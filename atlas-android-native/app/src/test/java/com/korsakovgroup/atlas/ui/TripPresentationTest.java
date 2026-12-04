package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import java.util.List;

import static org.junit.Assert.*;

public final class TripPresentationTest {
    private static JSONObject withPlan(String dateText) throws Exception {
        JSONObject detail = new JSONObject()
                .put("place", "Грузия")
                .put("timing_text", "через неделю")
                .put("note", "Тбилиси и Батуми");
        if (dateText != null) detail.put("date_text", dateText);
        JSONObject plan = new JSONObject()
                .put("key", "plan:test")
                .put("kind", "plan")
                .put("detail", detail);
        return new JSONObject()
                .put("bookings", new JSONArray())
                .put("items", new JSONArray().put(plan));
    }

    @Test public void destinationHeadlinesPlanAndExactDateOverridesRelativeTiming() throws Exception {
        List<TripPresentation.Booking> rows = TripPresentation.bookings(
                withPlan("15 December 2026"), true);
        assertEquals(1, rows.size());
        TripPresentation.Booking plan = rows.get(0);
        assertTrue(plan.plan);
        assertEquals("Грузия", plan.title);
        assertEquals("15 December 2026", plan.when);
        assertEquals("Пока только план", plan.status);
    }

    @Test public void undatedPlanStillShowsOriginalRelativeTiming() throws Exception {
        List<TripPresentation.Booking> rows = TripPresentation.bookings(withPlan(null), true);
        assertEquals(1, rows.size());
        assertEquals("Грузия", rows.get(0).title);
        assertEquals("через неделю", rows.get(0).when);
    }
}
