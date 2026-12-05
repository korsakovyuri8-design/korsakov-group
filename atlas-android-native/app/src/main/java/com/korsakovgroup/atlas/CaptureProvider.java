package com.korsakovgroup.atlas;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;

/** Lends the camera app one private cache file to write a ticket photo into.
 *  Not exported: another app reaches it only through the one-time grant on the capture request.
 *  The photo is deleted once it has been imported or the draft is dropped. */
public final class CaptureProvider extends ContentProvider {
    private static final String NAME = "ticket-photo.jpg";

    static Uri uri(Context context) {
        return Uri.parse("content://" + context.getPackageName() + ".capture/" + NAME);
    }

    static File file(Context context) { return new File(new File(context.getCacheDir(), "capture"), NAME); }

    static boolean owns(Context context, Uri uri) { return uri != null && uri(context).equals(uri); }

    /** A second private file: the trip as a calendar file, lent read-only to the app the person picks. */
    private static final String CALENDAR = "atlas-trip.ics";

    static Uri calendarUri(Context context) {
        return Uri.parse("content://" + context.getPackageName() + ".capture/" + CALENDAR);
    }

    static File calendarFile(Context context) { return new File(new File(context.getCacheDir(), "capture"), CALENDAR); }

    static void clearCalendar(Context context) {
        File file = calendarFile(context);
        if (file.exists() && !file.delete()) file.deleteOnExit();
    }

    private static boolean isCalendar(Context context, Uri uri) { return uri != null && calendarUri(context).equals(uri); }

    static void clear(Context context) {
        File file = file(context);
        if (file.exists() && !file.delete()) file.deleteOnExit();
    }

    private File target(Uri uri) throws FileNotFoundException {
        Context context = getContext();
        if (context == null || !owns(context, uri)) throw new FileNotFoundException("unknown");
        return file(context);
    }

    @Override public boolean onCreate() { return true; }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        Context owner = getContext();
        if (owner != null && isCalendar(owner, uri)) {
            if (mode != null && mode.contains("w")) throw new FileNotFoundException("read only");
            return ParcelFileDescriptor.open(calendarFile(owner), ParcelFileDescriptor.MODE_READ_ONLY);
        }
        File file = target(uri);
        if (mode != null && mode.contains("w")) {
            File folder = file.getParentFile();
            if (folder != null && !folder.isDirectory() && !folder.mkdirs()) throw new FileNotFoundException("cache");
            return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_CREATE
                    | ParcelFileDescriptor.MODE_TRUNCATE | ParcelFileDescriptor.MODE_READ_WRITE);
        }
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String order) {
        Context context = getContext();
        final boolean calendar = context != null && isCalendar(context, uri);
        if (context == null || (!calendar && !owns(context, uri))) return null;
        String[] columns = projection == null ? new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : projection;
        MatrixCursor cursor = new MatrixCursor(columns, 1);
        Object[] row = new Object[columns.length];
        for (int i = 0; i < columns.length; i++) {
            if (OpenableColumns.DISPLAY_NAME.equals(columns[i])) row[i] = calendar ? CALENDAR : NAME;
            else if (OpenableColumns.SIZE.equals(columns[i])) row[i] = (calendar ? calendarFile(context) : file(context)).length();
        }
        cursor.addRow(row);
        return cursor;
    }

    @Override public String getType(Uri uri) {
        Context context = getContext();
        return context != null && isCalendar(context, uri) ? "text/calendar" : "image/jpeg";
    }
    @Override public Uri insert(Uri uri, ContentValues values) { return null; }
    @Override public int delete(Uri uri, String selection, String[] args) { return 0; }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) { return 0; }
}
