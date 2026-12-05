"""Korsakov Atlas - public demo service (Competition Release 1.0).

    GET  /                    the demo page (import first, the 90-second demo second)
    GET  /demo/sample         a new session with the three sample bookings
    POST /demo/import         {session?, text | sample, assist?} -> what Atlas understood + the trip
    POST /demo/import/pdf     a PDF (text layer, or a scan read by local text recognition)
    POST /demo/import/image   a JPEG / PNG / WebP photo or screenshot, read by local text recognition
    GET  /demo/trip/{session} the current trip picture
    POST /demo/reset          {session} -> end access; preserve required real-world transaction records
    GET  /health

Privacy (docs/ATLAS_RELEASE.md): raw documents are never logged or returned
and Atlas Web does not retain the full raw source body in durable storage.
Structured trip facts, provenance and transaction state may be durable while
the session is active. Anonymous trip state is removed on reset or TTL expiry
unless a real-world provider transaction must be retained for audit,
reconciliation or cancellation. One document is at most 150 KB. Unknown
formats are refused and never stored. A document Atlas's own parsers cannot
read is sent to a language model ONLY when the operator configured one and the
traveller explicitly asked for assisted reading in that request (assist.py).
Photos and scans are read by a local engine and never leave the server (ocr.py).

    uvicorn app.atlas_web.app:create_app --factory
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from fastapi.responses import HTMLResponse

from app.atlas_web import assist, intake, ocr, view
from app.atlas_web.sessions import DemoSession, SessionStore, validate_production_storage
from app.atlas_web.localization import AtlasJSONResponse as JSONResponse, choose_language, language
from app.atlas_web.pdf_import import PDFError, PDFExtractor, MAX_PDF_BYTES
from app.atlas_web.revenue import revenue_router
from app import flightstatus
from app.config import get_settings
from app.db.models import TripItem
from app.llm.base import LLMProvider
from app.jobs.queue import PermanentJobError, RetryableJobError
from app.journey import ingest, plan_answers, removal, route_planner
from app.mobility import marketplace as mobility_marketplace
from app.trip import atlas_demo

log = logging.getLogger("atlas_web")
PAGE = Path(__file__).with_name("static") / "index.html"
SAMPLES = {"flight": "F1", "hotel": "F2", "restaurant": "F3", "transfer": "F13", "flight_change": "F1c"}
LIMITS = {"session": (10, 60.0), "import": (30, 60.0), "read": (120, 60.0),      # requests per window (s)
          "assist": (6, 60.0), "ocr": (10, 60.0), "status": (12, 60.0)}
ASSIST_UNAVAILABLE = {"code": "assist_unavailable",
                      "message": "Assisted reading is not available right now. No trip data was changed."}
_DEFAULT = object()
UNREADABLE = {"outcome": "unreadable", "message": "Atlas can't read this booking format yet.",
              "detail": "No trip data was changed."}
ENDED = {"message": "This demo session has ended. Start again with your bookings or the samples."}
CSP = ("default-src 'self'; script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'none'; form-action 'self'")


def _client_timezone(value: Any) -> str | None:
    """A browser-supplied IANA zone is display context, never a travel fact."""
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    return value


class RateLimiter:
    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock, self.hits, self.lock = clock, defaultdict(deque), threading.Lock()

    def allow(self, bucket: str, who: str) -> bool:
        limit, window = LIMITS[bucket]
        now = self.clock()
        with self.lock:
            q = self.hits[(bucket, who)]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True


def _visitor(request: Request) -> str:
    """The rate-limit key: the last X-Forwarded-For hop as Cloud Run passes it on.
    Best effort against casual overuse of the demo - not a security boundary."""
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else "unknown")


def _page_template() -> str:
    """The page with the playback scenes and the sample e-mail bodies embedded (computed once)."""
    def blob(obj: Any) -> str:
        return json.dumps(obj, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")

    samples = []                                             # in story order: what a visitor may paste
    for key, doc in SAMPLES.items():
        raw = (atlas_demo.FIX / atlas_demo.DOCS[doc][1]).read_text(encoding="utf-8")
        samples.append({"key": key, "label": atlas_demo.DOC_LABELS[doc], "text": raw.split("\n\n", 1)[1]})
    html = PAGE.read_text(encoding="utf-8")
    return (html.replace("/*ATLAS-PLAYBACK*/{}", blob(atlas_demo.run()))
                .replace("/*ATLAS-SAMPLES*/[]", blob(samples)))


def _assist_model() -> LLMProvider | None:
    """The model used for assisted reading, or None. Off unless the operator turns it on."""
    settings = get_settings()
    if not getattr(settings, "atlas_assist_enabled", False) or settings.llm_provider == "none":
        return None
    from app.llm.factory import build_llm
    return build_llm(settings.model_copy(update={
        "llm_model": settings.atlas_assist_model or settings.llm_model,
        "llm_timeout_seconds": settings.atlas_assist_timeout_seconds}))


def _flight_status_service() -> flightstatus.Service | None:
    """The live-status service, or None. Off unless the operator enables it and supplies a key."""
    settings = get_settings()
    if not getattr(settings, "atlas_flight_status_enabled", False):
        return None
    if not getattr(settings, "atlas_flight_status_api_key", ""):
        return None
    if getattr(settings, "atlas_flight_status_provider", "") != "aerodatabox":
        return None
    from app.flightstatus.aerodatabox import AeroDataBox
    return flightstatus.Service(AeroDataBox(
        api_key=settings.atlas_flight_status_api_key, base_url=settings.atlas_flight_status_base_url,
        host=settings.atlas_flight_status_host, timeout=settings.atlas_flight_status_timeout_seconds),
        daily_budget=settings.atlas_flight_status_daily_limit)


def create_app(*, store: SessionStore | None = None, clock: Callable[[], float] = time.monotonic,
               utcnow: Callable[[], datetime] | None = None,
               assist_llm: LLMProvider | None | object = _DEFAULT,
               ocr_extractor: ocr.OCRExtractor | None = None,
               flight_status: flightstatus.Service | None | object = _DEFAULT) -> FastAPI:
    if store is None:
        settings = get_settings()
        validate_production_storage(settings)
        store = SessionStore(
            database_url=settings.database_url,
            ttl_seconds=settings.atlas_session_ttl_seconds,
            max_sessions=settings.atlas_max_sessions,
        )
    limiter = RateLimiter(clock)
    pdf_extractor = PDFExtractor()
    if assist_llm is _DEFAULT:
        assist_llm = _assist_model()
    if flight_status is _DEFAULT:
        flight_status = _flight_status_service()
    if ocr_extractor is None:
        ocr_settings = get_settings()
        ocr_extractor = ocr.OCRExtractor(languages=getattr(ocr_settings, "atlas_ocr_languages", "rus+eng"),
                                         enabled=getattr(ocr_settings, "atlas_ocr_enabled", True))
    utcnow = utcnow or (lambda: datetime.now(timezone.utc))
    template = _page_template()
    app = FastAPI(title="Korsakov Atlas demo", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(revenue_router(store.factory, clock, utcnow))

    @app.middleware("http")
    async def headers(request: Request, call_next):  # noqa: ANN001, ANN202
        selected = choose_language(request.headers.get("x-atlas-language"), request.headers.get("accept-language"))
        marker = language.set(selected)
        try:
            try:
                response = await call_next(request)
            except Exception as exc:
                # Consume endpoint failures before ASGI can log raw traceback.
                response = await unhandled(request, exc)
        finally:
            language.reset(marker)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/demo"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Language"] = selected
            response.headers["Vary"] = "X-Atlas-Language, Accept-Language"
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception) -> JSONResponse:
        # A concrete URL may contain the bearer token in /demo/trip/{token}.
        # Log only the registered route template, never the URL, body or error
        # message. Fail closed when routing has not selected a template.
        route = getattr(request.scope.get("route"), "path", None)
        log.error("error route=%s type=%s", route if isinstance(route, str) else "unmatched", type(exc).__name__)
        return JSONResponse(status_code=500, content={"message": "Something went wrong. The result could not be confirmed."})

    def limited(request: Request, bucket: str) -> JSONResponse | None:
        if limiter.allow(bucket, _visitor(request)):
            return None
        return JSONResponse(status_code=429, content={"message": "Too many requests. Please wait a minute."})

    def trip(s: DemoSession) -> dict[str, Any]:
        now = atlas_demo.NOW if s.clock_mode == "demo" else utcnow()
        try:
            picture = view.picture(s.db, s.trip_id, s.world, now_utc=now, clock=s.clock_mode,
                                   fallback_timezone=s.client_timezone)
            # Cached sessions outlive requests. Release the read transaction
            # now, or file SQLite keeps a shared lock that blocks another
            # traveller's write. Mutations are committed by callers before
            # rendering; expire_on_commit=False keeps their ORM objects usable.
            s.db.commit()
            return picture
        except Exception:
            s.db.rollback()
            raise

    def ingest_one(s: DemoSession, raw: str, kind: str, source: str, *, commit: bool = True) -> dict[str, Any]:
        items = atlas_demo.items_of(s.db, s.trip_id)
        before = {k: (v.status, v.current_revision) for k, v in items.items()}
        report = ingest.import_document(
            s.db,
            s.trip_id,
            kind=kind,
            raw=raw,
            source_id=source,
            received_at=utcnow(),
            retain_raw=False,
        )
        if commit:
            s.db.commit()
        item = report.item
        if item is None and "unparsed_document" in report.issues:
            return dict(UNREADABLE)
        return view.understood(item, report, before.get(item.identity) if item is not None else None)

    def ingest_document(s: DemoSession, raw: str, kind: str, source: str) -> list[dict[str, Any]]:
        """Commit all bookings from one public document, or none of them.

        Journey imports can create source/issue rows even when a segment is
        ambiguous. Public refusals promise no trip changes, including those
        rows and any earlier segment revisions, so roll the transaction back.
        The caller holds the session lock throughout this operation.
        """
        try:
            cards = []
            for part in intake.split(raw, kind):
                card = ingest_one(s, part, kind, source, commit=False)
                if card["outcome"] in {"unreadable", "ambiguous"}:
                    s.db.rollback()
                    return [card]
                cards.append(card)
            s.db.commit()
            return cards
        except intake.UnreadableDocument:
            s.db.rollback()
            return [dict(UNREADABLE)]
        except Exception:
            # Keep cached ORM sessions usable after a parser/database failure.
            # The existing exception handler returns a sanitized response.
            s.db.rollback()
            raise

    def unreadable_response(s: DemoSession | None, *, assist_available: bool = False) -> JSONResponse:
        card = dict(UNREADABLE)
        if assist_available:                    # the client may ask again with the traveller's consent
            card["assist_available"] = True
        if s is None:
            return JSONResponse({"session": None, "understood": card, "trip": None})
        with s.lock:
            return JSONResponse({"session": s.token, "understood": card, "trip": trip(s)})

    def ingest_assisted(s: DemoSession, docs: list[assist.Document], source: str) -> list[dict[str, Any]]:
        """All bookings a model proposed for one document, or none of them."""
        try:
            cards = []
            for doc in docs:
                card = ingest_one(s, doc.raw, doc.kind, source, commit=False)
                if card["outcome"] in {"unreadable", "ambiguous"}:
                    s.db.rollback()
                    return [card]
                card["assisted"] = True
                cards.append(card)
            s.db.commit()
            return cards
        except Exception:
            s.db.rollback()
            raise

    async def read_and_import(request: Request, s: DemoSession | None, raw: str, source: str, *,
                              allow_assist: bool, zone: str | None, recognised: bool = False) -> JSONResponse:
        """The one way a traveller's document (pasted, PDF, photo) becomes trip data."""
        kind = intake.recognise(raw)
        docs: list[assist.Document] = []
        if kind is None:
            if assist_llm is None:                 # not stored, not sent anywhere
                log.info("import outcome=unreadable source=%s", source)
                return unreadable_response(s)
            if not allow_assist:
                log.info("import outcome=unreadable source=%s assist=offered", source)
                return unreadable_response(s, assist_available=True)
            if (refused := limited(request, "assist")) is not None:
                return refused
            try:
                docs = await asyncio.to_thread(assist.read, assist_llm, raw)
            except assist.AssistUnavailable:
                log.info("import outcome=assist_unavailable source=%s", source)
                return JSONResponse(status_code=503, content=dict(ASSIST_UNAVAILABLE))
            if not docs:
                log.info("import outcome=unreadable source=%s assist=used", source)
                return unreadable_response(s)
        if s is not None and zone:
            store.set_client_timezone(s, zone)
        s = s or store.create(clock_mode="live", client_timezone=zone)
        with s.lock:
            if kind is not None:
                cards = ingest_document(s, raw, kind, source)
            else:
                cards = ingest_assisted(s, docs, "assisted:" + source)
            if recognised:                         # read from pixels: the traveller should verify it
                for card in cards:
                    if card.get("outcome") not in {"unreadable", "ambiguous"}:
                        card["recognised"] = True
            card = cards[0] if len(cards) == 1 else cards   # one booking keeps the one-card response
            log.info("import outcome=%s kind=%s source=%s bookings=%d assisted=%s", cards[0]["outcome"],
                     kind or "assisted", source, len(cards), kind is None)
            return JSONResponse({"session": s.token, "understood": card, "trip": trip(s)})

    def error_response(error: PDFError | ocr.OCRError) -> JSONResponse:
        return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})

    def assist_allowed(request: Request) -> bool:
        return request.headers.get("x-atlas-assist", "").strip().lower() == "allow"

    @app.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(template.replace("{{NONCE}}", nonce),
                            headers={"Content-Security-Policy": CSP.format(nonce=nonce)})

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/demo/sample")
    def sample(request: Request) -> JSONResponse:
        if (refused := limited(request, "session")) is not None:
            return refused
        s = store.create(clock_mode="demo")
        with s.lock:
            cards = [ingest_one(s, (atlas_demo.FIX / atlas_demo.DOCS[d][1]).read_text(encoding="utf-8"),
                                atlas_demo.DOCS[d][0], f"sample:{d}") for d in ("F1", "F2", "F3")]
            return JSONResponse({"session": s.token, "understood": cards, "trip": trip(s)})

    @app.post("/demo/import")
    async def import_(request: Request) -> JSONResponse:
        if (refused := limited(request, "import")) is not None:
            return refused
        body = await request.body()
        if len(body) > intake.MAX_DOCUMENT_BYTES + 4096:
            return JSONResponse(status_code=413, content={"message": "This document is too large for the demo "
                                                                     "(limit 150 KB)."})
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send the document as JSON text."})
        if not isinstance(payload, dict):
            return JSONResponse(status_code=400, content={"message": "Send the document as JSON text."})
        token = payload.get("session")
        s = store.get(token) if token else None
        if token and s is None:
            return JSONResponse(status_code=404, content=ENDED)
        client_timezone = _client_timezone(payload.get("client_timezone"))
        if s is not None and client_timezone:
            store.set_client_timezone(s, client_timezone)
        if payload.get("sample") not in SAMPLES:
            try:
                raw = intake.prepare(str(payload.get("text") or ""))
            except intake.TooLarge:
                return JSONResponse(status_code=413, content={"message": "This document is too large for the demo "
                                                                         "(limit 150 KB)."})
            except intake.UnreadableDocument:
                return unreadable_response(s)
            return await read_and_import(request, s, raw, "pasted", allow_assist=payload.get("assist") is True,
                                         zone=client_timezone)
        doc = SAMPLES[payload["sample"]]
        raw, kind, source = (atlas_demo.FIX / atlas_demo.DOCS[doc][1]).read_text(encoding="utf-8"), \
            atlas_demo.DOCS[doc][0], f"sample:{doc}"
        s = s or store.create(clock_mode="demo", client_timezone=client_timezone)
        with s.lock:
            cards = ingest_document(s, raw, kind, source)
            card = cards[0] if len(cards) == 1 else cards   # one booking keeps the one-card response
            log.info("import outcome=%s kind=%s bookings=%d", cards[0]["outcome"], kind, len(cards))
            return JSONResponse({"session": s.token, "understood": card, "trip": trip(s)})

    def bearer(request: Request) -> str | None:
        header = request.headers.get("authorization", "")
        if not header:
            return None
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 512 or any(c.isspace() for c in token):
            raise ValueError("invalid_session_header")
        return token

    @app.post("/demo/import/pdf")
    async def import_pdf(request: Request) -> JSONResponse:
        if (refused := limited(request, "import")) is not None:
            return refused
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/pdf":
            return JSONResponse(status_code=415, content={"code": "pdf_content_type", "message": "Send a PDF document."})
        try:
            token = bearer(request)
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "The session header is invalid."})
        s = store.get(token) if token else None
        if token and s is None:
            return JSONResponse(status_code=404, content=ENDED)
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > MAX_PDF_BYTES:
                error = PDFError("pdf_too_large")
                return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})
            chunks.extend(chunk)
        recognised = False
        try:
            try:
                text = await pdf_extractor.extract(bytes(chunks))
            except PDFError as error:
                # A scan has no text layer. Read its pages with the local engine instead.
                if error.code != "pdf_no_text" or not ocr_extractor.available:
                    raise
                if (refused := limited(request, "ocr")) is not None:
                    return refused
                try:
                    text, recognised = await ocr_extractor.pdf(bytes(chunks)), True
                except ocr.OCRError as failed:
                    if failed.code == "ocr_no_text":           # an empty scan is still "no text in this PDF"
                        raise error from None
                    raise
            raw = intake.prepare(text, force_body=True)
        except (PDFError, ocr.OCRError) as error:
            return error_response(error)
        except intake.TooLarge:
            return error_response(PDFError("pdf_too_much_text"))
        except intake.UnreadableDocument:
            return unreadable_response(s)
        return await read_and_import(request, s, raw, "scan" if recognised else "pdf",
                                     allow_assist=assist_allowed(request), recognised=recognised,
                                     zone=_client_timezone(request.headers.get("x-atlas-timezone")))

    @app.post("/demo/import/image")
    async def import_image(request: Request) -> JSONResponse:
        if (refused := limited(request, "import")) is not None:
            return refused
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() not in ocr.IMAGE_TYPES:
            return JSONResponse(status_code=415, content={"code": "image_content_type",
                                                          "message": "Send a JPEG, PNG or WebP picture."})
        try:
            token = bearer(request)
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "The session header is invalid."})
        s = store.get(token) if token else None
        if token and s is None:
            return JSONResponse(status_code=404, content=ENDED)
        if (refused := limited(request, "ocr")) is not None:
            return refused
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > ocr.MAX_IMAGE_BYTES:
                return error_response(ocr.OCRError("image_too_large"))
            chunks.extend(chunk)
        try:
            raw = intake.prepare(await ocr_extractor.image(bytes(chunks)), force_body=True)
        except ocr.OCRError as error:
            return error_response(error)
        except intake.TooLarge:
            return error_response(ocr.OCRError("pdf_too_much_text"))
        except intake.UnreadableDocument:
            return unreadable_response(s)
        return await read_and_import(request, s, raw, "image", allow_assist=assist_allowed(request),
                                     recognised=True,
                                     zone=_client_timezone(request.headers.get("x-atlas-timezone")))

    @app.get("/demo/capabilities")
    def capabilities() -> JSONResponse:
        """What this server can do with a document, so clients offer only real choices."""
        return JSONResponse({"assist": assist_llm is not None, "ocr": ocr_extractor.available,
                             "image_types": list(ocr.IMAGE_TYPES) if ocr_extractor.available else [],
                             "flight_status": flight_status is not None})

    @app.post("/demo/flight-status")
    async def flight_status_now(request: Request) -> JSONResponse:
        """A live reading for one flight of the caller's trip, attributed to the outside service.
        It is returned, never stored: the trip and the booking's own status do not change."""
        if (refused := limited(request, "status")) is not None:
            return refused
        try:
            token = bearer(request)
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})
        s = store.get(token) if token else None
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)
        if flight_status is None:
            return JSONResponse(status_code=503, content={
                "code": "flight_status_unavailable",
                "message": "Live flight status is not connected on this server."})
        key = payload.get("key") if isinstance(payload, dict) else None
        with s.lock:
            item = s.db.scalar(select(TripItem).where(
                TripItem.trip_id == s.trip_id, TripItem.identity == str(key or ""), TripItem.kind == "flight"))
            details = dict(item.details or {}) if item is not None else None
            departs = ((item.times or {}).get("departs") or {}) if item is not None else {}
            s.db.rollback()  # read only; release the transaction as the trip view does
        if details is None:
            return JSONResponse(status_code=404, content={"code": "flight_status_no_flight",
                                                          "message": "That flight is no longer in this trip."})
        # The date the flight leaves now: a schedule change moves "departs", while service_date
        # stays as the anchor the booking was first identified by.
        moved = departs.get("local") if isinstance(departs, dict) else None
        number = str(details.get("flight_number") or "")
        day = moved[:10] if isinstance(moved, str) and len(moved) >= 10 else str(details.get("service_date") or "")
        origin, destination = str(details.get("origin") or ""), str(details.get("destination") or "")
        if not flightstatus.valid_flight(number) or len(origin) != 3 or len(destination) != 3:
            return JSONResponse(status_code=409, content={
                "code": "flight_status_not_identified",
                "message": "This booking does not name the flight and airports precisely enough for a live status."})
        if not flightstatus.in_window(day, utcnow().date()):
            return JSONResponse(status_code=409, content={
                "code": "flight_status_window",
                "message": "Live status is available from two days before departure until the day after."})
        try:
            found = await run_in_threadpool(lambda: flight_status.lookup(
                flight=number, day=day, origin=origin, destination=destination, now=utcnow()))
        except flightstatus.StatusError as error:
            log.info("flight status lookup failed reason=%s", error)
            return JSONResponse(status_code=502, content={
                "code": "flight_status_failed",
                "message": "The flight data service did not answer. Try again in a few minutes."})
        if found is None:
            return JSONResponse(status_code=404, content={
                "code": "flight_status_not_found",
                "message": "The flight data service has no single matching flight for this booking."})
        return JSONResponse({"status": found.as_json(language.get())})

    @app.post("/demo/item/remove")
    async def item_remove(request: Request) -> JSONResponse:
        """Erase one booking from the caller's trip at their request (app.journey.removal)."""
        if (refused := limited(request, "import")) is not None:
            return refused
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})
        payload = payload if isinstance(payload, dict) else {}
        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)
        key = str(payload.get("key") or "")
        with s.lock:
            try:
                removed = removal.remove_item(s.db, s.trip_id, key)
            except removal.NotRemovable:
                s.db.rollback()
                return JSONResponse(status_code=409, content={
                    "code": "item_not_removable",
                    "message": "This entry cannot be removed here."})
            except Exception:
                s.db.rollback()
                raise
            if not removed:
                s.db.rollback()
                return JSONResponse(status_code=404, content={
                    "code": "item_not_found",
                    "message": "That booking is no longer in this trip."})
            s.db.commit()
            return JSONResponse({"session": s.token, "removed": True, "trip": trip(s)})

    @app.post("/demo/plan/role")
    async def plan_role(request: Request) -> JSONResponse:
        if (refused := limited(request, "import")) is not None:
            return refused
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        plan_key = str(payload.get("plan_key") or "")
        role = str(payload.get("role") or "")

        if not plan_key or role not in plan_answers.PLACE_ROLES:
            return JSONResponse(
                status_code=400,
                content={"message": "Choose event venue, stay, or both."},
            )

        with s.lock:
            result = plan_answers.set_place_role(
                s.db,
                s.trip_id,
                plan_key,
                role,
                received_at=utcnow(),
            )
            if result is None:
                return JSONResponse(
                    status_code=404,
                    content={"message": "That stated plan is no longer available."},
                )

            _, changed = result
            s.db.commit()
            return JSONResponse({
                "session": s.token,
                "changed": changed,
                "trip": trip(s),
            })

    @app.post("/demo/plan/date")
    async def plan_date(request: Request) -> JSONResponse:
        if (refused := limited(request, "import")) is not None:
            return refused

        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        try:
            with s.lock:
                result = plan_answers.set_date_text(
                    s.db,
                    s.trip_id,
                    str(payload.get("plan_key") or ""),
                    str(payload.get("value") or ""),
                    received_at=utcnow(),
                )

                if result is None:
                    return JSONResponse(
                        status_code=404,
                        content={"message": "That stated plan is no longer available."},
                    )

                _, changed = result
                s.db.commit()

                return JSONResponse({
                    "session": s.token,
                    "changed": changed,
                    "trip": trip(s),
                })

        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"code": "plan_date_invalid", "message": "Choose a valid calendar date."},
            )


    @app.post("/demo/plan/stay-intent")
    async def plan_stay_intent(request: Request) -> JSONResponse:
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        value = payload.get("value")
        if not isinstance(value, bool):
            return JSONResponse(
                status_code=400,
                content={"message": "Choose whether you need an overnight stay."},
            )

        with s.lock:
            result = plan_answers.set_overnight_stay(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
                value,
                received_at=utcnow(),
            )

            if result is None:
                return JSONResponse(
                    status_code=404,
                    content={"message": "That stated plan is no longer available."},
                )

            _, changed = result
            s.db.commit()

            return JSONResponse({
                "session": s.token,
                "changed": changed,
                "trip": trip(s),
            })


    @app.post("/demo/plan/origin")
    async def plan_origin(request: Request) -> JSONResponse:
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        try:
            with s.lock:
                result = plan_answers.set_origin_text(
                    s.db,
                    s.trip_id,
                    str(payload.get("plan_key") or ""),
                    str(payload.get("origin") or ""),
                    received_at=utcnow(),
                )

                if result is None:
                    return JSONResponse(
                        status_code=404,
                        content={"message": "That stated plan is no longer available."},
                    )

                _, changed = result
                s.db.commit()

                return JSONResponse({
                    "session": s.token,
                    "changed": changed,
                    "trip": trip(s),
                })
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Tell Atlas where you will be coming from."},
            )


    @app.post("/demo/plan/arrival-time")
    async def plan_arrival_time(request: Request) -> JSONResponse:
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        try:
            with s.lock:
                result = plan_answers.set_arrival_time(
                    s.db,
                    s.trip_id,
                    str(payload.get("plan_key") or ""),
                    str(payload.get("value") or ""),
                    received_at=utcnow(),
                )

                if result is None:
                    return JSONResponse(
                        status_code=404,
                        content={"message": "That stated plan is no longer available."},
                    )

                _, changed = result
                s.db.commit()

                return JSONResponse({
                    "session": s.token,
                    "changed": changed,
                    "trip": trip(s),
                })
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Choose a valid arrival time."},
            )


    @app.post("/demo/plan/route")
    async def plan_route(request: Request) -> JSONResponse:
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        with s.lock:
            try:
                route = route_planner.plan_and_store(
                    s.db,
                    s.trip_id,
                    str(payload.get("plan_key") or ""),
                    generated_at=utcnow(),
                )
            except route_planner.RoutePlanError as exc:
                return JSONResponse(
                    status_code=exc.status,
                    content={
                        "code": exc.code,
                        "message": exc.message,
                    },
                )

            s.db.commit()

            return JSONResponse({
                "session": s.token,
                "route_plan": route,
                "trip": trip(s),
            })


    @app.post("/demo/plan/mobility")
    async def plan_mobility(request: Request) -> JSONResponse:
        try:
            payload = json.loads(
                await request.body() or b"{}"
            )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))

        if s is None:
            return JSONResponse(
                status_code=404,
                content=ENDED,
            )

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            try:
                result = mobility_marketplace.compare(
                    s.db,
                    plan,
                    now=utcnow(),
                )
            except ValueError as exc:
                return JSONResponse(
                    status_code=409,
                    content={
                        "message":
                            "The journey is not ready for transport search.",
                        "reason": str(exc),
                    },
                )

            s.db.commit()

            return JSONResponse({
                "session": s.token,
                "mobility": result,
                "trip": trip(s),
            })


    @app.post("/demo/plan/transport-state")
    async def plan_transport_state(request: Request) -> JSONResponse:
        if (refused := limited(request, "read")) is not None:
            return refused

        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            quote = mobility_marketplace.active_transfer_quote(
                s.db,
                s.trip_id,
                plan,
                now=utcnow(),
            )

            return JSONResponse({
                "session": s.token,
                "quote": quote,
            })


    @app.post("/demo/plan/transfer-quote")
    async def plan_transfer_quote(
        request: Request,
    ) -> JSONResponse:
        try:
            payload = json.loads(
                await request.body() or b"{}"
            )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))

        if s is None:
            return JSONResponse(
                status_code=404,
                content=ENDED,
            )

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            try:
                quote, provider_name = (
                    mobility_marketplace
                    .create_transfer_quote(
                        s.db,
                        s.trip_id,
                        plan,
                        now=utcnow(),
                    )
                )
            except ValueError as exc:
                s.db.rollback()

                return JSONResponse(
                    status_code=409,
                    content={
                        "message":
                            "No transfer quote is available.",
                        "reason": str(exc),
                    },
                )

            s.db.commit()

            return JSONResponse({
                "session": s.token,
                "quote":
                    mobility_marketplace.quote_payload(
                        quote,
                        provider_name,
                    ),
                "trip": trip(s),
            })


    @app.post("/demo/plan/transfer-confirm")
    async def plan_transfer_confirm(
        request: Request,
    ) -> JSONResponse:
        try:
            payload = json.loads(
                await request.body() or b"{}"
            )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))

        if s is None:
            return JSONResponse(
                status_code=404,
                content=ENDED,
            )

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            try:
                txn = (
                    mobility_marketplace
                    .confirm_transfer_quote(
                        s.db,
                        s.trip_id,
                        plan,
                        str(payload.get("quote_id") or ""),
                        consent=(
                            payload.get("consent")
                            is True
                        ),
                        now=utcnow(),
                    )
                )
            except ValueError as exc:
                s.db.rollback()

                return JSONResponse(
                    status_code=409,
                    content={
                        "message":
                            "The transfer could not be confirmed.",
                        "reason": str(exc),
                    },
                )

            s.db.commit()

            picture = trip(s)

            plan_row = next(
                (
                    item for item in picture["items"]
                    if item["kind"] == "plan"
                    and item["key"] == plan.identity
                ),
                None,
            )

            change = (
                plan_row["detail"].get("transport_change")
                if plan_row is not None
                else None
            )

            # Replacement evidence must never fail open.
            if txn.quote.replaces_transaction_id and change is None:
                change = {
                    "status": "needs_attention",
                    "reason": "change_state_unavailable",
                }

            response = {
                "session": s.token,
                "transaction":
                    mobility_marketplace.transaction_payload(txn),
                "trip": picture,
            }

            if change is not None:
                response["change"] = change

            return JSONResponse(
                status_code=(
                    202
                    if change is not None
                    and change["status"] == "needs_attention"
                    else 200
                ),
                content=response,
            )


    @app.post("/demo/plan/transfer-cancellation")
    async def plan_transfer_cancellation(
        request: Request,
    ) -> JSONResponse:
        try:
            payload = json.loads(
                await request.body() or b"{}"
            )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        s = store.get(payload.get("session"))

        if s is None:
            return JSONResponse(
                status_code=404,
                content=ENDED,
            )

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            state = (
                mobility_marketplace
                .cancellation_payload(
                    s.db,
                    s.trip_id,
                    plan,
                    now=utcnow(),
                )
            )

            return JSONResponse({
                "session": s.token,
                "cancellation": state,
            })


    @app.post("/demo/plan/transfer-cancel")
    async def plan_transfer_cancel(
        request: Request,
    ) -> JSONResponse:
        try:
            payload = json.loads(
                await request.body() or b"{}"
            )
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Send JSON."},
            )

        if payload.get("consent") is not True:
            return JSONResponse(
                status_code=409,
                content={
                    "message":
                        "Explicit cancellation consent is required.",
                    "reason":
                        "explicit_cancellation_consent_required",
                },
            )

        s = store.get(payload.get("session"))

        if s is None:
            return JSONResponse(
                status_code=404,
                content=ENDED,
            )

        with s.lock:
            plan = mobility_marketplace.plan_item(
                s.db,
                s.trip_id,
                str(payload.get("plan_key") or ""),
            )

            if plan is None:
                return JSONResponse(
                    status_code=404,
                    content={
                        "message":
                            "That stated plan is no longer available."
                    },
                )

            try:
                txn = mobility_marketplace.cancel_transfer(
                    s.db,
                    s.trip_id,
                    plan,
                    transaction_id=str(
                        payload.get("transaction_id") or ""
                    ),
                    now=utcnow(),
                )
            except (RetryableJobError, PermanentJobError) as exc:
                s.db.rollback()
                return JSONResponse(
                    status_code=(
                        503 if isinstance(exc, RetryableJobError)
                        else 502
                    ),
                    content={
                        "reason": "provider_cancellation_unverified",
                        "message":
                            "Cancellation could not be verified. "
                            "Do not assume the booking is cancelled.",
                    },
                )
            except ValueError as exc:
                s.db.rollback()

                return JSONResponse(
                    status_code=409,
                    content={
                        "message":
                            "The transfer could not be cancelled.",
                        "reason": str(exc),
                    },
                )

            # Persist both successful cancellation and provider refusal.
            # A refused cancellation must not lose its audit trail.
            s.db.commit()

            response = {
                "session": s.token,
                "transaction":
                    mobility_marketplace.transaction_payload(txn),
                "trip": trip(s),
            }

            if txn.action.status.value == "cancelled":
                return JSONResponse(response)

            # Sandbox cancellation executes synchronously.
            # No CANCELLED state means no confirmed cancellation.
            if txn.provider.slug == "atlas-sandbox-transfer":
                return JSONResponse(
                    status_code=409,
                    content={
                        **response,
                        "reason": "provider_cancellation_not_confirmed",
                        "message":
                            "The provider did not confirm cancellation. "
                            "The transaction remains active.",
                    },
                )

            # Real providers may process cancellation asynchronously.
            return JSONResponse(
                status_code=202,
                content={
                    **response,
                    "reason": "cancellation_pending",
                    "message":
                        "Cancellation requested. "
                        "Awaiting provider confirmation.",
                },
            )


    @app.post("/demo/plan/party-size")
    async def plan_party_size(request: Request) -> JSONResponse:
        try:
            payload = json.loads(await request.body() or b"{}")
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "Send JSON."})

        s = store.get(payload.get("session"))
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)

        value = payload.get("value")

        try:
            with s.lock:
                result = plan_answers.set_party_size(
                    s.db,
                    s.trip_id,
                    str(payload.get("plan_key") or ""),
                    value,
                    received_at=utcnow(),
                )

                if result is None:
                    return JSONResponse(
                        status_code=404,
                        content={"message": "That stated plan is no longer available."},
                    )

                _, changed = result
                s.db.commit()

                return JSONResponse({
                    "session": s.token,
                    "changed": changed,
                    "trip": trip(s),
                })
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"message": "Choose between 1 and 20 travellers."},
            )


    @app.get("/demo/trip/{token}")
    def get_trip(token: str, request: Request) -> JSONResponse:
        if (refused := limited(request, "read")) is not None:
            return refused
        s = store.get(token)
        if s is None:
            return JSONResponse(status_code=404, content=ENDED)
        with s.lock:
            return JSONResponse({"session": s.token, "trip": trip(s)})

    @app.get("/demo/trip")
    def get_trip_authenticated(request: Request) -> JSONResponse:
        try:
            token = bearer(request)
        except ValueError:
            return JSONResponse(status_code=400, content={"message": "The session header is invalid."})
        return get_trip(token or "", request)

    @app.post("/demo/reset")
    async def reset(request: Request) -> JSONResponse:
        try:
            token = json.loads(await request.body() or b"{}").get("session")
        except ValueError:
            token = None
        store.drop(token)
        return JSONResponse({"ok": True})

    return app
