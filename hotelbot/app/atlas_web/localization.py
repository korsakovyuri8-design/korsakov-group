"""Translate generated presentation text, never identifiers or document facts.

The original English response is the stable default. Russian is selected per
request; shared session state is never mutated or translated in the database.
"""

from __future__ import annotations

import copy
import re
from contextvars import ContextVar
from typing import Any

from fastapi.responses import JSONResponse

language: ContextVar[str] = ContextVar("atlas_language", default="en")


def choose_language(explicit: str | None, accept: str | None) -> str:
    if explicit in {"ru", "en"}:
        return explicit
    choices = []
    for index, part in enumerate((accept or "").split(",")):
        pieces = part.strip().lower().split(";")
        tag = pieces[0].split("-")[0]
        quality = 1.0
        for option in pieces[1:]:
            if option.strip().startswith("q="):
                try:
                    quality = float(option.strip()[2:])
                except ValueError:
                    quality = 0.0
        if tag in {"ru", "en"} and 0 < quality <= 1:
            choices.append((quality, -index, tag))
    return max(choices)[2] if choices else "en"


_TEXT = {
    "Atlas can't read this booking format yet.": "Atlas пока не умеет читать этот формат бронирования.",
    "No trip data was changed.": "Данные поездки не изменены.",
    "Atlas read this document but can't tell which booking it changes.": "Atlas прочитал документ, но не может определить, какое бронирование он изменяет.",
    "This demo session has ended. Start again with your bookings or the samples.": "Срок хранения поездки истёк или она была удалена. Создайте новую поездку.",
    "Something went wrong. The result could not be confirmed.": "Произошла ошибка. Результат операции не подтверждён.",
    "Too many requests. Please wait a minute.": "Слишком много запросов. Подождите минуту.",
    "This document is too large for the demo (limit 150 KB).": "Документ слишком большой: предел — 150 КБ текста.",
    "Send the document as JSON text.": "Отправьте текст документа в формате JSON.",
    "Send JSON.": "Отправьте корректный JSON-объект.",
    "Choose event venue, stay, or both.": "Выберите место события, проживание или оба варианта.",
    "That stated plan is no longer available.": "Этот план больше недоступен.",
    "Tell Atlas when you are going.": "Укажите, когда вы отправляетесь в поездку.",
    "Choose a valid calendar date.": "Выберите корректную дату поездки.",
    "Choose whether you need an overnight stay.": "Укажите, нужен ли вам ночлег.",
    "Tell Atlas where you will be coming from.": "Укажите, откуда вы отправляетесь.",
    "Choose a valid arrival time.": "Укажите корректное время прибытия.",
    "Choose between 1 and 20 travellers.": "Укажите от 1 до 20 путешественников.",
    "The journey is not ready for transport search.": "Для поиска транспорта не хватает данных о поездке.",
    "No transfer quote is available.": "Предложение трансфера недоступно.",
    "The transfer could not be confirmed.": "Подтверждение трансфера не получено.",
    "Explicit cancellation consent is required.": "Нужно ваше явное согласие на отмену.",
    "Cancellation could not be verified. Do not assume the booking is cancelled.": "Не удалось проверить отмену. Бронирование пока нельзя считать отменённым.",
    "The transfer could not be cancelled.": "Не удалось отменить трансфер.",
    "The provider did not confirm cancellation. The transaction remains active.": "Поставщик не подтвердил отмену. Заказ остаётся активным.",
    "Cancellation requested. Awaiting provider confirmation.": "Запрос на отмену отправлен. Ожидается подтверждение поставщика.",
    "Atlas could not calculate the road route right now.": "Сейчас не удалось рассчитать автомобильный маршрут.",
    "Atlas could not find a driving route.": "Не удалось найти автомобильный маршрут.",
    "Atlas needs an origin before planning transport.": "Для планирования транспорта укажите точку отправления.",
    "Atlas needs an arrival time before planning transport.": "Для планирования транспорта укажите время прибытия.",
    "Atlas cannot resolve the origin yet.": "Atlas пока не может определить точку отправления.",
    "Atlas cannot resolve the destination yet.": "Atlas пока не может определить пункт назначения.",
    "Atlas cannot resolve the plan date yet.": "Atlas пока не может определить дату поездки.",
    "Missing transport": "Не хватает транспорта",
    "A connection may no longer work": "Пересадка может не состояться",
    "Two bookings overlap": "Бронирования пересекаются по времени",
    "There is no transport between them.": "Транспорт между этими точками не указан.",
    "Atlas keeps both; you decide which one stays.": "Atlas сохраняет оба бронирования; вы решаете, какое оставить.",
    "Transfer needs rebooking": "Нужно перебронировать трансфер",
    "Connecting flight needs rebooking": "Нужно перебронировать стыковочный рейс",
    "Your existing transfer may no longer fit.": "Текущий трансфер может больше не подходить.",
    "Your existing connecting flight may no longer fit.": "Текущий стыковочный рейс может больше не подходить.",
    "Atlas can't place this in time yet (unknown time zone).": "Atlas пока не может разместить событие во времени: часовой пояс неизвестен.",
    "Arrange transfer": "Добавить трансфер",
    "Simulate a flight change": "Показать изменение рейса",
    "Adds the sample Demo Transfers confirmation: 15:00 from Podgorica airport.": "Добавляет учебное подтверждение Demo Transfers: 15:00 из аэропорта Подгорицы.",
    "Adds the sample Demo Air schedule change for DM1432.": "Добавляет учебное изменение расписания Demo Air для DM1432.",
    "Check-in": "Заселение", "Free time": "Свободное время",
    "Confirmed": "Подтверждено", "Cancelled": "Отменено", "Pending": "Ожидает подтверждения",
    "Live flight status is not connected on this server.": "Живой статус рейсов на этом сервере не подключён.",
    "That flight is no longer in this trip.": "Этого рейса больше нет в поездке.",
    "That booking is no longer in this trip.": "Этой брони больше нет в поездке.",
    "This entry cannot be removed here.": "Эту запись нельзя убрать таким способом.",
    "This booking does not name the flight and airports precisely enough for a live status.": "В брони недостаточно точно указаны рейс и аэропорты, чтобы запросить живой статус.",
    "Live status is available from two days before departure until the day after.": "Живой статус доступен за два дня до вылета и до следующего дня после него.",
    "The flight data service did not answer. Try again in a few minutes.": "Сервис данных о рейсах не ответил. Попробуйте через несколько минут.",
    "The flight data service has no single matching flight for this booking.": "Сервис данных о рейсах не нашёл однозначно подходящий рейс для этой брони.",
    "Unknown": "Неизвестно", "Stated": "Указано вами", "Stated plan": "Ваш план", "Dates not set": "Даты не указаны",
    "Send a PDF document.": "Отправьте PDF-документ.",
    "The PDF is too large (limit 5 MB).": "PDF слишком большой: предел — 5 МБ.",
    "The PDF has too many pages (limit 20).": "В PDF слишком много страниц: предел — 20.",
    "Password-protected PDFs are not supported. Paste the booking text instead.": "PDF с паролем пока не поддерживается. Вставьте текст бронирования.",
    "This PDF has no readable text.": "В PDF не найден читаемый текст.",
    "Atlas could not safely read this PDF. Paste its booking text instead.": "Atlas не смог безопасно прочитать PDF. Вставьте текст бронирования.",
    "PDF processing took too long. Paste the booking text instead.": "Обработка PDF заняла слишком много времени. Вставьте текст бронирования.",
    "PDF processing is busy. Please try again shortly.": "Обработка PDF занята. Повторите попытку немного позже.",
    "The PDF contains too much text (limit 150 KB).": "В PDF слишком много текста: предел — 150 КБ.",
    "Send a JPEG, PNG or WebP picture.": "Отправьте изображение в формате JPEG, PNG или WebP.",
    "Atlas could not open this picture. Send a JPEG, PNG or WebP photo of the booking.": "Atlas не смог открыть изображение. Отправьте фото бронирования в формате JPEG, PNG или WebP.",
    "The picture is too large (limit 8 MB).": "Изображение слишком большое: предел — 8 МБ.",
    "A scanned PDF can have at most 10 pages.": "В отсканированном PDF может быть не больше 10 страниц.",
    "Atlas found no readable text in this picture. Try a sharper, well-lit photo.": "Atlas не нашёл читаемого текста. Попробуйте более чёткое фото при хорошем освещении.",
    "Text recognition took too long. Try a smaller or sharper picture.": "Распознавание текста заняло слишком много времени. Попробуйте изображение меньше или чётче.",
    "Text recognition is busy. Please try again shortly.": "Распознавание текста занято. Повторите попытку немного позже.",
    "Text recognition is not available on this server.": "Распознавание текста на этом сервере недоступно.",
    "Atlas could not recognise the text in this document.": "Atlas не смог распознать текст в этом документе.",
    "Assisted reading is not available right now. No trip data was changed.": "Распознавание с помощью ИИ сейчас недоступно. Данные поездки не изменены.",
    "The session header is invalid.": "Некорректный заголовок доступа к поездке.",
}

_MONTHS = dict(zip(
    "January February March April May June July August September October November December".split(),
    "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split(),
))
_SHORT = dict(zip(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(),
    "янв фев мар апр мая июн июл авг сен окт ноя дек".split(),
))
_WEEK = dict(zip("Mon Tue Wed Thu Fri Sat Sun".split(), "пн вт ср чт пт сб вс".split()))
_FIELDS = {"Departure": "Вылет", "Arrival": "Прилёт", "Time": "Время", "Pickup": "Подача",
           "Drop-off": "Прибытие", "Check-in": "Заселение", "Check-out": "Выезд"}


def _date(value: str) -> str:
    return re.sub(r"\b[A-Za-z]+\b", lambda m: {**_MONTHS, **_SHORT, **_WEEK}.get(m[0], m[0]), value)


def _text(value: Any) -> Any:
    return _TEXT.get(value, value) if isinstance(value, str) else value


def _attention(value: str) -> str:
    if value in _TEXT:
        return _TEXT[value]
    patterns = [
        (r"You land in (.+) at (.+)\.", lambda m: f"Прилёт в {m[1]} в {m[2]}."),
        (r"By your plan you are in (.+) until (.+)\.", lambda m: f"По вашему плану вы находитесь в {m[1]} до {m[2]}."),
        (r"Your next confirmed place is (.+) in (.+) at (\d\d:\d\d)\.", lambda m: f"Следующее подтверждённое место: {_what(m[1])}, {m[2]}, в {m[3]}."),
        (r"Your next confirmed place is (.+) in (.+)\.", lambda m: f"Следующее подтверждённое место: {_what(m[1])}, {m[2]}."),
        (r"Your (transfer|connecting flight) from (.+) leaves at (.+) — (.+) min after landing; you need about (.+)\.", lambda m: f"{'Трансфер' if m[1] == 'transfer' else 'Стыковочный рейс'} из {m[2]} отправляется в {m[3]} — через {m[4]} мин после прилёта; нужно около {m[5]} мин."),
        (r"By your plan you are still due at (.+) at (.+)\.", lambda m: f"По вашему плану по-прежнему запланировано посещение {m[1]} в {m[2]}."),
        (r"(.+) and (.+) overlap by (\d+) min\.", lambda m: f"{m[1]} и {m[2]} пересекаются на {m[3]} мин."),
    ]
    for pattern, convert in patterns:
        if match := re.fullmatch(pattern, value):
            return convert(match)
    return value


def _what(value: str) -> str:
    for prefix, replacement in (("dinner at ", "ужин в "), ("your hotel, ", "ваш отель, "), ("flight ", "рейс ")):
        if value.startswith(prefix):
            return replacement + value[len(prefix):]
    return value


def _title(row: dict[str, Any], key: str = "title") -> None:
    value = row.get(key)
    if not isinstance(value, str):
        return
    if row.get("kind") == "transfer" and key == "label" and value.startswith("Transfer from "):
        row[key] = "Трансфер из " + value[len("Transfer from "):]
        return
    prefixes = {"flight": ("Flight ", "Рейс "), "transfer": ("Transfer ", "Трансфер "),
                "restaurant": ("Dinner at ", "Ужин в ")}
    if pair := prefixes.get(row.get("kind")):
        if value.startswith(pair[0]):
            row[key] = pair[1] + value[len(pair[0]):]


def _card(card: dict[str, Any]) -> None:
    for key in ("message", "detail", "status"):
        if key in card:
            card[key] = _text(card[key])
    _title(card)
    # A plan's title/date text may be written by the traveller; preserve it.
    # ...but the two placeholders Atlas itself supplies for a plan are ordinary interface text.
    if card.get("kind") == "plan":
        for key, placeholder in (("title", "Stated plan"), ("when", "Dates not set")):
            if card.get(key) == placeholder:
                card[key] = _TEXT[placeholder]
    if card.get("kind") != "plan" and isinstance(card.get("when"), str):
        card["when"] = _date(card["when"])
    for index, change in enumerate(card.get("changes", [])):
        if match := re.fullmatch(r"(.+) moved from (.+) to (.+)\.", change):
            card["changes"][index] = f"{_FIELDS.get(match[1], match[1])}: {match[2]} → {match[3]}."
        elif match := re.fullmatch(r"Status changed from (.+) to (.+)\.", change):
            card["changes"][index] = f"Статус: {_text(match[1])} → {_text(match[2])}."


def localized(content: Any) -> Any:
    if language.get() != "ru" or not isinstance(content, dict):
        return content
    result = copy.deepcopy(content)
    for key in ("message", "detail"):
        if key in result:
            result[key] = _text(result[key])
    understood = result.get("understood")
    cards = understood if isinstance(understood, list) else [understood]
    for card in cards:
        if isinstance(card, dict):
            _card(card)
    trip = result.get("trip")
    if not isinstance(trip, dict):
        return result
    if isinstance(trip.get("dates"), str):
        trip["dates"] = _date(trip["dates"])
    for row in trip.get("bookings", []):
        _title(row)
    for item in trip.get("attention", []):
        for key in ("headline", "status", "plan"):
            if isinstance(item.get(key), str):
                item[key] = _attention(item[key])
        item["lines"] = [_attention(line) for line in item.get("lines", [])]
    for row in trip.get("off_timeline", []):
        row["reason"] = _text(row.get("reason"))
    for row in trip.get("next", []):
        for key in ("label", "hint"):
            row[key] = _text(row.get(key))
    for day in trip.get("days", []):
        day["label"] = _date(day["label"])
        for row in day.get("itinerary", []):
            _title(row, "label")
            label = row.get("label", "")
            prefixes = {"transfer": ("Transfer from ", "Трансфер из "), "arrival": ("Hotel arrival — ", "Прибытие в отель — "), "check_out": ("Check-out — ", "Выезд — ")}
            if pair := prefixes.get(row.get("kind")):
                if label.startswith(pair[0]):
                    label = pair[1] + label[len(pair[0]):]
            row["label"] = _text(label)
            if row.get("kind") == "flight" and isinstance(row.get("detail"), str):
                if match := re.fullmatch(r"(\d{2}:\d{2}) (.+) time · (\d{2}:\d{2}) (.+) time · (\d+) h (\d+) min in the air", row["detail"]):
                    row["detail"] = f"{match[1]} по времени {match[2]} · {match[3]} по времени {match[4]} · {match[5]} ч {match[6]} мин в полёте"
    activities = trip.get("activities")
    if isinstance(activities, dict):
        if isinstance(activities.get("day"), str):
            activities["day"] = _date(activities["day"])
        headline = activities.get("headline", "")
        headline = re.sub(r"You have (\d+) hours before dinner\.", r"До ужина: \1 ч.", headline)
        headline = re.sub(r"You have (\d+) h (\d+) min before dinner\.", r"До ужина: \1 ч \2 мин.", headline)
        headline = re.sub(r"You have free time on (.+), (.+)\.", lambda m: f"Свободное время: {_date(m[1])}, {m[2]}.", headline)
        headline = re.sub(r"Here are (\d+) things that actually fit\.", r"Подходящих вариантов: \1.", headline)
        activities["headline"] = headline.replace("Nothing in the demo world fits this window.", "В учебных данных нет подходящих вариантов для этого промежутка.")
    return result


class AtlasJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(localized(content))
