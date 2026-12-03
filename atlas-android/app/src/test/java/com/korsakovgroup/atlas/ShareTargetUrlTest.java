package com.korsakovgroup.atlas;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import java.net.URI;
import java.net.URLDecoder;

import org.junit.Test;

public final class ShareTargetUrlTest {
    @Test
    public void bookingTextStaysOutOfRequestPathAndQuery() throws Exception {
        URI result = new URI(ShareTargetUrl.build("Бронь AB12CD", "Flight\nTAS → DXB"));
        assertEquals("https", result.getScheme());
        assertEquals("atlas.korsakovgroup.com", result.getHost());
        assertEquals("/import", result.getPath());
        assertEquals(null, result.getQuery());
        assertTrue(URLDecoder.decode(result.getRawFragment(), "UTF-8").contains("Flight\nTAS → DXB"));
    }

    @Test
    public void hostileLinkAndDelimiterRemainText() throws Exception {
        URI result = new URI(ShareTargetUrl.build("x&share_text=wrong", "https://other.example/#x?token=secret"));
        assertEquals("atlas.korsakovgroup.com", result.getHost());
        assertTrue(result.getRawFragment().contains("x%26share_text%3Dwrong"));
        assertFalse(result.getRawFragment().contains("https://other.example"));
    }

    @Test
    public void emptyShareOpensImporter() {
        assertEquals(ShareTargetUrl.IMPORT_URL, ShareTargetUrl.build(null, null));
    }

    @Test(expected = IllegalArgumentException.class)
    public void oversizedCombinedShareIsRejectedWithoutTruncation() {
        ShareTargetUrl.build("Title", "x".repeat(ShareTargetUrl.MAX_CHARACTERS));
    }
}
