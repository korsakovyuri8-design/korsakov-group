package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;
import org.junit.Test;
import java.util.List;
import static org.junit.Assert.*;

public class TripExploreTest {
    @Test public void emptyTripNeverInventsRouteOrFreeTime() { assertTrue(TripExplore.route(new JSONObject()).isEmpty());assertNull(TripExplore.window(new JSONObject())); }
    @Test public void duplicateRouteStopIsCollapsed() throws Exception {
        JSONObject trip=new JSONObject().put("route",new JSONArray().put("Tashkent").put("Tashkent").put("Samarkand"));
        assertEquals(2,TripExplore.route(trip).size());
    }
    @Test public void suggestionsOnlyComeFromServer() throws Exception {
        JSONObject trip=new JSONObject().put("activities",new JSONObject().put("window",new JSONObject().put("time","10:00–12:00"))
                .put("suggestions",new JSONArray().put(new JSONObject().put("name","Museum").put("visit_from","10:20").put("visit_to","11:40"))));
        TripExplore.FreeWindow window=TripExplore.window(trip);
        assertEquals("10:00",window.start); assertEquals("12:00",window.end);
        assertEquals(1,window.suggestions.size());assertEquals("Museum",window.suggestions.get(0).name);
    }
    @Test public void disruptionHoldsSuggestions() throws Exception {
        JSONObject trip=new JSONObject().put("activities",new JSONObject().put("window",new JSONObject().put("time","10:00–12:00"))
                .put("suggestions",new JSONArray().put(new JSONObject().put("name","Museum"))));
        trip.put("disruption",new JSONObject().put("windows_no_longer_provable",new JSONArray().put(new JSONObject().put("reason","changed"))));
        TripExplore.FreeWindow window=TripExplore.window(trip);
        assertTrue(window.held); assertTrue(window.suggestions.isEmpty());
    }
    @Test public void addressesOnlyFromExactProviderFacts() throws Exception {
        JSONObject trip=new JSONObject().put("items",new JSONArray().put(new JSONObject().put("kind","accommodation")
                .put("detail",new JSONObject().put("address","1 Main Street, Tashkent")))
                .put(new JSONObject().put("kind","plan").put("detail",new JSONObject().put("address","invented address"))));
        List<String> addresses=TripExplore.addressQueries(trip);
        assertEquals(1,addresses.size()); assertEquals("1 Main Street, Tashkent",addresses.get(0));
    }
}
