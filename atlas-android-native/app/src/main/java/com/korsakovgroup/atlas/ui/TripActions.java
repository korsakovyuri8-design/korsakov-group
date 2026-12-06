package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;

import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;

/** What a saved booking can hand to other apps on the phone: a map query, a calendar entry,
 *  a flight-status search, a plain-text summary and local reminders.
 *  Everything is derived from facts the server already returned; nothing is looked up or guessed.
 */
public final class TripActions {
    private TripActions() { }

    public static final int MAX_REMINDERS = 30;
    private static final long HOUR = 60L * 60L * 1000L;
    private static final String[] EN_MONTHS = {"January", "February", "March", "April", "May", "June", "July",
            "August", "September", "October", "November", "December"};
    private static final String[] RU_MONTHS = {"января", "февраля", "марта", "апреля", "мая", "июня", "июля",
            "августа", "сентября", "октября", "ноября", "декабря"};

    public static final class Event {
        public final String title;
        public final String location;
        public final long begin;
        public final long end;
        public final boolean allDay;
        Event(String title, String location, long begin, long end, boolean allDay) {
            this.title = title; this.location = location; this.begin = begin; this.end = end; this.allDay = allDay;
        }
    }

    public static final class Reminder implements Comparable<Reminder> {
        public final int id;
        public final long at;
        public final String title;
        public final String text;
        Reminder(int id, long at, String title, String text) { this.id = id; this.at = at; this.title = title; this.text = text; }
        @Override public int compareTo(Reminder other) { return Long.compare(at, other.at); }
    }

    private static String text(JSONObject o, String key) { return TripPresentation.text(o, key); }
    private static String tr(boolean ru, String russian, String english) { return ru ? russian : english; }

    /** Russian plural: 1 рейс, 2 рейса, 5 рейсов. */
    static String plural(long n, String one, String few, String many) {
        long tens = Math.abs(n) % 100, units = Math.abs(n) % 10;
        if (tens >= 11 && tens <= 14) return many;
        if (units == 1) return one;
        return units >= 2 && units <= 4 ? few : many;
    }

    /** "2 рейса · 1 отель · 3 ночи": what the trip holds, counted from its own bookings; cancelled
     *  ones are left out and nights come only from stays that state both dates. "" for an empty trip. */
    public static String overview(JSONObject trip, boolean ru) {
        JSONArray items = TripPresentation.array(trip, "items");
        int flights = 0, stays = 0, transfers = 0, tables = 0;
        long nights = 0;
        TimeZone utc = TimeZone.getTimeZone("UTC");
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            String kind = text(item, "kind");
            if ("flight".equals(kind)) flights++;
            else if ("transfer".equals(kind)) transfers++;
            else if ("restaurant".equals(kind)) tables++;
            else if ("accommodation".equals(kind)) {
                stays++;
                JSONObject d = item.optJSONObject("detail");
                if (d == null) continue;
                long in = day(text(d.optJSONObject("check_in"), "date"), utc, 0);
                long out = day(text(d.optJSONObject("check_out"), "date"), utc, 0);
                if (in >= 0 && out > in && out - in <= 365L * 24 * HOUR) nights += (out - in) / (24 * HOUR);
            }
        }
        List<String> parts = new ArrayList<>();
        if (flights > 0) parts.add(flights + " " + (ru ? plural(flights, "рейс", "рейса", "рейсов") : flights == 1 ? "flight" : "flights"));
        if (stays > 0) parts.add(stays + " " + (ru ? plural(stays, "отель", "отеля", "отелей") : stays == 1 ? "hotel" : "hotels"));
        if (nights > 0) parts.add(nights + " " + (ru ? plural(nights, "ночь", "ночи", "ночей") : nights == 1 ? "night" : "nights"));
        if (transfers > 0) parts.add(transfers + " " + (ru ? plural(transfers, "трансфер", "трансфера", "трансферов") : transfers == 1 ? "transfer" : "transfers"));
        if (tables > 0) parts.add(tables + " " + (ru ? plural(tables, "ресторан", "ресторана", "ресторанов") : tables == 1 ? "restaurant" : "restaurants"));
        StringBuilder out = new StringBuilder();
        for (String part : parts) out.append(out.length() == 0 ? "" : " · ").append(part);
        return out.toString();
    }

    /** The last moment any booking of the trip refers to (an arrival, a drop-off, a table, the end of the
     *  check-out day), or -1 when nothing in it is placed on the clock. Cancelled bookings are ignored. */
    public static long lastMoment(JSONObject trip, TimeZone device) {
        JSONArray items = TripPresentation.array(trip, "items");
        long last = -1;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            last = Math.max(last, itemEnd(item, device));
        }
        return last;
    }

    private static long itemEnd(JSONObject item, TimeZone device) {
        JSONObject d = item.optJSONObject("detail");
        if (d == null) return -1;
        long last = -1;
        for (String field : new String[]{"departs", "arrives", "pickup_at", "dropoff_at", "starts"}) {
            last = Math.max(last, instant(d.optJSONObject(field), null));
        }
        long out = day(text(d.optJSONObject("check_out"), "date"), device, 23);
        if (out >= 0) last = Math.max(last, out + HOUR);
        return last;
    }

    /** True once everything the trip holds ended more than half a day ago. One entry that cannot be
     *  placed on the clock — a stated plan, a stay without a check-out date, a time without a zone —
     *  is enough to never call the trip finished: Atlas does not know that it is. */
    public static boolean finished(JSONObject trip, long now, TimeZone device) {
        JSONArray items = TripPresentation.array(trip, "items");
        long last = -1;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            long end = itemEnd(item, device);
            if (end < 0) return false;
            last = Math.max(last, end);
        }
        return last >= 0 && last + 12 * HOUR < now;
    }

    /** Plain lines for what the server reports it can do; a field it does not mention reads as unknown. */
    public static String capabilities(JSONObject reply, boolean ru) {
        if (reply == null) return "";
        String[][] rows = {
                {"ocr", tr(ru, "Фото и сканы", "Photos and scans")},
                {"assist", tr(ru, "Чтение незнакомых документов с ИИ", "Assisted (AI) reading of unfamiliar documents")},
                {"flight_status", tr(ru, "Живой статус рейса", "Live flight status")}};
        StringBuilder out = new StringBuilder();
        for (String[] row : rows) {
            Object value = reply.opt(row[0]);
            String state = Boolean.TRUE.equals(value) ? tr(ru, "включено", "on")
                    : Boolean.FALSE.equals(value) ? tr(ru, "выключено", "off")
                    : tr(ru, "сервер не сообщает (старая версия)", "not reported (older server)");
            out.append(out.length() == 0 ? "" : "\n").append(row[1]).append(": ").append(state);
        }
        return out.toString();
    }

    /** The detailed item behind a booking card, by its canonical key. */
    public static JSONObject item(JSONObject trip, String key) {
        if (trip == null || key == null || key.isEmpty()) return null;
        JSONArray items = TripPresentation.array(trip, "items");
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item != null && key.equals(text(item, "key"))) return item;
        }
        return null;
    }

    private static String bookingTitle(JSONObject trip, String key) {
        JSONArray bookings = TripPresentation.array(trip, "bookings");
        for (int i = 0; i < bookings.length(); i++) {
            JSONObject b = bookings.optJSONObject(i);
            if (b != null && key.equals(text(b, "key"))) return text(b, "title");
        }
        return "";
    }

    private static boolean cancelled(JSONObject item) { return "cancelled".equals(text(item, "status")); }

    /** Milliseconds for a server time object; -1 when it cannot be placed on the clock.
     *  A bare local time without a zone is used only when {@code fallback} is given. */
    static long instant(JSONObject time, TimeZone fallback) {
        if (time == null) return -1;
        String utc = text(time, "utc");
        if (!utc.isEmpty()) {
            try {
                SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", Locale.US);
                format.setLenient(false);
                Date parsed = format.parse(utc);
                if (parsed != null) return parsed.getTime();
            } catch (ParseException | IllegalArgumentException ignored) { /* fall through to the local form */ }
        }
        String local = text(time, "local");
        if (local.length() < 16) return -1;
        String zone = text(time, "timezone");
        TimeZone tz = null;
        if (!zone.isEmpty()) {
            TimeZone named = TimeZone.getTimeZone(zone);
            // getTimeZone answers GMT for an unknown id; accept GMT only when it was asked for.
            if (!"GMT".equals(named.getID()) || zone.equals("GMT") || zone.equals("UTC")) tz = named;
        }
        if (tz == null) tz = fallback;
        if (tz == null) return -1;
        try {
            SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm", Locale.US);
            format.setLenient(false);
            format.setTimeZone(tz);
            Date parsed = format.parse(local.substring(0, 16));
            return parsed == null ? -1 : parsed.getTime();
        } catch (ParseException | IllegalArgumentException error) {
            return -1;
        }
    }

    private static long day(String date, TimeZone zone, int hour) {
        if (date == null || date.length() < 10) return -1;
        try {
            SimpleDateFormat format = new SimpleDateFormat("yyyy-MM-dd HH", Locale.US);
            format.setLenient(false);
            format.setTimeZone(zone);
            Date parsed = format.parse(date.substring(0, 10) + " " + (hour < 10 ? "0" : "") + hour);
            return parsed == null ? -1 : parsed.getTime();
        } catch (ParseException | IllegalArgumentException error) {
            return -1;
        }
    }

    private static String clock(JSONObject time) {
        String local = text(time, "local");
        return local.length() >= 16 ? local.substring(11, 16) : "";
    }

    private static String airport(JSONObject place) {
        String code = text(place, "code"), city = text(place, "city");
        if (!code.isEmpty()) return code + " airport" + (city.isEmpty() ? "" : " " + city);
        return city;
    }

    private static String spot(JSONObject place) {
        return TripPresentation.join(", ", text(place, "place"), text(place, "address"), text(place, "locality"), text(place, "city"));
    }

    /** A place a map app can search for, or "" when the booking names none. */
    public static String mapQuery(JSONObject item, String title) {
        if (item == null) return "";
        JSONObject d = item.optJSONObject("detail");
        if (d == null) return "";
        switch (text(item, "kind")) {
            case "flight": return airport(d.optJSONObject("origin"));
            case "accommodation": {
                String where = TripPresentation.join(", ", text(d, "address"), text(d, "locality"));
                return where.isEmpty() ? "" : TripPresentation.join(", ", title, where);
            }
            case "restaurant": {
                String where = TripPresentation.join(", ", text(d, "address"), text(d, "locality"));
                String venue = text(d, "venue");
                return where.isEmpty() && venue.isEmpty() ? "" : TripPresentation.join(", ", venue, where);
            }
            case "transfer": return spot(d.optJSONObject("pickup"));
            default: return "";
        }
    }

    /** Words for a web search that shows the live status of this flight, or "". */
    public static String flightStatusQuery(JSONObject item, boolean ru) {
        if (item == null || !"flight".equals(text(item, "kind"))) return "";
        JSONObject d = item.optJSONObject("detail");
        String number = text(d, "flight_number");
        if (number.isEmpty() || number.length() > 10) return "";
        for (int i = 0; i < number.length(); i++) {
            if (!Character.isLetterOrDigit(number.charAt(i))) return "";
        }
        return number + tr(ru, " статус рейса", " flight status");
    }

    /**
     * The server's live reading as plain lines, or "" when it is not in the expected shape.
     * Nothing is inferred here: only what the reading itself states is shown.
     */
    public static String liveStatus(JSONObject status, boolean ru) {
        String label = text(status, "state_label");
        if (status == null || label.isEmpty() || label.length() > 60) return "";
        StringBuilder out = new StringBuilder(label);
        Object delay = status.opt("delay_minutes");
        if (delay instanceof Integer && (Integer) delay >= 5 && !"cancelled".equals(text(status, "state"))) {
            out.append(" · +").append(duration((Integer) delay, ru));
        }
        String day = text(status, "date");
        String departure = liveSide(status.optJSONObject("departure"), day, tr(ru, "Вылет", "Departure"), ru);
        String arrival = liveSide(status.optJSONObject("arrival"), day, tr(ru, "Прилёт", "Arrival"), ru);
        if (!departure.isEmpty()) out.append("\n").append(departure);
        if (!arrival.isEmpty()) out.append("\n").append(arrival);
        String source = text(status, "source");
        String fetched = text(status, "fetched_at");
        if (!source.isEmpty() && source.length() <= 40) {
            out.append("\n\n").append(tr(ru, "Источник: ", "Source: ")).append(source);
            if (fetched.length() >= 16 && fetched.charAt(10) == 'T') {
                out.append(tr(ru, " · получено в ", " · fetched at ")).append(fetched, 11, 16).append(" UTC");
            }
        }
        String note = text(status, "note");
        if (!note.isEmpty() && note.length() <= 300) out.append("\n").append(note);
        return out.toString();
    }

    private static String duration(int minutes, boolean ru) {
        if (minutes < 60) return minutes + tr(ru, " мин", " min");
        return (minutes / 60) + tr(ru, " ч ", " h ") + (minutes % 60) + tr(ru, " мин", " min");
    }

    private static String liveSide(JSONObject side, String day, String name, boolean ru) {
        if (side == null) return "";
        String scheduled = liveTime(text(side, "scheduled"), day);
        if (scheduled.isEmpty()) return "";
        StringBuilder out = new StringBuilder(name);
        String airport = text(side, "airport");
        if (airport.length() == 3) out.append(' ').append(airport);
        out.append(": ").append(scheduled);
        String expected = liveTime(text(side, "expected"), day);
        if (!expected.isEmpty()) out.append(" → ").append(expected);
        livePart(out, side, "terminal", tr(ru, "терминал ", "terminal "));
        livePart(out, side, "gate", tr(ru, "выход ", "gate "));
        livePart(out, side, "baggage_belt", tr(ru, "багаж: лента ", "baggage belt "));
        return out.toString();
    }

    private static void livePart(StringBuilder out, JSONObject side, String field, String name) {
        String value = text(side, field);
        if (!value.isEmpty() && value.length() <= 8) out.append(" · ").append(name).append(value);
    }

    /** "2026-10-18T10:25" → "10:25", with the date added when it is not the flight's own day. */
    private static String liveTime(String local, String day) {
        if (local.length() != 16 || local.charAt(10) != 'T' || local.charAt(13) != ':') return "";
        String time = local.substring(11);
        return local.startsWith(day) && !day.isEmpty() ? time : time + " (" + local.substring(0, 10) + ")";
    }

    /** A calendar entry for this booking, or null when its time is not known precisely enough. */
    public static Event event(JSONObject item, String title, TimeZone device) {
        if (item == null) return null;
        JSONObject d = item.optJSONObject("detail");
        if (d == null) return null;
        String kind = text(item, "kind");
        if ("accommodation".equals(kind)) {
            TimeZone utc = TimeZone.getTimeZone("UTC");
            long begin = day(text(d.optJSONObject("check_in"), "date"), utc, 0);
            long end = day(text(d.optJSONObject("check_out"), "date"), utc, 0);
            if (begin < 0) return null;
            // All-day entries are UTC midnights and end on the morning after the last day shown.
            if (end < begin) end = begin;
            return new Event(title, TripPresentation.join(", ", text(d, "address"), text(d, "locality")),
                    begin, end + 24 * HOUR, true);
        }
        long begin, end;
        String where;
        if ("flight".equals(kind)) {
            begin = instant(d.optJSONObject("departs"), device);
            end = instant(d.optJSONObject("arrives"), device);
            where = airport(d.optJSONObject("origin"));
        } else if ("transfer".equals(kind)) {
            begin = instant(d.optJSONObject("pickup_at"), device);
            end = instant(d.optJSONObject("dropoff_at"), device);
            where = spot(d.optJSONObject("pickup"));
        } else if ("restaurant".equals(kind)) {
            begin = instant(d.optJSONObject("starts"), device);
            end = begin < 0 ? -1 : begin + 2 * HOUR;
            where = TripPresentation.join(", ", text(d, "venue"), text(d, "address"), text(d, "locality"));
        } else {
            return null;
        }
        if (begin < 0) return null;
        if (end <= begin) end = begin + HOUR;
        return new Event(title, where, begin, end, false);
    }

    private static String digest(String value) {
        try {
            byte[] hash = java.security.MessageDigest.getInstance("SHA-256").digest(value.getBytes(java.nio.charset.StandardCharsets.UTF_8));
            StringBuilder out = new StringBuilder();
            for (int i = 0; i < 12; i++) out.append(String.format(Locale.US, "%02x", hash[i]));
            return out.toString();
        } catch (java.security.NoSuchAlgorithmException impossible) {
            return Integer.toHexString(value.hashCode());
        }
    }

    private static String icsText(String value) {
        return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replaceAll("[\\r\\n]+", " ");
    }

    /** One content line, folded so that no physical line exceeds 75 octets (RFC 5545 §3.1). */
    private static void icsLine(StringBuilder out, String line) {
        int octets = 0;
        for (int i = 0; i < line.length(); ) {
            int point = line.codePointAt(i);
            int size = point < 0x80 ? 1 : point < 0x800 ? 2 : point < 0x10000 ? 3 : 4;
            if (octets + size > 73) { out.append("\r\n "); octets = 1; }
            out.appendCodePoint(point);
            octets += size;
            i += Character.charCount(point);
        }
        out.append("\r\n");
    }

    private static String icsStamp(long at, boolean dateOnly) {
        SimpleDateFormat format = new SimpleDateFormat(dateOnly ? "yyyyMMdd" : "yyyyMMdd'T'HHmmss'Z'", Locale.US);
        format.setTimeZone(TimeZone.getTimeZone("UTC"));
        return format.format(new Date(at));
    }

    /**
     * The whole trip as an iCalendar file: one event per booking whose time the server placed on the
     * clock, cancelled ones left out. Titles, times and places only — no booking references or names.
     * "" when the trip has nothing to put in a calendar.
     */
    public static String calendar(JSONObject trip, boolean ru, long stamp) {
        JSONArray items = TripPresentation.array(trip, "items");
        StringBuilder out = new StringBuilder();
        int events = 0;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            String key = text(item, "key");
            String title = bookingTitle(trip, key);
            if (title.isEmpty()) title = TripPresentation.kind(text(item, "kind"), ru);
            Event event = event(item, title, null);
            if (event == null) continue;
            icsLine(out, "BEGIN:VEVENT");
            // From the booking's key alone, so an export after a schedule change updates the same event.
            icsLine(out, "UID:atlas-" + digest(key) + "@atlas.korsakovgroup.com");
            icsLine(out, "DTSTAMP:" + icsStamp(stamp, false));
            if (event.allDay) {
                icsLine(out, "DTSTART;VALUE=DATE:" + icsStamp(event.begin, true));
                icsLine(out, "DTEND;VALUE=DATE:" + icsStamp(event.end, true));
            } else {
                icsLine(out, "DTSTART:" + icsStamp(event.begin, false));
                icsLine(out, "DTEND:" + icsStamp(event.end, false));
            }
            icsLine(out, "SUMMARY:" + icsText(event.title));
            if (!event.location.isEmpty()) icsLine(out, "LOCATION:" + icsText(event.location));
            icsLine(out, "END:VEVENT");
            events++;
        }
        if (events == 0) return "";
        StringBuilder file = new StringBuilder();
        icsLine(file, "BEGIN:VCALENDAR");
        icsLine(file, "VERSION:2.0");
        icsLine(file, "PRODID:-//Korsakov Group//Atlas//EN");
        icsLine(file, "CALSCALE:GREGORIAN");
        file.append(out);
        icsLine(file, "END:VCALENDAR");
        return file.toString();
    }

    private static void remind(List<Reminder> out, long now, String key, String tag, long at, String title, String text) {
        if (at <= now || title.isEmpty()) return;
        out.add(new Reminder((key + "|" + tag).hashCode(), at, title, text));
    }

    /** Local reminders for one saved trip. A time is used only when the server placed it on the clock;
     *  hotel check-in and check-out have a date alone, so they are announced at 09:00 and 08:00 on this phone. */
    public static List<Reminder> reminders(JSONObject trip, boolean ru, long now, TimeZone device) {
        return reminders(trip, ru, now, device, 3);
    }

    /** Hours before departure the traveller may choose for the second flight reminder. */
    public static final int[] FLIGHT_LEADS = {2, 3, 4, 6};

    public static int flightLead(int wanted) {
        for (int lead : FLIGHT_LEADS) if (lead == wanted) return lead;
        return 3;
    }

    public static List<Reminder> reminders(JSONObject trip, boolean ru, long now, TimeZone device, int flightLead) {
        final int lead = flightLead(flightLead);
        List<Reminder> out = new ArrayList<>();
        JSONArray items = TripPresentation.array(trip, "items");
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            JSONObject d = item.optJSONObject("detail");
            String key = text(item, "key"), kind = text(item, "kind");
            if (d == null || key.isEmpty()) continue;
            String title = bookingTitle(trip, key);
            if ("flight".equals(kind)) {
                JSONObject departs = d.optJSONObject("departs");
                long at = instant(departs, null);
                if (at < 0) continue;
                String name = title.isEmpty() ? text(d, "flight_number") : title;
                String when = clock(departs);
                String line = when.isEmpty() ? name : name + tr(ru, " · вылет в ", " · departs ") + when
                        + tr(ru, " (местное время)", " (local time)");
                remind(out, now, key, "24h", at - 24 * HOUR, tr(ru, "Вылет завтра", "Flight tomorrow"), line);
                // The tag stays "3h" whatever the lead, so changing the setting moves the alarm instead of adding one.
                remind(out, now, key, "3h", at - lead * HOUR, tr(ru, "Вылет через " + lead + " " + plural(lead, "час", "часа", "часов"),
                        "Flight in " + lead + " hours"), line);
            } else if ("accommodation".equals(kind)) {
                long at = day(text(d.optJSONObject("check_in"), "date"), device, 9);
                String from = text(d.optJSONObject("check_in"), "from");
                String line = title + (from.isEmpty() ? "" : tr(ru, " · заезд с ", " · check-in from ") + from);
                if (at >= 0) remind(out, now, key, "day", at, tr(ru, "Сегодня заезд в отель", "Hotel check-in today"), line);
                long leave = day(text(d.optJSONObject("check_out"), "date"), device, 8);
                String until = text(d.optJSONObject("check_out"), "until");
                if (leave >= 0) remind(out, now, key, "out", leave, tr(ru, "Сегодня выезд из отеля", "Hotel check-out today"),
                        title + (until.isEmpty() ? "" : tr(ru, " · выезд до ", " · check-out by ") + until));
            } else if ("transfer".equals(kind)) {
                JSONObject pickup = d.optJSONObject("pickup_at");
                long at = instant(pickup, null);
                if (at < 0) continue;
                String place = spot(d.optJSONObject("pickup"));
                String line = TripPresentation.join(" · ", title.isEmpty() ? place : title, clock(pickup));
                remind(out, now, key, "1h", at - HOUR, tr(ru, "Трансфер через час", "Transfer in 1 hour"), line);
            } else if ("restaurant".equals(kind)) {
                JSONObject starts = d.optJSONObject("starts");
                long at = instant(starts, null);
                if (at < 0) continue;
                String name = title.isEmpty() ? text(d, "venue") : title;
                remind(out, now, key, "2h", at - 2 * HOUR, tr(ru, "Столик через 2 часа", "Table in 2 hours"),
                        TripPresentation.join(" · ", name, clock(starts)));
            }
        }
        Collections.sort(out);
        return out;
    }

    /** "Until departure: 2 d 4 h" for the nearest future flight, transfer or table whose time the server
     *  placed on the clock; "" when there is none. A statement about the saved booking, not a live status. */
    public static String countdown(JSONObject trip, long now, boolean ru) {
        JSONArray items = TripPresentation.array(trip, "items");
        long best = Long.MAX_VALUE;
        String label = "";
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item)) continue;
            JSONObject d = item.optJSONObject("detail");
            if (d == null) continue;
            String kind = text(item, "kind");
            long at;
            String name;
            if ("flight".equals(kind)) { at = instant(d.optJSONObject("departs"), null); name = tr(ru, "До вылета", "Until departure"); }
            else if ("transfer".equals(kind)) { at = instant(d.optJSONObject("pickup_at"), null); name = tr(ru, "До трансфера", "Until the transfer"); }
            else if ("restaurant".equals(kind)) { at = instant(d.optJSONObject("starts"), null); name = tr(ru, "До ресторана", "Until the table"); }
            else continue;
            if (at > now && at < best) {
                best = at;
                String number = "flight".equals(kind) ? text(d, "flight_number") : "";
                label = number.isEmpty() ? name : name + " " + number;
            }
        }
        if (label.isEmpty()) return "";
        long minutes = (best - now) / 60_000L;
        long days = minutes / (24 * 60), hours = (minutes / 60) % 24, rest = minutes % 60;
        String span;
        if (days >= 2) span = days + tr(ru, " дн.", " d") + (hours > 0 ? " " + hours + tr(ru, " ч", " h") : "");
        else if (minutes >= 60) span = (days * 24 + hours) + tr(ru, " ч", " h") + (rest > 0 ? " " + rest + tr(ru, " мин", " min") : "");
        else span = tr(ru, "меньше часа", "less than an hour");
        return label + ": " + span;
    }

    /**
     * The flight a live status makes sense for right now: the one whose departure is nearest to
     * {@code now} within a day behind and two days ahead, or null. Cancelled bookings and flights
     * without a usable number are skipped.
     */
    public static JSONObject liveFlight(JSONObject trip, long now) {
        JSONArray items = TripPresentation.array(trip, "items");
        JSONObject found = null;
        long nearest = Long.MAX_VALUE;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item) || text(item, "key").isEmpty()) continue;
            if (flightStatusQuery(item, false).isEmpty()) continue;
            long at = instant(item.optJSONObject("detail").optJSONObject("departs"), null);
            if (at < 0 || at < now - 24 * 3_600_000L || at > now + 48 * 3_600_000L) continue;
            long distance = Math.abs(at - now);
            if (distance < nearest) { nearest = distance; found = item; }
        }
        return found;
    }

    /** "Tashkent now: 15:20 · 2 h ahead of your phone" for where the next flight lands (or, once every
     *  flight has left, where the last one landed). "" without a known zone or when it matches the phone's. */
    public static String destinationClock(JSONObject trip, long now, TimeZone device, boolean ru) {
        JSONArray items = TripPresentation.array(trip, "items");
        long nextAt = Long.MAX_VALUE, lastAt = Long.MIN_VALUE;
        JSONObject next = null, last = null;
        for (int i = 0; i < items.length(); i++) {
            JSONObject item = items.optJSONObject(i);
            if (item == null || cancelled(item) || !"flight".equals(text(item, "kind"))) continue;
            JSONObject d = item.optJSONObject("detail");
            if (d == null) continue;
            long at = instant(d.optJSONObject("departs"), null);
            if (at < 0) continue;
            JSONObject destination = d.optJSONObject("destination");
            if (at > now && at < nextAt) { nextAt = at; next = destination; }
            if (at <= now && at > lastAt) { lastAt = at; last = destination; }
        }
        JSONObject place = next != null ? next : last;
        String id = text(place, "timezone"), city = text(place, "city");
        if (id.isEmpty() || city.isEmpty() || device == null) return "";
        TimeZone zone = TimeZone.getTimeZone(id);
        if ("GMT".equals(zone.getID()) && !id.equals("GMT") && !id.equals("UTC")) return "";
        int minutes = (zone.getOffset(now) - device.getOffset(now)) / 60_000;
        if (minutes == 0) return "";
        SimpleDateFormat clock = new SimpleDateFormat("HH:mm", Locale.US);
        clock.setTimeZone(zone);
        int ahead = Math.abs(minutes);
        String span = (ahead / 60 > 0 ? ahead / 60 + tr(ru, " ч", " h") : "")
                + (ahead % 60 > 0 ? (ahead / 60 > 0 ? " " : "") + ahead % 60 + tr(ru, " мин", " min") : "");
        return city + tr(ru, " сейчас: ", " now: ") + clock.format(new Date(now)) + " · "
                + (minutes > 0 ? tr(ru, "на " + span + " больше, чем на телефоне", span + " ahead of your phone")
                               : tr(ru, "на " + span + " меньше, чем на телефоне", span + " behind your phone"));
    }

    /** A short plain-text itinerary for a messenger. Booking references and guest names are left out. */
    public static String summary(String label, JSONObject trip, boolean ru) {
        StringBuilder b = new StringBuilder();
        if (label != null && !label.trim().isEmpty()) b.append(label.trim()).append('\n');
        String route = TripPresentation.route(trip), dates = text(trip, "dates");
        if (!route.isEmpty()) b.append(route).append('\n');
        if (!dates.isEmpty()) b.append(dates).append('\n');
        List<TripPresentation.Booking> bookings = TripPresentation.bookings(trip, ru);
        if (!bookings.isEmpty()) b.append('\n');
        for (TripPresentation.Booking booking : bookings) {
            b.append("• ");
            if (!booking.title.toLowerCase(Locale.ROOT).contains(TripPresentation.kind(booking.kind, ru).toLowerCase(Locale.ROOT))) {
                b.append(TripPresentation.kind(booking.kind, ru)).append(": ");
            }
            b.append(booking.title);
            if (!booking.when.isEmpty()) b.append(" — ").append(booking.when);
            if (booking.plan) b.append(tr(ru, " (план, не бронь)", " (plan, not booked)"));
            b.append('\n');
        }
        b.append('\n').append(tr(ru, "Из Korsakov Atlas", "From Korsakov Atlas"));
        return b.toString();
    }

    /** "16 January 2027" → "16 января 2027" for display; the stored fact is not changed. */
    public static String localDate(String dateText, boolean ru) {
        if (!ru || dateText == null || dateText.isEmpty()) return dateText == null ? "" : dateText;
        String out = dateText;
        for (int i = 0; i < EN_MONTHS.length; i++) {
            out = out.replaceAll("(?<![A-Za-z])" + EN_MONTHS[i] + "(?![A-Za-z])", RU_MONTHS[i]);
            if (EN_MONTHS[i].length() > 3) {
                out = out.replaceAll("(?<![A-Za-z])" + EN_MONTHS[i].substring(0, 3) + "(?![A-Za-z])", RU_MONTHS[i]);
            }
        }
        return out;
    }

    /** A fictional flight confirmation in a format the server reads, dated so that its reminders and
     *  countdown can be seen soon. Nothing in it belongs to a real passenger or booking.
     *  @param month 1–12 */
    public static String sampleConfirmation(boolean ru, int day, int month, int year) {
        String date = day + " " + (ru ? RU_MONTHS : EN_MONTHS)[Math.max(1, Math.min(12, month)) - 1] + " " + year;
        return ru
                ? "Uzbekistan Airways\nМаршрутная квитанция электронного билета\nКод бронирования: KLMN7P\n"
                + "Пассажир: IVANOV IVAN\nРейс HY 602\nВылет: Москва (DME) " + date + " 10:20\n"
                + "Прилёт: Ташкент (TAS) " + date + " 16:05\nСтатус: подтверждено"
                : "Uzbekistan Airways\nE-ticket itinerary receipt\nBooking reference: KLMN7P\n"
                + "Passenger: IVANOV IVAN\nFlight HY 602\nDeparture: Moscow (DME) " + date + " 10:20\n"
                + "Arrival: Tashkent (TAS) " + date + " 16:05\nStatus: confirmed";
    }

    /** One line a traveller typed about a place, with no control characters; "" if unusable. */
    public static String cleanPlace(String value) {
        if (value == null) return "";
        String place = value.replaceAll("[\\p{Cntrl}]+", " ").replaceAll("\\s+", " ").trim();
        place = place.replaceAll("[.!?;:,]+$", "").trim();
        return place.length() > 80 ? "" : place;
    }

    /** The sentence sent for a manually added plan. It is the traveller's own statement and
     *  the server keeps it as "stated", never as a provider booking.
     *  @param month 1–12, or 0 when no date was chosen */
    public static String planSentence(String place, boolean stay, int day, int month, int year) {
        String name = cleanPlace(place);
        if (name.isEmpty()) return "";
        String text = (stay ? "I'm staying at " : "I want to go to ") + name;
        if (month >= 1 && month <= 12 && day >= 1 && day <= 31 && year >= 2000 && year <= 2100) {
            text += " on " + day + " " + EN_MONTHS[month - 1] + " " + year;
        }
        return text;
    }
}
