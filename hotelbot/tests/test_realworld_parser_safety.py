"""Regression cases found while integrating Claude's real-world parser.

All documents are synthetic. These test false facts and lost segments, not
claims about the coverage of genuine airlines or booking providers.
"""

from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

from app.journey.parsers import airline, realworld
from tests.test_realworld_parsers import LABELLED_EN, ROUND_TRIP_EN, pasted, summary, values


@pytest.mark.parametrize("written", [
    "03/04/2026", "31 Feb 2026", "2026-02-31", "14 Dec", "Dec 14", "14 декабря", "14.12", "14DEC",
])
def test_an_explicit_unreadable_arrival_date_is_never_replaced_by_departure_day(written):
    raw = LABELLED_EN.replace("Sat, 12 Dec 2026 10:40", f"{written} 10:40")
    assert realworld.flights(raw) == []
    assert airline.parse(raw) is None


@pytest.mark.parametrize("header", ["Confirmation sent: 01 Sep 2026", "Date: 01 Sep 2026", "Thank you on 01 Sep 2026"])
def test_a_non_schedule_date_header_cannot_supply_an_absent_departure_date(header):
    raw = pasted(f"PNR: AB12CD\n{header}\nFlight HY 271\nDeparture: Tashkent (TAS) 07:15\n"
                 "Arrival: Istanbul (IST) 10:40")
    assert airline.parse(raw) is None


def test_an_explicit_invalid_arrival_day_header_is_not_ignored():
    raw = LABELLED_EN.replace("Arrival:   Sat, 12 Dec 2026 10:40", "31 Feb 2026\nArrival: 10:40")
    assert airline.parse(raw) is None


@pytest.mark.parametrize("departure,arrival", [
    ("19:15 AM", "22:40"), ("00:15 AM", "03:40"), ("13:15 PM", "16:40"), ("07:15", "13:40 AM"),
])
def test_contradictory_am_pm_hours_are_not_silently_normalized(departure, arrival):
    raw = LABELLED_EN.replace("Sat, 12 Dec 2026 07:15", f"12 Dec 2026 {departure}").replace(
        "Sat, 12 Dec 2026 10:40", f"12 Dec 2026 {arrival}")
    assert realworld.flights(raw) == []
    assert airline.parse(raw) is None


@pytest.mark.parametrize("header", ["Sat, 12 Dec 2026", "Flight date: 12 Dec 2026", "Дата вылета: 12 декабря 2026"])
def test_a_schedule_day_header_still_supplies_its_following_flight_times(header):
    raw = pasted(f"PNR: AB12CD\n{header}\nFlight HY 271\nDeparture: Tashkent (TAS) 07:15\n"
                 "Arrival: Istanbul (IST) 10:40")
    assert summary(airline.parse(raw)) == ("HY271", "TAS", "2026-12-12T07:15", "IST", "2026-12-12T10:40")


@pytest.mark.parametrize("marker", ["2/99", "0/3", "4/3", "1/0", "garbage", "1/3\nX-Atlas-Segment: 2/3"])
def test_invalid_or_conflicting_segment_headers_cannot_select_a_booking(marker):
    assert airline.parse(f"X-Atlas-Segment: {marker}\n{ROUND_TRIP_EN}") is None


def same_number_document(*, joined_airports: bool = True, second_arrival: str = "20 Dec 2026 10:40") -> str:
    if joined_airports:
        leg = "Flight HY 271\nDeparture: Tashkent (TAS) {dep}\nArrival: Istanbul (IST) {arr}"
    else:
        leg = "Flight HY 271\nFrom: Tashkent (TAS)\nTo: Istanbul (IST)\nDeparts: {dep}\nArrives: {arr}"
    return pasted("PNR: AB12CD\n" + leg.format(dep="12 Dec 2026 07:15", arr="12 Dec 2026 10:40") +
                  "\n\n" + leg.format(dep="20 Dec 2026 07:15", arr=second_arrival))


@pytest.mark.parametrize("joined_airports", [True, False])
def test_same_flight_number_and_route_on_two_dates_are_both_preserved(joined_airports):
    raw = same_number_document(joined_airports=joined_airports)
    copies = realworld.split_flights(raw)
    assert len(copies) == 2
    assert [summary(airline.parse(c))[2] for c in copies] == ["2026-12-12T07:15", "2026-12-20T07:15"]


def test_an_unreadable_second_occurrence_of_the_same_flight_refuses_the_whole_document():
    assert realworld.flights(same_number_document(second_arrival="20 Dec 10:40")) == []


def test_conflicting_arrival_times_for_one_segment_are_not_silently_deduplicated():
    raw = same_number_document().replace("20 Dec 2026 07:15", "12 Dec 2026 07:15").replace(
        "20 Dec 2026 10:40", "12 Dec 2026 11:40")
    assert realworld.flights(raw) == []


def fixture_header_document() -> str:
    return ROUND_TRIP_EN.replace("Your trip is confirmed", "Turkish Airlines - booking confirmation").replace(
        "Reservation code:", "Booking reference:").replace(
        "From: Tashkent (TAS)\nTo: Istanbul (IST)\nDeparts: 12 Dec 2026 03:05\nArrives: 12 Dec 2026 06:25",
        "Depart: Tashkent (TAS) 12 Dec 2026 03:05\nArrive: Istanbul (IST) 12 Dec 2026 06:25")


def test_a_legacy_provider_header_does_not_merge_flights_or_override_segment_selection():
    raw = fixture_header_document()
    copies = realworld.split_flights(raw)
    assert [values(airline.parse(c))["flight_number"] for c in copies] == ["TK371", "TK1979", "TK1986"]
    assert summary(airline.parse(raw)) == ("TK371", "TAS", "2026-12-12T03:05", "IST", "2026-12-12T06:25")


def test_a_legacy_provider_header_cannot_bypass_an_incomplete_later_flight():
    raw = fixture_header_document().replace("Arrives: 12 Dec 2026 09:50\n", "")
    assert airline.parse(raw) is None


@pytest.mark.parametrize("departure,arrival", [
    ("28 Mar 2026 23:45", "01:10"),          # next day's time does not exist in Europe/London
    ("24 Oct 2026 23:45", "01:10"),          # next day's time occurs twice in Europe/London
])
def test_next_day_inference_does_not_choose_a_dst_gap_or_fold(departure, arrival):
    raw = pasted(f"PNR: AB12CD\nFlight BA 123\nDeparture: Dublin (DUB) {departure}\nArrival: London (LHR) {arrival}")
    assert realworld.flights(raw) == []


def test_next_day_inference_uses_the_destination_offset_on_the_next_day():
    # Departure is 00:50 UTC on the 29th; 02:00 BST is 01:00 UTC. A naive
    # +24-hour UTC shift would turn this impossible 10-minute trip into 70.
    raw = pasted("PNR: AB12CD\nFlight BA 123\nDeparture: New York (JFK) 28 Mar 2026 20:50\n"
                 "Arrival: London (LHR) 02:00")
    assert realworld.flights(raw) == []


def test_conflicting_booking_codes_are_not_assigned_to_every_flight_or_hidden_by_ticket_fallback():
    raw = LABELLED_EN.replace("Passenger:", "Booking reference: ZQ4T9P\nPassenger:")
    assert realworld.flights(raw) == []


@pytest.mark.parametrize("rule", ["If your booking is cancelled, contact support.",
                                  "Если рейс отменён, свяжитесь с авиакомпанией."])
def test_a_conditional_cancellation_rule_does_not_cancel_the_booking(rule):
    parsed = airline.parse(LABELLED_EN + rule + "\n")
    assert parsed.doc_type == "confirmation"
    assert values(parsed)["status_event"] == "confirm"


def test_extended_registry_keeps_old_identities_and_has_resolvable_consistent_zones():
    registry = yaml.safe_load((Path(__file__).resolve().parents[1] / "data/trips/tz_registry.yaml").read_text())
    old_airports = {"LGW": "Europe/London", "LHR": "Europe/London", "TGD": "Europe/Podgorica",
                    "TIV": "Europe/Podgorica", "DBV": "Europe/Zagreb", "FCO": "Europe/Rome"}
    for airport, zone in old_airports.items():
        assert registry["airports"][airport] == zone
    for country, zone in {"Montenegro": "Europe/Podgorica", "Croatia": "Europe/Zagreb",
                           "United Kingdom": "Europe/London"}.items():
        assert registry["countries"][country] == zone
    for kind in ("airports", "countries"):
        for zone in registry[kind].values():
            assert ZoneInfo(zone).utcoffset(datetime(2026, 12, 12)) is not None
    assert {"LGW", "LHR"} <= set(registry["cities"]["London"]["airports"])
    assert registry["cities"]["Kotor"] == {"tz": "Europe/Podgorica", "airports": []}
    seen = set()
    for city in registry["cities"].values():
        assert ZoneInfo(city["tz"]).utcoffset(datetime(2026, 12, 12)) is not None
        for airport in city["airports"]:
            assert airport not in seen
            seen.add(airport)
            assert registry["airports"][airport] == city["tz"]
    # The registry explicitly relies on the unified 2024 Kazakhstan offset.
    moment = datetime(2026, 12, 12, tzinfo=timezone.utc)
    assert moment.astimezone(ZoneInfo(registry["airports"]["ALA"])).utcoffset().total_seconds() == 5 * 3600
