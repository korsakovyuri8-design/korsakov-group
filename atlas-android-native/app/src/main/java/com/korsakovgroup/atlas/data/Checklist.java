package com.korsakovgroup.atlas.data;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** A traveller's own to-do list for one trip. It lives only on this phone and is never sent to Atlas. */
public final class Checklist {
    public static final int MAX_ITEMS = 40;
    public static final int MAX_TEXT = 80;

    public static final class Item {
        public final String text;
        public final boolean done;
        Item(String text, boolean done) { this.text = text; this.done = done; }
    }

    private final List<Item> items = new ArrayList<>();

    private Checklist() { }

    /** The starting list for a trip that has none yet. */
    public static Checklist starter(boolean ru) {
        Checklist list = new Checklist();
        String[] names = ru
                ? new String[]{"Паспорт и документы", "Билеты и брони под рукой", "Страховка", "Зарядка и переходник", "Карта и немного наличных"}
                : new String[]{"Passport and documents", "Tickets and bookings at hand", "Insurance", "Charger and plug adapter", "Card and some cash"};
        for (String name : names) list.items.add(new Item(name, false));
        return list;
    }

    /** Reads a stored list; anything malformed yields null so the caller can start afresh. */
    public static Checklist parse(String stored) {
        if (stored == null || stored.isEmpty()) return null;
        try {
            JSONArray array = new JSONArray(stored);
            Checklist list = new Checklist();
            for (int i = 0; i < array.length() && list.items.size() < MAX_ITEMS; i++) {
                JSONObject entry = array.optJSONObject(i);
                if (entry == null) continue;
                String text = clean(entry.optString("t", ""));
                if (!text.isEmpty()) list.items.add(new Item(text, entry.optBoolean("d", false)));
            }
            return list;
        } catch (JSONException error) {
            return null;
        }
    }

    public String serialise() {
        JSONArray array = new JSONArray();
        try {
            for (Item item : items) array.put(new JSONObject().put("t", item.text).put("d", item.done));
        } catch (JSONException impossible) {
            return "[]";
        }
        return array.toString();
    }

    /** One line without control characters, at most {@link #MAX_TEXT} long. */
    public static String clean(String value) {
        if (value == null) return "";
        String text = value.replaceAll("[\\p{Cntrl}]+", " ").replaceAll("\\s+", " ").trim();
        return text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT).trim() : text;
    }

    public List<Item> items() { return Collections.unmodifiableList(items); }

    public int remaining() {
        int count = 0;
        for (Item item : items) if (!item.done) count++;
        return count;
    }

    /** False when the text is empty, already listed or the list is full. */
    public boolean add(String value) {
        String text = clean(value);
        if (text.isEmpty() || items.size() >= MAX_ITEMS) return false;
        for (Item item : items) if (item.text.equalsIgnoreCase(text)) return false;
        items.add(new Item(text, false));
        return true;
    }

    public void set(int index, boolean done) {
        if (index < 0 || index >= items.size()) return;
        items.set(index, new Item(items.get(index).text, done));
    }

    public void remove(int index) {
        if (index >= 0 && index < items.size()) items.remove(index);
    }
}
