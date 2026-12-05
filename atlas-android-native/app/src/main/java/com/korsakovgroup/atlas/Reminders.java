package com.korsakovgroup.atlas;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

import com.korsakovgroup.atlas.data.TripRecord;
import com.korsakovgroup.atlas.ui.TripActions;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TimeZone;

/** Trip reminders computed on this phone from saved trips. No server, account or push service is involved,
 *  so a delay or gate change the airline announces later is not known here. */
final class Reminders {
    static final String ACTION = "com.korsakovgroup.atlas.REMINDER";
    static final String EXTRA_TITLE = "title";
    static final String EXTRA_TEXT = "text";
    static final String EXTRA_ID = "id";
    private static final String CHANNEL = "trip_reminders";
    private static final String PREFS = "atlas_reminders";

    private Reminders() { }

    private static SharedPreferences prefs(Context context) {
        return context.getApplicationContext().getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    static boolean enabled(Context context) { return prefs(context).getBoolean("enabled", false); }

    /** Hours before departure for the second flight reminder; 3 unless the traveller chose otherwise. */
    static int flightLead(Context context) { return TripActions.flightLead(prefs(context).getInt("flight_lead", 3)); }

    static void setFlightLead(Context context, int hours) {
        prefs(context).edit().putInt("flight_lead", TripActions.flightLead(hours)).apply();
    }

    static void setEnabled(Context context, boolean enabled) {
        prefs(context).edit().putBoolean("enabled", enabled).apply();
    }

    /** Android 13+ shows nothing until the person allows notifications for Atlas. */
    static boolean permitted(Context context) {
        NotificationManager manager = (NotificationManager) context.getSystemService(Context.NOTIFICATION_SERVICE);
        if (manager != null && !manager.areNotificationsEnabled()) return false; // switched off in the phone settings
        return Build.VERSION.SDK_INT < 33
                || context.checkSelfPermission("android.permission.POST_NOTIFICATIONS") == PackageManager.PERMISSION_GRANTED;
    }

    private static PendingIntent alarm(Context context, int id, String title, String text) {
        Intent intent = new Intent(context, ReminderReceiver.class).setAction(ACTION);
        intent.putExtra(EXTRA_ID, id);
        if (title != null) intent.putExtra(EXTRA_TITLE, title);
        if (text != null) intent.putExtra(EXTRA_TEXT, text);
        return PendingIntent.getBroadcast(context, id, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    /** Replaces every scheduled reminder with the set that follows from the saved trips.
     *  Only reminder ids are remembered outside the encrypted vault; texts live in the pending alarms. */
    static synchronized int sync(Context context, List<TripRecord> trips, boolean ru) {
        Context app = context.getApplicationContext();
        AlarmManager alarms = (AlarmManager) app.getSystemService(Context.ALARM_SERVICE);
        if (alarms == null) return 0;
        SharedPreferences prefs = prefs(app);
        if (!enabled(app) && prefs.getStringSet("ids", Collections.<String>emptySet()).isEmpty()) return 0;
        for (String old : prefs.getStringSet("ids", Collections.<String>emptySet())) {
            try {
                PendingIntent pending = alarm(app, Integer.parseInt(old), null, null);
                alarms.cancel(pending);
                pending.cancel();
            } catch (NumberFormatException ignored) { /* an unreadable id has no alarm to cancel */ }
        }
        Set<String> ids = new HashSet<>();
        if (enabled(app) && trips != null) {
            List<TripActions.Reminder> all = new ArrayList<>();
            long now = System.currentTimeMillis();
            for (TripRecord record : trips) all.addAll(TripActions.reminders(record.trip, ru, now, TimeZone.getDefault(), flightLead(app)));
            Collections.sort(all);
            for (TripActions.Reminder reminder : all) {
                if (ids.size() >= TripActions.MAX_REMINDERS) break;
                if (!ids.add(String.valueOf(reminder.id))) continue;
                PendingIntent pending = alarm(app, reminder.id, reminder.title, reminder.text);
                // Inexact on purpose: no exact-alarm permission is requested for a "tomorrow" style reminder.
                alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, reminder.at, pending);
            }
        }
        prefs.edit().putStringSet("ids", ids).putBoolean("ru", ru).apply();
        return ids.size();
    }

    static void show(Context context, Intent intent) {
        Context app = context.getApplicationContext();
        if (!enabled(app) || !permitted(app)) return;
        String title = intent.getStringExtra(EXTRA_TITLE), text = intent.getStringExtra(EXTRA_TEXT);
        if (title == null || title.isEmpty()) return;
        NotificationManager manager = (NotificationManager) app.getSystemService(Context.NOTIFICATION_SERVICE);
        if (manager == null) return;
        Notification.Builder builder;
        if (Build.VERSION.SDK_INT >= 26) {
            manager.createNotificationChannel(new NotificationChannel(CHANNEL,
                    prefs(app).getBoolean("ru", false) ? "Напоминания о поездке" : "Trip reminders", NotificationManager.IMPORTANCE_DEFAULT));
            builder = new Notification.Builder(app, CHANNEL);
        } else {
            builder = legacyBuilder(app);
        }
        PendingIntent open = PendingIntent.getActivity(app, 0,
                new Intent(app, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        builder.setSmallIcon(R.drawable.atlas_notification)
                .setContentTitle(title)
                .setContentText(text == null ? "" : text)
                .setStyle(new Notification.BigTextStyle().bigText(text == null ? "" : text))
                .setVisibility(Notification.VISIBILITY_PRIVATE)
                .setCategory(Notification.CATEGORY_REMINDER)
                .setAutoCancel(true)
                .setContentIntent(open);
        manager.notify(intent.getIntExtra(EXTRA_ID, 0), builder.build());
    }

    @SuppressWarnings("deprecation")
    private static Notification.Builder legacyBuilder(Context app) { return new Notification.Builder(app); }
}
