"""Live flight status from an outside data service, kept apart from trip truth.

A booking's own status in Atlas comes only from the provider's document. What this
package returns is a separate, clearly attributed reading of the moment: it is never
written to the trip, never changes an item's status, and is "unknown" whenever the
service's answer is missing, ambiguous or in a shape this code does not recognise.
Off unless the operator configures a provider and a key.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Protocol

STATES = ("scheduled", "check_in", "boarding", "departed", "landed", "delayed", "cancelled", "diverted", "unknown")
LABELS = {
    "en": {"scheduled": "On schedule", "check_in": "Check-in open", "boarding": "Boarding",
           "departed": "Departed", "landed": "Landed", "delayed": "Delayed", "cancelled": "Cancelled",
           "diverted": "Diverted", "unknown": "Status unknown"},
    "ru": {"scheduled": "По расписанию", "check_in": "Идёт регистрация", "boarding": "Посадка",
           "departed": "Вылетел", "landed": "Приземлился", "delayed": "Задержан", "cancelled": "Отменён",
           "diverted": "Направлен в другой аэропорт", "unknown": "Статус неизвестен"},
}
NOTE = {
    "en": "Live data from an outside service, not from your booking. The airline's own notice is what counts.",
    "ru": "Данные стороннего сервиса, а не вашей брони. Решающим остаётся сообщение авиакомпании.",
}
# How far from today a flight may be for a live lookup: services hold only near dates,
# and every lookup spends the operator's quota.
# One day wider than the promise on each side: "today" here is UTC, the flight's date is local.
DAYS_BEFORE, DAYS_AFTER = 3, 2
_FLIGHT = re.compile(r"^[A-Z0-9]{2,3}\d{1,4}[A-Z]?$")
_LOCAL = re.compile(r"^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})")
_SHORT = re.compile(r"^[A-Za-z0-9 \-]{1,8}$")


class StatusError(Exception):
    """The service could not be asked or did not answer usefully. Carries no trip data."""


class Provider(Protocol):
    name: str

    def flights(self, number: str, day: str) -> list[dict[str, Any]]:
        """Every flight the service lists for this number on this local departure date, as
        dictionaries in the neutral shape documented in ``reading``; [] when it knows none."""


@dataclass(frozen=True)
class Reading:
    flight: str
    day: str
    state: str
    departure: dict[str, str]
    arrival: dict[str, str]
    delay_minutes: int | None
    source: str
    fetched_at: str

    def as_json(self, language: str) -> dict[str, Any]:
        lang = "ru" if language == "ru" else "en"
        return {"flight": self.flight, "date": self.day, "state": self.state,
                "state_label": LABELS[lang][self.state], "departure": self.departure,
                "arrival": self.arrival, "delay_minutes": self.delay_minutes, "source": self.source,
                "fetched_at": self.fetched_at, "note": NOTE[lang]}


def valid_flight(number: str) -> bool:
    return bool(_FLIGHT.fullmatch(number or ""))


def in_window(day: str, today: date) -> bool:
    try:
        when = date.fromisoformat(day)
    except (TypeError, ValueError):
        return False
    return today - timedelta(days=DAYS_AFTER) <= when <= today + timedelta(days=DAYS_BEFORE)


def _local(value: Any) -> str:
    match = _LOCAL.match(value) if isinstance(value, str) else None
    if not match:
        return ""
    try:
        return datetime.fromisoformat(f"{match[1]}T{match[2]}").isoformat(timespec="minutes")
    except ValueError:
        return ""


def _short(value: Any) -> str:
    return value.strip() if isinstance(value, str) and _SHORT.match(value.strip()) else ""


def _side(raw: Any, *, belt: bool) -> dict[str, str]:
    raw = raw if isinstance(raw, dict) else {}
    out = {"airport": _short(raw.get("airport")).upper(), "scheduled": _local(raw.get("scheduled")),
           "expected": _local(raw.get("expected")), "terminal": _short(raw.get("terminal")),
           "gate": _short(raw.get("gate"))}
    if belt:
        out["baggage_belt"] = _short(raw.get("baggage_belt"))
    if out["expected"] == out["scheduled"]:
        out["expected"] = ""
    return out


def _delay(side: dict[str, str]) -> int | None:
    if not side["scheduled"] or not side["expected"]:
        return None
    minutes = int((datetime.fromisoformat(side["expected"]) - datetime.fromisoformat(side["scheduled"])).total_seconds() // 60)
    return minutes if -720 <= minutes <= 2880 else None


def reading(candidates: list[dict[str, Any]], *, flight: str, day: str, origin: str, destination: str,
            source: str, fetched_at: datetime) -> Reading | None:
    """Pick the one listed flight that is this booking's flight, or nothing.

    Neutral candidate shape (a provider adapter produces it):
    ``{"state": one of STATES, "departure": {"airport", "scheduled", "expected", "terminal", "gate"},
    "arrival": {... , "baggage_belt"}}`` with local times as "YYYY-MM-DD HH:MM" or ISO.
    The same number can fly several legs a day, so both airports and the departure date must agree;
    if more than one candidate still fits, none is chosen.
    """
    fits = []
    for raw in candidates if isinstance(candidates, list) else []:
        if not isinstance(raw, dict):
            continue
        departure, arrival = _side(raw.get("departure"), belt=False), _side(raw.get("arrival"), belt=True)
        if departure["airport"] != origin.upper() or arrival["airport"] != destination.upper():
            continue
        if not departure["scheduled"].startswith(day):
            continue
        state = raw.get("state") if raw.get("state") in STATES else "unknown"
        fits.append((state, departure, arrival))
    if len(fits) != 1:
        return None
    state, departure, arrival = fits[0]
    delay = _delay(departure)
    if state == "scheduled" and delay is not None and delay >= 15:
        state = "delayed"  # the service still says "expected" but has already moved the time
    return Reading(flight=flight, day=day, state=state, departure=departure, arrival=arrival,
                   delay_minutes=delay, source=source, fetched_at=fetched_at.isoformat(timespec="seconds"))


@dataclass
class Service:
    """Asks the provider at most once per flight number and day within ``ttl`` seconds.

    What is cached is the provider's whole answer for (number, day), so the same flight asked about
    with other airports costs nothing more. A failure is remembered briefly too, and a process-wide
    daily budget stops any way of asking from spending the operator's quota without bound.
    """
    provider: Provider
    clock: Callable[[], float] = time.monotonic
    ttl: float = 600.0
    miss_ttl: float = 120.0
    error_ttl: float = 60.0
    daily_budget: int = 300
    max_entries: int = 500
    _cache: dict[tuple[str, str], tuple[float, float, Any]] = field(default_factory=dict)
    _spent: tuple[str, int] = ("", 0)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def _candidates(self, flight: str, day: str, today: str) -> list[dict[str, Any]]:
        key, moment = (flight, day), self.clock()
        with self._lock:
            held = self._cache.get(key)
            if held and moment - held[0] < held[1]:
                if isinstance(held[2], StatusError):
                    raise held[2]
                return held[2]
            spent = self._spent[1] if self._spent[0] == today else 0
            if spent >= self.daily_budget:
                raise StatusError("daily_budget")
            self._spent = (today, spent + 1)
        try:
            found: Any = self.provider.flights(flight, day)
            if not isinstance(found, list):
                found = []
            keep = self.ttl if found else self.miss_ttl
        except StatusError as error:
            found, keep = error, self.error_ttl
        except Exception as error:  # an adapter bug must never take the request down with it
            found, keep = StatusError(type(error).__name__), self.error_ttl
        with self._lock:
            if len(self._cache) >= self.max_entries:
                self._cache.clear()
            self._cache[key] = (moment, keep, found)
        if isinstance(found, StatusError):
            raise found
        return found

    def lookup(self, *, flight: str, day: str, origin: str, destination: str, now: datetime) -> Reading | None:
        candidates = self._candidates(flight, day, now.date().isoformat())
        try:
            return reading(candidates, flight=flight, day=day, origin=origin, destination=destination,
                           source=self.provider.name, fetched_at=now)
        except (ValueError, TypeError, AttributeError) as error:  # an answer in a shape nobody expected
            raise StatusError(type(error).__name__) from None
