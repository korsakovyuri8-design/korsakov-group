"""Korsakov Atlas - public demo service (Competition Release 1.0).

    GET  /                    the demo page (import first, the 90-second demo second)
    GET  /demo/sample         a new session with the three sample bookings
    POST /demo/import         {session?, text | sample} -> what Atlas understood + the trip
    GET  /demo/trip/{session} the current trip picture
    POST /demo/reset          {session} -> end access; preserve required real-world transaction records
    GET  /health

Privacy (docs/ATLAS_RELEASE.md): raw documents are never logged or returned
and Atlas Web does not retain the full raw source body in durable storage.
Structured trip facts, provenance and transaction state may be durable while
the session is active. Anonymous trip state is removed on reset or TTL expiry
unless a real-world provider transaction must be retained for audit,
reconciliation or cancellation. One document is at most 150 KB. Unknown
formats are refused - never stored, never sent to a model.

    uvicorn app.atlas_web.app:create_app --factory
"""

from __future__ import annotations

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
from fastapi.responses import HTMLResponse

from app.atlas_web import intake, view
from app.atlas_web.sessions import DemoSession, SessionStore, validate_production_storage
from app.atlas_web.localization import AtlasJSONResponse as JSONResponse, choose_language, language
from app.atlas_web.pdf_import import PDFError, PDFExtractor, MAX_PDF_BYTES
from app.atlas_web.revenue import revenue_router
from app.config import get_settings
from app.jobs.queue import PermanentJobError, RetryableJobError
from app.journey import ingest, plan_answers, route_planner
from app.mobility import marketplace as mobility_marketplace
from app.trip import atlas_demo

log = logging.getLogger("atlas_web")
PAGE = Path(__file__).with_name("static") / "index.html"
SAMPLES = {"flight": "F1", "hotel": "F2", "restaurant": "F3", "transfer": "F13", "flight_change": "F1c"}
LIMITS = {"session": (10, 60.0), "import": (30, 60.0), "read": (120, 60.0)}     # requests per window (s)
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


def create_app(*, store: SessionStore | None = None, clock: Callable[[], float] = time.monotonic,
               utcnow: Callable[[], datetime] | None = None) -> FastAPI:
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

    def unreadable_response(s: DemoSession | None) -> JSONResponse:
        if s is None:
            return JSONResponse({"session": None, "understood": UNREADABLE, "trip": None})
        with s.lock:
            return JSONResponse({"session": s.token, "understood": UNREADABLE, "trip": trip(s)})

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
        clock_mode = "demo" if payload.get("sample") in SAMPLES else "live"
        if payload.get("sample") in SAMPLES:
            doc = SAMPLES[payload["sample"]]
            raw, kind, source = (atlas_demo.FIX / atlas_demo.DOCS[doc][1]).read_text(encoding="utf-8"), \
                atlas_demo.DOCS[doc][0], f"sample:{doc}"
        else:
            try:
                raw = intake.prepare(str(payload.get("text") or ""))
            except intake.TooLarge:
                return JSONResponse(status_code=413, content={"message": "This document is too large for the demo "
                                                                         "(limit 150 KB)."})
            except intake.UnreadableDocument:
                return unreadable_response(s)
            kind, source = intake.recognise(raw), "pasted"
            if kind is None:                       # not stored, not sent anywhere
                log.info("import outcome=unreadable")
                return unreadable_response(s)
        s = s or store.create(clock_mode=clock_mode, client_timezone=client_timezone)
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
        try:
            text = await pdf_extractor.extract(bytes(chunks))
            raw = intake.prepare(text, force_body=True)
        except PDFError as error:
            return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})
        except intake.TooLarge:
            error = PDFError("pdf_too_much_text")
            return JSONResponse(status_code=error.status, content={"code": error.code, "message": error.message})
        except intake.UnreadableDocument:
            return unreadable_response(s)
        kind = intake.recognise(raw)
        if kind is None:
            return unreadable_response(s)
        zone = _client_timezone(request.headers.get("x-atlas-timezone"))
        if s is not None and zone:
            store.set_client_timezone(s, zone)
        s = s or store.create(clock_mode="live", client_timezone=zone)
        with s.lock:
            cards = ingest_document(s, raw, kind, "pdf")
            card = cards[0] if len(cards) == 1 else cards
            log.info("import outcome=%s kind=%s source=pdf bookings=%d", cards[0]["outcome"], kind, len(cards))
            return JSONResponse({"session": s.token, "understood": card, "trip": trip(s)})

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
