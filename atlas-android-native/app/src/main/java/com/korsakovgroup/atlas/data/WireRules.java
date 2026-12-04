package com.korsakovgroup.atlas.data;

import java.nio.charset.StandardCharsets;

/** Protocol limits and input rules shared by the transport and local vault. */
public final class WireRules {
    public enum ImportDisposition { ACCEPTED, REFUSED, INVALID }
    public static final int MAX_TEXT_BYTES = 150 * 1024;
    public static final int MAX_PDF_BYTES = 5 * 1024 * 1024;
    public static final int MAX_IMAGE_BYTES = 8 * 1024 * 1024;
    public static final int MAX_RESPONSE_BYTES = 2 * 1024 * 1024;
    public static final int MAX_TOKEN_LENGTH = 512;

    private WireRules() { }

    /** Current and legacy Atlas tokens are URL-safe opaque secrets. Never trim them. */
    public static boolean validToken(String value) {
        if (value == null || value.isEmpty() || value.length() > MAX_TOKEN_LENGTH) return false;
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
                    || (c >= '0' && c <= '9') || c == '_' || c == '-')) return false;
        }
        return true;
    }

    public static boolean validText(String text) {
        return text != null && text.length() <= MAX_TEXT_BYTES && !text.trim().isEmpty()
                && text.getBytes(StandardCharsets.UTF_8).length <= MAX_TEXT_BYTES;
    }

    public static boolean validPdf(byte[] bytes) {
        return bytes != null && bytes.length >= 5 && bytes.length <= MAX_PDF_BYTES
                && bytes[0] == '%' && bytes[1] == 'P' && bytes[2] == 'D'
                && bytes[3] == 'F' && bytes[4] == '-';
    }

    /** The MIME type of a JPEG, PNG or WebP picture by its leading bytes; null for anything else. */
    public static String imageType(byte[] bytes) {
        if (bytes == null || bytes.length < 12 || bytes.length > MAX_IMAGE_BYTES) return null;
        if ((bytes[0] & 0xff) == 0xff && (bytes[1] & 0xff) == 0xd8 && (bytes[2] & 0xff) == 0xff) return "image/jpeg";
        if ((bytes[0] & 0xff) == 0x89 && bytes[1] == 'P' && bytes[2] == 'N' && bytes[3] == 'G'
                && bytes[4] == '\r' && bytes[5] == '\n' && bytes[6] == 0x1a && bytes[7] == '\n') return "image/png";
        if (bytes[0] == 'R' && bytes[1] == 'I' && bytes[2] == 'F' && bytes[3] == 'F'
                && bytes[8] == 'W' && bytes[9] == 'E' && bytes[10] == 'B' && bytes[11] == 'P') return "image/webp";
        return null;
    }

    public static boolean successfulImportOutcome(String outcome) {
        return "new".equals(outcome) || "updated".equals(outcome)
                || "already_known".equals(outcome);
    }

    /** A response may contain several cards: a single accepted segment is insufficient. */
    public static ImportDisposition importDisposition(String[] outcomes) {
        if (outcomes == null || outcomes.length == 0) return ImportDisposition.INVALID;
        boolean refused = false;
        for (String outcome : outcomes) {
            if ("unreadable".equals(outcome) || "ambiguous".equals(outcome)) refused = true;
            else if (!successfulImportOutcome(outcome)) return ImportDisposition.INVALID;
        }
        return refused ? ImportDisposition.REFUSED : ImportDisposition.ACCEPTED;
    }

    public static String language(String language) {
        return language != null && language.toLowerCase(java.util.Locale.ROOT).startsWith("ru")
                ? "ru" : "en";
    }

    /** Only a bounded ASCII IANA identifier can enter an HTTP header. */
    public static boolean validTimezone(String value) {
        if (value == null || value.isEmpty() || value.length() > 64) return false;
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
                    || (c >= '0' && c <= '9') || c == '/' || c == '_' || c == '-'
                    || c == '+' || c == '.')) return false;
        }
        return true;
    }
}
