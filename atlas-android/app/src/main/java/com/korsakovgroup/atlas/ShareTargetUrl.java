package com.korsakovgroup.atlas;

import java.io.UnsupportedEncodingException;
import java.net.URLEncoder;

/** Text-only handoff to the web importer; never interprets input as a URL. */
final class ShareTargetUrl {
    static final String IMPORT_URL = "https://atlas.korsakovgroup.com/import";
    static final int MAX_CHARACTERS = 48_000;

    private ShareTargetUrl() { }

    static String build(CharSequence title, CharSequence text) {
        int titleLength = title == null ? 0 : title.length();
        int textLength = text == null ? 0 : text.length();
        if (titleLength > MAX_CHARACTERS || textLength > MAX_CHARACTERS
                || titleLength + textLength > MAX_CHARACTERS) {
            throw new IllegalArgumentException("Shared text is too long");
        }
        if (titleLength + textLength == 0) {
            return IMPORT_URL;
        }
        return IMPORT_URL + "#share_title=" + encode(title) + "&share_text=" + encode(text);
    }

    private static String encode(CharSequence value) {
        try {
            return URLEncoder.encode(value == null ? "" : value.toString(), "UTF-8")
                    .replace("+", "%20");
        } catch (UnsupportedEncodingException impossible) {
            throw new AssertionError("UTF-8 is required by the Java platform", impossible);
        }
    }
}
