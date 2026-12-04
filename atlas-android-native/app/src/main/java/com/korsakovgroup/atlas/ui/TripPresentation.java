package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/** Display-only mapping. Travel facts, status, sequencing and fit remain server-owned. */
public final class TripPresentation {
    private TripPresentation() {}

    public static final class Row {
        public final String label;
        public final String value;
        Row(String label, String value) { this.label = label; this.value = value; }
    }

    public static final class Booking {
        public final String key;
        public final String kind;
        public final String title;
        public final String when;
        public final String status;
        public final boolean plan;
        public final List<Row> facts;

        Booking(String key, String kind, String title, String when, String status,
                boolean plan, List<Row> facts) {
            this.key = key; this.kind = kind; this.title = title; this.when = when;
            this.status = status; this.plan = plan; this.facts = facts;
        }
    }

    public static String text(JSONObject o, String key) {
        if (o == null) return "";
        Object v = o.opt(key);
        return v instanceof String ? ((String) v).trim() : "";
    }

    public static JSONArray array(JSONObject o, String key) {
        JSONArray a = o == null ? null : o.optJSONArray(key);
        return a == null ? new JSONArray() : a;
    }

    public static String join(String separator, String... values) {
        StringBuilder b = new StringBuilder();
        for (String v : values) {
            if (v == null || v.trim().isEmpty()) continue;
            if (b.length() > 0) b.append(separator);
            b.append(v.trim());
        }
        return b.toString();
    }

    public static String route(JSONObject trip) {
        JSONArray route = array(trip, "route");
        List<String> parts = new ArrayList<>();
        for (int i = 0; i < route.length(); i++) {
            Object p = route.opt(i);
            if (p instanceof String && !((String) p).trim().isEmpty()) parts.add(((String) p).trim());
        }
        StringBuilder result = new StringBuilder();
        for (String part : parts) {
            if (result.length() > 0) result.append(" → ");
            result.append(part);
        }
        return result.toString();
    }

    public static String kind(String kind, boolean ru) {
        switch (kind) {
            case "flight": return tr(ru, "Рейс", "Flight");
            case "accommodation": case "hotel": return tr(ru, "Отель", "Hotel");
            case "transfer": return tr(ru, "Трансфер", "Transfer");
            case "restaurant": return tr(ru, "Ресторан", "Restaurant");
            case "plan": return tr(ru, "План", "Plan");
            default: return tr(ru, "Бронирование", "Booking");
        }
    }

    public static String status(String raw, boolean ru) {
        switch (raw) {
            case "confirmed": return tr(ru, "Подтверждено", "Confirmed");
            case "cancelled": return tr(ru, "Отменено", "Cancelled");
            case "unknown": return tr(ru, "Статус неизвестен", "Status unknown");
            case "planned": return tr(ru, "Запланировано", "Planned");
            case "tentative": return tr(ru, "Предварительно", "Tentative");
            case "changed": return tr(ru, "Изменено", "Changed");
            default: return tr(ru, "Статус не указан", "Status not provided");
        }
    }

    private static String tr(boolean ru, String russian, String english) { return ru ? russian : english; }
    private static void row(List<Row> rows, boolean ru, String r, String e, String value) {
        if (value != null && !value.isEmpty()) rows.add(new Row(tr(ru, r, e), value));
    }
    private static String number(JSONObject obj, String key) {
        Object value = obj == null ? null : obj.opt(key);
        return value instanceof Number ? value.toString() : "";
    }
    private static String time(JSONObject obj) {
        return obj == null ? "" : join(" · ", text(obj, "local").replace('T', ' '), text(obj, "timezone"));
    }
    private static String place(JSONObject obj) {
        return obj == null ? "" : join(" · ", text(obj, "code"), text(obj, "city"), text(obj, "place"), text(obj, "locality"));
    }

    /** Pair by canonical key, never by array position or a shared multi-segment PNR. */
    private static JSONObject matchingItem(JSONObject booking, JSONArray items) {
        String key = text(booking, "key");
        if (!key.isEmpty()) {
            for (int i = 0; i < items.length(); i++) {
                JSONObject it = items.optJSONObject(i);
                if (key.equals(text(it, "key"))) return it;
            }
            return null;
        }
        String reference = text(booking, "reference");
        if (reference.isEmpty()) return null;
        JSONObject unique = null;
        for (int i = 0; i < items.length(); i++) {
            JSONObject it = items.optJSONObject(i);
            if (it != null && reference.equals(text(it, "reference"))
                    && text(booking, "kind").equals(text(it, "kind"))
                    && text(booking, "provider").equals(text(it, "provider"))) {
                if (unique != null) return null;
                unique = it;
            }
        }
        return unique;
    }

    public static List<Booking> bookings(JSONObject trip, boolean ru) {
        List<Booking> result = new ArrayList<>();
        JSONArray bookings = array(trip, "bookings"), items = array(trip, "items");
        for (int i = 0; i < bookings.length(); i++) {
            JSONObject b = bookings.optJSONObject(i);
            if (b == null) continue;
            JSONObject item = matchingItem(b, items);
            String k = text(b, "kind"), title = text(b, "title");
            List<Row> facts = new ArrayList<>();
            row(facts, ru, "Когда", "When", text(b, "when"));
            row(facts, ru, "Поставщик", "Provider", text(b, "provider"));
            row(facts, ru, "Номер бронирования", "Booking reference", text(b, "reference"));
            row(facts, ru, "Статус", "Status", status(text(b, "status"), ru));
            addDetails(facts, item, ru);
            result.add(new Booking(text(b, "key"), k,
                    title.isEmpty() ? kind(k, ru) : title, text(b, "when"),
                    status(text(b, "status"), ru), false, facts));
        }
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (!"plan".equals(text(item, "kind"))) continue;
            JSONObject d = item.optJSONObject("detail");
            String event = text(d, "event");
            String placeName = text(d, "place");
            String explicitDate = text(d, "date_text");
            List<Row> facts = new ArrayList<>();
            row(facts, ru, "Событие", "Event", event);
            row(facts, ru, "Откуда", "From", text(d, "origin_text"));
            row(facts, ru, "Место", "Place", text(d, "place"));
            row(facts, ru, "Дата", "Date", TripActions.localDate(text(d, "date_text"), ru));
            row(facts, ru, "Время", "Timing", text(d, "timing_text"));
            row(facts, ru, "Продолжительность", "Duration", text(d, "duration_text"));
            row(facts, ru, "Заметка", "Note", text(d, "note"));
            result.add(new Booking(text(item, "key"), "plan",
                    !event.isEmpty() ? event : (placeName.isEmpty() ? tr(ru, "Ваш план", "Your plan") : placeName),
                    explicitDate.isEmpty() ? text(d, "timing_text") : TripActions.localDate(explicitDate, ru),
                    tr(ru, "Пока только план", "Not booked yet"), true, facts));
        }
        return result;
    }

    private static void addDetails(List<Row> rows, JSONObject item, boolean ru) {
        if (item == null) return;
        JSONObject d = item.optJSONObject("detail");
        if (d == null) return;
        String kind = text(item, "kind");
        if ("flight".equals(kind)) {
            row(rows, ru, "Рейс", "Flight", text(d, "flight_number"));
            row(rows, ru, "Авиакомпания", "Carrier", text(d, "carrier"));
            row(rows, ru, "Откуда", "From", place(d.optJSONObject("origin")));
            row(rows, ru, "Куда", "To", place(d.optJSONObject("destination")));
            row(rows, ru, "Вылет", "Departure", time(d.optJSONObject("departs")));
            row(rows, ru, "Прилёт", "Arrival", time(d.optJSONObject("arrives")));
            row(rows, ru, "Пассажиры", "Passengers", number(d, "passengers"));
            row(rows, ru, "Класс", "Cabin", text(d, "cabin"));
        } else if ("accommodation".equals(kind)) {
            row(rows, ru, "Адрес", "Address", text(d, "address"));
            row(rows, ru, "Город", "Locality", text(d, "locality"));
            row(rows, ru, "Номер", "Room", text(d, "room"));
            row(rows, ru, "Гости", "Guests", number(d, "guests"));
            JSONObject ci = d.optJSONObject("check_in"), co = d.optJSONObject("check_out");
            row(rows, ru, "Заезд", "Check-in", join(" · ", text(ci, "date"), text(ci, "from")));
            row(rows, ru, "Выезд", "Check-out", join(" · ", text(co, "date"), text(co, "until")));
            row(rows, ru, "Ночи", "Nights", number(d, "nights"));
        } else if ("transfer".equals(kind)) {
            row(rows, ru, "Подача", "Pickup", place(d.optJSONObject("pickup")));
            row(rows, ru, "Место прибытия", "Drop-off", place(d.optJSONObject("dropoff")));
            row(rows, ru, "Время подачи", "Pickup time", time(d.optJSONObject("pickup_at")));
            row(rows, ru, "Время прибытия", "Drop-off time", time(d.optJSONObject("dropoff_at")));
            row(rows, ru, "Пассажиры", "Passengers", number(d, "passengers"));
        } else if ("restaurant".equals(kind)) {
            row(rows, ru, "Место", "Venue", text(d, "venue"));
            row(rows, ru, "Адрес", "Address", text(d, "address"));
            row(rows, ru, "Город", "Locality", text(d, "locality"));
            row(rows, ru, "Начало", "Starts", time(d.optJSONObject("starts")));
            row(rows, ru, "Гости", "Party", number(d, "party"));
        }
        JSONObject revision = item.optJSONObject("revision");
        if (revision != null && revision.optInt("count", 0) > 1) {
            row(rows, ru, "Версия", "Revision", join(" / ", number(revision, "current"), number(revision, "count")));
        }
    }
}
