package com.korsakovgroup.atlas.data;

import org.json.JSONException;
import org.json.JSONObject;

/** A local handle to one independently authorised server trip and its saved snapshot. */
public final class TripRecord {
    public final String id;
    public final String label;
    public final String session;
    public final JSONObject trip;
    public final long updatedAt;

    public TripRecord(String id, String label, String session, JSONObject trip, long updatedAt) {
        if (id == null || id.isEmpty() || id.length() > 100 || !WireRules.validToken(session)
                || trip == null || updatedAt <= 0) throw new IllegalArgumentException("Invalid trip record");
        this.id = id;
        this.label = normalizedLabel(label);
        this.session = session;
        this.trip = copy(trip);
        this.updatedAt = updatedAt;
    }

    private static String normalizedLabel(String value) {
        String label = value == null ? "" : value.replace('\r', ' ').replace('\n', ' ').trim();
        if (label.isEmpty()) return "Atlas";
        int count = label.codePointCount(0, label.length());
        return count > 120 ? label.substring(0, label.offsetByCodePoints(0, 120)) : label;
    }

    static JSONObject copy(JSONObject value) {
        try { return new JSONObject(value.toString()); }
        catch (JSONException error) { throw new IllegalArgumentException("Invalid trip snapshot"); }
    }

    JSONObject toJson() throws JSONException {
        return new JSONObject().put("id", id).put("label", label).put("session", session)
                .put("trip", trip).put("updatedAt", updatedAt);
    }

    static TripRecord fromJson(JSONObject value) throws JSONException {
        Object time = value.get("updatedAt");
        if (!(time instanceof Number)) throw new JSONException("Invalid snapshot timestamp");
        return new TripRecord(value.getString("id"), value.getString("label"),
                value.getString("session"), value.getJSONObject("trip"), ((Number) time).longValue());
    }
}
