package com.korsakovgroup.atlas.data;

import java.nio.charset.StandardCharsets;

/** Dependency-free security-boundary checks; run with javac/java without an emulator. */
public final class WireRulesTest {
    private static int checks;
    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        checks++;
    }
    public static void main(String[] args) {
        checks = 0;
        check(WireRules.validToken("demo-session_legacy-123"), "Legacy opaque URL-safe token");
        check(WireRules.validToken("A".repeat(32)), "Current token length");
        check(!WireRules.validToken(null) && !WireRules.validToken(""), "Missing token rejected");
        check(!WireRules.validToken(" token "), "Token is not silently trimmed");
        check(!WireRules.validToken("token\r\nAuthorization: evil"), "Header injection rejected");
        check(!WireRules.validToken("token?leak=yes"), "URL-form token rejected");
        check(!WireRules.validToken("A".repeat(513)), "Token bounded");
        check(WireRules.validText("А".repeat(WireRules.MAX_TEXT_BYTES / 2)), "UTF-8 boundary accepted");
        check(!WireRules.validText("А".repeat(WireRules.MAX_TEXT_BYTES / 2 + 1)), "UTF-8 bytes not characters");
        check(!WireRules.validText("\n\t "), "Blank text rejected");
        check(WireRules.validPdf("%PDF-1.7\n".getBytes(StandardCharsets.US_ASCII)), "PDF magic checked");
        check(!WireRules.validPdf("<!doctype html>".getBytes(StandardCharsets.US_ASCII)), "HTML is not a PDF");
        byte[] large = new byte[WireRules.MAX_PDF_BYTES + 1];
        System.arraycopy("%PDF-".getBytes(StandardCharsets.US_ASCII), 0, large, 0, 5);
        check(!WireRules.validPdf(large), "PDF bound");
        byte[] jpeg = new byte[64]; jpeg[0] = (byte) 0xff; jpeg[1] = (byte) 0xd8; jpeg[2] = (byte) 0xff;
        check("image/jpeg".equals(WireRules.imageType(jpeg)), "JPEG magic checked");
        byte[] png = new byte[64];
        System.arraycopy(new byte[]{(byte) 0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'}, 0, png, 0, 8);
        check("image/png".equals(WireRules.imageType(png)), "PNG magic checked");
        byte[] webp = new byte[64];
        System.arraycopy("RIFF".getBytes(StandardCharsets.US_ASCII), 0, webp, 0, 4);
        System.arraycopy("WEBP".getBytes(StandardCharsets.US_ASCII), 0, webp, 8, 4);
        check("image/webp".equals(WireRules.imageType(webp)), "WebP magic checked");
        check(WireRules.imageType("GIF89a-not-accepted".getBytes(StandardCharsets.US_ASCII)) == null, "Other pictures refused");
        check(WireRules.imageType("%PDF-1.7 is not a picture".getBytes(StandardCharsets.US_ASCII)) == null, "A PDF is not a picture");
        check(WireRules.imageType(null) == null && WireRules.imageType(new byte[3]) == null, "Short input refused");
        byte[] hugeJpeg = new byte[WireRules.MAX_IMAGE_BYTES + 1]; hugeJpeg[0] = (byte) 0xff; hugeJpeg[1] = (byte) 0xd8; hugeJpeg[2] = (byte) 0xff;
        check(WireRules.imageType(hugeJpeg) == null, "Picture bound");
        check(WireRules.successfulImportOutcome("new") && WireRules.successfulImportOutcome("updated")
                && WireRules.successfulImportOutcome("already_known"), "Known successful outcomes");
        check(!WireRules.successfulImportOutcome("unreadable") && !WireRules.successfulImportOutcome("ambiguous")
                && !WireRules.successfulImportOutcome("success") && !WireRules.successfulImportOutcome(null), "No inferred import success");
        check(WireRules.importDisposition(new String[]{"new", "already_known", "updated"})
                == WireRules.ImportDisposition.ACCEPTED, "Multi-flight accepted only when every card succeeds");
        check(WireRules.importDisposition(new String[]{"new", "unreadable"})
                == WireRules.ImportDisposition.REFUSED, "Refusal in a later array card blocks partial success");
        check(WireRules.importDisposition(new String[]{"ambiguous"})
                == WireRules.ImportDisposition.REFUSED, "Ambiguous single object blocks success");
        check(WireRules.importDisposition(new String[]{"new", ""})
                == WireRules.ImportDisposition.INVALID, "Missing array outcome is not a success");
        check(WireRules.importDisposition(new String[]{"new", null})
                == WireRules.ImportDisposition.INVALID, "Non-object array card is not a success");
        check(WireRules.importDisposition(new String[0]) == WireRules.ImportDisposition.INVALID,
                "Empty understood array is not a successful import");
        check(WireRules.importDisposition(new String[]{"unreadable", "unexpected"})
                == WireRules.ImportDisposition.INVALID
                && WireRules.importDisposition(new String[]{"unexpected", "unreadable"})
                == WireRules.ImportDisposition.INVALID,
                "Malformed mixed outcomes remain uncertain regardless of refusal position");
        check(WireRules.validTimezone("Asia/Samarkand") && WireRules.validTimezone("Etc/GMT+5"), "IANA header values");
        check(!WireRules.validTimezone("UTC\nBearer secret"), "Timezone header injection rejected");
        check("ru".equals(WireRules.language("ru-RU")) && "en".equals(WireRules.language("en-US")), "Known locales");
        System.out.println("WireRules: " + checks + " checks passed");
    }
}
