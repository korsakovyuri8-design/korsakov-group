package com.korsakovgroup.atlas;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.widget.Toast;

/**
 * Launches Atlas using Android Browser Helper's validated TWA flow.
 * The helper handles Android task navigation, verified HTTPS intents and
 * Custom Tabs fallback. Atlas does not embed a WebView or a JavaScript bridge.
 */
public final class LauncherActivity
        extends com.google.androidbrowserhelper.trusted.LauncherActivity {
    private Uri sharedTextUrl;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        boolean shareRejected = false;
        Intent incoming = getIntent();
        boolean textShare = Intent.ACTION_SEND.equals(incoming.getAction());
        Uri rawIncomingUrl = incoming.getData();
        Uri incomingUrl = rawIncomingUrl == null ? null : Uri.parse(rawIncomingUrl.toString());
        boolean resumedShare = Intent.ACTION_VIEW.equals(incoming.getAction())
                && incomingUrl != null
                && "https".equals(incomingUrl.getScheme())
                && "atlas.korsakovgroup.com".equals(incomingUrl.getHost())
                && "/import".equals(incomingUrl.getPath())
                && incomingUrl.getQuery() == null
                && incomingUrl.getEncodedFragment() != null
                && incomingUrl.getEncodedFragment().startsWith("share_title=");
        if (textShare || resumedShare) {
            try {
                CharSequence title;
                CharSequence text;
                if (textShare) {
                    if (!"text/plain".equals(incoming.getType())) {
                        throw new IllegalArgumentException("Only plain text is accepted");
                    }
                    title = incoming.getCharSequenceExtra(Intent.EXTRA_SUBJECT);
                    if (title == null) {
                        title = incoming.getCharSequenceExtra(Intent.EXTRA_TITLE);
                    }
                    text = incoming.getCharSequenceExtra(Intent.EXTRA_TEXT);
                } else {
                    if (incomingUrl.getEncodedFragment().length() > 450_000) {
                        throw new IllegalArgumentException("Shared text is too long");
                    }
                    Uri parameters = new Uri.Builder().scheme("https").authority("atlas.korsakovgroup.com")
                            .encodedQuery(incomingUrl.getEncodedFragment()).build();
                    title = parameters.getQueryParameter("share_title");
                    text = parameters.getQueryParameter("share_text");
                }
                sharedTextUrl = Uri.parse(ShareTargetUrl.build(title, text));
            } catch (RuntimeException ignored) {
                // Never log shared text, intent extras or parsing exceptions.
                sharedTextUrl = Uri.parse(ShareTargetUrl.IMPORT_URL);
                shareRejected = true;
            }
            // Discard all foreign extras, clip data, attachments and URI grants.
            // Keep the encoded fragment for ABH's task restart. getUrlForIntent
            // removes it from ABH's intent logging and original-URL forwarding.
            // The browser receives it only through getLaunchingUrl().
            setIntent(new Intent(Intent.ACTION_VIEW, sharedTextUrl)
                    .setComponent(incoming.getComponent())
                    .setFlags(incoming.getFlags() & Intent.FLAG_ACTIVITY_NEW_TASK));
        }
        super.onCreate(savedInstanceState);
        if (shareRejected) {
            Toast.makeText(this, R.string.share_rejected, Toast.LENGTH_LONG).show();
        }
    }

    @Override
    protected Uri getLaunchingUrl() {
        return sharedTextUrl != null ? sharedTextUrl : super.getLaunchingUrl();
    }

    @Override
    protected Uri getUrlForIntent(Intent intent) {
        return sharedTextUrl != null
                ? null
                : super.getUrlForIntent(intent);
    }
}
