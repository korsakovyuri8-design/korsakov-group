package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;

import java.util.List;
import java.util.TimeZone;

import static org.junit.Assert.*;

public final class TripActionsTest {
    private static final long HOUR = 3600_000L;
    private static final TimeZone TASHKENT = TimeZone.getTimeZone("Asia/Tashkent");
    // 2026-10-18T08:15:00Z
    private static final long DEPARTS = 1792311300000L;

    private static JSONObject time(String local, String utc, String zone) throws Exception {
        JSONObject t = new JSONObject().put("local", local);
        if (utc != null) t.put("utc", utc);
        if (zone != null) t.put("timezone", zone);
        return t;
    }

    private static JSONObject flight(String status) throws Exception {
        return new JSONObject().put("key", "flight|1").put("kind", "flight").put("status", status)
                .put("detail", new JSONObject().put("flight_number", "DM1432")
                        .put("origin", new JSONObject().put("code", "LGW").put("city", "London"))
                        .put("destination", new JSONObject().put("code", "TGD").put("city", "Podgorica"))
                        .put("departs", time("2026-10-18T09:15", "2026-10-18T08:15:00+00:00", "Europe/London"))
                        .put("arrives", time("2026-10-18T12:55", "2026-10-18T10:55:00+00:00", "Europe/Podgorica")));
    }

    private static JSONObject hotel() throws Exception {
        return new JSONObject().put("key", "hotel|1").put("kind", "accommodation").put("status", "confirmed")
                .put("detail", new JSONObject().put("address", "Stari Grad 12").put("locality", "Kotor")
                        .put("check_in", new JSONObject().put("date", "2026-10-18").put("from", "15:00"))
                        .put("check_out", new JSONObject().put("date", "2026-10-21")));
    }

    private static JSONObject trip(JSONObject... items) throws Exception {
        JSONArray list = new JSONArray(), bookings = new JSONArray();
        for (JSONObject item : items) {
            list.put(item);
            bookings.put(new JSONObject().put("key", item.getString("key")).put("kind", item.getString("kind"))
                    .put("title", "flight".equals(item.getString("kind")) ? "Рейс DM1432 London → Podgorica" : "Hotel Demo Kotor")
                    .put("when", "2026-10-18").put("status", item.getString("status")).put("reference", "SECRET1"));
        }
        return new JSONObject().put("items", list).put("bookings", bookings)
                .put("route", new JSONArray().put("London").put("Kotor")).put("dates", "18–21 Oct 2026");
    }

    @Test public void serverUtcTimePlacesAFlightOnTheClock() throws Exception {
        assertEquals(DEPARTS, TripActions.instant(flight("confirmed").getJSONObject("detail").getJSONObject("departs"), null));
    }

    @Test public void localTimeNeedsAZoneUnlessAFallbackIsAllowed() throws Exception {
        assertEquals(-1, TripActions.instant(time("2026-10-18T09:15", null, null), null));
        assertEquals(-1, TripActions.instant(time("2026-10-18T09:15", null, "Not/AZone"), null));
        assertEquals(DEPARTS, TripActions.instant(time("2026-10-18T09:15", null, "Europe/London"), null));
        assertEquals(DEPARTS - 4 * HOUR, TripActions.instant(time("2026-10-18T09:15", null, null), TASHKENT));
        assertEquals(-1, TripActions.instant(time("soon", null, "Europe/London"), TASHKENT));
    }

    @Test public void flightGetsTwoRemindersAndPastOnesAreDropped() throws Exception {
        JSONObject trip = trip(flight("confirmed"));
        List<TripActions.Reminder> early = TripActions.reminders(trip, true, DEPARTS - 48 * HOUR, TASHKENT);
        assertEquals(2, early.size());
        assertEquals(DEPARTS - 24 * HOUR, early.get(0).at);
        assertEquals("Вылет завтра", early.get(0).title);
        assertTrue(early.get(0).text.contains("DM1432") && early.get(0).text.contains("09:15"));
        assertEquals(DEPARTS - 3 * HOUR, early.get(1).at);
        assertNotEquals(early.get(0).id, early.get(1).id);
        List<TripActions.Reminder> late = TripActions.reminders(trip, false, DEPARTS - 5 * HOUR, TASHKENT);
        assertEquals(1, late.size());
        assertEquals("Flight in 3 hours", late.get(0).title);
        assertTrue(TripActions.reminders(trip, false, DEPARTS, TASHKENT).isEmpty());
    }

    @Test public void cancelledBookingsAndUnplacedTimesAreNeverAnnounced() throws Exception {
        assertTrue(TripActions.reminders(trip(flight("cancelled")), true, 0, TASHKENT).isEmpty());
        JSONObject vague = flight("confirmed");
        vague.getJSONObject("detail").put("departs", time("2026-10-18T09:15", null, null));
        assertTrue(TripActions.reminders(trip(vague), true, 0, TASHKENT).isEmpty());
    }

    @Test public void hotelIsAnnouncedOnTheMorningOfCheckIn() throws Exception {
        List<TripActions.Reminder> list = TripActions.reminders(trip(hotel()), false, 0, TASHKENT);
        assertEquals(2, list.size());
        // 09:00 in Tashkent (UTC+5) on 18 October 2026
        assertEquals(1792296000000L, list.get(0).at);
        assertEquals("Hotel Demo Kotor · check-in from 15:00", list.get(0).text);
        // 08:00 in Tashkent three days later; the booking states no check-out hour
        assertEquals(1792296000000L + 3 * 24 * HOUR - HOUR, list.get(1).at);
        assertEquals("Hotel check-out today", list.get(1).title);
        assertEquals("Hotel Demo Kotor", list.get(1).text);
        JSONObject timed = hotel();
        timed.getJSONObject("detail").getJSONObject("check_out").put("until", "11:00");
        assertEquals("Hotel Demo Kotor · выезд до 11:00",
                TripActions.reminders(trip(timed), true, 1792296000000L, TASHKENT).get(0).text);
    }

    @Test public void calendarEntriesFollowTheBooking() throws Exception {
        TripActions.Event f = TripActions.event(flight("confirmed"), "DM1432", TASHKENT);
        assertEquals(DEPARTS, f.begin);
        assertEquals(DEPARTS + 160 * 60_000L, f.end);
        assertFalse(f.allDay);
        assertEquals("LGW airport London", f.location);
        TripActions.Event h = TripActions.event(hotel(), "Hotel Demo Kotor", TASHKENT);
        assertTrue(h.allDay);
        assertEquals(1792281600000L, h.begin);            // 2026-10-18T00:00Z
        assertEquals(1792281600000L + 4 * 24 * HOUR, h.end); // exclusive end after the check-out day
        assertEquals("Stari Grad 12, Kotor", h.location);
        assertNull(TripActions.event(new JSONObject().put("kind", "plan").put("detail", new JSONObject()), "x", TASHKENT));
        assertNull(TripActions.event(null, "x", TASHKENT));
    }

    @Test public void mapAndStatusQueriesUseOnlyStatedFacts() throws Exception {
        assertEquals("LGW airport London", TripActions.mapQuery(flight("confirmed"), "x"));
        assertEquals("Hotel Demo Kotor, Stari Grad 12, Kotor", TripActions.mapQuery(hotel(), "Hotel Demo Kotor"));
        JSONObject bare = hotel();
        bare.put("detail", new JSONObject());
        assertEquals("", TripActions.mapQuery(bare, "Hotel Demo Kotor"));
        assertEquals("DM1432 статус рейса", TripActions.flightStatusQuery(flight("confirmed"), true));
        assertEquals("", TripActions.flightStatusQuery(hotel(), true));
        JSONObject odd = flight("confirmed");
        odd.getJSONObject("detail").put("flight_number", "DM 14&q=");
        assertEquals("", TripActions.flightStatusQuery(odd, false));
    }

    @Test public void liveStatusShowsOnlyWhatTheReadingStates() throws Exception {
        JSONObject status = new JSONObject()
                .put("flight", "DM1432").put("date", "2026-10-18").put("state", "delayed")
                .put("state_label", "Задержан").put("delay_minutes", 95)
                .put("departure", new JSONObject().put("airport", "LHR").put("scheduled", "2026-10-18T10:25")
                        .put("expected", "2026-10-18T12:00").put("terminal", "5").put("gate", ""))
                .put("arrival", new JSONObject().put("airport", "TGD").put("scheduled", "2026-10-18T23:40")
                        .put("expected", "2026-10-19T01:15").put("terminal", "").put("gate", "").put("baggage_belt", "3"))
                .put("source", "aerodatabox").put("fetched_at", "2026-10-18T08:02:11+00:00")
                .put("note", "Данные стороннего сервиса.");
        assertEquals("Задержан · +1 ч 35 мин\n"
                + "Вылет LHR: 10:25 → 12:00 · терминал 5\n"
                + "Прилёт TGD: 23:40 → 01:15 (2026-10-19) · багаж: лента 3\n\n"
                + "Источник: aerodatabox · получено в 08:02 UTC\nДанные стороннего сервиса.",
                TripActions.liveStatus(status, true));
        JSONObject bare = new JSONObject().put("state", "unknown").put("state_label", "Status unknown")
                .put("delay_minutes", JSONObject.NULL).put("departure", new JSONObject().put("scheduled", "soon"));
        assertEquals("Status unknown", TripActions.liveStatus(bare, false));
        assertEquals("", TripActions.liveStatus(new JSONObject().put("state", "landed"), false));
        assertEquals("", TripActions.liveStatus(null, true));
    }

    @Test public void liveFlightIsOfferedOnlyNearDeparture() throws Exception {
        JSONObject flight = flight("confirmed");
        JSONObject trip = trip(flight, hotel());
        long departs = TripActions.instant(flight.getJSONObject("detail").getJSONObject("departs"), null);
        assertTrue(departs > 0);
        assertEquals(flight.getString("key"), TripActions.liveFlight(trip, departs - 47 * 3_600_000L).getString("key"));
        assertEquals(flight.getString("key"), TripActions.liveFlight(trip, departs + 23 * 3_600_000L).getString("key"));
        assertNull(TripActions.liveFlight(trip, departs - 49 * 3_600_000L));
        assertNull(TripActions.liveFlight(trip, departs + 25 * 3_600_000L));
        assertNull(TripActions.liveFlight(trip(flight("cancelled"), hotel()), departs));
        assertNull(TripActions.liveFlight(trip(hotel()), departs));
    }

    @Test public void overviewCountsWhatTheTripHolds() throws Exception {
        assertEquals("1 рейс · 1 отель · 3 ночи", TripActions.overview(trip(flight("confirmed"), hotel()), true));
        assertEquals("1 hotel · 3 nights", TripActions.overview(trip(flight("cancelled"), hotel()), false));
        assertEquals("2 flights", TripActions.overview(trip(flight("confirmed"), flight("confirmed")), false));
        assertEquals("", TripActions.overview(trip(), true));
        assertEquals("рейсов", TripActions.plural(11, "рейс", "рейса", "рейсов"));
        assertEquals("рейса", TripActions.plural(22, "рейс", "рейса", "рейсов"));
        assertEquals("рейс", TripActions.plural(101, "рейс", "рейса", "рейсов"));
        assertEquals("рейсов", TripActions.plural(5, "рейс", "рейса", "рейсов"));
    }

    @Test public void aTripIsOverOnlyHalfADayAfterItsLastBooking() throws Exception {
        JSONObject trip = trip(flight("confirmed"));
        long arrives = DEPARTS + 160 * 60_000L;
        assertEquals(arrives, TripActions.lastMoment(trip, TASHKENT));
        assertFalse(TripActions.finished(trip, arrives + 11 * HOUR, TASHKENT));
        assertTrue(TripActions.finished(trip, arrives + 13 * HOUR, TASHKENT));
        // The stay ends with its check-out day: 24:00 on 21 October in Tashkent.
        long checkout = 1792296000000L + 3 * 24 * HOUR + 15 * HOUR;
        assertEquals(checkout, TripActions.lastMoment(trip(flight("confirmed"), hotel()), TASHKENT));
        assertEquals(-1, TripActions.lastMoment(trip(flight("cancelled")), TASHKENT));
        assertFalse(TripActions.finished(trip(flight("cancelled")), Long.MAX_VALUE / 2, TASHKENT));
        // Anything Atlas cannot place on the clock keeps the trip open: a plan, a stay with no check-out.
        JSONObject plan = new JSONObject().put("key", "plan|1").put("kind", "plan").put("status", "stated")
                .put("detail", new JSONObject().put("place", "Tashkent"));
        assertFalse(TripActions.finished(trip(flight("confirmed"), plan), arrives + 400 * HOUR, TASHKENT));
        JSONObject open = hotel();
        open.getJSONObject("detail").remove("check_out");
        assertFalse(TripActions.finished(trip(flight("confirmed"), open), arrives + 400 * HOUR, TASHKENT));
        assertTrue(TripActions.finished(trip(flight("confirmed"), hotel()), checkout + 13 * HOUR, TASHKENT));
    }

    @Test public void flightLeadFollowsTheSettingAndKeepsItsId() throws Exception {
        JSONObject trip = trip(flight("confirmed"));
        List<TripActions.Reminder> three = TripActions.reminders(trip, true, DEPARTS - 48 * HOUR, TASHKENT, 3);
        List<TripActions.Reminder> six = TripActions.reminders(trip, true, DEPARTS - 48 * HOUR, TASHKENT, 6);
        assertEquals(DEPARTS - 6 * HOUR, six.get(1).at);
        assertEquals("Вылет через 6 часов", six.get(1).title);
        assertEquals("Вылет через 3 часа", three.get(1).title);
        assertEquals(three.get(1).id, six.get(1).id);
        assertEquals(DEPARTS - 3 * HOUR, TripActions.reminders(trip, false, 0, TASHKENT, 99).get(1).at);
    }

    @Test public void calendarFileHoldsTimedBookingsWithoutReferences() throws Exception {
        JSONObject trip = trip(flight("confirmed"), hotel(), flight("cancelled"));
        String ics = TripActions.calendar(trip, false, DEPARTS);
        assertTrue(ics.startsWith("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"));
        assertTrue(ics.endsWith("END:VCALENDAR\r\n"));
        assertEquals(2, ics.split("BEGIN:VEVENT", -1).length - 1);
        assertTrue(ics.contains("DTSTART:20261018T081500Z\r\nDTEND:20261018T105500Z\r\n"));
        assertTrue(ics.contains("DTSTART;VALUE=DATE:20261018\r\nDTEND;VALUE=DATE:20261022\r\n"));
        assertTrue(ics.contains("LOCATION:Stari Grad 12\\, Kotor\r\n"));
        assertFalse(ics.contains("SECRET1"));
        // The same booking keeps its UID when its time moves, so a calendar updates it instead of adding one.
        JSONObject moved = flight("confirmed");
        moved.getJSONObject("detail").put("departs", time("2026-10-19T09:15", "2026-10-19T08:15:00+00:00", "Europe/London"))
                .put("arrives", time("2026-10-19T12:55", "2026-10-19T10:55:00+00:00", "Europe/Podgorica"));
        String uid = ics.substring(ics.indexOf("UID:"), ics.indexOf("\r\n", ics.indexOf("UID:")));
        assertTrue(TripActions.calendar(trip(moved), false, DEPARTS).contains(uid + "\r\n"));
        for (String line : ics.split("\r\n")) assertTrue(line.getBytes("UTF-8").length <= 75);
        assertEquals("", TripActions.calendar(trip(flight("cancelled")), true, DEPARTS));
    }

    @Test public void serverFeaturesAreReadWithoutGuessing() throws Exception {
        JSONObject reply = new JSONObject().put("ocr", true).put("assist", false);
        assertEquals("Фото и сканы: включено\nЧтение незнакомых документов с ИИ: выключено\n"
                + "Живой статус рейса: сервер не сообщает (старая версия)", TripActions.capabilities(reply, true));
        assertEquals("", TripActions.capabilities(null, false));
    }

    @Test public void sharedSummaryLeavesOutBookingReferences() throws Exception {
        String text = TripActions.summary("Черногория", trip(flight("confirmed"), hotel()), true);
        assertTrue(text.startsWith("Черногория\nLondon → Kotor\n18–21 Oct 2026\n"));
        assertTrue(text.contains("• Рейс DM1432 London → Podgorica — 2026-10-18"));
        assertTrue(text.contains("• Отель: Hotel Demo Kotor"));
        assertFalse(text.contains("SECRET1"));
    }

    @Test public void countdownNamesTheNearestFutureDeparture() throws Exception {
        JSONObject trip = trip(flight("confirmed"), hotel());
        assertEquals("До вылета DM1432: 2 дн. 4 ч", TripActions.countdown(trip, DEPARTS - 52 * HOUR, true));
        assertEquals("Until departure DM1432: 26 h 30 min", TripActions.countdown(trip, DEPARTS - 26 * HOUR - 30 * 60_000L, false));
        assertEquals("Until departure DM1432: less than an hour", TripActions.countdown(trip, DEPARTS - 60_000L, false));
        assertEquals("", TripActions.countdown(trip, DEPARTS, true));
        assertEquals("", TripActions.countdown(trip(flight("cancelled")), 0, true));
        assertEquals("", TripActions.countdown(trip(hotel()), 0, true));
    }

    @Test public void sampleConfirmationIsDatedAsAsked() {
        String ru = TripActions.sampleConfirmation(true, 9, 12, 2026);
        assertTrue(ru.contains("Вылет: Москва (DME) 9 декабря 2026 10:20"));
        assertTrue(ru.contains("Прилёт: Ташкент (TAS) 9 декабря 2026 16:05"));
        String en = TripActions.sampleConfirmation(false, 9, 12, 2026);
        assertTrue(en.contains("Departure: Moscow (DME) 9 December 2026 10:20"));
        assertEquals(8, en.split("\n").length);
    }

    @Test public void destinationClockComparesWithThePhone() throws Exception {
        JSONObject f = flight("confirmed");
        f.getJSONObject("detail").getJSONObject("destination").put("timezone", "Europe/Podgorica");
        JSONObject trip = trip(f);
        TimeZone london = TimeZone.getTimeZone("Europe/London");
        // 2026-10-17T08:15Z: London is on summer time (UTC+1), Podgorica on UTC+2.
        assertEquals("Podgorica now: 10:15 · 1 h ahead of your phone", TripActions.destinationClock(trip, DEPARTS - 24 * HOUR, london, false));
        assertEquals("Podgorica сейчас: 10:15 · на 3 ч меньше, чем на телефоне", TripActions.destinationClock(trip, DEPARTS - 24 * HOUR, TASHKENT, true));
        assertEquals("", TripActions.destinationClock(trip, DEPARTS - 24 * HOUR, TimeZone.getTimeZone("Europe/Podgorica"), false));
        assertEquals("Podgorica now: 12:15 · 1 h ahead of your phone", TripActions.destinationClock(trip, DEPARTS + 2 * HOUR, london, false));
        assertEquals("", TripActions.destinationClock(trip(hotel()), DEPARTS, london, false));
        assertEquals("", TripActions.destinationClock(trip(flight("confirmed")), DEPARTS - HOUR, london, false));
    }

    @Test public void datesAreShownInRussianWithoutChangingOtherWords() {
        assertEquals("16 января 2027", TripActions.localDate("16 January 2027", true));
        assertEquals("3–9 мая", TripActions.localDate("3–9 May", true));
        assertEquals("12 февраля", TripActions.localDate("12 Feb", true));
        assertEquals("16 January 2027", TripActions.localDate("16 January 2027", false));
        assertEquals("Maybe Marching", TripActions.localDate("Maybe Marching", true));
        assertEquals("", TripActions.localDate(null, true));
    }

    @Test public void manualPlanSentenceIsOneCleanLine() {
        assertEquals("I want to go to Самарканд on 16 January 2027", TripActions.planSentence(" Самарканд. ", false, 16, 1, 2027));
        assertEquals("I'm staying at Hotel Registan Plaza", TripActions.planSentence("Hotel\nRegistan  Plaza", true, 0, 0, 0));
        assertEquals("", TripActions.planSentence("   ", false, 1, 1, 2027));
        assertEquals("I want to go to Tbilisi", TripActions.planSentence("Tbilisi", false, 40, 13, 2027));
    }
}
