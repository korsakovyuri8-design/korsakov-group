package com.korsakovgroup.atlas.data;

import org.junit.Test;

import static org.junit.Assert.*;

public final class ChecklistTest {
    @Test public void starterListSurvivesARoundTripWithItsTicks() {
        Checklist list = Checklist.starter(true);
        assertEquals(5, list.items().size());
        list.set(1, true);
        assertTrue(list.add("  Купить\nсим-карту  "));
        Checklist again = Checklist.parse(list.serialise());
        assertNotNull(again);
        assertEquals(6, again.items().size());
        assertTrue(again.items().get(1).done);
        assertEquals("Купить сим-карту", again.items().get(5).text);
        assertEquals(5, again.remaining());
    }

    @Test public void readyMadeSetsAddOnlyWhatIsMissing() {
        Checklist list = Checklist.starter(true);
        assertEquals(4, Checklist.sets(true).length);
        assertEquals(Checklist.sets(true).length, Checklist.sets(false).length);
        assertEquals(5, list.addSet(0, true));
        assertEquals(0, list.addSet(0, true));
        assertEquals(10, list.items().size());
        assertEquals(0, list.addSet(9, true));
        assertEquals(0, list.addSet(0, false));   // the same set in the other language adds nothing
        for (int i = 1; i < 4; i++) assertEquals(5, list.addSet(i, false));
    }

    @Test public void duplicatesEmptyLinesAndOverflowAreRefused() {
        Checklist list = Checklist.starter(false);
        assertFalse(list.add("insurance"));
        assertFalse(list.add("   "));
        for (int i = 0; list.items().size() < Checklist.MAX_ITEMS; i++) assertTrue(list.add("item " + i));
        assertFalse(list.add("one more"));
        list.remove(0);
        assertTrue(list.add("one more"));
        list.remove(99);
        list.set(-1, true);
        assertEquals(Checklist.MAX_ITEMS, list.items().size());
    }

    @Test public void damagedStorageStartsAfreshInsteadOfCrashing() {
        assertNull(Checklist.parse(null));
        assertNull(Checklist.parse("not json"));
        Checklist odd = Checklist.parse("[1, {\"t\": \"\"}, {\"t\": \"ok\", \"d\": \"yes\"}]");
        assertNotNull(odd);
        assertEquals(1, odd.items().size());
        assertFalse(odd.items().get(0).done);
        assertEquals(Checklist.MAX_TEXT, Checklist.clean(new String(new char[200]).replace('\0', 'x')).length());
    }
}
