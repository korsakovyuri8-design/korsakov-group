"""Real-world confirmations (app/journey/parsers/realworld.py).

The documents below are synthetic: written for these tests in the layouts
carriers, agencies and booking sites use, with invented travellers and
references. They are NOT copies of real e-mails; real samples from the
field are the next gate before the listing may promise a format.

Pure parser tests: no database, no web app.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.journey.parsers import airline, hotel, realworld

FIXTURES = Path(__file__).resolve().parents[1] / "data" / "trips" / "fixtures"


def pasted(body: str) -> str:
    """What intake.prepare hands to the parsers for a pasted body."""
    return "X-Atlas-Import: pasted\n\n" + body.strip("\n") + "\n"


def values(parsed) -> dict:
    return {field: value for field, value, _ in parsed.observations}


def summary(parsed) -> tuple:
    v = values(parsed)
    return v["flight_number"], v["origin"], v["departs"]["local"], v["destination"], v["arrives"]["local"]


LABELLED_EN = pasted("""
E-TICKET ITINERARY RECEIPT
Booking reference (PNR): K7XQ2M
Passenger: EXAMPLE/ANA MS
Ticket number: 250 2401234567
Date of issue: 01 Sep 2026

HY 271  Tashkent (TAS) - Istanbul (IST)
Departure: Sat, 12 Dec 2026 07:15  Terminal 2
Arrival:   Sat, 12 Dec 2026 10:40
Class: Economy (Y)  Baggage: 1PC
Status: Confirmed
""")

ROUND_TRIP_EN = pasted("""
Your trip is confirmed
Reservation code: ZQ4T9P
Travellers:
  1. Mr Marko Example
  2. Ms Ana Example

Outbound - Tashkent to London
Flight TK 371
From: Tashkent (TAS)
To: Istanbul (IST)
Departs: 12 Dec 2026 03:05
Arrives: 12 Dec 2026 06:25
Layover in Istanbul: 2:10

Flight TK 1979
From: Istanbul (IST)
To: London Heathrow (LHR)
Departs: 12 Dec 2026 08:35
Arrives: 12 Dec 2026 09:50

Return - London to Tashkent
Flight TK 1986
From: London Heathrow (LHR)
To: Istanbul (IST)
Departs: 20 Dec 2026 16:40
Arrives: 20 Dec 2026 23:35
""")

ITINERARY_CARDS = pasted("""
Booking code: 7HGT2L
Tashkent → Dubai
Fri, 11 Dec 2026
23:40 TAS Tashkent International Airport
02:25 DXB Dubai International Airport
flydubai FZ 1942

Dubai → Tashkent
Sun, 20 Dec 2026
10:15 DXB Dubai International Airport
15:20 TAS Tashkent International Airport
flydubai FZ 1941
""")

LABELLED_RU = pasted("""
Маршрутная квитанция электронного билета
Номер бронирования: K7XQ2M
Пассажир: Пример Анна
Дата оформления: 01.09.2026 14:22
Авиакомпания: Uzbekistan Airways
Рейс HY 271, Ташкент (TAS) - Стамбул (IST)
Вылет: 12.12.2026 07:15
Прилёт: 12.12.2026 10:40
Класс: Эконом
Статус бронирования: подтверждено
""")

AGENCY_RU = pasted("""
Ваш заказ оплачен. Номер заказа: 48213377
Код бронирования: QW3RT9
Пассажиры:
- Пример Анна
- Пример Марко

Ташкент — Москва
Рейс: SU 1871
Отправление: 12 декабря 2026 г., 23:55, Ташкент (TAS)
Прибытие: 02:35 (+1), Москва (SVO)
Время в пути: 4 ч 40 мин
""")

AM_PM_EN = pasted("""
Confirmation code: MXR8KD
Flight DL 47
Departs New York (JFK) Dec 12, 2026 7:15 PM
Arrives Amsterdam (AMS) Dec 13, 2026 8:40 AM
""")

FORWARDED = pasted("""
---------- Forwarded message ---------
From: Airline <noreply@airline.example>
Date: Tue, 01 Sep 2026 10:22:00 +0100
Subject: Your e-ticket

> Booking reference: K7XQ2M
> Flight HY 271
> Depart: Tashkent (TAS) 12 Dec 2026 07:15
> Arrive: Istanbul (IST) 12 Dec 2026 10:40
""")


# ------------------------------------------------------------------ flights that must be read
def test_a_labelled_english_e_ticket_is_read():
    parsed = airline.parse(LABELLED_EN)
    v = values(parsed)
    assert parsed.kind == "flight" and parsed.doc_type == "confirmation"
    assert parsed.booking_reference == "K7XQ2M" and parsed.provider is None      # no carrier line: no provider
    assert summary(parsed) == ("HY271", "TAS", "2026-12-12T07:15", "IST", "2026-12-12T10:40")
    assert v["carrier"] == "HY" and v["cabin"] == "Economy" and v["passengers"] == ["EXAMPLE/ANA MS"]
    assert v["departs"] == {"raw": "12 Dec 2026 07:15", "local": "2026-12-12T07:15", "place": "TAS",
                            "place_kind": "airport"}
    assert v["status_event"] == "confirm"


def test_a_connection_and_a_return_leg_are_three_flights():
    found = realworld.flights(ROUND_TRIP_EN)
    assert [summary(p) for p in found] == [
        ("TK371", "TAS", "2026-12-12T03:05", "IST", "2026-12-12T06:25"),
        ("TK1979", "IST", "2026-12-12T08:35", "LHR", "2026-12-12T09:50"),
        ("TK1986", "LHR", "2026-12-20T16:40", "IST", "2026-12-20T23:35"),
    ]
    assert all(p.booking_reference == "ZQ4T9P" for p in found)
    assert values(found[0])["passengers"] == ["Mr Marko Example", "Ms Ana Example"]
    assert "status_event" not in values(found[0])          # "Your trip is confirmed" names no booking


def test_itinerary_cards_with_a_day_header_and_the_flight_number_last():
    found = realworld.flights(ITINERARY_CARDS)
    assert [summary(p) for p in found] == [
        ("FZ1942", "TAS", "2026-12-11T23:40", "DXB", "2026-12-12T02:25"),    # lands after midnight
        ("FZ1941", "DXB", "2026-12-20T10:15", "TAS", "2026-12-20T15:20"),
    ]
    departs = [(f, e) for f, _, e in found[0].observations if f == "departs"][0]
    assert departs[1] == "Fri, 11 Dec 2026\n23:40 TAS Tashkent International Airport"   # both lines are evidence


def test_a_russian_e_ticket_is_read():
    parsed = airline.parse(LABELLED_RU)
    v = values(parsed)
    assert summary(parsed) == ("HY271", "TAS", "2026-12-12T07:15", "IST", "2026-12-12T10:40")
    assert parsed.provider == "uzbekistan airways" and parsed.booking_reference == "K7XQ2M"
    assert v["cabin"] == "Эконом" and v["passengers"] == ["Пример Анна"] and v["status_event"] == "confirm"


def test_a_russian_agency_ticket_keeps_the_booking_code_not_the_order_number():
    parsed = airline.parse(AGENCY_RU)
    assert parsed.booking_reference == "QW3RT9"
    assert summary(parsed) == ("SU1871", "TAS", "2026-12-12T23:55", "SVO", "2026-12-13T02:35")   # "(+1)"
    assert values(parsed)["passengers"] == ["Пример Анна", "Пример Марко"]


def test_american_dates_and_am_pm_times():
    assert summary(airline.parse(AM_PM_EN)) == ("DL47", "JFK", "2026-12-12T19:15", "AMS", "2026-12-13T08:40")


def test_a_forwarded_quoted_ticket_is_read_and_the_mail_stamp_is_not_a_flight_time():
    assert summary(airline.parse(FORWARDED)) == ("HY271", "TAS", "2026-12-12T07:15", "IST", "2026-12-12T10:40")


def test_deadlines_durations_and_personal_dates_are_not_flight_times():
    noisy = LABELLED_EN.replace("Arrival:", "Date of birth: 07 Mar 1990\nCheck-in closes: 06:15\nBoarding: 06:35\n"
                                            "Flight duration: 05:25\nPassport expiry: 01 Jan 2030\nArrival:")
    assert summary(airline.parse(noisy)) == summary(airline.parse(LABELLED_EN))


@pytest.mark.parametrize("document", [LABELLED_EN, ROUND_TRIP_EN, ITINERARY_CARDS, LABELLED_RU, AGENCY_RU, AM_PM_EN,
                                      FORWARDED])
def test_every_observation_points_at_lines_of_the_document(document):
    lines = set(document.splitlines())
    for parsed in realworld.flights(document):
        for field, _, evidence in parsed.observations:
            assert evidence and all(line in lines for line in evidence.split("\n")), field


def one(body: str) -> tuple:
    found = realworld.flights(pasted(body))
    assert len(found) == 1
    return summary(found[0])


HY271 = ("HY271", "TAS", "2026-12-12T07:15", "IST", "2026-12-12T10:40")


@pytest.mark.parametrize("body", [
    "PNR: AB12CD\nHY 271 TAS 07:15 - IST 10:40 12 Dec 2026",                                    # one line
    "Booking reference: AB12CD\nFlight HY 271\n07:15, 12 Dec 2026 Tashkent (TAS)\n10:40, 12 Dec 2026 Istanbul (IST)",
    "Booking reference: AB12CD\nFlight HY 271\nDeparture: TAS 2026-12-12T07:15\nArrival: IST 2026-12-12T10:40",
    "Код бронирования: AB12CD\n12 декабря 2026\n07:15 TAS Ташкент\n10:40 IST Стамбул\nUzbekistan Airways, HY 271",
    # lines around the flight that carry other times, dates and flight numbers
    "Booking made at 14:22 on 01 Sep 2026\nBooking reference: AB12CD\nFlight HY 271\n"
    "Departure: Tashkent (TAS) 12 Dec 2026 07:15\nArrival: Istanbul (IST) 12 Dec 2026 10:40\n"
    "Changes permitted until 10 Dec 2026 23:59\nCall centre 09:00-18:00, (c) 2026 Example Travel\n"
    "Earn miles on your next flight TK 1 to anywhere",
])
def test_other_layouts_of_the_same_flight(body):
    assert one(body) == HY271


def test_a_table_row_per_flight():
    found = realworld.flights(pasted(
        "Booking reference: AB12CD\nFlight | From | To | Departure | Arrival\n"
        "TK 371 | TAS | IST | 12 Dec 2026 03:05 | 12 Dec 2026 06:25\n"
        "TK 1979 | IST | LHR | 12 Dec 2026 08:35 | 12 Dec 2026 09:50"))
    assert [summary(p)[0:2] + summary(p)[3:4] for p in found] == [("TK371", "TAS", "IST"), ("TK1979", "IST", "LHR")]


def test_the_ticketed_flight_number_wins_over_the_operating_carrier():
    assert one("Booking reference: AB12CD\nFlight TK 8271\nOperated by Uzbekistan Airways HY 271\n"
               "Departure: Tashkent (TAS) 12 Dec 2026 07:15\nArrival: Istanbul (IST) 12 Dec 2026 10:40")[0] == "TK8271"


def test_a_zone_abbreviation_after_a_time_is_not_an_airport():
    assert one("PNR: AB12CD\nFlight 6E 2045\nDeparture: 06:00 IST Delhi (DEL) 12 Dec 2026\n"
               "Arrival: 08:10 IST Mumbai (BOM) 12 Dec 2026") == \
        ("6E2045", "DEL", "2026-12-12T06:00", "BOM", "2026-12-12T08:10")


def test_airports_outside_the_registry_are_read_as_written_and_never_shifted():
    body = "PNR: AB12CD\nFlight XX 12\nDeparture: Springfield (SGF) 12 Dec 2026 {dep}\nArrival: Shelbyville (SYI) {arr}"
    assert one(body.format(dep="07:15", arr="12 Dec 2026 08:40")) == \
        ("XX12", "SGF", "2026-12-12T07:15", "SYI", "2026-12-12T08:40")
    assert realworld.flights(pasted(body.format(dep="23:15", arr="00:40"))) == []      # which day? not stated


def test_a_cancellation_notice_is_a_cancellation():
    found = realworld.flights(pasted("Your booking has been cancelled.\nBooking reference: AB12CD\nFlight HY 271\n"
                                     "Departure: Tashkent (TAS) 12 Dec 2026 07:15\n"
                                     "Arrival: Istanbul (IST) 12 Dec 2026 10:40"))
    assert found[0].doc_type == "cancellation" and values(found[0])["status_event"] == "cancel"


CARD = ("Booking code: 7HGT2L\nFri, 11 Dec 2026\n{under}23:40 TAS Tashkent International Airport\n"
        "02:25 DXB Dubai International Airport\nflydubai FZ 1942")


@pytest.mark.parametrize("under", ["Economy, baggage 1 x 23.5 kg\n", "Seat fee 12.50 EUR\n", "Seat fee €9.90\n",
                                   "Fee USD 12.50\n", "Support 24/7\n", "Багаж 1 x 23.5 кг\n"])
def test_a_quantity_under_the_day_header_is_not_a_broken_date(under):
    assert one(CARD.format(under=under)) == ("FZ1942", "TAS", "2026-12-11T23:40", "DXB", "2026-12-12T02:25")


@pytest.mark.parametrize("under", ["Вылет 20.12\n", "Departure 20/12\n", "Sun, 20 Dec\n", "12.12\n"])
def test_a_date_without_its_year_still_refuses_the_times_under_it(under):
    assert realworld.flights(pasted(CARD.format(under=under))) == []


# ------------------------------------------------------------------ flights that must be refused
def test_no_booking_reference_is_not_a_booking():
    text = "\n".join(line for line in LABELLED_EN.splitlines()
                     if "Booking reference" not in line and "Ticket number" not in line) + "\n"
    assert realworld.flights(text) == [] and airline.parse(text) is None


def test_a_ticket_number_alone_is_a_reference():
    text = "\n".join(line for line in LABELLED_EN.splitlines() if "Booking reference" not in line) + "\n"
    assert airline.parse(text).booking_reference == "2502401234567"


@pytest.mark.parametrize("broken", [
    LABELLED_EN.replace("Sat, 12 Dec 2026 07:15", "Sat, 12 Dec 07:15"),            # no year: never invented
    LABELLED_EN.replace("Sat, 12 Dec 2026 07:15", "03/04/2026 07:15"),             # day/month or month/day?
    LABELLED_EN.replace("Tashkent (TAS) - Istanbul (IST)", "Tashkent - Istanbul"),  # no airport codes
    LABELLED_EN.replace("Sat, 12 Dec 2026 10:40", "Sat, 12 Dec 2026 03:00"),       # lands before it leaves
    LABELLED_EN.replace("Istanbul (IST)", "Tashkent (TAS)"),                        # goes nowhere
])
def test_a_ticket_that_does_not_fix_the_flight_is_refused(broken):
    assert airline.parse(broken) is None


def test_a_document_is_never_imported_in_part():
    cut = ROUND_TRIP_EN.replace("Arrives: 12 Dec 2026 09:50\n", "")     # the second flight loses its arrival
    assert realworld.flights(cut) == [] and airline.parse(cut) is None


@pytest.mark.parametrize("text", [
    "Hi! Your parcel 4471 ships tomorrow.",
    "I want to go to Samarkand 12-15 December",
    "Flights from Tashkent (TAS) to Istanbul (IST) on 12 Dec 2026 from 07:15, fares from 210 USD. Book now!",
    "Meeting moved to 10:40 on 12 Dec 2026, room TK 371.",
])
def test_ordinary_text_is_not_a_ticket(text):
    assert airline.parse(pasted(text)) is None and hotel.parse(pasted(text)) is None


# ------------------------------------------------------------------ one document, several flights
def test_split_gives_one_marked_copy_per_flight():
    copies = realworld.split_flights(ROUND_TRIP_EN)
    assert [c.splitlines()[0] for c in copies] == ["X-Atlas-Segment: 1/3", "X-Atlas-Segment: 2/3",
                                                   "X-Atlas-Segment: 3/3"]
    assert [values(airline.parse(c))["flight_number"] for c in copies] == ["TK371", "TK1979", "TK1986"]
    assert all(c.split("\n", 1)[1] == ROUND_TRIP_EN for c in copies)        # the document itself is untouched
    assert len(set(copies)) == 3                                            # three records, not one re-delivery
    assert realworld.split_flights(copies[1]) == [copies[1]]                # a copy is not split again


def test_one_flight_or_no_flight_is_not_split():
    assert realworld.split_flights(LABELLED_EN) == [LABELLED_EN]
    assert realworld.split_flights(pasted("Hi! Your parcel 4471 ships tomorrow.")) == [pasted(
        "Hi! Your parcel 4471 ships tomorrow.")]
    assert values(airline.parse(ROUND_TRIP_EN))["flight_number"] == "TK371"   # unmarked: the first flight


# ------------------------------------------------------------------ hotels
HOTEL_EN = pasted("""
Your booking is confirmed
Confirmation number: 4821.337.905
Hotel Example Samarkand
Address: 12 Registan St, Samarkand, Uzbekistan
Check-in: Saturday, 12 December 2026 (from 14:00)
Check-out: Tuesday, 15 December 2026 (until 12:00)
Guest name: Ana Example
Room type: Deluxe Double Room
2 adults
""")

HOTEL_RU = pasted("""
Бронирование подтверждено
Номер бронирования: 5530981274
Отель: Гостиница Пример Бухара
Адрес: ул. Накшбанди, 5, Бухара, Узбекистан
Заезд: 12 декабря 2026 г., с 14:00
Выезд: 15 декабря 2026 г., до 12:00
Гость: Анна Пример
Тип номера: Двухместный номер
Количество гостей: 2
""")

HOTEL_STACKED = pasted("""
Reservation confirmed
Booking ID:
BK-77120
Property: Old Town Guest House
Check-in
18 Oct 2026
Check-out
21 Oct 2026
""")


def test_an_english_hotel_confirmation_is_read():
    parsed = hotel.parse(HOTEL_EN)
    v = values(parsed)
    assert parsed.kind == "accommodation" and parsed.doc_type == "confirmation"
    assert parsed.provider == "hotel example samarkand" and parsed.booking_reference == "4821.337.905"
    assert v["check_in"] == {"raw": "12 December 2026", "local": "2026-12-12", "date_only": True,
                             "place": "Uzbekistan", "place_kind": "country"}
    assert v["check_out"]["local"] == "2026-12-15" and v["check_in_from"] == "14:00"
    assert v["check_out_until"] == "12:00" and v["guest_name"] == "Ana Example"
    assert v["room"] == "Deluxe Double Room" and v["guests"] == 2 and v["status_event"] == "confirm"
    assert v["address"] == "12 Registan St, Samarkand, Uzbekistan"


def test_a_russian_hotel_confirmation_is_read():
    parsed = hotel.parse(HOTEL_RU)
    v = values(parsed)
    assert parsed.provider == "гостиница пример бухара" and parsed.booking_reference == "5530981274"
    assert (v["check_in"]["local"], v["check_out"]["local"]) == ("2026-12-12", "2026-12-15")
    assert v["check_in"]["place"] == "Узбекистан" and v["check_in_from"] == "14:00" and v["check_out_until"] == "12:00"
    assert v["guest_name"] == "Анна Пример" and v["guests"] == 2 and v["status_event"] == "confirm"


def test_labels_and_values_on_separate_lines():
    parsed = hotel.parse(HOTEL_STACKED)
    v = values(parsed)
    assert parsed.provider == "old town guest house" and parsed.booking_reference == "BK-77120"
    assert (v["check_in"]["local"], v["check_out"]["local"]) == ("2026-10-18", "2026-10-21")
    assert v["check_in"]["place"] is None                   # no address: the zone stays unknown, not guessed


def test_a_booking_site_layout_with_american_dates():
    parsed = hotel.parse(pasted(
        "Example Booking Site\nConfirmation number: 4821.337.905\nPIN code: 1234\nHotel Example Samarkand\n"
        "Check-in  Sat, Dec 12, 2026 (from 2:00 PM)\nCheck-out Tue, Dec 15, 2026 (until 12:00 PM)"))
    v = values(parsed)
    assert parsed.provider == "hotel example samarkand"
    assert (v["check_in"]["local"], v["check_in_from"], v["check_out"]["local"], v["check_out_until"]) == \
        ("2026-12-12", "14:00", "2026-12-15", "12:00")


def test_a_sentence_that_starts_with_check_in_is_not_the_stay_date():
    parsed = hotel.parse(pasted(
        "Reservation number: R-55120\nProperty: Silk Road Boutique Hotel\n"
        "Check-in instructions will be sent on 10 Dec 2026\nCheck-in: 12 Dec 2026\nCheck-out: 15 Dec 2026\n"
        "Free cancellation until 10 Dec 2026 23:59\n2 adults, 1 child"))
    v = values(parsed)
    assert (v["check_in"]["local"], v["check_out"]["local"]) == ("2026-12-12", "2026-12-15")
    assert "guests" not in v and "check_out_until" not in v        # "2 adults, 1 child" is not "2 guests"


@pytest.mark.parametrize("broken", [
    HOTEL_EN.replace("15 December 2026", "11 December 2026"),                      # leaves before arriving
    HOTEL_EN.replace("Confirmation number: 4821.337.905\n", ""),                   # no reference
    HOTEL_EN.replace("Hotel Example Samarkand\n", ""),                             # no property
    HOTEL_EN.replace("Saturday, 12 December 2026", "Saturday, 12 December"),       # no year
])
def test_a_hotel_document_that_does_not_fix_the_stay_is_refused(broken):
    assert hotel.parse(broken) is None


def test_a_ticket_is_not_a_hotel_and_a_hotel_is_not_a_ticket():
    assert hotel.parse(LABELLED_EN) is None and hotel.parse(ROUND_TRIP_EN) is None
    assert airline.parse(HOTEL_EN) is None and airline.parse(HOTEL_RU) is None


# ------------------------------------------------------------------ the fixture family is untouched
@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.eml")), ids=lambda p: p.name)
def test_fixture_documents_parse_exactly_as_before(path):
    raw = path.read_text(encoding="utf-8")
    for module in (airline, hotel):
        before, now = module.parse_fixture_format(raw), module.parse(raw)
        assert (before is None) == (now is None)
        if before is not None:
            assert (now.kind, now.doc_type, now.provider, now.booking_reference, now.observations) == \
                (before.kind, before.doc_type, before.provider, before.booking_reference, before.observations)
