import { afterEach, describe, expect, it } from "vitest";

import { MAX_NOTES, NOTES_KEY, saveTripNotes, session, tripNotes } from "./storage";

afterEach(() => {
  session.clear();
  window.localStorage.clear();
});

describe("trip notes in browser storage", () => {
  it("keeps notes with the trip they were written for", () => {
    session.set("trip-one");
    saveTripNotes("Meet at gate B");
    expect(tripNotes()).toBe("Meet at gate B");

    session.set("trip-two");
    expect(tripNotes()).toBe("");
  });

  it("removes notes with the trip and when they are emptied", () => {
    session.set("trip-one");
    saveTripNotes("Call the hotel");
    saveTripNotes("   ");
    expect(window.localStorage.getItem(NOTES_KEY)).toBeNull();

    saveTripNotes("Call the hotel");
    session.clear();
    expect(window.localStorage.getItem(NOTES_KEY)).toBeNull();
    expect(tripNotes()).toBe("");
  });

  it("bounds the stored text and ignores damaged storage", () => {
    session.set("trip-one");
    saveTripNotes("x".repeat(MAX_NOTES + 50));
    expect(tripNotes()).toHaveLength(MAX_NOTES);

    window.localStorage.setItem(NOTES_KEY, "{not json");
    expect(tripNotes()).toBe("");
  });

  it("stores nothing without a trip", () => {
    saveTripNotes("orphan");
    expect(window.localStorage.getItem(NOTES_KEY)).toBeNull();
  });
});
