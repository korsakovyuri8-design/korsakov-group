package com.korsakovgroup.atlas.ui;

import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Read-only journey and free-window projection of server-proven trip data.
 *  No coordinates, provider availability, prices or opening hours are inferred.
 */
public final class TripExplore {
    private TripExplore() { }

    public static final class Suggestion {
        public final String name;
        public final String category;
        public final String from;
        public final String to;
        public final String walkThere;
        public final String walkOn;
        public Suggestion(String name, String category, String from, String to,
                          String walkThere, String walkOn) {
            this.name=name; this.category=category; this.from=from; this.to=to;
            this.walkThere=walkThere; this.walkOn=walkOn;
        }
    }

    public static final class FreeWindow {
        public final String day;
        public final String headline;
        public final String start;
        public final String end;
        public final String from;
        public final String to;
        public final boolean held;
        public final List<Suggestion> suggestions;
        public FreeWindow(String day, String headline, String start, String end,
                          String from, String to, boolean held, List<Suggestion> suggestions) {
            this.day=day; this.headline=headline; this.start=start; this.end=end;
            this.from=from; this.to=to; this.held=held;
            this.suggestions=Collections.unmodifiableList(new ArrayList<>(suggestions));
        }
    }

    public static List<String> route(JSONObject trip) {
        JSONArray raw=trip==null?null:trip.optJSONArray("route");
        List<String> names=new ArrayList<>();
        if (raw==null) return names;
        for (int i=0;i<raw.length() && names.size()<12;i++) {
            Object v=raw.opt(i);
            if (!(v instanceof String)) continue;
            String value=((String)v).trim();
            if (value.isEmpty()||value.length()>120||value.equals(names.isEmpty()?null:names.get(names.size()-1))) continue;
            names.add(value);
        }
        return names;
    }

    private static String val(JSONObject item,String key) {
        Object v=item==null?null:item.opt(key);
        return v instanceof String ? ((String)v).trim() : "";
    }
    private static String number(JSONObject item,String key) {
        Object v=item==null?null:item.opt(key);
        return v instanceof Number && ((Number)v).doubleValue()>=0 ? v.toString() : "";
    }

    public static FreeWindow window(JSONObject trip) {
        JSONObject activities=trip==null?null:trip.optJSONObject("activities");
        if (activities==null) return null;
        JSONObject w=activities.optJSONObject("window");
        if (w==null) return null;
        String span=val(w,"time");
        if (span.isEmpty()) return null;
        // A disruption can invalidate previously provable windows. Do not suggest visits.
        JSONObject disruption=trip.optJSONObject("disruption");
        JSONArray lost=disruption==null?null:disruption.optJSONArray("windows_no_longer_provable");
        boolean held=lost!=null && lost.length()>0;
        String[] bounds=span.split("[–—-]",2);
        String start=bounds.length>0?bounds[0].trim():"";
        String end=bounds.length>1?bounds[1].trim():"";
        JSONArray raw=activities.optJSONArray("suggestions");
        List<Suggestion> suggestions=new ArrayList<>();
        if (!held && raw!=null) for (int i=0;i<raw.length() && suggestions.size()<30;i++) {
            JSONObject s=raw.optJSONObject(i);
            if (s==null||val(s,"name").isEmpty())continue;
            suggestions.add(new Suggestion(val(s,"name"),val(s,"kind"),val(s,"visit_from"),
                    val(s,"visit_to"),number(s,"walk_there"),number(s,"walk_on")));
        }
        return new FreeWindow(val(activities,"day"),val(activities,"headline"),start,end,
                val(w,"from"),val(w,"to"),held,suggestions);
    }

    /** Only explicit addresses/places supplied as booking facts may open external maps. */
    public static List<String> addressQueries(JSONObject trip) {
        JSONArray items=trip==null?null:trip.optJSONArray("items");
        List<String> addresses=new ArrayList<>();
        if (items==null)return addresses;
        for (int i=0;i<items.length() && addresses.size()<12;i++) {
            JSONObject item=items.optJSONObject(i);
            if (item==null)continue;
            JSONObject d=item.optJSONObject("detail");
            if (d==null)continue;
            String value="";
            if ("accommodation".equals(val(item,"kind")) || "restaurant".equals(val(item,"kind")))
                value=val(d,"address");
            if (value.isEmpty() || value.length()>250 || addresses.contains(value))continue;
            addresses.add(value);
        }
        return addresses;
    }
}
