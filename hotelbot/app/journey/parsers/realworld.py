"""Real-world booking confirmations: airline e-tickets and hotel bookings,
English and Russian, in the layouts carriers, agencies and booking sites
actually send (labelled lines, route lines, itinerary cards).

Same contract as the fixture parsers:

* every observation carries the raw line(s) it came from;
* a fact the document does not state is never produced - no invented year,
  airport, provider, status or booking reference;
* a document that does not yield complete, self-consistent bookings is
  refused as a whole (None / []), never imported in part.

A flight needs: a flight number, two IATA airport codes, a dated departure
time, an arrival time and a booking reference (or e-ticket number). When
both airports are in the time-zone registry the flight must also last a
plausible time (20 minutes to 20 hours); that check catches mis-read
layouts and is the only place a missing arrival date may become "next day".

An e-ticket usually holds several flights (a connection, a return leg) while
the Journey pipeline imports one booking per document. `split_flights`
therefore turns such a document into one copy per flight, each marked with
an `X-Atlas-Segment: i/n` line in its header block; `flight` reads the mark.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.journey import timeinfo
from app.journey.parsers import common
from app.journey.parsers.airline import Parsed

SEGMENT_HEADER = "X-Atlas-Segment"
_SEGMENT_MARK = re.compile(rf"^{SEGMENT_HEADER}:\s*(\d{{1,2}})/(\d{{1,2}})\s*$", re.I)
MAX_SEGMENTS = 12

# ------------------------------------------------------------------ dates
_EN_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_RU_MONTHS = {"янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7, "авг": 8,
              "сен": 9, "окт": 10, "ноя": 11, "дек": 12}
_MON_EN = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
           r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_MON_RU = (r"(?:январ[яь]|феврал[яь]|марта?|апрел[яь]|ма[яй]|июн[яь]|июл[яь]|августа?|сентябр[яь]|"
           r"октябр[яь]|ноябр[яь]|декабр[яь]|янв|фев|мар|апр|июн|июл|авг|сент|сен|окт|ноя|дек)")
_DATE_PATTERNS = (
    ("iso", re.compile(r"(?<![\d\-])(\d{4})-(\d{2})-(\d{2})(?!\d)")),
    ("dot", re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)")),
    ("slash", re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)")),
    ("dmy_en", re.compile(rf"(?<![\d:])(\d{{1,2}})(?:st|nd|rd|th)?[\s\-]+({_MON_EN})\.?,?[\s\-]+(\d{{4}})(?!\d)",
                          re.I)),
    ("mdy_en", re.compile(rf"(?<![A-Za-z])({_MON_EN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})(?!\d)",
                          re.I)),
    ("compact", re.compile(r"(?<![A-Za-z0-9])(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)"
                           r"(\d{4}|\d{2})(?![A-Za-z0-9])")),
    ("dmy_ru", re.compile(rf"(?<![\d:])(\d{{1,2}})\s+({_MON_RU})\.?\s+(\d{{4}})(?!\d)", re.I)),
    # Recognise an explicitly incomplete date as unreadable, rather than treating
    # it as no date and silently inheriting the departure's year/day.
    ("missing_year", re.compile(rf"(?<![\d:])(\d{{1,2}})[\s\-]+(?:{_MON_EN}|{_MON_RU})\b", re.I)),
    ("missing_year", re.compile(rf"(?<![A-Za-z]){_MON_EN}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b", re.I)),
    ("missing_year", re.compile(r"(?<![A-Za-z0-9])\d{2}(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\b")),
    ("missing_year_numeric", re.compile(r"(?<![\d./])\d{1,2}[./]\d{1,2}(?![\d./])")),
)
# "23.5 kg", "12.50 EUR", "€9.90" and "Support 24/7" are quantities, not dates that lost their year.
# Units/currencies must be whole tokens: "European" is not EUR. A schedule label or an ambiguous
# standalone "24/7" still denotes an unreadable date, never a reason to inherit an earlier day.
_UNIT_AFTER = re.compile(
    r"\s*(?:(?:kg|кг|lbs?|g|гр?|cm|см|km|км|m|м|h|hrs?|hours?|ч|час(?:а|ов)?|"
    r"min|мин(?:ут(?:а|ы)?)?|eur|usd|uzs|rub|gbp|try|aed|kzt|chf|сум(?:а|ов)?|"
    r"руб(?:ль|ля|лей)?|евро|доллар(?:а|ов)?)\b|%|[€$£₽])", re.I)
_MONEY_BEFORE = re.compile(r"(?:(?<!\w)(?:eur|usd|uzs|rub|gbp|try|aed|kzt|chf)|[€$£₽])\s*$", re.I)
_DATE_LABEL_BEFORE = re.compile(
    r"\b(?:date|depart(?:ure|s)?|arriv(?:al|e|es)|check[ -]?(?:in|out)|"
    r"дата(?:\s+(?:вылета|прил[её]та))?|вылет|прил[её]т|отправление|прибытие)\s*[:\-]?\s*$", re.I)
_ROUND_THE_CLOCK = re.compile(
    r"\b(?:support|service|help(?:desk)?|reception|open|available|hotline|"
    r"поддержка|ресепшен|ресепшн|работаем|доступно|открыто)\b", re.I)


def _is_quantity(text: str, m: re.Match[str]) -> bool:
    if _DATE_LABEL_BEFORE.search(text, 0, m.start()):
        return False
    return (bool(m.group(0) == "24/7" and _ROUND_THE_CLOCK.search(text))
            or bool(_UNIT_AFTER.match(text, m.end()))
            # Search the original string so the lookbehind still sees a word
            # character just before this bounded window (e.g. "xUSD 12.12").
            or bool(_MONEY_BEFORE.search(text, max(0, m.start() - 6), m.start())))


@dataclass(frozen=True)
class _Date:
    start: int
    end: int
    day: date | None        # None: written ambiguously (03/04/2026) - never guessed
    text: str


def _make_day(year: int, month: int, day: int) -> date | None:
    if not 2000 <= year <= 2100:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _read_date(style: str, m: re.Match[str]) -> tuple[bool, date | None]:
    """(is a date at all, the day or None when it cannot be read without guessing)."""
    g = m.groups()
    if style in ("missing_year", "missing_year_numeric"):
        return True, None
    if style == "iso":
        day = _make_day(int(g[0]), int(g[1]), int(g[2]))
    elif style == "dot":
        day = _make_day(int(g[2]), int(g[1]), int(g[0]))
    elif style == "slash":
        a, b, year = int(g[0]), int(g[1]), int(g[2])
        if a > 12 >= b:
            day = _make_day(year, b, a)
        elif b > 12 >= a:
            day = _make_day(year, a, b)
        elif a == b:
            day = _make_day(year, a, b)
        else:                                   # day/month or month/day: the document does not say
            return True, None
    elif style == "dmy_en":
        day = _make_day(int(g[2]), _EN_MONTHS[g[1][:3].lower()], int(g[0]))
    elif style == "mdy_en":
        day = _make_day(int(g[2]), _EN_MONTHS[g[0][:3].lower()], int(g[1]))
    elif style == "compact":
        year = int(g[2]) if len(g[2]) == 4 else 2000 + int(g[2])
        day = _make_day(year, _EN_MONTHS[g[1].lower()], int(g[0]))
    else:
        day = _make_day(int(g[2]), _RU_MONTHS[g[1][:3].lower()], int(g[0]))
    # A written but invalid date is evidence of a broken schedule, not a
    # missing date that can be supplied from a neighbouring line.
    return True, day


def find_dates(text: str) -> list[_Date]:
    found: list[_Date] = []
    for style, pattern in _DATE_PATTERNS:
        for m in pattern.finditer(text):
            if style == "missing_year_numeric" and _is_quantity(text, m):
                continue
            is_date, day = _read_date(style, m)
            if is_date:
                found.append(_Date(m.start(), m.end(), day, m.group(0)))
    found.sort(key=lambda d: (d.start, -(d.end - d.start)))
    kept: list[_Date] = []
    for d in found:
        if not kept or d.start >= kept[-1].end:
            kept.append(d)
    return kept


# ------------------------------------------------------------------ times
_TZ_OFFSET = re.compile(r"(?:UTC|GMT)\s*[+\-−]\s*\d{1,2}(?::\d{2})?|\+\d{2}:?\d{2}\b|(?<=\s)[\-−]\d{2}:\d{2}\b")
_TIME = re.compile(r"(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?(?![\d:])(?:\s*([AaPp])\.?\s?[Mm]\b\.?)?")
_HEADER_REACH = 5        # body lines a day header governs
_DAY_HEADER_WORDS = re.compile(
    r"^(?:[\s,.:;()\-–]|mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|"
    r"fri(?:day)?|sat(?:urday)?|sun(?:day)?|понедельник|вторник|среда|четверг|пятница|суббота|воскресенье|"
    r"пн|вт|ср|чт|пт|сб|вс|flight\s+date|departure\s+date|дата\s+вылета|г\.?)*$", re.I)
_PLUS_DAY = re.compile(r"\(\s*\+\s*1\s*\)|\+\s*1\s*(?:day|d\b|день|дн|сут)|\+1(?![\d:])|next\s+day|следующ\w+\s+д",
                       re.I)


def _mask(text: str, pattern: re.Pattern[str]) -> str:
    return pattern.sub(lambda m: " " * len(m.group(0)), text)


@dataclass
class _Time:
    pos: int
    hh: int
    mm: int
    text: str
    day: date | None = None
    day_text: str | None = None
    day_line: str | None = None       # the line that states the day, when it is not the time's own line
    day_stated: bool = False          # the day is written on the time's own line
    plus_day: bool = False

    def same(self, other: "_Time") -> bool:
        return (self.hh, self.mm, self.day) == (other.hh, other.mm, other.day)


def find_times(text: str, dates: list[_Date]) -> list[_Time]:
    out = []
    for m in _TIME.finditer(text):
        if any(d.start <= m.start() < d.end for d in dates):
            continue
        hh, mm, half = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
        if half and not 1 <= hh <= 12:
            return []                             # contradictory 12-hour notation is not a valid time
        if half:
            hh = hh % 12 + (12 if half == "p" else 0)
        out.append(_Time(m.start(), hh, mm, re.sub(r"\s+", " ", m.group(0)).strip()))
    return out


# ------------------------------------------------------------------ airports and flight numbers
_PAREN_CODE = re.compile(r"\(\s*([A-Z]{3})\s*\)")
_BARE_CODE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{3})(?![A-Za-z0-9])")
_CODE_PAIR = re.compile(r"(?<![A-Za-z0-9])([A-Z]{3})\s*(?:-|–|—|→|>|/|to)\s*([A-Z]{3})(?![A-Za-z0-9])")
# registry codes that are also ordinary upper-case words: accepted only in brackets or as a pair
_ZONE_WORDS = frozenset({"IST", "HKT"})      # also India Standard Time, Hong Kong Time
_AFTER_TIME = re.compile(r"\d:\d{2}(?:\s*[AaPp]\.?[Mm]\.?)?\s*$")
_WORD_CODES = frozenset({"CAN", "MAN", "DEL", "LED", "ADD", "HAM", "MAD", "NAP", "SIN", "BUS", "BEG", "LOS", "MED",
                         "HAN", "TUN", "VIE", "LIS", "ALG", "SAW", "LAS", "MIA", "DEN", "SEA", "HER", "SHA", "DUB",
                         "MRS", "AER", "CIT", "PEE", "ALA"})

# IATA designators of carriers a traveller in Europe, the CIS and Asia is likely to hold a ticket for.
# Only used to recognise a flight number written WITHOUT the word "flight"; it names no provider.
_CARRIERS = frozenset("""
HY C6 HH TK PC XQ VF SU S7 U6 UT DP FV N4 5N WZ A4 KC DV IQ J2 A9 SZ 7J T5 B2 PS 9U
EK FZ QR EY G9 XY SV F3 GF WY KU J9 OV RJ ME LY 6H MS W5 IR RQ FG PK
LH LX OS AF KL BA AZ IB VY TP SK AY LO OK RO JU 4O OU A3 BT W6 W4 FR U2 QS EW DE X3 LS EI FI DY D8 HV
V7 EN SN LG WK
AI 6E IX SG CZ CA MU HU CX SQ TG MH GA VN KE OZ JL NH QF NZ 3U HO ZH MF
AA DL UA AC WS B6 AS WN LA AV CM AM ET KQ
""".split())
_STOP_CODES = frozenset({"TO", "ON", "AT", "IN", "OF", "IS", "BY", "NO", "AS", "OR", "IF", "IT", "AN", "BE", "DO",
                         "GO", "UP", "WE", "MY", "US", "AM", "PM"})
_FLIGHT_LABELLED = re.compile(
    r"(?i:\bflight|рейс[а-я]*)(?i:\s*(?:no\.?|number|num\.?|номер))?\s*[:#№]?\s*"
    r"([A-Z][A-Z0-9]|[0-9][A-Z])\s?-?\s?(\d{1,4})(?![\d:A-Za-z])")
_FLIGHT_BARE = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?-?\s?(\d{2,4})(?![\d:A-Za-z])")
_MONTH_AFTER = re.compile(rf"\s*(?:{_MON_EN}|{_MON_RU})\b", re.I)
_OPERATED = re.compile(r"operated\s+by|operating\s+carrier|code\s?share|выполня\w+|фактическ\w+\s+перевозчик", re.I)

# ------------------------------------------------------------------ line roles and noise
_DEP = re.compile(r"\b(?:depart(?:ure|s|ing|ed)?|dep\.?|take[\s-]?off|origin)\b|^from\b|"
                  r"вылет|отправлени|отправка|откуда|отбыти", re.I)
_ARR = re.compile(r"\b(?:arriv(?:al|e|es|ing|ed)|arr\.?|landing|destination)\b|^to\b|"
                  r"прил[её]т|прибыти|куда", re.I)
# lines whose dates and times are NOT the flight's: issue and payment stamps, the traveller's
# documents, check-in and boarding deadlines, durations and layovers, refund rules
_NOISE = re.compile(
    r"issued|date\s+of\s+issue|issue\s+date|issuing|booked\s+on|booking\s+date|date\s+of\s+booking|purchase|"
    r"created|order\s+date|ordered|updated|"
    r"payment|\bpaid\b|invoice|printed|generated|valid\s+(?:until|till|thru|through)|expir|birth|\bdob\b|"
    r"passport|check[\s-]?in|boarding|gate\s+clos|bag(?:gage)?\s+drop|duration|journey\s+time|flight\s+time|"
    r"travel\s+time|total\s+time|layover|stopover|connecti(?:on|ng)\s+time|transfer\s+time|refund|penalt|"
    r"оформлен|дата\s+оформления|дата\s+выдачи|дата\s+выписки|выписан|дата\s+брони|дата\s+покупки|оплач|оплата|"
    r"плат[её]ж|дата\s+рождения|паспорт|срок\s+действия|действителен|регистрац|посадка\b|выход\s+на\s+посадку|"
    r"окончание\s+посадки|начало\s+посадки|посадочн|время\s+в\s+пути|длительность|продолжительность|"
    r"пересадк|стыковк|возврат|штраф|дата\s+заказа|создан|обновл", re.I)
_MAIL_STAMP = re.compile(r"^(?:sent|отправлено|received|получено)\s*:|^(?:date|дата)\s*:.*(?:\d:\d{2}:\d{2}|[+\-]\d{4}\b)",
                         re.I)

# ------------------------------------------------------------------ document-level fields
_REF_LABEL = re.compile(
    r"(?:airline\s+)?(?:booking|reservation|confirmation)\s*(?:reference|ref\.?|code|number|no\.?|id)\b|"
    r"\bpnr\b|record\s+locator|\blocator\b|"
    r"(?:номер|код)\s+(?:бронирования|брони|заказа|подтверждения)|бронь", re.I)
_REF_STRONG = re.compile(r"booking|reservation|pnr|locator|бронир|брони|бронь", re.I)
_REF_VALUE = re.compile(r"^([A-Z0-9]{5,12})(?![A-Za-z0-9])")
_TICKET = re.compile(r"(?:e-?ticket|ticket|билет\w*)\s*(?:number|no\.?|номер)?\s*[:#№]?\s*(\d{3}[\s\-]?\d{10})(?!\d)",
                     re.I)
_PASSENGER = re.compile(r"^(?:passengers?(?:\s+names?)?|travell?ers?(?:\s+names?)?|name\s+of\s+passenger|"
                        r"пассажир\w*|фио\s+пассажира)\s*:\s*(.*)$", re.I)
_LIST_ITEM = re.compile(r"^(?:\d{1,2}[.)]\s*|[-•*·]\s*)?([^\d:@]{3,60})$")
_CABIN = re.compile(r"^(?:cabin(?:\s+class)?|class(?:\s+of\s+travel)?|travel\s+class|"
                    r"класс(?:\s+обслуживания|\s+перел[её]та)?)\s*[:\-]\s*([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё ]{2,29})", re.I)
_PROVIDER = re.compile(r"^(?:airline|carrier|marketing\s+carrier|авиакомпания|перевозчик)\s*[:\-]\s*(.{2,60})$", re.I)
_NEGATED = re.compile(r"\bnot\b|\bне\b|pending|awaiting|ожида|unconfirmed|неподтвержд", re.I)
_CANCELLED = re.compile(r"\bcancell?ed\b|отмен[её]н|аннулирован", re.I)
_CONFIRMED = re.compile(r"\bconfirmed\b|подтвержд[её]н", re.I)
_BOOKING_WORD = re.compile(r"booking|reservation|ticket|flight|status|бронь|бронирован|билет|рейс|статус|заказ", re.I)
_CONDITIONAL_STATUS = re.compile(r"\b(?:if|unless|when|would|could|may|might|если|может)\b|в\s+случае", re.I)


def _status_event(text: str) -> str | None:
    """An explicit sentence only; 'not confirmed', 'pending' and a bare word in a rule say nothing."""
    if _NEGATED.search(text) or _CONDITIONAL_STATUS.search(text):
        return None
    if (event := common.status_event(text)) is not None:
        return event
    if not _BOOKING_WORD.search(text):
        return None
    if _CANCELLED.search(text):
        return "cancel"
    if _CONFIRMED.search(text):
        return "confirm"
    return None


class _ConflictingReferences(ValueError):
    """Different equally authoritative references cannot be assigned to every flight."""


def _reference(lines: list[tuple[str, str]], value: re.Pattern[str] = _REF_VALUE) -> tuple[str, str] | None:
    """(reference, evidence). The value follows its label on the line, or stands alone on the next one.
    A booking / PNR label outranks an order or confirmation number of the shop that sold the ticket."""
    best: tuple[int, str, str] | None = None
    conflicting = False
    for i, (text, raw) in enumerate(lines):
        for m in _REF_LABEL.finditer(text):
            rest = re.sub(r"^[\s.]*(?:\([^)]{0,20}\))?[\s:#№.\-–]*", "", text[m.end():])
            rest = re.sub(r"^(?:PNR|is)\b[\s:#№\-–]*", "", rest)
            hit, evidence = value.match(rest), raw
            if not hit and not rest and i + 1 < len(lines):
                hit, evidence = value.fullmatch(lines[i + 1][0]), f"{raw}\n{lines[i + 1][1]}"
            if not (hit and _plausible_reference(hit.group(1))):
                continue
            rank = 2 if _REF_STRONG.search(m.group(0)) else 1
            if best is None or rank > best[0]:
                best = (rank, hit.group(1), evidence)
                conflicting = False
            elif rank == best[0] and hit.group(1) != best[1]:
                conflicting = True
    if conflicting:
        raise _ConflictingReferences
    return (best[1], best[2]) if best else None


def _plausible_reference(token: str) -> bool:
    return any(c.isdigit() for c in token) or len(token) == 6


def _passengers(raw: str) -> tuple[list[str], str] | None:
    """Names after a passenger label: on its line, or as the indented / numbered lines under it."""
    lines = raw.splitlines()
    started = False
    for i, line in enumerate(lines):
        if not started:
            started = line.strip() == ""
            continue
        text = common.flat(line)
        m = _PASSENGER.match(text)
        if not m:
            continue
        if m.group(1).strip():
            return [m.group(1).strip()], line
        names, block = [], [line]
        for nxt in lines[i + 1:i + 10]:
            plain = common.unquote(nxt)
            listed = plain[:1] in (" ", "\t") or re.match(r"^\s*(?:\d{1,2}[.)]|[-•*·])\s", plain)
            item = _LIST_ITEM.match(common.flat(nxt))
            if not (listed and item):
                break
            names.append(item.group(1).strip())
            block.append(nxt)
        if names:
            return names, "\n".join(block)
    return None


# ------------------------------------------------------------------ flights: lines -> events
def _known_airport(code: str) -> bool:
    return timeinfo.zone_for(code, "airport") is not None


def _airports(text: str, dated_or_timed: bool) -> list[tuple[int, str]]:
    found = {m.start(1): m.group(1) for m in _PAREN_CODE.finditer(text)}
    for m in _CODE_PAIR.finditer(text):
        if _known_airport(m.group(1)) and _known_airport(m.group(2)):
            found.setdefault(m.start(1), m.group(1))
            found.setdefault(m.start(2), m.group(2))
    if dated_or_timed:
        for m in _BARE_CODE.finditer(text):
            code = m.group(1)
            if code not in _WORD_CODES and _known_airport(code):
                found.setdefault(m.start(1), code)
    if len(found) > 1:                                   # "21:05 IST Delhi (DEL)": a zone abbreviation, not an airport
        bracketed = {m.start(1) for m in _PAREN_CODE.finditer(text)}
        for at in [at for at in found if at not in bracketed and found[at] in _ZONE_WORDS
                   and _AFTER_TIME.search(text[:at])]:
            if len(found) > 1:
                del found[at]
    return sorted(found.items())


def _flight_numbers(text: str, dates: list[_Date]) -> list[tuple[int, str, str]]:
    found: dict[int, tuple[str, str]] = {}

    def usable(m: re.Match[str]) -> bool:
        if any(d.start < m.end() and m.start(1) < d.end for d in dates):
            return False
        return not (m.group(1) in _STOP_CODES and _MONTH_AFTER.match(text, m.end()))

    for m in _FLIGHT_LABELLED.finditer(text):
        if usable(m):
            found[m.start(1)] = (m.group(1), m.group(2))
    if not _OPERATED.search(text):
        for m in _FLIGHT_BARE.finditer(text):
            if m.group(1) in _CARRIERS and usable(m):
                found.setdefault(m.start(1), (m.group(1), m.group(2)))
    return [(pos, carrier, number) for pos, (carrier, number) in sorted(found.items())]


def _role_at(text: str, pos: int) -> str | None:
    """The departure / arrival word that governs position `pos` on the line."""
    marks = sorted([(m.start(), "dep") for m in _DEP.finditer(text)] + [(m.start(), "arr") for m in _ARR.finditer(text)])
    if not marks:
        return None
    before = [role for start, role in marks if start <= pos]
    if before:
        return before[-1]
    kinds = {role for _, role in marks}
    return kinds.pop() if len(kinds) == 1 else None


def _events(lines: list[tuple[str, str]]) -> list[tuple]:
    """Document order: ("flight", carrier, number, line) | ("pair", a, b, line) |
    ("airport", code, role, line) | ("time", _Time, role, line) | ("stop", _Time, code, role, line)."""
    events: list[tuple] = []
    context: tuple[date | None, str, str, int] | None = None     # a day stated on a line of its own
    for index, (text, raw) in enumerate(lines):
        if _NOISE.search(text) or _MAIL_STAMP.search(text):
            continue
        masked = _mask(text, _TZ_OFFSET)
        dates = find_dates(masked)
        times = find_times(masked, dates)
        if dates and not times:                           # a day header for the times that follow
            days = {d.day for d in dates}
            only = dates[0]
            rest = masked
            for item in reversed(dates):
                rest = rest[:item.start] + " " * (item.end - item.start) + rest[item.end:]
            context = (only.day, only.text, raw, index) if (len(days) == 1
                       and _DAY_HEADER_WORDS.fullmatch(rest)) else None
        date_first = bool(dates and times and dates[0].start < times[0].pos)
        for t in times:
            before = [d for d in dates if d.end <= t.pos]
            after = [d for d in dates if d.start > t.pos]
            pick = (before[-1] if before else after[0] if after else None) if date_first else \
                (after[0] if after else before[-1] if before else None)
            if pick is not None:
                t.day, t.day_text, t.day_stated = pick.day, pick.text, True
            elif context is not None and index - context[3] <= _HEADER_REACH:
                t.day, t.day_text, t.day_line = context[:3]
            later = [x.pos for x in times if x.pos > t.pos]
            tail = masked[t.pos:later[0]] if later else masked[t.pos:]
            t.plus_day = bool(_PLUS_DAY.search(tail))
        codes = _airports(text, bool(dates or times))
        here: list[tuple[int, tuple]] = [(pos, ("flight", carrier, number, raw))
                                         for pos, carrier, number in _flight_numbers(text, dates)]
        if times and len(times) == len(codes):
            for t, (pos, code) in zip(times, codes):
                here.append((min(t.pos, pos), ("stop", t, code, _role_at(text, min(t.pos, pos)), raw)))
        else:
            if len(codes) == 2 and codes[0][1] != codes[1][1]:
                here.append((codes[0][0], ("pair", codes[0][1], codes[1][1], raw)))
            elif len(codes) == 1:
                here.append((codes[0][0], ("airport", codes[0][1], _role_at(text, codes[0][0]), raw)))
            for t in times:
                here.append((t.pos, ("time", t, _role_at(text, t.pos), raw)))
        events += [event for _, event in sorted(here, key=lambda item: item[0])]
    return events


# ------------------------------------------------------------------ flights: events -> segments
@dataclass
class _Place:
    code: str
    sure: bool            # stated with its own time or under a departure / arrival label
    line: str


class _Draft:
    def __init__(self) -> None:
        self.flight: tuple[str, str, str] | None = None
        self.origin: _Place | None = None
        self.dest: _Place | None = None
        self.dep: tuple[_Time, str] | None = None
        self.arr: tuple[_Time, str] | None = None

    def complete(self) -> bool:
        return None not in (self.flight, self.origin, self.dest, self.dep, self.arr)

    def substantial(self) -> bool:
        timed, placed = bool(self.dep or self.arr), bool(self.origin or self.dest)
        return bool((self.flight and (timed or placed)) or (timed and placed))


def _repeats(d: _Draft, event: tuple) -> bool:
    """The event restates what the finished segment already holds (a summary, a second mention)."""
    kind = event[0]
    if kind == "flight":
        return (event[1], event[2]) == d.flight[:2]
    if kind == "pair":
        return (event[1], event[2]) == (d.origin.code, d.dest.code)
    if kind == "airport":
        return event[1] == {"dep": d.origin.code, "arr": d.dest.code}.get(event[2], event[1]) and \
            event[1] in (d.origin.code, d.dest.code)
    slots = {"dep": [d.dep], "arr": [d.arr]}.get(event[-2], [d.dep, d.arr])
    if kind == "time":
        return any(slot[0].same(event[1]) for slot in slots)
    places = {"dep": [d.origin], "arr": [d.dest]}.get(event[-2], [d.origin, d.dest])
    return any(slot[0].same(event[1]) and place.code == event[2] for slot, place in zip(slots, places))


def _segments(events: list[tuple]) -> list[_Draft] | None:
    """Finished segments, or None when part of the document cannot be accounted for."""
    if any(e[0] == "stop" or (e[0] == "time" and e[2]) for e in events):
        events = [e for e in events if not (e[0] == "time" and e[2] is None)]
    done: list[_Draft] = []
    state = {"cur": _Draft(), "lost": False}

    def close() -> None:
        cur = state["cur"]
        if cur.complete():
            done.append(cur)
        elif cur.substantial():
            state["lost"] = True
        state["cur"] = _Draft()

    def place(slot: str, code: str, sure: bool, line: str) -> None:
        held = getattr(state["cur"], slot)
        if held is not None and held.sure and held.code != code and sure:
            close()
        elif held is not None and held.sure and not sure:
            return
        setattr(state["cur"], slot, _Place(code, sure or bool(held and held.code == code and held.sure), line))

    for event in events:
        cur = state["cur"]
        kind = event[0]
        if cur.complete():
            # A later booking can use the same flight number and airports on
            # another day. Keep its flight anchor until its schedule is read.
            if kind != "flight" and _repeats(cur, event):
                continue
            close()
            cur = state["cur"]
        if kind == "flight":
            if cur.flight is not None and cur.flight[:2] != (event[1], event[2]):
                close()
            if state["cur"].flight is None:
                state["cur"].flight = (event[1], event[2], event[3])
        elif kind == "pair":
            _, a, b, line = event
            if cur.origin and cur.dest and (cur.origin.code, cur.dest.code) == (a, b):
                continue
            if cur.dep or cur.arr or (cur.origin and cur.origin.sure) or (cur.dest and cur.dest.sure):
                close()
            state["cur"].origin, state["cur"].dest = _Place(a, False, line), _Place(b, False, line)
        elif kind == "airport":
            _, code, role, line = event
            if role == "dep":
                place("origin", code, True, line)
            elif role == "arr":
                place("dest", code, True, line)
            elif cur.origin is None:
                cur.origin = _Place(code, False, line)
            elif code == cur.origin.code:
                continue
            elif cur.dest is None:
                cur.dest = _Place(code, False, line)
            elif code == cur.dest.code:
                continue
            elif cur.dep or cur.arr:
                close()
                state["cur"].origin = _Place(code, False, line)
            else:
                cur.origin, cur.dest = _Place(code, False, line), None
        elif kind == "time":
            _, t, role, line = event
            slot = role or ("dep" if cur.dep is None else "arr")
            held = getattr(cur, slot)
            if held is not None and held[0].same(t):
                continue
            if held is not None:
                close()
                slot = role or "dep"
            setattr(state["cur"], slot, (t, line))
        else:
            _, t, code, role, line = event
            slot = role or ("dep" if cur.dep is None else "arr")
            name = "origin" if slot == "dep" else "dest"
            held, there = getattr(cur, slot), getattr(cur, name)
            if (held is not None and not held[0].same(t)) or (there is not None and there.sure and there.code != code):
                close()
                slot = role or "dep"
                name = "origin" if slot == "dep" else "dest"
            setattr(state["cur"], slot, (t, line))
            setattr(state["cur"], name, _Place(code, True, line))
    close()
    return None if state["lost"] else done


def _utc(local: datetime, code: str) -> datetime | None:
    zone = timeinfo.zone_for(code, "airport")
    if not zone:
        return None
    z = ZoneInfo(zone)
    first, second = local.replace(tzinfo=z, fold=0), local.replace(tzinfo=z, fold=1)
    if first.utcoffset() != second.utcoffset():
        return None                              # never choose a DST fold or a non-existent wall time
    return first.astimezone(timezone.utc)


_SHORTEST, _LONGEST = timedelta(minutes=20), timedelta(hours=20)


def _schedule(d: _Draft) -> tuple[datetime, datetime] | None:
    """Local departure and arrival, or None when the document does not fix them."""
    dep, arr = d.dep[0], d.arr[0]
    if (dep.day is None or ((arr.day_stated or arr.day_line) and arr.day is None)
            or d.origin.code == d.dest.code):
        return None
    departs = datetime(dep.day.year, dep.day.month, dep.day.day, dep.hh, dep.mm)
    day_given = arr.day is not None and arr.day_stated
    base = arr.day if arr.day is not None else dep.day
    arrives = datetime(base.year, base.month, base.day, arr.hh, arr.mm)
    if arr.plus_day and not day_given:
        arrives += timedelta(days=1)
    start, end = _utc(departs, d.origin.code), _utc(arrives, d.dest.code)
    if start is None or end is None:                      # no registry zone: accept only what is written
        return (departs, arrives) if (day_given or arr.plus_day or arrives > departs) else None
    if _SHORTEST <= end - start <= _LONGEST:
        return departs, arrives
    if not day_given and not arr.plus_day:
        next_arrival = arrives + timedelta(days=1)
        next_end = _utc(next_arrival, d.dest.code)
        if next_end is not None and _SHORTEST <= next_end - start <= _LONGEST:
            return departs, next_arrival           # recompute the zone offset on the inferred day
    return None


def flights(raw: str) -> list[Parsed]:
    """Every flight the document states, in document order; [] when it is not a readable e-ticket."""
    lines = common.body(raw)
    drafts = _segments(_events(lines))
    if not drafts or len(drafts) > MAX_SEGMENTS:
        return []
    try:
        reference = _reference(lines)
    except _ConflictingReferences:
        return []
    if reference is None:
        for text, line in lines:
            if m := _TICKET.search(text):
                reference = (re.sub(r"[\s\-]", "", m.group(1)), line)
                break
    if reference is None:
        return []
    provider = next(((m.group(1).strip().lower(), line) for text, line in lines if (m := _PROVIDER.match(text))), None)
    cabins = [(m.group(1).strip(), line) for text, line in lines if (m := _CABIN.match(text))]
    cabin = cabins[0] if len({c.lower() for c, _ in cabins}) == 1 else None
    passengers = _passengers(raw)
    statuses = [(event, line) for text, line in lines if (event := _status_event(text))]

    out, seen = [], {}
    for d in drafts:
        when = _schedule(d)
        if when is None:
            return []
        departs, arrives = when
        carrier, number, flight_line = d.flight
        key = (carrier, number, d.origin.code, d.dest.code, departs)
        if key in seen:
            if seen[key] != arrives:
                return []                          # conflicting schedules are not a duplicate summary
            continue
        seen[key] = arrives
        p = Parsed("flight")
        p.doc_type = "cancellation" if any(e == "cancel" for e, _ in statuses) else "confirmation"
        if provider:
            p.provider = provider[0]
            p.observations.append(("provider", provider[0], provider[1]))
        p.booking_reference = reference[0]
        p.observations.append(("booking_reference", reference[0], reference[1]))
        p.observations += [("carrier", carrier, flight_line), ("flight_number", carrier + number, flight_line)]
        for field_name, place_field, slot, moment, spot in (("departs", "origin", d.dep, departs, d.origin),
                                                              ("arrives", "destination", d.arr, arrives, d.dest)):
            t, line = slot
            evidence = line if not t.day_line or t.day_line == line else f"{t.day_line}\n{line}"
            raw_value = f"{t.day_text} {t.text}" if t.day_text else t.text
            p.observations.append((place_field, spot.code, spot.line))
            p.observations.append((field_name, {"raw": raw_value, "local": moment.strftime("%Y-%m-%dT%H:%M"),
                                                "place": spot.code, "place_kind": "airport"}, evidence))
        if cabin:
            p.observations.append(("cabin", cabin[0], cabin[1]))
        if passengers:
            p.observations.append(("passengers", passengers[0], passengers[1]))
        p.observations += [("status_event", event, line) for event, line in statuses]
        out.append(p)
    return out


def _marked_segment(raw: str) -> tuple[int, int] | None:
    """A valid internal selection, None if absent, (0, 0) for a malformed/duplicate header."""
    found = None
    for line in raw.splitlines():
        if line.strip() == "":
            break
        if re.match(rf"\s*{SEGMENT_HEADER}\s*:", line, re.I):
            m = _SEGMENT_MARK.fullmatch(line)
            if found is not None or m is None:
                return (0, 0)
            found = (int(m.group(1)), int(m.group(2)))
    return found


def flight(raw: str) -> Parsed | None:
    """The flight this document copy stands for: the marked one, else the first."""
    found = flights(raw)
    if not found:
        return None
    mark = _marked_segment(raw)
    if mark is None:
        return found[0]
    n, total = mark
    return found[n - 1] if 1 <= n <= total == len(found) else None


def split_flights(raw: str) -> list[str]:
    """One document copy per flight. A document with a single flight (or none) is returned as it is."""
    if _marked_segment(raw) is not None:
        return [raw]
    n = len(flights(raw))
    if n <= 1:
        return [raw]
    return [f"{SEGMENT_HEADER}: {i}/{n}\n{raw}" for i in range(1, n + 1)]


# ------------------------------------------------------------------ hotels
_H_REF = re.compile(r"^(?:your\s+)?(?:confirmation|booking|reservation)\s*(?:number|no\.?|code|id|reference|ref\.?)?"
                    r"\s*[:#№]\s*(.*)$|^(?:номер|код)\s+(?:бронирования|брони|подтверждения|заказа)\s*[:#№]?\s*(.*)$",
                    re.I)
_H_REF_VALUE = re.compile(r"^([A-Z0-9][A-Z0-9.\-/]{3,19})(?![A-Za-z0-9])")
_H_IN = re.compile(r"^(?:check[\s-]?in(?:\s+date)?|заезд|дата\s+заезда|дата\s+прибытия)\b\s*[:\-–]?\s*(.*)$", re.I)
_H_OUT = re.compile(r"^(?:check[\s-]?out(?:\s+date)?|выезд|отъезд|дата\s+выезда|дата\s+отъезда)\b\s*[:\-–]?\s*(.*)$",
                    re.I)
_H_NAME = re.compile(r"^(?:hotel(?:\s+name)?|property(?:\s+name)?|accommodation|название\s+отеля|отель|гостиница|"
                     r"объект(?:\s+размещения)?)\s*:\s*(.{2,80})$", re.I)
_H_KIND = re.compile(r"\b(?:hotel|hostel|resort|inn|guest\s?house|apartments?|aparthotel|villa|lodge|suites|"
                     r"boutique|b&b|отель|гостиница|хостел|гостевой\s+дом|апартаменты|вилла|пансионат|санаторий)\b",
                     re.I)
_H_NOT_NAME = re.compile(r"^(?:your|thank|thanks|dear|we|the\s+hotel|this|please|ваш|ваше|ваша|спасибо|уважаем|мы)\b|"
                         r"[.!?]$|:", re.I)
_H_ADDRESS = re.compile(r"^(?:(?:hotel|property)\s+)?(?:address|адрес(?:\s+отеля|\s+объекта)?)\s*:\s*(.{4,160})$", re.I)
_H_GUEST = re.compile(r"^(?:(?:main|lead)\s+guest|guest(?:\s+name)?|booked\s+by|гость|имя\s+гостя|основной\s+гость|"
                      r"фио(?:\s+гостя)?)\s*:\s*(.{2,80})$", re.I)
_H_ROOM = re.compile(r"^(?:room(?:\s+type)?|тип\s+номера|категория\s+номера|номер)\s*:\s*(.{2,80})$", re.I)
_H_GUESTS = re.compile(r"^(?:guests|number\s+of\s+guests|гостей|количество\s+гостей)\s*:\s*(\d{1,2})\b|"
                       r"(?<!\d)(\d{1,2})\s+(?:adults?|guests?|взросл\w*|гост(?:я|ей|ь))\b", re.I)
_H_LEAD = re.compile(r"^(?:[\s,.:;\-–(]|mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:r(?:s(?:day)?)?)?|fri(?:day)?|"
                     r"sat(?:urday)?|sun(?:day)?|понедельник|вторник|среда|четверг|пятница|суббота|воскресенье|"
                     r"пн|вт|ср|чт|пт|сб|вс|on|date|дата|с)*$", re.I)
_H_CHILDREN = re.compile(r"child|kid|infant|дет|реб[её]н", re.I)


def _hotel_reference(lines: list[tuple[str, str]]) -> tuple[str, str] | None:
    for i, (text, raw) in enumerate(lines):
        m = _H_REF.match(text)
        if not m:
            continue
        rest = (m.group(1) if m.group(1) is not None else m.group(2) or "").strip()
        hit, evidence = _H_REF_VALUE.match(rest), raw
        if not hit and not rest and i + 1 < len(lines):
            hit, evidence = _H_REF_VALUE.fullmatch(lines[i + 1][0]), f"{raw}\n{lines[i + 1][1]}"
        if hit and any(c.isdigit() for c in hit.group(1)):
            return hit.group(1).rstrip(".-/"), evidence
    return None


def _stay_day(lines: list[tuple[str, str]], label: re.Pattern[str]) -> tuple[_Date, list[_Time], str] | None:
    """The first labelled line that carries a date (on it, or alone on the next line)."""
    for i, (text, raw) in enumerate(lines):
        m = label.match(text)
        if not m:
            continue
        rest, evidence = m.group(1), raw
        if not rest.strip() and i + 1 < len(lines):
            rest, evidence = lines[i + 1][0], f"{raw}\n{lines[i + 1][1]}"
        dates = find_dates(rest)
        if len(dates) == 1 and dates[0].day is not None and _H_LEAD.match(rest[:dates[0].start]):
            return dates[0], find_times(rest, dates), evidence
    return None


def hotel(raw: str) -> Parsed | None:
    """A hotel confirmation as booking sites and properties send it. Check-in and check-out stay DATES;
    'from 14:00' / 'until 12:00' are the property's policy, kept as details."""
    lines = common.body(raw)
    arrive, leave = _stay_day(lines, _H_IN), _stay_day(lines, _H_OUT)
    reference = _hotel_reference(lines)
    if not (arrive and leave and reference) or leave[0].day <= arrive[0].day:
        return None
    name = next(((m.group(1).strip(), line) for text, line in lines if (m := _H_NAME.match(text))), None)
    if name is None:                                       # the property's own line: "Hotel Example Samarkand"
        name = next(((text, line) for text, line in lines
                     if _H_KIND.search(text) and not _H_NOT_NAME.search(text) and len(text.split()) <= 8
                     and not find_dates(text)), None)
    if name is None:
        return None
    out = Parsed("accommodation")
    statuses = [(event, line) for text, line in lines if (event := _status_event(text))]
    out.doc_type = "cancellation" if any(e == "cancel" for e, _ in statuses) else "confirmation"
    out.provider = name[0].lower()
    out.observations.append(("provider", out.provider, name[1]))
    out.booking_reference = reference[0]
    out.observations.append(("booking_reference", reference[0], reference[1]))
    country = None
    for text, line in lines:
        if m := _H_GUEST.match(text):
            out.observations.append(("guest_name", m.group(1).strip(), line))
            break
    for text, line in lines:
        if m := _H_ADDRESS.match(text):
            address = m.group(1).strip()
            country = common.country_of(address) if "," in address else None
            out.observations.append(("address", address, line))
            break
    for field_name, policy, (day, times, evidence), pick in (("check_in", "check_in_from", arrive, 0),
                                                             ("check_out", "check_out_until", leave, -1)):
        out.observations.append((field_name, {"raw": day.text, "local": day.day.isoformat(), "date_only": True,
                                              "place": country, "place_kind": "country"}, evidence))
        if times:
            out.observations.append((policy, f"{times[pick].hh:02d}:{times[pick].mm:02d}", evidence))
    for text, line in lines:
        if (m := _H_ROOM.match(text)) and not m.group(1).strip().isdigit():
            out.observations.append(("room", m.group(1).strip(), line))
            break
    for text, line in lines:
        if (m := _H_GUESTS.search(text)) and not _H_CHILDREN.search(text):
            out.observations.append(("guests", int(m.group(1) or m.group(2)), line))
            break
    out.observations += [("status_event", event, line) for event, line in statuses]
    return out
