"""AeroDataBox adapter (flight status by number and local departure date).

WRITTEN FROM THE PUBLISHED API DESCRIPTION AND NOT YET RUN AGAINST THE LIVE SERVICE:
no key was available when this was written. Field names below (``status``,
``departure.airport.iata``, ``scheduledTime.local``, ``revisedTime.local``, ``terminal``,
``gate``, ``baggageBelt``) must be confirmed with one real call before the feature is
switched on. Anything missing or differently shaped degrades to "unknown"/empty, never
to an invented value.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.flightstatus import StatusError

_STATES = {
    "expected": "scheduled", "checkin": "check_in", "boarding": "boarding", "gateclosed": "boarding",
    "departed": "departed", "enroute": "departed", "approaching": "departed", "arrived": "landed",
    "delayed": "delayed", "canceled": "cancelled", "cancelled": "cancelled", "diverted": "diverted",
}


def _time(side: dict[str, Any], name: str) -> Any:
    value = side.get(name)
    return value.get("local") if isinstance(value, dict) else None


def _side(raw: Any) -> dict[str, Any]:
    side = raw if isinstance(raw, dict) else {}
    airport = side.get("airport") if isinstance(side.get("airport"), dict) else {}
    return {"airport": airport.get("iata"), "scheduled": _time(side, "scheduledTime"),
            "expected": _time(side, "revisedTime") or _time(side, "predictedTime"),
            "terminal": side.get("terminal"), "gate": side.get("gate"), "baggage_belt": side.get("baggageBelt")}


def neutral(payload: Any) -> list[dict[str, Any]]:
    """The service's answer in the neutral shape ``app.flightstatus.reading`` expects."""
    flights = payload if isinstance(payload, list) else []
    out = []
    for flight in flights:
        if not isinstance(flight, dict):
            continue
        status = flight.get("status")
        state = _STATES.get(status.replace(" ", "").lower(), "unknown") if isinstance(status, str) else "unknown"
        out.append({"state": state, "departure": _side(flight.get("departure")),
                    "arrival": _side(flight.get("arrival"))})
    return out


class AeroDataBox:
    name = "AeroDataBox"

    def __init__(self, *, api_key: str, base_url: str, host: str, timeout: float = 12.0,
                 client: httpx.Client | None = None) -> None:
        self._headers = {"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": host, "Accept": "application/json"}
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._client = client

    def flights(self, number: str, day: str) -> list[dict[str, Any]]:
        url = f"{self._base}/flights/number/{number}/{day}"
        try:
            if self._client is not None:
                response = self._client.get(url, headers=self._headers, timeout=self._timeout)
            else:
                response = httpx.get(url, headers=self._headers, timeout=self._timeout)
        except httpx.HTTPError as error:
            raise StatusError(type(error).__name__) from None
        if response.status_code in (204, 404):
            return []
        if response.status_code != 200:
            raise StatusError(f"http_{response.status_code}")
        try:
            return neutral(response.json())
        except ValueError:
            raise StatusError("not_json") from None
