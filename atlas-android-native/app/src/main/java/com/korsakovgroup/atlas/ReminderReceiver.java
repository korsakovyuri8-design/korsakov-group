package com.korsakovgroup.atlas;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import com.korsakovgroup.atlas.data.TripStore;

import java.util.Locale;

/** Shows a due trip reminder, and puts reminders back after the phone restarts (alarms do not survive a reboot). */
public final class ReminderReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context context, Intent intent) {
        if (intent == null) return;
        String action = intent.getAction();
        if (Reminders.ACTION.equals(action)) {
            Reminders.show(context, intent);
            resync(context); // only the nearest reminders are scheduled at once; pull in the next ones
        } else if (Intent.ACTION_BOOT_COMPLETED.equals(action)) {
            resync(context);
        }
    }

    private void resync(Context context) {
        if (!Reminders.enabled(context)) return;
        final Context app = context.getApplicationContext();
        final PendingResult result = goAsync();
        new Thread(() -> {
            try {
                String saved = app.getSharedPreferences("atlas_native_ui", Context.MODE_PRIVATE).getString("language", null);
                boolean ru = "ru".equals(AppLanguage.resolve(saved, Locale.getDefault()));
                Reminders.sync(app, new TripStore(app).list(), ru);
            } catch (Exception ignored) {
                // The vault can be unreadable right after boot; reminders are restored the next time Atlas opens.
            } finally {
                result.finish();
            }
        }, "atlas-reminders").start();
    }
}
