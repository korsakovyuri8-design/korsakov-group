package com.korsakovgroup.atlas;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Matrix;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.media.ExifInterface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.provider.CalendarContract;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.text.Editable;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.korsakovgroup.atlas.data.AtlasApi;
import com.korsakovgroup.atlas.data.AtlasApi.PlanAction;
import com.korsakovgroup.atlas.data.Checklist;
import com.korsakovgroup.atlas.data.TripRecord;
import com.korsakovgroup.atlas.data.TripStore;
import com.korsakovgroup.atlas.ui.AtlasIcon;
import com.korsakovgroup.atlas.data.WireRules;
import com.korsakovgroup.atlas.ui.TripActions;
import com.korsakovgroup.atlas.ui.TripExplore;
import com.korsakovgroup.atlas.ui.JourneySketchView;
import com.korsakovgroup.atlas.ui.TripPresentation;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.io.InputStream;
import java.lang.ref.WeakReference;
import java.text.DateFormat;
import java.util.ArrayList;
import java.util.Calendar;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Real Android views over the Atlas JSON API. No browser or WebView renders the app. */
public final class MainActivity extends Activity {
    // The palette is semantic (ink on surface), so the dark set is the same roles with other values.
    // Set in onCreate before any view is built; only the main thread reads or writes it.
    private static int BACKGROUND, INK, MUTED, SURFACE, LINE, SELECTED, ERROR;
    private static boolean night;

    private static void palette(boolean dark) {
        night = dark;
        BACKGROUND = dark ? Color.rgb(16, 24, 28) : Color.rgb(247, 244, 236);
        INK = dark ? Color.rgb(232, 236, 232) : Color.rgb(14, 47, 59);
        MUTED = dark ? Color.rgb(160, 170, 170) : Color.rgb(100, 112, 113);
        SURFACE = dark ? Color.rgb(26, 36, 41) : Color.rgb(255, 253, 248);
        LINE = dark ? Color.rgb(52, 64, 68) : Color.rgb(221, 219, 207);
        SELECTED = dark ? Color.rgb(40, 54, 60) : Color.rgb(235, 233, 221);
        ERROR = dark ? Color.rgb(240, 140, 125) : Color.rgb(145, 52, 42);
    }

    /** "light", "dark" or anything else for "as the phone is set". */
    private boolean wantsNight() {
        String chosen = getSharedPreferences("atlas_native_ui", MODE_PRIVATE).getString("theme", "system");
        if ("dark".equals(chosen)) return true;
        if ("light".equals(chosen)) return false;
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
    }

    private void changeTheme(String value) {
        if (state.busy) return;
        state.prefs.edit().putString("theme", value).apply();
        recreate();
    }
    private static final int PDF_REQUEST = 401;
    private static final int CAMERA_REQUEST = 402;
    private static final int NOTIFY_REQUEST = 403;
    private static final String KEY_PREFIX = "ATLAS-KEY:";
    private static final int MAX_PDF = 5 * 1024 * 1024;
    private static final int MAX_IMAGE = 8 * 1024 * 1024;
    private static final int MAX_IMAGE_SIDE = 3200;
    private static final String[] DOCUMENT_TYPES = {"application/pdf", "image/*"};
    private static final int MAX_TEXT_CHARS = 150 * 1024;
    private static final int TODAY = 0, TRIP = 1, IMPORT = 2, SETTINGS = 3, EXPLORE = 4;
    private static State processState;
    private State state;
    private LinearLayout root;
    private LinearLayout body;
    private LinearLayout navBar;
    private ScrollView scroller;

    /** Process-scoped state keeps in-flight work and text through rotation, never an Activity. */
    private static final class State {
        final Context app;
        final TripStore store;
        final SharedPreferences prefs;
        final ExecutorService worker = Executors.newSingleThreadExecutor();
        final Handler main = new Handler(Looper.getMainLooper());
        WeakReference<MainActivity> owner = new WeakReference<>(null);
        List<TripRecord> trips = new ArrayList<>();
        String selectedId;
        String language;
        boolean welcomeCompleted;
        boolean exploreMap;
        boolean planMutation;
        boolean uncertainPlan;
        JSONObject lastMobility;
        String mobilityPlanKey;
        String importText = "";
        String newTripLabel = "";
        Uri pdfUri;
        String pdfName = "";
        boolean pdfIsImage;        // the selected document is a photo or screenshot, not a PDF
        boolean assistOffer;       // the server could not read the current draft and offers AI reading
        boolean assistForDocument; // ...and that draft is the selected file rather than the pasted text
        boolean lastImportDocument;
        int tab;
        boolean loaded;
        boolean busy;
        boolean noticeError;
        String notice = "";
        String progress = "";
        long operation;
        boolean uncertainImport;
        String uncertainSession;
        PendingSave pendingSave;
        Incoming queuedIncoming;
        final ExecutorService quiet = Executors.newSingleThreadExecutor(); // background refresh; never blocks the UI
        String quietTrip;
        long quietAt;
        boolean quietRunning;
        boolean keepScroll; // a silent refresh must not throw the reader back to the top

        State(Context context) throws IOException {
            app = context.getApplicationContext();
            store = new TripStore(app);
            prefs = app.getSharedPreferences("atlas_native_ui", MODE_PRIVATE);
            language = AppLanguage.resolve(prefs.getString("language", null), Locale.getDefault());
            welcomeCompleted = prefs.getBoolean("welcome_completed", false);
            selectedId = prefs.getString("selected_trip", null);
        }
    }

    private static final class Incoming {
        final String text;
        final Uri pdf;
        final boolean image;
        Incoming(String text, Uri pdf) { this(text, pdf, false); }
        Incoming(String text, Uri pdf, boolean image) { this.text = text; this.pdf = pdf; this.image = image; }
    }

    private static final class PendingSave {
        final String label;
        final AtlasApi.Result result;
        PendingSave(String label, AtlasApi.Result result) { this.label = label; this.result = result; }
    }

    private static final class SaveFailure extends IOException {
        final PendingSave pending;
        SaveFailure(PendingSave pending, IOException cause) { super("local_save_failed", cause); this.pending = pending; }
    }

    private static final class Saved {
        final TripRecord record;
        final List<TripRecord> records;
        final JSONArray outcomes;
        final JSONObject mobility;
        Saved(TripRecord record, List<TripRecord> records, JSONArray outcomes, JSONObject mobility) {
            this.record = record; this.records = records; this.outcomes = outcomes; this.mobility=mobility;
        }
    }

    /** This server has no flight data service; remembered until the process ends. */
    private static volatile boolean liveStatusOff;
    private interface Job<T> { T run() throws Exception; }
    private interface Success<T> { void accept(State state, T value); }

    @Override protected void onCreate(Bundle savedInstanceState) {
        palette(wantsNight());
        setTheme(night ? R.style.AtlasNativeThemeDark : R.style.AtlasNativeThemeLight);
        super.onCreate(savedInstanceState);
        try {
            if (processState == null) processState = new State(this);
            state = processState;
        } catch (Exception error) {
            showStorageFailure();
            return;
        }
        state.owner = new WeakReference<>(this);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        int flags = night ? 0 : View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR;
        if (Build.VERSION.SDK_INT >= 26 && !night) flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
        if (Build.VERSION.SDK_INT < 30) flags |= View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN;
        getWindow().getDecorView().setSystemUiVisibility(flags);
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
        redraw();
        if (!state.loaded && !state.busy) loadTrips();
        // Queue a first-launch share while the encrypted trip list is loading.
        // Starting PDF metadata work before this load would leave loaded=false.
        if (savedInstanceState == null) {
            // A calendar file lent during an earlier run is no longer needed; a fresh one may still be being read.
            File lent=CaptureProvider.calendarFile(this);
            if (lent.exists() && System.currentTimeMillis()-lent.lastModified()>10*60_000L) CaptureProvider.clearCalendar(this);
            showWhatsNew();
            readIncoming(getIntent());
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        readIncoming(intent);
    }

    @Override protected void onDestroy() {
        if (state != null && state.owner.get() == this) state.owner.clear();
        super.onDestroy();
    }

    // API 33+ uses OnBackInvokedCallback; pre-33 uses this fallback.
    @android.annotation.SuppressLint("GestureBackNavigation")
    @Override public void onBackPressed() { handleBack(); }

    private void handleBack() {
        if (state == null) { finish(); return; }
        if (!state.welcomeCompleted) { finish(); return; }
        if (state.busy) {
            Toast.makeText(this, tr("Дождитесь завершения операции.", "Please wait for the current operation."), Toast.LENGTH_SHORT).show();
        } else if (state.tab != TODAY) {
            state.tab = TODAY;
            redraw();
        } else if (state.pendingSave != null) {
            new AlertDialog.Builder(this).setTitle(tr("Поездка ещё не сохранена", "Trip not saved yet"))
                    .setMessage(tr("Результат получен с сервера, но пока хранится только в памяти. Сначала повторите сохранение на телефон.",
                            "The server responded, but this trip is still held only in memory. Retry saving it to this phone first."))
                    .setPositiveButton(tr("Сохранить", "Save"), (d,w) -> retrySave())
                    .setNegativeButton(tr("Остаться", "Stay"), null).show();
        } else {
            finish();
        }
    }

    private static void notifyOwner(State state) {
        MainActivity owner = state.owner.get();
        if (owner != null && !owner.isFinishing() && !owner.isDestroyed()) {
            owner.redraw();
            if (state.welcomeCompleted && !state.busy && state.queuedIncoming != null) {
                Incoming incoming = state.queuedIncoming;
                state.queuedIncoming = null;
                owner.offerIncoming(incoming);
            }
        }
    }

    private static String tr(State state, String ru, String en) { return "ru".equals(state.language) ? ru : en; }
    private String tr(String ru, String en) { return tr(state, ru, en); }
    private boolean ru() { return "ru".equals(state.language); }
    private int dp(float value) { return Math.round(getResources().getDisplayMetrics().density * value); }
    private static String str(JSONObject o, String key) { return TripPresentation.text(o, key); }
    private static JSONArray arr(JSONObject o, String key) { return TripPresentation.array(o, key); }

    private TripRecord current() {
        if (state.selectedId == null) return null;
        for (TripRecord record : state.trips) if (state.selectedId.equals(record.id)) return record;
        return null;
    }

    private AtlasApi api() { return new AtlasApi(state.language, TimeZone.getDefault().getID()); }

    private <T> void work(String progress, boolean mutation, Job<T> job, Success<T> success) {
        if (state.busy) return;
        State s = state;
        s.busy = true;
        s.progress = progress;
        s.notice = "";
        s.noticeError = false;
        final long operation = ++s.operation;
        redraw();
        s.worker.execute(() -> {
            try {
                T value = job.run();
                s.main.post(() -> {
                    if (s.operation != operation) return;
                    s.busy = false;
                    s.progress = "";
                    success.accept(s, value);
                    if (s.pdfUri == null && s.queuedIncoming == null) CaptureProvider.clear(s.app);
                    syncReminders(s);
                    notifyOwner(s);
                });
            } catch (Exception error) {
                s.main.post(() -> {
                    if (s.operation != operation) return;
                    s.busy = false;
                    s.progress = "";
                    s.noticeError = true;
                    if (s.planMutation && !(error instanceof AtlasApi.ApiException && ((AtlasApi.ApiException) error).outcomeUncertain)) s.planMutation=false;
                    if (error instanceof SaveFailure) {
                        s.pendingSave = ((SaveFailure) error).pending;
                        s.notice = tr(s, "Сервер обработал запрос, но поездку не удалось сохранить на телефоне. Повторите сохранение ниже; документ повторно не отправляется.",
                                "The server processed the request, but this phone could not save the trip. Retry saving below; your document will not be sent again.");
                    } else if (error instanceof AtlasApi.ApiException && ((AtlasApi.ApiException) error).outcomeUncertain && mutation) {
                        if (s.planMutation) {
                            s.uncertainPlan = true;
                            s.notice = tr(s, "Изменение плана могло сохраниться на сервере. Сначала обновите поездку, прежде чем повторять действие.",
                                    "The planning change may have been saved. Refresh the trip before trying again.");
                        } else {
                            s.uncertainImport = true;
                            s.notice = tr(s, "Не удалось подтвердить результат отправки. Сервер мог принять документ. Если это существующая поездка, сначала обновите её.",
                                    "The upload result could not be confirmed. The server may have received the document. Refresh an existing trip before trying again.");
                        }
                    } else if (mutation && error instanceof AtlasApi.ApiException && ((AtlasApi.ApiException) error).assistAvailable) {
                        s.assistOffer = true;
                        s.assistForDocument = s.lastImportDocument;
                        s.noticeError = false;
                        s.notice = tr(s, "Atlas не узнал формат этого документа. Поездка не изменена. Ниже можно распознать его с помощью ИИ.",
                                "Atlas does not know this document's format. No trip data changed. You can read it with AI below.");
                    } else {
                        s.notice = errorMessage(s, error);
                    }
                    notifyOwner(s);
                });
            }
        });
    }

    private static String errorMessage(State s, Exception error) {
        if ("pdf_too_large".equals(error.getMessage())) return tr(s, "PDF превышает 5 МБ. Выберите файл меньшего размера.", "This PDF is larger than 5 MB. Choose a smaller file.");
        if ("not_a_pdf".equals(error.getMessage())) return tr(s, "В выбранном файле нет корректного заголовка PDF. Выберите исходный PDF подтверждения.", "This file does not have a valid PDF header. Choose the original PDF confirmation.");
        if ("image_too_large".equals(error.getMessage()) && !(error instanceof AtlasApi.ApiException)) return tr(s, "Фото слишком большое даже после сжатия. Обрежьте его до области с бронированием.", "This photo is too large even after compression. Crop it to the booking.");
        if ("image_unreadable".equals(error.getMessage())) return tr(s, "Не удалось открыть изображение. Выберите другое фото или сделайте скриншот.", "This picture could not be opened. Choose another photo or take a screenshot.");
        if ("document_permission_expired".equals(error.getMessage()) || "document_unavailable".equals(error.getMessage())) return tr(s, "Доступ к файлу потерян. Выберите файл ещё раз.", "Access to this file was lost. Select the file again.");
        if (error instanceof AtlasApi.ApiException) {
            AtlasApi.ApiException e = (AtlasApi.ApiException) error;
            if (e.code != null && (e.code.startsWith("ocr_") || e.code.startsWith("image_") || e.code.startsWith("item_")
                    || "remove_uncertain".equals(e.code) || "assist_unavailable".equals(e.code))) return e.getMessage();
            if ("plan_date_invalid".equals(e.code)) {
                return tr(s, "Не удалось сохранить дату. Выберите корректный день в календаре.",
                        "The date could not be saved. Choose a valid day in the calendar.");
            }
            if (e.status == 401 || e.status == 403 || e.status == 404 || e.status == 410) {
                return tr(s, "Сервер не подтвердил доступ к поездке. Сохранённая копия оставлена на телефоне. Проверьте ключ доступа или повторите попытку позже.",
                        "The server could not confirm access to this trip. Your saved copy remains on this phone. Check the access key or try again later.");
            }
            if (e.status == 413) return tr(s, "Документ слишком большой. Выберите PDF до 5 МБ или сократите текст.", "This document is too large. Choose a PDF up to 5 MB or shorten the text.");
            if (e.status == 429) return tr(s, "Слишком много запросов. Подождите и повторите попытку.", "Too many requests. Wait a little before trying again.");
            if ("unreadable".equals(e.code) || "ambiguous".equals(e.code) || "import_unreadable".equals(e.code)
                    || "import_ambiguous".equals(e.code) || e.status == 422) {
                if ("ambiguous".equals(e.code) || "import_ambiguous".equals(e.code))
                    return tr(s, "Atlas прочитал документ, но не понял, какое бронирование он меняет. Поездка не изменена. Добавьте сначала исходное подтверждение этой брони, затем письмо об изменении.",
                            "Atlas read this document but could not tell which booking it changes. No trip data changed. Add the original confirmation of that booking first, then the change notice.");
                return tr(s, "Atlas не узнал это бронирование, поездка не изменена. Что помогает: вставьте письмо целиком — с кодом брони, датами и маршрутом; выберите PDF от авиакомпании или отеля; для фото — снимите весь документ ровно и при хорошем свете. Не получилось — нажмите «Сообщить о проблеме» в настройках.",
                        "Atlas did not recognise this booking and no trip data changed. What helps: paste the whole message, with the booking code, dates and route; choose the PDF from the airline or hotel; for a photo, capture the whole document straight and well lit. Still stuck? Use Report a problem in Settings.");
            }
            if (e.status == 400 || e.status == 415) return tr(s, "Проверьте документ или ключ доступа. Поддерживаются текст, PDF и фото.", "Check the document or access key. Text, PDFs and photos are supported.");
            if (e.status >= 500) return tr(s, "Сервер Atlas временно недоступен. Сохранённые поездки доступны на телефоне.", "Atlas is temporarily unavailable. Saved trips remain available on this phone.");
        }
        return tr(s, "Не удалось завершить операцию. Проверьте подключение и свободное место на телефоне. Сохранённые поездки не удалены.",
                "The operation could not be completed. Check your connection and available storage. Saved trips have not been deleted.");
    }

    private static Saved saveResponse(TripStore store, String label, AtlasApi.Result result) throws IOException {
        try {
            TripRecord record = store.save(label, result.session, result.trip);
            return new Saved(record, store.list(), result.understood, result.mobility);
        } catch (IOException error) {
            throw new SaveFailure(new PendingSave(label, result), error);
        }
    }

    private static void select(State s, String id) {
        s.selectedId = id;
        s.prefs.edit().putString("selected_trip", id).apply();
    }

    private static void applySaved(State s, Saved value) {
        s.trips = value.records;
        select(s, value.record.id);
        s.pendingSave = null;
        s.uncertainImport = false;
        s.lastMobility=null;
        s.uncertainPlan=false;
        s.planMutation=false;
        s.mobilityPlanKey=null;
        s.uncertainSession = null;
    }

    private void loadTrips() {
        TripStore store = state.store;
        work(tr("Открываем сохранённые поездки…", "Opening saved trips…"), false, store::list, (s, records) -> {
            s.trips = records;
            s.loaded = true;
            boolean found = false;
            for (TripRecord r : records) if (r.id.equals(s.selectedId)) found = true;
            if (!found && !records.isEmpty()) select(s, records.get(0).id);
            if (!found && records.isEmpty()) select(s, null);
            MainActivity owner = s.owner.get();
            if (owner != null) s.main.post(owner::quietRefresh);
        });
    }

    private static final long QUIET_INTERVAL = 5L * 60L * 1000L;

    @Override protected void onResume() {
        super.onResume();
        // The countdown on Today is worked out when the screen is drawn; draw it again after time away.
        if (state != null && state.loaded && !state.busy && state.welcomeCompleted && state.tab == TODAY && body != null) redraw();
        quietRefresh();
    }

    /** Brings the open trip up to date when Atlas comes to the front, so a second phone or the web sees
     *  the same trip without a manual refresh. Silent: no progress bar, and offline simply changes nothing. */
    private void quietRefresh() {
        final State s = state;
        if (s == null || !s.loaded || s.busy || s.quietRunning || !s.welcomeCompleted) return;
        if (s.pendingSave != null || s.uncertainPlan || s.uncertainImport) return;
        final TripRecord trip = current();
        if (trip == null) return;
        long now = android.os.SystemClock.elapsedRealtime();
        if (trip.id.equals(s.quietTrip) && now - s.quietAt < QUIET_INTERVAL) return;
        s.quietTrip = trip.id;
        s.quietAt = now;
        s.quietRunning = true;
        final long started = s.operation;
        final AtlasApi api = api();
        final TripStore store = s.store;
        s.quiet.execute(() -> {
            AtlasApi.Result fetched = null;
            try { fetched = api.getTrip(trip.session); } catch (Exception ignored) { /* offline or expired: keep the saved copy */ }
            final AtlasApi.Result result = fetched;
            s.main.post(() -> {
                s.quietRunning = false;
                if (result == null) s.quietAt = 0; // offline or refused: try again the next time Atlas is opened
                // Anything the person started meanwhile wins; its own response is newer than this one.
                if (result == null || s.busy || s.operation != started || s.pendingSave != null) return;
                if (result.trip.toString().equals(trip.trip.toString())) return;
                s.worker.execute(() -> {
                    try {
                        store.save(trip.label, result.session, result.trip);
                        final List<TripRecord> records = store.list();
                        s.main.post(() -> {
                            if (s.busy || s.operation != started) return;
                            s.trips = records;
                            syncReminders(s);
                            // Rebuilding the screen under someone typing a note or a checklist item would
                            // take the keyboard away; the fresh trip is shown on the next redraw instead.
                            MainActivity shown = s.owner.get();
                            boolean typing = shown != null && shown.getCurrentFocus() instanceof EditText;
                            if (s.tab != IMPORT && !typing) { s.keepScroll = true; notifyOwner(s); s.keepScroll = false; }
                        });
                    } catch (IOException ignored) { /* the saved copy stays as it was */ }
                });
            });
        });
    }

    private void refreshTrip() {
        TripRecord trip = current();
        if (trip == null || state.pendingSave != null) return;
        AtlasApi api = api();
        TripStore store = state.store;
        work(tr("Обновляем поездку…", "Refreshing trip…"), false,
                () -> saveResponse(store, trip.label, api.getTrip(trip.session)), (s, saved) -> {
                    applySaved(s, saved);
                    s.notice = tr(s, "Поездка обновлена и сохранена на телефоне.", "Trip refreshed and saved on this phone.");
                });
    }

    private void retrySave() {
        PendingSave pending = state.pendingSave;
        if (pending == null) return;
        TripStore store = state.store;
        work(tr("Сохраняем на телефон…", "Saving to this phone…"), false,
                () -> saveResponse(store, pending.label, pending.result), (s, saved) -> {
                    applySaved(s, saved);
                    s.importText = ""; s.pdfUri = null; s.pdfName = ""; s.pdfIsImage = false; s.assistOffer = false;
                    s.tab = TRIP;
                    s.notice = tr(s, "Поездка сохранена.", "Trip saved.");
                });
    }

    private void redraw() {
        if (state == null || isFinishing() || isDestroyed()) return;
        final int keepY = state.keepScroll && scroller != null ? scroller.getScrollY() : 0;
        scroller = null;
        navBar = null;
        root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BACKGROUND);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            int left, top, right, bottom;
            boolean keyboard = false;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                android.graphics.Insets ime = insets.getInsets(WindowInsets.Type.ime());
                left = bars.left; top = bars.top; right = bars.right; bottom = Math.max(bars.bottom, ime.bottom);
                keyboard = insets.isVisible(WindowInsets.Type.ime());
            } else {
                left = insets.getSystemWindowInsetLeft(); top = insets.getSystemWindowInsetTop();
                right = insets.getSystemWindowInsetRight(); bottom = insets.getSystemWindowInsetBottom();
            }
            view.setPadding(left, top, right, bottom);
            if (navBar != null) navBar.setVisibility(keyboard && state.tab == IMPORT ? View.GONE : View.VISIBLE);
            return insets;
        });
        setContentView(root);
        if (!state.welcomeCompleted) {
            renderWelcome();
            root.requestApplyInsets();
            return;
        }
        addHeader();
        if (state.busy) {
            ProgressBar progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
            progress.setIndeterminate(true);
            progress.setIndeterminateTintList(ColorStateList.valueOf(INK));
            root.addView(progress, new LinearLayout.LayoutParams(-1, dp(3)));
        }
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        body = new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL);
        body.setPadding(dp(22), dp(22), dp(22), dp(20));
        scroll.addView(body, new ScrollView.LayoutParams(-1,-2));
        root.addView(scroll, new LinearLayout.LayoutParams(-1,0,1));
        scroller = scroll;
        if (keepY > 0) scroll.post(() -> scroll.scrollTo(0, keepY));
        addNotice();
        if (state.tab == TODAY) renderToday();
        else if (state.tab == TRIP) renderTrip();
        else if (state.tab == IMPORT) renderImport();
        else if (state.tab == EXPLORE) renderExplore();
        else renderSettings();
        addNavigation();
        root.requestApplyInsets();
    }


    /** The first screen uses device locale by default and a previously saved manual choice. */
    private void renderWelcome() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        LinearLayout outer = vertical();
        outer.setGravity(Gravity.CENTER);
        outer.setPadding(dp(20), dp(24), dp(20), dp(24));
        LinearLayout panel = vertical();
        panel.setGravity(Gravity.CENTER_HORIZONTAL);
        int width = Math.max(dp(240), Math.min(dp(440),
                getResources().getDisplayMetrics().widthPixels - dp(40)));
        outer.addView(panel, new LinearLayout.LayoutParams(width, -2));

        LinearLayout emblem = vertical();
        emblem.setGravity(Gravity.CENTER);
        emblem.setBackground(shape(SURFACE, 28, LINE));
        ImageView image = new ImageView(this);
        image.setImageResource(R.drawable.atlas_foreground);
        image.setContentDescription(tr("Логотип Atlas", "Atlas logo"));
        emblem.addView(image, new LinearLayout.LayoutParams(dp(146), dp(146)));
        LinearLayout.LayoutParams emblemParams = new LinearLayout.LayoutParams(dp(170), dp(170));
        emblemParams.setMargins(0, 0, 0, dp(24));
        panel.addView(emblem, emblemParams);

        TextView brand = text("K O R S A K O V", 13, INK);
        brand.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        brand.setLetterSpacing(.13f);
        brand.setGravity(Gravity.CENTER);
        add(panel, brand, 0, 10);
        TextView atlas = serif("Atlas", 38);
        atlas.setTypeface(Typeface.create("serif", Typeface.ITALIC));
        atlas.setGravity(Gravity.CENTER);
        add(panel, atlas, 0, 22);

        TextView title = serif(tr("Добро пожаловать.", "Welcome aboard."), 31);
        title.setGravity(Gravity.CENTER);
        add(panel, title, 0, 16);
        TextView subtitle = text(
                tr("Билеты, отели и план поездки в одном месте. Сохранённую поездку можно открыть без интернета.",
                   "Flights, hotels and your itinerary in one place. Saved trips can be opened offline."),
                16, MUTED);
        subtitle.setGravity(Gravity.CENTER);
        add(panel, subtitle, 0, 32);

        TextView prompt = text(tr("Язык приложения", "App language"), 14, INK);
        prompt.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        prompt.setGravity(Gravity.CENTER);
        add(panel, prompt, 0, 14);
        LinearLayout languages = horizontal();
        Button russian = button("Русский", ru(), () -> changeWelcomeLanguage("ru"));
        Button english = button("English", !ru(), () -> changeWelcomeLanguage("en"));
        languages.addView(russian, new LinearLayout.LayoutParams(0, dp(52), 1));
        LinearLayout.LayoutParams englishParams = new LinearLayout.LayoutParams(0, dp(52), 1);
        englishParams.setMarginStart(dp(10));
        languages.addView(english, englishParams);
        add(panel, languages, 0, 14);

        TextView hint = text(
                tr("По умолчанию используется язык устройства. Его можно изменить здесь или позже в настройках.",
                   "Your device language is the default. You can change it here or later in Settings."),
                13, MUTED);
        hint.setGravity(Gravity.CENTER);
        add(panel, hint, 0, 28);

        add(panel, button(tr("Начать", "Get started"), true, this::completeWelcome), 0, 12);
        TextView footer = text(tr("Ваш Atlas. Ваши поездки.", "Your Atlas. Your journeys."), 12, MUTED);
        footer.setGravity(Gravity.CENTER);
        add(panel, footer, 4, 0);
        scroll.addView(outer, new ScrollView.LayoutParams(-1, -2));
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
    }

    private void changeWelcomeLanguage(String newLanguage) {
        if (!"ru".equals(newLanguage) && !"en".equals(newLanguage)) return;
        if (!state.prefs.edit().putString("language", newLanguage).commit()) {
            Toast.makeText(this, tr("Не удалось сохранить язык", "Could not save language"),
                    Toast.LENGTH_LONG).show();
            return;
        }
        state.language = newLanguage;
        redraw();
    }

    /** A fictional ticket for a week from today, so import, countdown and reminders can be tried at once. */
    private void pasteSample() {
        if (state.busy || !state.importText.trim().isEmpty() || !canChange()) return;
        // A made-up flight must not land in a real trip, where it would also schedule real reminders.
        if (current()!=null) {
            select(state,null);
            if (state.newTripLabel.trim().isEmpty()) state.newTripLabel=tr("Пример билета","Sample ticket");
        }
        Calendar when=Calendar.getInstance();
        when.add(Calendar.DAY_OF_MONTH,7);
        state.importText=TripActions.sampleConfirmation(ru(),when.get(Calendar.DAY_OF_MONTH),when.get(Calendar.MONTH)+1,when.get(Calendar.YEAR));
        state.assistOffer=false;
        notice(tr("Это вымышленный билет: рейс, имя и код брони придуманы. Он попадёт в отдельную учебную поездку. Нажмите «Импортировать текст».",
                "This is a fictional ticket: the flight, name and booking code are made up. It goes into a separate practice trip. Tap Import text."),false);
    }

    private String appVersion() {
        try {
            String version=getPackageManager().getPackageInfo(getPackageName(),0).versionName;
            return version==null?"":version.replace("-debug","");
        } catch (Exception error) { return ""; }
    }

    /** Shown once after an update, so a tester knows what changed and what to try. */
    private void showWhatsNew() {
        String version=appVersion();
        if (version.isEmpty() || !state.welcomeCompleted || version.equals(state.prefs.getString("seen_version",""))) return;
        state.prefs.edit().putString("seen_version",version).apply();
        new AlertDialog.Builder(this).setTitle(tr("Что нового в Atlas ","What's new in Atlas ")+version)
                .setMessage(tr(
                        "• Фото и сканы: «Импорт» → выбрать файл или сфотографировать билет.\n"
                        +"• Напоминания о вылете, заезде и трансфере: «Настройки» → включить.\n"
                        +"• В «Деталях» брони: карта, маршрут, календарь и статус рейса — теперь прямо в Atlas, если на сервере подключён сервис данных о рейсах.\n"
                        +"• Обратный отсчёт до вылета и местное время в пункте назначения на экране «Сегодня».\n"
                        +"• Список дел «Перед поездкой» и личные заметки в конце экрана «Поездка».\n"
                        +"• Напоминание в день выезда из отеля.\n"
                        +"• Тёмное оформление: «Настройки» → «Оформление».\n"
                        +"• Готовые наборы для списка дел: пляж, зима, командировка, с ребёнком.\n"
                        +"• Краткая сводка поездки: сколько рейсов, отелей и ночей.\n"
                        +"• Когда поездка завершена, «Сегодня» предлагает открыть следующую.\n"
                        +"• Ошибочную запись можно убрать: «Детали» → «Убрать из поездки».\n"
                        +"• «Настройки» → «Что умеет сервер сейчас»: включены ли фото, ИИ и статус рейса.\n"
                        +"• «Вся поездка — в календарь» одним файлом и выбор времени напоминания о вылете.\n"
                        +"• Нет документа — «Добавить вручную»; для пробы — «Вставить пример билета».\n"
                        +"• Поездку можно открыть на втором телефоне, переименовать и отправить текстом.\n\n"
                        +"Нашли ошибку? «Настройки» → «Сообщить о проблеме».",
                        "• Photos and scans: Import → choose a file or take a photo of a ticket.\n"
                        +"• Reminders for flights, check-ins and transfers: Settings → turn on.\n"
                        +"• In a booking's Details: map, directions, calendar and flight status — now inside Atlas when the server has a flight data service connected.\n"
                        +"• A countdown to departure and the local time at your destination on Today.\n"
                        +"• A “Before you go” checklist and private notes at the end of the Trip screen.\n"
                        +"• A reminder on the day of hotel check-out.\n"
                        +"• Dark appearance: Settings → Appearance.\n"
                        +"• Ready-made checklist sets: beach, winter, business, with a child.\n"
                        +"• A short trip overview: how many flights, hotels and nights.\n"
                        +"• When a trip is over, Today offers to open the next one.\n"
                        +"• A wrong entry can be removed: Details → Remove from trip.\n"
                        +"• Settings → What the server can do now: whether photos, AI and flight status are on.\n"
                        +"• Whole trip to calendar as one file, and a choice of when the flight reminder comes.\n"
                        +"• No document? Add manually; to try it out, Paste a sample ticket.\n"
                        +"• Open a trip on a second phone, rename it, or share it as text.\n\n"
                        +"Found a problem? Settings → Report a problem."))
                .setPositiveButton(tr("Понятно","Got it"),null).show();
    }

    private void completeWelcome() {
        if (state == null || state.welcomeCompleted) return;
        if (!state.prefs.edit().putString("language", state.language)
                .putString("seen_version", appVersion())
                .putBoolean("welcome_completed", true).commit()) {
            Toast.makeText(this, tr("Не удалось сохранить настройки", "Could not save preferences"),
                    Toast.LENGTH_LONG).show();
            return;
        }
        state.welcomeCompleted = true;
        state.tab = TODAY;
        redraw();
        if (!state.busy && state.queuedIncoming != null) {
            Incoming incoming = state.queuedIncoming;
            state.queuedIncoming = null;
            offerIncoming(incoming);
        }
    }

    private void addHeader() {
        LinearLayout header = vertical();
        header.setPadding(dp(22),dp(18),dp(22),dp(13));
        LinearLayout brand = horizontal();
        TextView word = text("K O R S A K O V", 13, INK);
        word.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        brand.addView(word);
        TextView atlas = text(" Atlas",24,INK);
        atlas.setTypeface(Typeface.create("serif",Typeface.ITALIC));
        brand.addView(atlas);
        header.addView(brand);
        // The selected trip matters on Today/Trip/Import, but not Settings.
        // "New trip" already lives in the chooser: no roaming duplicate '+' button.
        if (state.loaded && state.tab != SETTINGS) {
            LinearLayout selector = horizontal();
            selector.setPadding(0,dp(12),0,0);
            TripRecord trip = current();
            Button choose = button((trip == null ? tr("Новая поездка", "New trip") : trip.label) + "  ▾", false, this::showTripChooser);
            choose.setTextSize(14);
            choose.setMaxLines(1);
            choose.setEllipsize(android.text.TextUtils.TruncateAt.END);
            selector.addView(choose,new LinearLayout.LayoutParams(-1,dp(48)));
            header.addView(selector);
        }
        root.addView(header,new LinearLayout.LayoutParams(-1,-2));
        View line = new View(this); line.setBackgroundColor(LINE);
        root.addView(line,new LinearLayout.LayoutParams(-1,dp(1)));
    }

    private void addNotice() {
        if (state.busy) {
            TextView progress = text(state.progress,14,MUTED);
            add(body,progress,0,16);
        } else if (!state.notice.isEmpty()) {
            LinearLayout banner = card();
            banner.addView(text(state.notice,14,state.noticeError ? ERROR : INK));
            add(body,banner,0,18);
        }
        if (state.pendingSave != null) add(body,button(tr("Повторить сохранение", "Retry saving"),true,this::retrySave),0,18);
        if (!state.loaded && !state.busy) add(body,button(tr("Повторить открытие поездок", "Retry opening trips"),false,this::loadTrips),0,18);
    }

    private void renderToday() {
        TripRecord record = current();
        if (record == null) {
            eyebrow(tr("ВАШ ATLAS", "YOUR ATLAS"));
            heading(tr("Поездка начинается\nс одного билета.", "Your next trip,\nin one place."));
            paragraph(tr("Добавьте подтверждение рейса или отеля. Бронирования и план поездки будут собраны здесь и сохранены на телефоне.",
                    "Add a flight or hotel confirmation. Keep bookings and your itinerary together, saved on this phone."));
            add(body,button(tr("Добавить бронирование", "Add a booking"),true,() -> showTab(IMPORT)),16,14);
            add(body,button(tr("Посмотреть на примере", "Try a sample trip"),false,this::openSampleTrip),0,14);
            add(body,button(tr("Открыть сохранённую поездку", "Open a saved trip"),false,this::showTripChooser),0,16);
            paragraph(tr("Для импорта и обновления нужен интернет. Сохранённую поездку можно читать без подключения.",
                    "Importing and refreshing need an internet connection. Saved trips can be read offline."));
            return;
        }
        JSONObject trip = record.trip;
        eyebrow(tr("СЕГОДНЯ", "TODAY"));
        String route = TripPresentation.route(trip);
        heading(route.isEmpty() ? record.label : route);
        if (!str(trip,"dates").isEmpty()) paragraph(str(trip,"dates"));
        if (TripActions.finished(trip, System.currentTimeMillis(), TimeZone.getDefault())) {
            add(body,text(tr("Эта поездка завершена.","This trip is over."),17,INK),0,6);
            TripRecord ahead=null; long nearest=Long.MAX_VALUE;
            for (TripRecord other:state.trips) {
                if (other.id.equals(record.id)) continue;
                if (TripActions.finished(other.trip, System.currentTimeMillis(), TimeZone.getDefault())) continue;
                long last=TripActions.lastMoment(other.trip, TimeZone.getDefault());
                // A trip with dated bookings comes first; one that is only a plan is offered when nothing else is.
                if (last<0) { if (ahead==null) ahead=other; continue; }
                if (last<nearest) { nearest=last; ahead=other; }
            }
            if (ahead!=null) {
                final String next=ahead.id;
                add(body,button(tr("Открыть следующую: ","Open the next one: ")+ahead.label,true,()->{
                    if (!canChange()) return;
                    select(state,next);state.notice="";state.lastMobility=null;state.mobilityPlanKey=null;redraw();
                }),0,12);
            } else {
                add(body,button(tr("Начать новую поездку","Start a new trip"),false,this::newTrip),0,12);
            }
        }
        String countdown = TripActions.countdown(trip, System.currentTimeMillis(), ru());
        if (!countdown.isEmpty()) {
            add(body,text(countdown,17,INK),0,4);
            add(body,text(tr("По сохранённой брони; изменения рейса Atlas не отслеживает.","From the saved booking; Atlas does not track flight changes."),12,MUTED),0,12);
        }
        final JSONObject live = TripActions.liveFlight(trip, System.currentTimeMillis());
        if (live != null) {
            final String liveKey = str(live,"key"), liveQuery = TripActions.flightStatusQuery(live, ru());
            add(body,button(tr("Статус рейса ","Flight status ")+str(live.optJSONObject("detail"),"flight_number"),false,
                    ()->checkFlightStatus(liveKey,liveQuery)),0,12);
        }
        String clock = TripActions.destinationClock(trip, System.currentTimeMillis(), TimeZone.getDefault(), ru());
        if (!clock.isEmpty()) add(body,text(clock,14,MUTED),0,12);
        cacheNote(record);
        JSONObject next = trip.optJSONObject("next_item");
        if (next != null) {
            LinearLayout card = card();
            add(card,text(tr("Далее по плану", "Next on your plan"),13,MUTED),0,8);
            String key = str(next,"key");
            TripPresentation.Booking found = null;
            for (TripPresentation.Booking booking : TripPresentation.bookings(trip,ru())) if (!key.isEmpty() && key.equals(booking.key)) found=booking;
            String nextTitle = found != null ? found.title : str(next,"place");
            if (nextTitle.isEmpty()) nextTitle = TripPresentation.kind(str(next,"kind"),ru());
            add(card,serif(nextTitle,24),0,8);
            JSONObject starts = next.optJSONObject("starts");
            String timing = TripPresentation.join(" · ",str(starts,"local").replace('T',' '),str(starts,"timezone"));
            if (!timing.isEmpty()) add(card,text(timing,15,INK),0,4);
            JSONArray issues = arr(next,"issues");
            for (int i=0;i<issues.length();i++) if (issues.opt(i) instanceof String) add(card,text(issues.optString(i),14,MUTED),4,0);
            TripPresentation.Booking captured=found;
            if (captured != null) add(card,button(tr("Посмотреть детали", "View details"),false,() -> showBooking(captured)),12,0);
            add(body,card,20,18);
        } else {
            LinearLayout summary=card();
            add(summary,serif(tr("Ваша поездка под рукой", "Your trip at hand"),24),0,8);
            int count=arr(trip,"bookings").length();
            add(summary,text(tr("Бронирований: ","Bookings: ")+count,16,INK),0,8);
            add(summary,button(tr("Открыть поездку", "Open trip"),false,() -> showTab(TRIP)),8,0);
            add(body,summary,20,18);
        }
        renderAttention(trip);
        add(body,button(tr("Маршрут и свободное время", "Journey and free time"),false,() -> openExplore(true)),8,8);
        JSONArray nextSteps=arr(trip,"next");
        if (nextSteps.length()>0) {
            section(tr("Что дальше", "Next steps"));
            for (int i=0;i<nextSteps.length();i++) {
                JSONObject step=nextSteps.optJSONObject(i);
                if (step == null || str(step,"label").isEmpty()) continue;
                LinearLayout c=card();
                add(c,text(str(step,"label"),16,INK),0,4);
                if (!str(step,"hint").isEmpty()) c.addView(text(str(step,"hint"),14,MUTED));
                add(body,c,0,10);
            }
        }
    }

    private void cacheNote(TripRecord record) {
        String saved=DateFormat.getDateTimeInstance(DateFormat.MEDIUM,DateFormat.SHORT,
                ru() ? new Locale("ru") : Locale.ENGLISH).format(new Date(record.updatedAt));
        paragraph(tr("Сохранено на устройстве · ", "Saved on device · ")+saved);
        add(body,button(tr("Обновить", "Refresh"),false,this::refreshTrip),0,8);
    }

    private void renderAttention(JSONObject trip) {
        JSONArray attention=arr(trip,"attention");
        if (attention.length()==0) return;
        section(tr("Требует внимания", "Needs attention"));
        for (int i=0;i<attention.length();i++) {
            JSONObject issue=attention.optJSONObject(i);
            if (issue==null) continue;
            LinearLayout c=card();
            String title=str(issue,"headline");
            if (!title.isEmpty()) add(c,text(title,17,INK),0,8);
            JSONArray lines=arr(issue,"lines");
            for (int j=0;j<lines.length();j++) if (lines.opt(j) instanceof String) add(c,text(lines.optString(j),15,MUTED),0,6);
            for (String key:new String[]{"status","plan"}) if (!str(issue,key).isEmpty()) add(c,text(str(issue,key),14,MUTED),4,0);
            add(body,c,0,12);
        }
    }

    private void renderTrip() {
        eyebrow(tr("ПОЕЗДКА", "TRIP"));
        TripRecord record=current();
        if (record==null) {
            heading(tr("Все детали —\nв одном месте.", "Every detail.\nOne place."));
            paragraph(tr("Добавьте первое бронирование, чтобы начать поездку.", "Add the first booking to start your trip."));
            add(body,button(tr("Добавить бронирование", "Add a booking"),true,() -> showTab(IMPORT)),16,0);
            return;
        }
        heading(record.label);
        String overview=TripActions.overview(record.trip,ru());
        if (!overview.isEmpty()) add(body,text(overview,15,MUTED),0,10);
        cacheNote(record);
        // Route and free time already live under the Explore tab; avoid duplicate actions.
        List<TripPresentation.Booking> bookings=TripPresentation.bookings(record.trip,ru());
        section(arr(record.trip,"bookings").length()==0
                ? tr("План поездки", "Trip plan")
                : tr("Бронирования и планы", "Bookings and plans"));
        if (bookings.isEmpty()) paragraph(tr("В этой поездке пока нет бронирований.", "No bookings in this trip yet."));
        for (TripPresentation.Booking booking:bookings) {
            LinearLayout c=card();
            add(c,text(TripPresentation.kind(booking.kind,ru()).toUpperCase(ru()?new Locale("ru"):Locale.ENGLISH),12,MUTED),0,8);
            add(c,serif(booking.title,23),0,6);
            if (!booking.when.isEmpty()) add(c,text(booking.when,15,INK),0,6);
            add(c,text(booking.status,13,MUTED),0,10);
            add(c,button(tr("Детали", "Details"),false,() -> showBooking(booking)),0,0);
            if (booking.plan && !booking.key.isEmpty()) addPlanActions(c, record, booking.key);
            add(body,c,0,14);
        }
        add(body,button(tr("Добавить бронирование", "Add a booking"),true,() -> showTab(IMPORT)),8,10);
        if (!bookings.isEmpty()) add(body,button(tr("Поделиться поездкой", "Share trip"),false,() -> shareTrip(record)),0,6);
        if (!bookings.isEmpty()) paragraph(tr("Отправляется короткий текст: названия и даты, без номеров брони и имён.","Sends a short text: titles and dates, without booking references or names."));
        if (!TripActions.calendar(record.trip,ru(),0).isEmpty()) {
            add(body,button(tr("Вся поездка — в календарь","Whole trip to calendar"),false,() -> exportCalendar(record)),0,6);
            paragraph(tr("Atlas создаёт файл календаря (.ics) с названиями, временем и местами и передаёт его приложению, которое вы выберете. Номеров брони и имён в нём нет.","Atlas makes a calendar file (.ics) with titles, times and places and hands it to the app you choose. It holds no booking references or names."));
        }
        JSONArray days=arr(record.trip,"days");
        if (days.length()>0) section(tr("План по дням", "Day by day"));
        for (int i=0;i<days.length();i++) {
            JSONObject day=days.optJSONObject(i);
            if (day==null) continue;
            String label=str(day,"label");
            add(body,text(label.isEmpty()?str(day,"date"):label,17,INK),8,10);
            JSONArray itinerary=arr(day,"itinerary");
            for (int j=0;j<itinerary.length();j++) {
                JSONObject entry=itinerary.optJSONObject(j);
                if (entry==null) continue;
                LinearLayout c=card();
                if (!str(entry,"time").isEmpty()) add(c,text(str(entry,"time"),14,MUTED),0,5);
                add(c,text(str(entry,"label"),17,INK),0,4);
                if (!str(entry,"detail").isEmpty()) add(c,text(str(entry,"detail"),14,MUTED),0,4);
                if (entry.optBoolean("assumed",false)) c.addView(text(tr("Предположение в плане", "Assumption in the plan"),12,MUTED));
                add(body,c,0,10);
            }
        }
        renderChecklist(record);
        renderNotes(record);
    }

    private static final int MAX_NOTES=2000;

    /** Free-form notes for one trip. They stay in a private file on this phone and are never sent to Atlas. */
    private void renderNotes(TripRecord record) {
        final SharedPreferences notes=getSharedPreferences("atlas_notes",MODE_PRIVATE);
        final String id=record.id;
        section(tr("Заметки","Notes"));
        final EditText note=field(tr("Например: адрес встречи, что взять с собой, кому позвонить","For example: meeting address, what to bring, who to call"),true);
        note.setFilters(new InputFilter[]{new InputFilter.LengthFilter(MAX_NOTES)});
        note.setMinLines(3);
        note.setText(notes.getString(id,""));
        watch(note,value->{
            if (value.trim().isEmpty()) notes.edit().remove(id).apply();
            else notes.edit().putString(id,value).apply();
        });
        add(body,note,0,8);
        paragraph(tr("Заметки сохраняются сразу и хранятся только на этом телефоне, без шифрования — не записывайте сюда пароли и коды. В текст «Поделиться» они не попадают.","Notes are saved as you type and kept on this phone only, unencrypted — do not write passwords or codes here. They are not included when you share the trip."));
    }

    private SharedPreferences checklists() { return getSharedPreferences("atlas_checklists",MODE_PRIVATE); }

    private void saveChecklist(TripRecord record,Checklist list) {
        checklists().edit().putString(record.id,list.serialise()).apply();
    }

    /** The traveller's own to-do list. Kept on this phone only; nothing here is sent to Atlas. */
    private void renderChecklist(TripRecord record) {
        Checklist stored=Checklist.parse(checklists().getString(record.id,null));
        final Checklist list=stored!=null?stored:Checklist.starter(ru());
        section(tr("Перед поездкой","Before you go"));
        final TextView left=text("",14,MUTED);
        final Runnable count=()->left.setText(list.items().isEmpty()?tr("Список пуст. Добавьте свои пункты ниже.","The list is empty. Add your own items below."):
                list.remaining()==0?tr("Всё готово.","All done."):tr("Осталось: ","Left: ")+list.remaining());
        count.run();
        add(body,left,0,10);
        LinearLayout box=card();
        for (int i=0;i<list.items().size();i++) {
            final int index=i;
            Checklist.Item item=list.items().get(i);
            LinearLayout row=horizontal();
            CheckBox tick=new CheckBox(this);
            tick.setText(item.text);tick.setTextSize(16);tick.setTextColor(INK);
            tick.setButtonTintList(ColorStateList.valueOf(INK));
            tick.setMinHeight(dp(48));tick.setMinimumHeight(dp(48));
            tick.setChecked(item.done);
            tick.setEnabled(!state.busy);
            tick.setOnCheckedChangeListener((view,checked)->{list.set(index,checked);saveChecklist(record,list);count.run();});
            row.addView(tick,new LinearLayout.LayoutParams(0,-2,1));
            Button drop=button("✕",false,()->{list.remove(index);saveChecklist(record,list);state.keepScroll=true;redraw();state.keepScroll=false;});
            drop.setContentDescription(tr("Убрать пункт: ","Remove item: ")+item.text);
            row.addView(drop,new LinearLayout.LayoutParams(dp(48),dp(48)));
            box.addView(row);
        }
        final EditText extra=field(tr("Свой пункт, например «Купить сим-карту»","Your own item, e.g. “Buy a SIM card”"),false);
        extra.setFilters(new InputFilter[]{new InputFilter.LengthFilter(Checklist.MAX_TEXT)});
        add(box,extra,list.items().isEmpty()?0:10,8);
        add(box,button(tr("Добавить пункт","Add item"),false,()->{
            if (!list.add(extra.getText().toString())) {
                extra.setError(list.items().size()>=Checklist.MAX_ITEMS?tr("Список заполнен","The list is full"):tr("Напишите новый пункт","Write a new item"));
                return;
            }
            saveChecklist(record,list);state.keepScroll=true;redraw();state.keepScroll=false;
        }),0,0);
        add(body,box,0,8);
        add(body,text(tr("Добавить готовый набор:","Add a ready-made set:"),13,MUTED),4,6);
        String[] sets=Checklist.sets(ru());
        for (int row=0;row<sets.length;row+=2) {
            LinearLayout pair=horizontal();
            for (int i=row;i<Math.min(row+2,sets.length);i++) {
                final int index=i;
                Button more=button(sets[i],false,()->{
                    int added=list.addSet(index,ru());
                    if (added==0) { Toast.makeText(this,tr("Этот набор уже в списке или список заполнен.","This set is already listed or the list is full."),Toast.LENGTH_SHORT).show(); return; }
                    saveChecklist(record,list);state.keepScroll=true;redraw();state.keepScroll=false;
                });
                LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(48),1);
                if (i>row) lp.setMarginStart(dp(8));
                pair.addView(more,lp);
            }
            add(body,pair,0,8);
        }
        paragraph(tr("Список хранится только на этом телефоне.","The list is kept on this phone only."));
    }

    private void openExplore(boolean map) {
        state.exploreMap=map;
        showTab(EXPLORE);
    }

    /** Discover shows server-sourced free windows only; the map is an honest route sketch. */
    private void renderExplore() {
        eyebrow(tr("МАРШРУТ И ОТКРЫТИЯ", "JOURNEY & DISCOVER"));
        heading(tr("Исследуйте поездку.", "Explore your journey."));
        TripRecord record=current();
        if (record==null) {
            paragraph(tr("Добавьте билет или подтверждение отеля, чтобы построить обзор маршрута.",
                    "Add a flight or hotel confirmation to build your journey overview."));
            add(body,button(tr("Добавить бронирование", "Add a booking"),true,()->showTab(IMPORT)),8,0);
            return;
        }
        cacheNote(record);
        LinearLayout choices=horizontal();
        choices.addView(button(tr("Маршрут","Route"),state.exploreMap,()->openExplore(true)),new LinearLayout.LayoutParams(0,dp(52),1));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,dp(52),1);p.setMarginStart(dp(8));
        choices.addView(button(tr("Свободное время","Free time"),!state.exploreMap,()->openExplore(false)),p);
        add(body,choices,4,18);
        if (state.exploreMap) renderRouteOverview(record);
        else renderDiscover(record);
    }

    private void renderRouteOverview(TripRecord record) {
        List<String> locations=TripExplore.route(record.trip);
        section(tr("По маршруту", "Along the journey"));
        if (locations.isEmpty()) {
            paragraph(tr("Пока нет подтверждённой последовательности мест. Atlas не будет придумывать маршрут.",
                    "No proven sequence of places yet. Atlas will not invent a route."));
        } else {
            add(body,new JourneySketchView(this,locations,INK,BACKGROUND,MUTED,SURFACE),0,10);
            paragraph(tr("Схема поездки, не географическая карта. Масштаб, расстояния и время движения не рассчитаны.",
                    "Schematic route, not a geographic map. Distances, scale and travel times are not calculated."));
            for(int i=0;i<locations.size();i++) {
                LinearLayout c=card();
                add(c,text((i+1)+"  "+locations.get(i),17,INK),0,2);
                add(body,c,0,8);
            }
        }
        List<String> addresses=TripExplore.addressQueries(record.trip);
        if(!addresses.isEmpty()) {
            section(tr("Адреса из бронирований", "Addresses from bookings"));
            paragraph(tr("При открытии адреса он будет передан установленному картографическому приложению.",
                    "Opening an address shares it with the map app you choose."));
            for(String address: addresses) {
                LinearLayout c=card();
                add(c,text(address,15,INK),0,8);
                add(c,button(tr("Открыть в картах", "Open in maps"),false,()->openAddressMap(address)),0,0);
                add(body,c,0,10);
            }
        }
    }

    private void openAddressMap(String address) {
        if (state.busy || address==null || address.trim().isEmpty()) return;
        Uri uri=Uri.parse("geo:0,0?q="+Uri.encode(address.trim()));
        Intent intent=new Intent(Intent.ACTION_VIEW,uri);
        try { startActivity(intent); }
        catch(ActivityNotFoundException error) {
            notice(tr("На телефоне нет приложения карт.","No map application is installed."),true);
        }
    }

    private void renderDiscover(TripRecord record) {
        section(tr("Что подходит по времени", "Things that fit your time"));
        TripExplore.FreeWindow window=TripExplore.window(record.trip);
        if(window==null) {
            paragraph(tr("Для предложений нужны два надёжно определённых события и промежуток между ними.",
                    "Atlas needs two reliably timed events and the window between them before suggesting anything."));
            return;
        }
        if(window.held) {
            paragraph(tr("Из-за изменения поездки расчёт свободного времени приостановлен. Обновите бронирования и поездку.",
                    "A trip change has put your free time on hold. Update your bookings and refresh your trip."));
            return;
        }
        if(!window.headline.isEmpty()) paragraph(window.headline);
        if(!window.start.isEmpty() || !window.end.isEmpty())
            add(body,text(window.day+"  "+window.start+" – "+window.end,17,INK),0,14);
        if(window.suggestions.isEmpty()) {
            paragraph(tr("Подходящие варианты пока не найдены.", "Nothing that fits has been found yet."));
            return;
        }
        paragraph(tr("Предложения рассчитаны по данным Atlas и могут быть демонстрационными. Это не подтверждение доступности или бронирование. Проверьте актуальные часы перед посещением.",
                "These are Atlas planning suggestions and may be demo data. They are not live availability or a booking. Check current opening hours before visiting."));
        for(TripExplore.Suggestion suggestion:window.suggestions) {
            LinearLayout c=card();
            if(!suggestion.category.isEmpty())add(c,text(suggestion.category,12,MUTED),0,8);
            add(c,serif(suggestion.name,23),0,8);
            String visit=TripPresentation.join(" – ",suggestion.from,suggestion.to);
            if(!visit.isEmpty())add(c,text(tr("Время: ","Visit: ")+visit,15,INK),0,6);
            if(!suggestion.walkThere.isEmpty()||!suggestion.walkOn.isEmpty())
                add(c,text(tr("Пешком, оценка (мин): ","Walking estimate (min): ")+
                        TripPresentation.join(" / ",suggestion.walkThere,suggestion.walkOn),13,MUTED),0,6);
            add(body,c,0,12);
        }
    }

    private JSONObject statedPlan(TripRecord record, String planKey) {
        JSONArray items=arr(record.trip,"items");
        for(int i=0;i<items.length();i++){
            JSONObject item=items.optJSONObject(i);
            if(item!=null && "plan".equals(str(item,"kind")) && planKey.equals(str(item,"key")))return item;
        }
        return null;
    }

    /** Planning facts are guest statements, never a booking or supplier confirmation. */
    private void addPlanActions(LinearLayout box, TripRecord record, String key) {
        JSONObject item=statedPlan(record,key);
        if(item==null)return;
        JSONObject detail=item.optJSONObject("detail");
        JSONObject planning=detail==null?null:detail.optJSONObject("planning");
        JSONArray needs=planning==null?null:planning.optJSONArray("needs");
        if(detail==null)return;
        boolean hasDate=!str(detail,"date_text").isEmpty();
        add(box,button(hasDate ? tr("Изменить дату", "Change date")
                : tr("Выбрать дату", "Choose date"),false,()->pickPlanDate(key)),8,4);
        if(needs==null||needs.length()==0)return;
        java.util.HashSet<String> seen=new java.util.HashSet<>();
        for(int i=0;i<needs.length();i++){
            JSONObject need=needs.optJSONObject(i);
            String code=str(need,"code");
            if(code.isEmpty()||!seen.add(code))continue;
            switch(code) {
                case "date_unknown":
                    // Date selection is always available above, including later edits.
                    break;
                case "place_role_unknown":
                    add(box,button(tr("Это место события или ночлега?", "Event or place to stay?"),false,()->planRole(key)),4,0);break;
                case "overnight_stay_unknown":
                    add(box,button(tr("Планируется ночлег?", "Will you stay overnight?"),false,()->planStay(key)),4,0);break;
                case "arrival_origin_unknown": case "arrival_origin_unresolved":
                    add(box,button(tr("Уточнить место отправления", "Set your starting point"),false,()->planInput(key,PlanAction.ORIGIN)),4,0);break;
                case "arrival_time_unknown":
                    add(box,button(tr("Уточнить время прибытия", "Set arrival time"),false,()->planInput(key,PlanAction.ARRIVAL_TIME)),4,0);break;
                case "arrival_transport_unconfirmed":
                    add(box,button(tr("Оценить автомобильный маршрут", "Estimate road route"),false,()->confirmRoute(key)),4,0);
                    add(box,button(tr("Сравнить варианты транспорта", "Compare transport modes"),false,()->updatePlan(key,PlanAction.MOBILITY,null)),4,0);
                    break;
                case "accommodation_unconfirmed":
                    add(box,button(tr("Добавить подтверждение отеля", "Import hotel confirmation"),false,()->showTab(IMPORT)),4,0);break;
                default: break;
            }
        }
        if(key.equals(state.mobilityPlanKey) && state.lastMobility!=null) renderMobility(box,state.lastMobility);
        JSONObject route=detail.optJSONObject("route_plan");
        if(route!=null) {
            add(box,text(tr("Оценка маршрута — не заказ транспорта", "Route estimate — not a transport booking"),12,MUTED),12,7);
            for(String field:new String[]{"leave_by_local","drive_minutes","distance_km","buffer_minutes","timezone"}){
                Object v=route.opt(field);
                if(v instanceof String||v instanceof Number) add(box,text(field.replace('_',' ')+": "+v,13,INK),0,5);
            }
        }
    }

    private void renderMobility(LinearLayout box, JSONObject comparison) {
        JSONArray modes=comparison.optJSONArray("modes");
        if(modes==null||modes.length()==0){add(box,text(tr("Варианты пока не получены.","No modes returned."),13,MUTED),10,0);return;}
        add(box,text(tr("Статус провайдера ≠ подтверждённая бронь", "Provider status ≠ confirmed booking"),13,MUTED),12,7);
        for(int i=0;i<modes.length();i++){
            JSONObject mode=modes.optJSONObject(i);if(mode==null)continue;
            String desc=str(mode,"mode").replace('_',' ')+": "+str(mode,"status");
            String reason=str(mode,"reason");
            if(!reason.isEmpty())desc+=" ("+reason+")";
            add(box,text(desc,13,INK),0,7);
        }
    }

    private void planRole(String key) {
        if(!canChange())return;
        String[] titles={tr("Место события","Event venue"),tr("Место ночлега","Accommodation"),tr("И то и другое","Both")};
        String[] values={"venue","stay","both"};
        new AlertDialog.Builder(this).setTitle(tr("Как используется это место?", "How will you use this place?"))
                .setItems(titles,(d,idx)->updatePlan(key,PlanAction.ROLE,values[idx]))
                .setNegativeButton(tr("Отмена","Cancel"),null).show();
    }

    private void planStay(String key) {
        if(!canChange())return;
        new AlertDialog.Builder(this).setTitle(tr("Нужен ночлег?","Do you need an overnight stay?"))
                .setPositiveButton(tr("Да","Yes"),(d,w)->updatePlan(key,PlanAction.STAY_INTENT,true))
                .setNeutralButton(tr("Нет","No"),(d,w)->updatePlan(key,PlanAction.STAY_INTENT,false))
                .setNegativeButton(tr("Отмена","Cancel"),null).show();
    }

    /** A calendar replaces error-prone YYYY-MM-DD text entry. */
    private void pickPlanDate(String key) {
        if(!canChange())return;
        Calendar selected=Calendar.getInstance();
        TripRecord record=current();
        JSONObject item=record==null?null:statedPlan(record,key);
        JSONObject detail=item==null?null:item.optJSONObject("detail");
        JSONObject resolved=detail==null?null:detail.optJSONObject("resolved_date");
        String existing=str(resolved,"start_date");
        if(existing.matches("\\d{4}-\\d{2}-\\d{2}")) {
            try {
                selected.setLenient(false);
                selected.set(Integer.parseInt(existing.substring(0,4)),
                        Integer.parseInt(existing.substring(5,7))-1,
                        Integer.parseInt(existing.substring(8,10)));
                selected.getTimeInMillis();
            } catch(IllegalArgumentException invalid) {
                selected=Calendar.getInstance();
            }
        }
        DatePickerDialog dialog=new DatePickerDialog(this,(picker,year,month,day)->{
            String iso=String.format(Locale.ROOT,"%04d-%02d-%02d",year,month+1,day);
            updatePlan(key,PlanAction.DATE,iso);
        },selected.get(Calendar.YEAR),selected.get(Calendar.MONTH),selected.get(Calendar.DAY_OF_MONTH));
        dialog.setTitle(tr("Дата поездки","Trip date"));
        dialog.show();
    }

    private void planInput(String key, PlanAction action) {
        if(!canChange())return;
        if(action!=PlanAction.ORIGIN && action!=PlanAction.ARRIVAL_TIME)return;
        String title=action==PlanAction.ORIGIN?tr("Откуда вы отправляетесь?","Where are you coming from?"):
                tr("Время, к которому нужно прибыть","Arrival deadline");
        String hint=action==PlanAction.ORIGIN?tr("Город или адрес","City or address"):"18:30";
        EditText entry=field(hint,false);
        entry.setFilters(new InputFilter[]{new InputFilter.LengthFilter(120)});
        LinearLayout wrap=vertical();wrap.setPadding(dp(20),dp(10),dp(20),0);add(wrap,entry,8,8);
        new AlertDialog.Builder(this).setTitle(title).setView(wrap)
                .setPositiveButton(tr("Сохранить","Save"),(d,w)->{
                    String v=entry.getText().toString().trim();
                    boolean valid=!v.isEmpty()&&v.length()<=120;
                    if(action==PlanAction.ARRIVAL_TIME)valid=valid && v.matches("(?:[01]\\d|2[0-3]):[0-5]\\d");
                    if(!valid)notice(tr("Проверьте формат: ","Check the format: ")+hint,true);
                    else updatePlan(key,action,v);
                }).setNegativeButton(tr("Отмена","Cancel"),null).show();
    }

    private void confirmRoute(String key) {
        if(!canChange())return;
        new AlertDialog.Builder(this).setTitle(tr("Оценка маршрута","Route estimate"))
                .setMessage(tr("Для оценки Atlas отправит координаты известных пунктов в сервис маршрутизации. Это приблизительное время без учёта дорожной обстановки и не заказ транспорта.",
                        "Atlas will send known start and destination coordinates to a route service. This is an estimate without live traffic, not a transport booking."))
                .setPositiveButton(tr("Рассчитать","Estimate"),(d,w)->updatePlan(key,PlanAction.ROUTE,null))
                .setNegativeButton(tr("Отмена","Cancel"),null).show();
    }

    private void updatePlan(String key, PlanAction action, Object value) {
        if(!canChange())return;
        TripRecord record=current();if(record==null)return;
        final AtlasApi api=api();final TripStore store=state.store;
        state.planMutation=true;
        work(tr("Обновляем план…","Updating plan…"),true,
            ()->saveResponse(store,record.label,api.updatePlan(record.session,key,action,value)),
            (s,saved)->{
                applySaved(s,saved);
                if(action==PlanAction.MOBILITY){s.lastMobility=saved.mobility;s.mobilityPlanKey=key;}
                s.tab=TRIP;
                s.notice=tr(s,"Ответ сохранён. План не является подтверждённой бронью.",
                        "Your answer was saved. A plan is not a confirmed booking.");
            });
    }

    private void showBooking(TripPresentation.Booking booking) {
        LinearLayout content=vertical(); content.setPadding(dp(24),dp(12),dp(24),dp(12));
        for (TripPresentation.Row row:booking.facts) {
            add(content,text(row.label,12,MUTED),10,3);
            TextView value=text(row.value,16,INK);
            value.setTextIsSelectable(true);
            add(content,value,0,6);
        }
        TripRecord record=current();
        JSONObject item=record==null?null:TripActions.item(record.trip,booking.key);
        final AlertDialog[] shown=new AlertDialog[1];
        int actions=0;
        final String place=TripActions.mapQuery(item,booking.title);
        if (!place.isEmpty()) {
            add(content,button(tr("Открыть на карте","Open on the map"),false,()->{shown[0].dismiss();openMap(place);}),14,8);
            add(content,button(tr("Проложить маршрут сюда","Directions to here"),false,()->{shown[0].dismiss();
                openExternal("https://www.google.com/maps/dir/?api=1&destination="+Uri.encode(place));}),0,8);
            actions++;
        }
        final String status=TripActions.flightStatusQuery(item,ru());
        if (!status.isEmpty()) {
            final String flightKey=booking.key;
            add(content,button(tr("Проверить статус рейса","Check flight status"),false,()->{shown[0].dismiss();
                checkFlightStatus(flightKey,status);}),actions==0?14:0,8);
            actions++;
        }
        final TripActions.Event event=TripActions.event(item,booking.title,null);
        if (event!=null) {
            add(content,button(tr("Добавить в календарь","Add to calendar"),false,()->{shown[0].dismiss();addToCalendar(event);}),actions==0?14:0,8);
            actions++;
        }
        if (actions>0) add(content,text(tr("Карта, маршрут и календарь открываются в приложениях телефона: туда передаётся только адрес или время этой записи. Статус рейса Atlas запрашивает через свой сервер у сервиса данных о рейсах (номер рейса, дата и аэропорты); если сервис не подключён, открывается поиск в браузере.",
                "The map, directions and calendar open in apps on this phone: only this entry's address or time is passed on. Flight status is requested through the Atlas server from a flight data service (flight number, date and airports); when no service is connected, a browser search opens instead."),12,MUTED),4,0);
        if (!booking.plan && !booking.key.isEmpty() && record!=null) {
            add(content,button(tr("Убрать из поездки","Remove from trip"),false,()->{shown[0].dismiss();confirmRemove(record,booking);}),18,0);
        }
        ScrollView scroller=new ScrollView(this); scroller.addView(content);
        shown[0]=new AlertDialog.Builder(this).setTitle(booking.title).setView(scroller)
                .setPositiveButton(tr("Закрыть", "Close"),null).show();
    }

    /** Asks the server which optional features are switched on. Nothing about the traveller is sent. */
    private void checkServer() {
        if (state.busy) return;
        final AtlasApi api=api();
        final String old=tr("Сервер не сообщает о своих возможностях: на нём старая версия Atlas или этот адрес не открыт. Импорт текста и PDF от этого не зависит.",
                "The server does not report its features: it runs an older Atlas or this address is not published. Importing text and PDF does not depend on it.");
        work(tr("Спрашиваем сервер…","Asking the server…"),false,()->{
            try { return (Object) api.capabilities(); }
            catch (AtlasApi.ApiException refused) {
                if (refused.status==404||refused.status==405) return old;
                throw refused;
            }
        },(s,value)->{
            MainActivity owner=s.owner.get();
            if (owner==null||owner.isFinishing()||owner.isDestroyed()) return;
            String body=value instanceof JSONObject?TripActions.capabilities((JSONObject) value,owner.ru()):String.valueOf(value);
            new AlertDialog.Builder(owner).setTitle(owner.tr("Сервер Atlas","Atlas server")).setMessage(body)
                    .setPositiveButton(owner.tr("Понятно","OK"),null).show();
        });
    }

    private void confirmRemove(TripRecord record,TripPresentation.Booking booking) {
        if (!canChange()) return;
        new AlertDialog.Builder(this).setTitle(tr("Убрать из поездки?","Remove from this trip?"))
                .setMessage(booking.title+"\n\n"+tr("Atlas сотрёт эту запись и её документ из поездки на сервере и на телефоне. Сам билет или бронь у перевозчика или отеля это не отменяет. Вместе с ней стираются и более поздние уведомления об изменении или отмене. Чтобы вернуть запись, импортируйте заново все её документы.",
                        "Atlas erases this entry and its document from the trip on the server and on this phone. It does not cancel the ticket or booking with the airline or hotel. Later change or cancellation notices for it are erased too. To bring the entry back, import all of its documents again."))
                .setNegativeButton(tr("Оставить","Keep"),null)
                .setPositiveButton(tr("Убрать","Remove"),(d,w)->{
                    if (!canChange()) return;
                    final AtlasApi api=api();final TripStore store=state.store;final String key=booking.key;
                    final Context app=getApplicationContext();
                    final String unsure=tr("Не удалось подтвердить, что запись убрана. Обновите поездку и проверьте.","Atlas could not confirm the entry was removed. Refresh the trip and check.");
                    work(tr("Убираем запись…","Removing the entry…"),false,()->{
                        AtlasApi.Result result;
                        try { result=api.removeItem(record.session,key); }
                        catch (AtlasApi.ApiException failed) {
                            if (!failed.outcomeUncertain) throw failed;
                            // The reply was lost: say so plainly instead of the import wording.
                            throw new AtlasApi.ApiException(failed.status,"remove_uncertain",false,unsure);
                        }
                        CaptureProvider.clearCalendar(app); // an exported calendar file would still name the entry
                        return saveResponse(store,record.label,result);
                    },(s,saved)->{
                        applySaved(s,saved);
                        s.lastMobility=null;s.mobilityPlanKey=null;
                        s.notice=tr(s,"Запись убрана из поездки.","The entry was removed from the trip.");
                    });
                }).show();
    }

    /** A plan the traveller types in. It travels the same import path as text and stays "stated by you". */
    private void addManually() {
        if (!canChange()) return;
        final boolean[] stay={false};
        final int[] date={0,0,0}; // day, month 1–12, year; zeros mean no date chosen
        LinearLayout fields=vertical(); fields.setPadding(dp(24),dp(8),dp(24),0);
        LinearLayout kinds=horizontal();
        final Button[] choice=new Button[2];
        final Runnable[] paint=new Runnable[1];
        choice[0]=button(tr("Поездка","Trip"),true,()->{stay[0]=false;paint[0].run();});
        choice[1]=button(tr("Проживание","Stay"),false,()->{stay[0]=true;paint[0].run();});
        kinds.addView(choice[0],new LinearLayout.LayoutParams(0,dp(48),1));
        LinearLayout.LayoutParams kp=new LinearLayout.LayoutParams(0,dp(48),1);kp.setMarginStart(dp(8));
        kinds.addView(choice[1],kp);
        add(fields,kinds,0,12);
        final EditText place=field(tr("Куда: город, страна","Where: city or country"),false);
        place.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        add(fields,place,0,12);
        paint[0]=()->{
            paint(choice[0],!stay[0]);paint(choice[1],stay[0]);
            place.setHint(stay[0]?tr("Где: отель или адрес","Where: hotel or address"):tr("Куда: город, страна","Where: city or country"));
        };
        final Button when=button(tr("Выбрать дату (необязательно)","Pick a date (optional)"),false,null);
        when.setOnClickListener(v->{
            Calendar now=Calendar.getInstance();
            DatePickerDialog picker=new DatePickerDialog(this,(view,y,m,d)->{
                date[0]=d;date[1]=m+1;date[2]=y;
                Calendar chosen=Calendar.getInstance();chosen.set(y,m,d);
                when.setText(DateFormat.getDateInstance(DateFormat.LONG,ru()?new Locale("ru"):Locale.ENGLISH).format(chosen.getTime()));
            },date[2]>0?date[2]:now.get(Calendar.YEAR),date[1]>0?date[1]-1:now.get(Calendar.MONTH),date[0]>0?date[0]:now.get(Calendar.DAY_OF_MONTH));
            picker.show();
        });
        add(fields,when,0,8);
        add(fields,text(tr("Запись уйдёт на сервер Atlas как ваш план. Бронь у поставщика не создаётся.","The entry is sent to Atlas as your own plan. No booking is made with any provider."),13,MUTED),4,0);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle(tr("Добавить вручную","Add manually")).setView(fields)
                .setNegativeButton(tr("Отмена","Cancel"),null).setPositiveButton(tr("Добавить","Add"),null).create();
        dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String sentence=TripActions.planSentence(place.getText().toString(),stay[0],date[0],date[1],date[2]);
            if (sentence.isEmpty()) {place.setError(tr("Напишите место","Enter a place"));return;}
            if (!canChange()) {dialog.dismiss();return;}
            dialog.dismiss();
            TripRecord target=current();
            final String session=target==null?null:target.session;
            String label=target==null?state.newTripLabel.trim():target.label;
            if (label.isEmpty()) label=TripActions.cleanPlace(place.getText().toString());
            final String savedLabel=label;
            final AtlasApi api=api();final TripStore store=state.store;
            state.lastImportDocument=false;state.uncertainSession=session;
            work(tr("Сохраняем план…","Saving your plan…"),true,()->saveResponse(store,savedLabel,api.importText(session,sentence,false)),(s,saved)->{
                applySaved(s,saved);s.newTripLabel="";s.tab=TRIP;
                s.notice=tr(s,"План добавлен. Он помечен как указанный вами; дату и детали можно уточнить в карточке.","Plan added. It is marked as stated by you; refine the date and details on its card.");
            });
        }));
        dialog.show();
    }

    private void openMap(String query) {
        if (query==null || query.trim().isEmpty()) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse("geo:0,0?q="+Uri.encode(query.trim())))); }
        catch (ActivityNotFoundException error) { openExternal("https://www.google.com/maps/search/?api=1&query="+Uri.encode(query.trim())); }
    }

    private void addToCalendar(TripActions.Event event) {
        Intent intent=new Intent(Intent.ACTION_INSERT,CalendarContract.Events.CONTENT_URI)
                .putExtra(CalendarContract.Events.TITLE,event.title)
                .putExtra(CalendarContract.EXTRA_EVENT_BEGIN_TIME,event.begin)
                .putExtra(CalendarContract.EXTRA_EVENT_END_TIME,event.end)
                .putExtra(CalendarContract.EXTRA_EVENT_ALL_DAY,event.allDay);
        if (!event.location.isEmpty()) intent.putExtra(CalendarContract.Events.EVENT_LOCATION,event.location);
        try { startActivity(intent); }
        catch (ActivityNotFoundException error) {notice(tr("На телефоне нет приложения календаря.","No calendar app is installed."),true);}
    }

    /** Writes the trip as an .ics file in the private cache and lends it, read-only, to one app. */
    private void exportCalendar(TripRecord record) {
        if (state.busy || record==null) return;
        String text=TripActions.calendar(record.trip,ru(),System.currentTimeMillis());
        if (text.isEmpty()) return;
        // The address of the file never changes, so an app that was lent an earlier export loses that
        // access before a new one, possibly of another trip, is written.
        try { revokeUriPermission(CaptureProvider.calendarUri(this),Intent.FLAG_GRANT_READ_URI_PERMISSION); }
        catch (RuntimeException ignored) { /* nothing was lent */ }
        File target=CaptureProvider.calendarFile(this);
        File folder=target.getParentFile();
        if (folder!=null && !folder.isDirectory() && !folder.mkdirs()) { notice(tr("Не удалось подготовить файл календаря.","The calendar file could not be prepared."),true); return; }
        try (FileOutputStream output=new FileOutputStream(target)) { output.write(text.getBytes(StandardCharsets.UTF_8)); }
        catch (IOException error) { notice(tr("Не удалось подготовить файл календаря.","The calendar file could not be prepared."),true); return; }
        Uri uri=CaptureProvider.calendarUri(this);
        Intent view=new Intent(Intent.ACTION_VIEW).setDataAndType(uri,"text/calendar").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        view.setClipData(ClipData.newRawUri("",uri));
        try { startActivity(view); return; }
        catch (ActivityNotFoundException none) { /* no calendar app opens such files: offer to send the file instead */ }
        Intent send=new Intent(Intent.ACTION_SEND).setType("text/calendar").putExtra(Intent.EXTRA_STREAM,uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        send.setClipData(ClipData.newRawUri("",uri));
        try { startActivity(Intent.createChooser(send,tr("Файл календаря","Calendar file"))); }
        catch (ActivityNotFoundException error) {notice(tr("На телефоне нет приложения, которое принимает файл календаря.","No app on this phone accepts a calendar file."),true);}
    }

    private void shareTrip(TripRecord record) {
        if (state.busy || record==null) return;
        Intent send=new Intent(Intent.ACTION_SEND).setType("text/plain")
                .putExtra(Intent.EXTRA_TEXT,TripActions.summary(record.label,record.trip,ru()));
        try { startActivity(Intent.createChooser(send,tr("Поделиться поездкой","Share trip"))); }
        catch (ActivityNotFoundException error) {notice(tr("Нет приложения, которому можно передать текст.","No app can receive the text."),true);}
    }

    /** The access key opens the same trip on another phone. It is shown only on request and never logged. */
    private void transferTrip() {
        TripRecord record=current();
        if (record==null || state.busy) return;
        final String line=KEY_PREFIX+record.session;
        new AlertDialog.Builder(this).setTitle(tr("Открыть на другом телефоне","Open on another phone"))
                .setMessage(tr("Отправьте ключ себе (например, в «Избранное» мессенджера). На втором телефоне: «Поделиться» → Atlas, либо Настройки → «Восстановить по ключу доступа».\n\nОба телефона увидят одну и ту же поездку; изменения подтягиваются, когда вы открываете приложение при наличии сети. Ключ даёт полный доступ к поездке, включая удаление, — не пересылайте его посторонним.",
                        "Send the key to yourself (for example to your saved messages). On the second phone: Share → Atlas, or Settings → Restore with an access key.\n\nBoth phones see the same trip; changes are picked up when you open the app with a connection. The key gives full access to the trip, including deleting it — do not send it to anyone else."))
                .setNegativeButton(tr("Закрыть","Close"),null)
                .setNeutralButton(tr("Скопировать","Copy"),(d,w)->{
                    ClipboardManager clipboard=(ClipboardManager)getSystemService(CLIPBOARD_SERVICE);
                    if (clipboard==null) return;
                    ClipData clip=ClipData.newPlainText("Atlas",line);
                    PersistableBundle extras=new PersistableBundle();
                    extras.putBoolean("android.content.extra.IS_SENSITIVE",true); // keeps the key out of the clipboard preview
                    clip.getDescription().setExtras(extras);
                    clipboard.setPrimaryClip(clip);
                    Toast.makeText(this,tr("Ключ скопирован. Через минуту Atlas уберёт его из буфера обмена.","Key copied. Atlas clears it from the clipboard in a minute."),Toast.LENGTH_LONG).show();
                    final Context app=getApplicationContext();
                    state.main.postDelayed(()->{
                        try {
                            ClipboardManager board=(ClipboardManager)app.getSystemService(CLIPBOARD_SERVICE);
                            ClipData now=board==null?null:board.getPrimaryClip();
                            if (now==null || now.getItemCount()==0 || !line.contentEquals(String.valueOf(now.getItemAt(0).getText()))) return;
                            if (Build.VERSION.SDK_INT>=28) board.clearPrimaryClip();
                            else board.setPrimaryClip(ClipData.newPlainText("",""));
                        } catch (RuntimeException ignored) { /* Android 10+ hides the clipboard from a backgrounded app */ }
                    },60_000L);
                })
                .setPositiveButton(tr("Отправить себе","Send to myself"),(d,w)->{
                    Intent send=new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,line);
                    try { startActivity(Intent.createChooser(send,tr("Ключ поездки","Trip key"))); }
                    catch (ActivityNotFoundException error) {notice(tr("Нет приложения, которому можно передать текст.","No app can receive the text."),true);}
                }).show();
    }

    /** The key inside a shared or pasted "ATLAS-KEY:…" line, or null. */
    private static String keyFrom(String text) {
        if (text==null) return null;
        String value=text.trim();
        // Only a message that is the key line itself counts; a key buried in other text is ordinary text.
        if (!value.startsWith(KEY_PREFIX)) return null;
        value=value.substring(KEY_PREFIX.length()).trim();
        int end=0;
        while (end<value.length() && !Character.isWhitespace(value.charAt(end))) end++;
        value=value.substring(0,end);
        return WireRules.validToken(value)?value:null;
    }

    /** A ready-made fictional trip, so a first-time user sees what Atlas does before sharing anything. */
    private void openSampleTrip() {
        if (!canChange()) return;
        new AlertDialog.Builder(this).setTitle(tr("Пример поездки","Sample trip"))
                .setMessage(tr("Atlas создаст учебную поездку с вымышленными рейсом, отелем и рестораном. Ваши данные не отправляются. Её можно удалить в настройках.",
                        "Atlas will create a practice trip with a fictional flight, hotel and restaurant. None of your data is sent. You can delete it in Settings."))
                .setNegativeButton(tr("Отмена","Cancel"),null)
                .setPositiveButton(tr("Создать","Create"),(d,w)->{
                    if (!canChange()) return;
                    select(state,null);
                    final AtlasApi api=api();
                    final TripStore store=state.store;
                    final String label=tr("Пример поездки","Sample trip");
                    state.uncertainSession=null;
                    work(tr("Готовим пример…","Preparing the sample…"),false,()->saveResponse(store,label,api.sampleTrip()),(s,saved)->{
                        applySaved(s,saved);
                        s.tab=TRIP;
                        s.notice=tr(s,"Это учебная поездка с вымышленными бронированиями. Добавьте своё бронирование через «Импорт» — оно попадёт в отдельную поездку.",
                                "This is a practice trip with fictional bookings. Add your own booking in Import; it goes into a separate trip.");
                    });
                }).show();
    }

    /** Opens the user's mail app with a draft; nothing is sent by Atlas and no trip data is attached. */
    private void reportProblem() {
        if (state.busy) return;
        String version="";
        try { version=getPackageManager().getPackageInfo(getPackageName(),0).versionName; } catch (Exception ignored) { /* stays empty */ }
        String subject="Atlas "+version+" — "+tr("отзыв тестировщика","tester feedback");
        String body=tr("Что вы делали:\n\nЧто ожидали:\n\nЧто произошло:\n\n\n— Не прикладывайте настоящие билеты и ключи доступа —\n",
                "What you did:\n\nWhat you expected:\n\nWhat happened:\n\n\n— Please do not attach real tickets or access keys —\n")
                +"Atlas "+version+" · Android "+Build.VERSION.RELEASE+" (API "+Build.VERSION.SDK_INT+") · "+Build.MANUFACTURER+" "+Build.MODEL
                +" · "+state.language;
        Intent mail=new Intent(Intent.ACTION_SENDTO,Uri.parse("mailto:"));
        mail.putExtra(Intent.EXTRA_EMAIL,new String[]{"yuri@korsakovgroup.com"});
        mail.putExtra(Intent.EXTRA_SUBJECT,subject);
        mail.putExtra(Intent.EXTRA_TEXT,body);
        try { startActivity(mail); }
        catch (ActivityNotFoundException error) {notice(tr("На устройстве нет почтового приложения. Напишите на yuri@korsakovgroup.com.","No mail app is available. Write to yuri@korsakovgroup.com."),true);}
    }

    private void renderImport() {
        eyebrow(tr("ИМПОРТ", "IMPORT"));
        heading(tr("Добавьте\nбронирование.", "Add a\nbooking."));
        TripRecord target=current();
        paragraph(target==null?tr("Будет создана новая поездка.","A new trip will be created."):
                tr("Добавляем в поездку: ","Adding to: ")+target.label);
        if (target==null) {
            label(tr("Название поездки", "Trip name"));
            EditText name=field(tr("Например, Узбекистан", "For example, Uzbekistan"),false);
            name.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
            name.setText(state.newTripLabel);
            watch(name,value -> state.newTripLabel=value);
            add(body,name,0,16);
        }
        label(tr("Текст подтверждения", "Confirmation text"));
        EditText input=field(tr("Вставьте письмо с билетом или бронью отеля…", "Paste your flight or hotel confirmation…"),true);
        input.setMinLines(6); input.setMaxLines(12);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(MAX_TEXT_CHARS)});
        input.setText(state.importText);
        watch(input,value -> { if (!value.equals(state.importText) && state.assistOffer && !state.assistForDocument) state.assistOffer=false; state.importText=value; });
        add(body,input,0,14);
        add(body,button(tr("Импортировать текст", "Import text"),true,() -> confirmImport(false,false)),0,8);
        if (state.importText.trim().isEmpty()) add(body,button(tr("Вставить пример билета", "Paste a sample ticket"),false,this::pasteSample),0,20);
        else add(body,new View(this),0,12);
        if (state.assistOffer && !state.assistForDocument && !state.importText.trim().isEmpty()) addAssistOffer(false);
        LinearLayout pdf=card();
        add(pdf,serif(tr("Или выберите PDF или фото", "Or choose a PDF or photo"),23),0,8);
        add(pdf,text(tr("PDF: до 5 МБ и 20 страниц (скан — до 10). Фото и скриншоты — в любом формате, который открывает телефон. Текст на фото и сканах распознаётся на сервере Atlas; проверьте результат после импорта.",
                "PDF: up to 5 MB and 20 pages (10 for a scan). Photos and screenshots: any format this phone can open. Text in photos and scans is recognised on the Atlas server; check the result after import."),14,MUTED),0,12);
        if (state.pdfUri!=null) {
            add(pdf,text(state.pdfName.isEmpty()?tr("Файл выбран", "File selected"):state.pdfName,15,INK),0,10);
            add(pdf,button(state.pdfIsImage?tr("Импортировать фото", "Import photo"):tr("Импортировать PDF", "Import PDF"),true,() -> confirmImport(true,false)),0,8);
        }
        add(pdf,button(tr("Выбрать PDF или фото", "Choose a PDF or photo"),false,this::choosePdf),0,8);
        add(pdf,button(tr("Сфотографировать билет", "Take a photo of a ticket"),false,this::takePhoto),0,0);
        add(body,pdf,0,18);
        if (state.pdfUri!=null && state.assistOffer && state.assistForDocument) addAssistOffer(true);
        LinearLayout manual=card();
        add(manual,serif(tr("Нет документа?", "No document?"),23),0,8);
        add(manual,text(tr("Запишите поездку или проживание сами. Atlas сохранит это как ваш план — «указано вами», а не как подтверждённую бронь.",
                "Write down a trip or a stay yourself. Atlas keeps it as your own plan — “stated by you”, not a confirmed booking."),14,MUTED),0,12);
        add(manual,button(tr("Добавить вручную", "Add manually"),false,this::addManually),0,0);
        add(body,manual,0,18);
        LinearLayout mail=card();
        add(mail,serif(tr("Письмо из почты", "From your mailbox"),23),0,8);
        add(mail,text(tr("Откройте письмо с билетом в Gmail или другой почте, нажмите «Поделиться» (или выделите текст → «Поделиться») и выберите Atlas. PDF-вложение: откройте его и тоже нажмите «Поделиться». Atlas сам почту не читает.",
                "Open the ticket email in Gmail or another mail app, tap Share (or select the text → Share) and choose Atlas. For a PDF attachment, open it and tap Share as well. Atlas never reads your mailbox itself."),14,MUTED),0,0);
        add(body,mail,0,18);
        paragraph(tr("Выбранный текст, PDF или фото отправляется на сервер Atlas только после вашего подтверждения. Фото перед отправкой уменьшается и сохраняется заново без геометок и других метаданных. Само приложение не читает почту и другие файлы.",
                "The selected text, PDF or photo is sent to Atlas only after you confirm. A photo is downscaled and re-encoded first, without location tags or other metadata. This app does not read your mailbox or other files."));
    }

    /** Shown only after the server refused the current draft and said assisted reading is possible. */
    private void addAssistOffer(boolean document) {
        LinearLayout offer=card();
        add(offer,serif(tr("Распознать с помощью ИИ", "Read it with AI"),21),0,8);
        add(offer,text(tr("Atlas не узнал формат. Можно один раз отправить этот документ ИИ-модели, подключённой к серверу Atlas. В поездку попадёт только то, что буквально есть в документе; сам документ Atlas не сохраняет.",
                "Atlas does not know this format. You can send this document once to the AI model connected to the Atlas server. Only what the document literally states is added to the trip; Atlas does not keep the document."),14,MUTED),0,12);
        add(offer,button(tr("Распознать с ИИ", "Read with AI"),true,() -> confirmImport(document,true)),0,0);
        add(body,offer,0,18);
    }

    private void choosePdf() {
        if (!canChange()) return;
        Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, DOCUMENT_TYPES);
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try { startActivityForResult(intent,PDF_REQUEST); }
        catch (ActivityNotFoundException error) { notice(tr("На устройстве не найден выбор файлов.","No file picker is available on this device."),true); }
    }

    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data) {
        super.onActivityResult(requestCode,resultCode,data);
        if (requestCode==CAMERA_REQUEST) {
            if (state==null) return;
            if (resultCode!=RESULT_OK || CaptureProvider.file(this).length()==0) {
                // A cancelled retake may already have emptied the earlier photo; never leave a draft pointing at nothing.
                if (CaptureProvider.file(this).length()==0) {
                    CaptureProvider.clear(this);
                    if (CaptureProvider.owns(this,state.pdfUri)) {
                        state.pdfUri=null;state.pdfName="";state.pdfIsImage=false;state.assistOffer=false;
                        redraw();
                    }
                }
            }
            // The camera may have pushed Atlas out of memory; then the trips are still loading, so queue the photo.
            else if (state.busy || !state.loaded) state.queuedIncoming=new Incoming(null,CaptureProvider.uri(this),true);
            else setPdf(CaptureProvider.uri(this),true);
            return;
        }
        if (requestCode!=PDF_REQUEST || resultCode!=RESULT_OK || data==null || data.getData()==null) return;
        Uri uri=data.getData();
        if (!"content".equalsIgnoreCase(uri.getScheme())) {
            notice(tr("Выберите файл через системный список файлов.","Choose a file using the system file picker."),true);
            return;
        }
        String type=null;
        try { type=getContentResolver().getType(uri); } catch (RuntimeException ignored) { /* decided again from the bytes */ }
        setPdf(uri,type!=null && type.startsWith("image/"));
    }

    /** Opens the phone's camera app; Atlas itself asks for no camera permission and keeps no copy of the photo. */
    private void takePhoto() {
        if (!canChange()) return;
        Uri target=CaptureProvider.uri(this);
        Intent intent=new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        intent.putExtra(MediaStore.EXTRA_OUTPUT,target);
        intent.setClipData(ClipData.newRawUri("",target));
        intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION|Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try { startActivityForResult(intent,CAMERA_REQUEST); }
        catch (ActivityNotFoundException|SecurityException error) {
            notice(tr("Не удалось открыть камеру. Сделайте снимок обычной камерой и выберите его как файл.","The camera could not be opened. Take the photo with your camera app and choose it as a file."),true);
        }
    }

    @Override public void onRequestPermissionsResult(int requestCode,String[] permissions,int[] results) {
        super.onRequestPermissionsResult(requestCode,permissions,results);
        if (requestCode!=NOTIFY_REQUEST || state==null) return;
        if (Reminders.permitted(this)) enableReminders();
        else notice(tr("Уведомления для Atlas запрещены. Разрешите их в настройках телефона, чтобы получать напоминания.","Notifications are blocked for Atlas. Allow them in the phone settings to get reminders."),true);
    }

    private void enableReminders() {
        Reminders.setEnabled(this,true);
        int count=syncReminders(state);
        notice(count>0?tr("Напоминания включены. Запланировано: ","Reminders are on. Scheduled: ")+count+".":
                tr("Напоминания включены. В сохранённых поездках пока нет будущих рейсов, заездов или трансферов с известным временем.",
                        "Reminders are on. Saved trips have no upcoming flights, check-ins or transfers with a known time yet."),false);
    }

    /** Reminders follow the saved trips, so nothing is rescheduled until those have actually been read. */
    private static int syncReminders(State s) {
        return s.loaded ? Reminders.sync(s.app, s.trips, "ru".equals(s.language)) : 0;
    }

    private void toggleReminders() {
        if (state.busy || !state.loaded) return;
        if (Reminders.enabled(this)) {
            Reminders.setEnabled(this,false);
            syncReminders(state);
            notice(tr("Напоминания выключены.","Reminders are off."),false);
        } else if (Build.VERSION.SDK_INT>=33 && !Reminders.permitted(this)) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},NOTIFY_REQUEST);
        } else enableReminders();
    }

    private void setPdf(Uri uri,boolean image) {
        if (state.busy || state.pendingSave!=null) return;
        state.pdfUri=uri;
        state.pdfIsImage=image;
        state.assistOffer=false;
        state.pdfName=tr("Файл выбран", "File selected");
        state.tab=IMPORT;
        Context app=getApplicationContext();
        work(tr("Читаем название файла…", "Reading file name…"),false,() -> documentName(app,uri),(s,name) -> {
            s.pdfName=name;
            s.notice=s.pdfIsImage?tr(s,"Фото выбрано. Нажмите «Импортировать фото», чтобы отправить его в Atlas.","Photo selected. Tap Import photo to send it to Atlas."):
                    tr(s,"PDF выбран. Нажмите «Импортировать PDF», чтобы отправить его в Atlas.","PDF selected. Tap Import PDF to send it to Atlas.");
        });
    }

    private static String documentName(Context context,Uri uri) {
        try (Cursor cursor=context.getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)) {
            if (cursor!=null && cursor.moveToFirst()) {
                String value=cursor.getString(0);
                if (value!=null) return value.replaceAll("[\\r\\n\\t]"," ").substring(0,Math.min(value.length(),120));
            }
        } catch (RuntimeException ignored) { /* An untrusted provider cannot prevent the import screen opening. */ }
        return "";
    }

    /**
     * A photo ready for upload: bounded in size, upright, and re-encoded as JPEG. Re-encoding drops
     * EXIF data (location, device), so only the pixels the traveller chose leave the phone.
     */
    private static byte[] readImage(Context context,Uri uri) throws IOException {
        if (uri==null || !"content".equalsIgnoreCase(uri.getScheme())) throw new IOException("invalid_document_uri");
        Bitmap bitmap=null, upright=null;
        try {
            BitmapFactory.Options bounds=new BitmapFactory.Options();
            bounds.inJustDecodeBounds=true;
            try (InputStream stream=context.getContentResolver().openInputStream(uri)) {
                if (stream==null) throw new IOException("document_unavailable");
                BitmapFactory.decodeStream(stream,null,bounds);
            }
            if (bounds.outWidth<=0 || bounds.outHeight<=0 || (long) bounds.outWidth*bounds.outHeight>200_000_000L) throw new IOException("image_unreadable");
            BitmapFactory.Options options=new BitmapFactory.Options();
            options.inSampleSize=1;
            while (Math.max(bounds.outWidth,bounds.outHeight)/options.inSampleSize>MAX_IMAGE_SIDE) options.inSampleSize*=2;
            try (InputStream stream=context.getContentResolver().openInputStream(uri)) {
                if (stream==null) throw new IOException("document_unavailable");
                bitmap=BitmapFactory.decodeStream(stream,null,options);
            }
            if (bitmap==null) throw new IOException("image_unreadable");
            int degrees=0;
            try (InputStream stream=context.getContentResolver().openInputStream(uri)) {
                if (stream!=null) {
                    int orientation=new ExifInterface(stream).getAttributeInt(ExifInterface.TAG_ORIENTATION,ExifInterface.ORIENTATION_NORMAL);
                    if (orientation==ExifInterface.ORIENTATION_ROTATE_90) degrees=90;
                    else if (orientation==ExifInterface.ORIENTATION_ROTATE_180) degrees=180;
                    else if (orientation==ExifInterface.ORIENTATION_ROTATE_270) degrees=270;
                }
            } catch (IOException | RuntimeException ignored) { /* no orientation tag: keep the picture as decoded */ }
            upright=bitmap;
            if (degrees!=0) {
                Matrix matrix=new Matrix();
                matrix.postRotate(degrees);
                upright=Bitmap.createBitmap(bitmap,0,0,bitmap.getWidth(),bitmap.getHeight(),matrix,true);
            }
            for (int quality : new int[]{90,75,60}) {
                ByteArrayOutputStream output=new ByteArrayOutputStream();
                if (!upright.compress(Bitmap.CompressFormat.JPEG,quality,output)) throw new IOException("image_unreadable");
                if (output.size()<=MAX_IMAGE) return output.toByteArray();
            }
            throw new IOException("image_too_large");
        } catch (SecurityException error) {
            throw new IOException("document_permission_expired",error);
        } catch (OutOfMemoryError | RuntimeException error) {
            throw new IOException("image_unreadable");
        } finally {
            if (upright!=null && upright!=bitmap) upright.recycle();
            if (bitmap!=null) bitmap.recycle();
        }
    }

    private static byte[] readPdf(Context context,Uri uri) throws IOException {
        if (uri==null || !"content".equalsIgnoreCase(uri.getScheme())) throw new IOException("invalid_document_uri");
        try (InputStream stream=context.getContentResolver().openInputStream(uri)) {
            if (stream==null) throw new IOException("document_unavailable");
            ByteArrayOutputStream output=new ByteArrayOutputStream();
            byte[] buffer=new byte[16384]; int read;
            while ((read=stream.read(buffer))!=-1) {
                if (output.size()+read>MAX_PDF) throw new IOException("pdf_too_large");
                output.write(buffer,0,read);
            }
            byte[] bytes=output.toByteArray();
            if (bytes.length<5 || bytes[0]!='%' || bytes[1]!='P' || bytes[2]!='D' || bytes[3]!='F' || bytes[4]!='-') throw new IOException("not_a_pdf");
            return bytes;
        } catch (SecurityException error) { throw new IOException("document_permission_expired",error); }
    }

    private void confirmImport(boolean pdf,boolean assist) {
        if (!canChange()) return;
        if (pdf && state.pdfUri==null) { choosePdf(); return; }
        if (!pdf && state.importText.trim().isEmpty()) {
            notice(tr("Сначала вставьте текст подтверждения.","Paste the confirmation text first."),true); return;
        }
        if (state.uncertainImport) {
            TripRecord trip=current();
            String message=trip!=null?tr("Предыдущая отправка могла пройти. Обновите поездку, чтобы проверить результат перед повторной отправкой.",
                    "The previous upload may have succeeded. Refresh this trip to check before sending again."):
                    tr("Предыдущая отправка могла создать поездку, но ключ доступа не был получен. Повторная отправка может создать отдельную поездку.",
                            "The previous upload may have created a trip, but its access key was not received. Sending again may create another trip.");
            AlertDialog.Builder warning=new AlertDialog.Builder(this).setTitle(tr("Результат не подтверждён","Result not confirmed")).setMessage(message)
                    .setNegativeButton(tr("Отмена","Cancel"),null);
            if (trip!=null) warning.setPositiveButton(tr("Обновить","Refresh"),(d,w)->refreshTrip());
            else warning.setPositiveButton(tr("Продолжить","Continue"),(d,w)->{state.uncertainImport=false;confirmImport(pdf,assist);});
            warning.show(); return;
        }
        TripRecord target=current();
        String destination=target==null?tr("новую поездку","a new trip"):target.label;
        String what=!pdf?tr("вставленный текст","the pasted text"):state.pdfIsImage?tr("выбранное фото","the selected photo"):tr("выбранный PDF","the selected PDF");
        String message=tr("Отправить ","Send ")+what+
                tr(" на сервер Atlas и добавить бронирования в "," to Atlas and add bookings to ")+destination+"?";
        if (assist) message+=tr("\n\nДокумент будет один раз передан ИИ-модели, подключённой к серверу Atlas, чтобы разобрать незнакомый формат. Проверьте результат после импорта.",
                "\n\nThe document will be passed once to the AI model connected to the Atlas server to read the unfamiliar format. Check the result after import.");
        new AlertDialog.Builder(this).setTitle(assist?tr("Распознать с помощью ИИ","Read with AI"):tr("Импорт бронирования","Import booking")).setMessage(message)
                .setNegativeButton(tr("Отмена","Cancel"),null)
                .setPositiveButton(tr("Отправить","Send"),(d,w)->performImport(pdf,assist)).show();
    }

    private static boolean flagged(JSONArray outcomes,String key) {
        for (int i=0;outcomes!=null && i<outcomes.length();i++) {
            JSONObject card=outcomes.optJSONObject(i);
            if (card!=null && Boolean.TRUE.equals(card.opt(key))) return true;
        }
        return false;
    }

    private void performImport(boolean pdf,boolean assist) {
        if (!canChange()) return;
        TripRecord target=current();
        String session=target==null?null:target.session;
        String label=target==null?state.newTripLabel.trim():target.label;
        if (label.isEmpty()) label=tr("Моя поездка","My trip");
        final String savedLabel=label;
        final String input=state.importText;
        final Uri uri=state.pdfUri;
        final boolean image=pdf && state.pdfIsImage;
        state.lastImportDocument=pdf;
        state.assistOffer=false;
        final AtlasApi api=api();
        final TripStore store=state.store;
        final Context app=getApplicationContext();
        state.uncertainSession=session;
        String progress=assist?tr("Распознаём с помощью ИИ… это может занять до двух минут.","Reading with AI… this can take up to two minutes."):
                image?tr("Распознаём текст на фото…","Recognising the text in your photo…"):tr("Распознаём бронирование…","Reading your booking…");
        work(progress,true,()->{
            AtlasApi.Result result=image?api.importImage(session,readImage(app,uri),assist):
                    pdf?api.importPdf(session,readPdf(app,uri),assist):api.importText(session,input,assist);
            return saveResponse(store,savedLabel,result);
        },(s,saved)->{
            applySaved(s,saved);
            s.importText="";s.pdfUri=null;s.pdfName="";s.pdfIsImage=false;s.assistOffer=false;s.newTripLabel="";
            s.tab=TRIP;
            int count=saved.outcomes==null?0:saved.outcomes.length();
            s.notice=tr(s,"Подтверждение обработано. Результат сохранён на телефоне.","Confirmation processed. The result is saved on this phone.")+
                    (count>1?tr(s," Записей: "," Entries: ")+count:"");
            if (flagged(saved.outcomes,"assisted")) s.notice+=tr(s," Документ разобран с помощью ИИ: проверьте даты, время, номера рейсов и коды брони."," This document was read with AI: check the dates, times, flight numbers and booking codes.");
            else if (flagged(saved.outcomes,"recognised")) s.notice+=tr(s," Текст распознан с изображения: проверьте даты, время и коды брони."," The text was recognised from a picture: check the dates, times and booking codes.");
        });
    }

    private void readIncoming(Intent intent) {
        if (state==null || intent==null || !Intent.ACTION_SEND.equals(intent.getAction())) return;
        try {
            String type=intent.getType();
            Incoming incoming=null;
            if ("text/plain".equals(type)) {
                CharSequence text=intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
                if (text!=null && text.length()>0 && text.length()<=MAX_TEXT_CHARS) incoming=new Incoming(text.toString(),null);
                else if (text!=null) notice(tr("Этот текст слишком длинный. Выберите часть с подтверждением бронирования.","This text is too long. Select the booking confirmation section."),true);
            } else if ("application/pdf".equals(type) || (type!=null && type.startsWith("image/"))) {
                Uri uri;
                if (Build.VERSION.SDK_INT>=33) uri=intent.getParcelableExtra(Intent.EXTRA_STREAM,Uri.class);
                else uri=intent.getParcelableExtra(Intent.EXTRA_STREAM);
                if (uri==null && intent.getClipData()!=null && intent.getClipData().getItemCount()==1) uri=intent.getClipData().getItemAt(0).getUri();
                if (uri!=null && "content".equalsIgnoreCase(uri.getScheme())) incoming=new Incoming(null,uri,type.startsWith("image/"));
            }
            setIntent(new Intent(Intent.ACTION_MAIN));
            if (incoming!=null) {
                if (state.busy || !state.welcomeCompleted) state.queuedIncoming=incoming;
                else offerIncoming(incoming);
            }
        } catch (RuntimeException error) {
            notice(tr("Не удалось прочитать переданный файл или текст. Выберите его из приложения.","The shared file or text could not be read. Select it from inside Atlas."),true);
        }
    }

    private void offerIncoming(Incoming incoming) {
        if (state.pendingSave!=null) {
            state.queuedIncoming=incoming;
            return;
        }
        final String sharedKey=incoming.pdf==null?keyFrom(incoming.text):null;
        if (sharedKey!=null) {
            // A trip key sent from another phone is an invitation to open that trip, never text to import.
            state.tab=SETTINGS;redraw();
            restoreTrip(sharedKey);
            return;
        }
        Runnable apply=()->{
            state.tab=IMPORT;
            if (incoming.pdf!=null) {state.importText="";setPdf(incoming.pdf,incoming.image);}
            else {
                state.pdfUri=null;state.pdfName="";state.pdfIsImage=false;state.assistOffer=false;state.importText=incoming.text;
                state.notice=tr("Текст подготовлен. Проверьте поездку и подтвердите отправку.","Text is ready. Check the destination trip and confirm the upload.");
                state.noticeError=false;redraw();
            }
        };
        if (!state.importText.trim().isEmpty() || state.pdfUri!=null) {
            new AlertDialog.Builder(this).setTitle(tr("Заменить черновик импорта?","Replace the import draft?"))
                    .setMessage(tr("В Atlas уже подготовлен текст или файл. Новый документ заменит его; ничего не будет отправлено автоматически.",
                            "Atlas already has a text or file ready. The new document will replace it; nothing is sent automatically."))
                    .setNegativeButton(tr("Отмена","Cancel"),null)
                    .setPositiveButton(tr("Заменить","Replace"),(d,w)->apply.run()).show();
        } else apply.run();
    }

    private void renderSettings() {
        eyebrow(tr("НАСТРОЙКИ","SETTINGS"));
        heading(tr("Ваш Atlas.","Your Atlas."));
        section(tr("Язык","Language"));
        LinearLayout languages=horizontal();
        Button russian=button("Русский",ru(),()->changeLanguage("ru"));
        Button english=button("English",!ru(),()->changeLanguage("en"));
        languages.addView(russian,new LinearLayout.LayoutParams(0,dp(48),1));
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(48),1);lp.setMarginStart(dp(10));languages.addView(english,lp);
        add(body,languages,0,24);
        section(tr("Оформление","Appearance"));
        String theme=state.prefs.getString("theme","system");
        boolean light="light".equals(theme),dark="dark".equals(theme);
        LinearLayout themes=horizontal();
        themes.addView(button(tr("Авто","Auto"),!light&&!dark,()->changeTheme("system")),new LinearLayout.LayoutParams(0,dp(48),1));
        LinearLayout.LayoutParams tp=new LinearLayout.LayoutParams(0,dp(48),1);tp.setMarginStart(dp(8));
        themes.addView(button(tr("Светлое","Light"),light,()->changeTheme("light")),tp);
        tp=new LinearLayout.LayoutParams(0,dp(48),1);tp.setMarginStart(dp(8));
        themes.addView(button(tr("Тёмное","Dark"),dark,()->changeTheme("dark")),tp);
        add(body,themes,0,8);
        add(body,text(tr("«Авто» следует настройке телефона.","Auto follows the phone's setting."),12,MUTED),0,24);
        section(tr("Поездки на этом телефоне","Trips on this phone"));
        paragraph(tr("Сохранено поездок: ","Saved trips: ")+state.trips.size());
        add(body,button(tr("Выбрать поездку","Choose trip"),false,this::showTripChooser),0,10);
        add(body,button(tr("Восстановить по ключу доступа","Restore with an access key"),false,this::restoreTrip),0,20);
        paragraph(tr("Ключ открывает доступ к поездке. Восстановление доступно, если он у вас уже есть. Поездки из веб-версии не переносятся автоматически.",
                "An access key unlocks a trip. Restore is available if you already have its key. Trips from the web version do not transfer automatically."));
        TripRecord record=current();
        if (record!=null) {
            section(tr("Текущая поездка","Current trip"));
            paragraph(record.label);
            add(body,button(tr("Переименовать","Rename"),false,this::renameTrip),0,10);
            add(body,button(tr("Открыть на другом телефоне","Open on another phone"),false,this::transferTrip),0,10);
            add(body,button(tr("Удалить поездку","Delete trip"),false,this::deleteTrip),0,14);
        }
        section(tr("Напоминания","Reminders"));
        boolean reminders=Reminders.enabled(this);
        final int lead=Reminders.flightLead(this);
        paragraph(tr("За сутки и за "+lead+" ч до вылета, утром в дни заезда и выезда, за час до трансфера и за 2 часа до ресторана. Считаются на этом телефоне по сохранённым поездкам; о задержках и изменениях рейса Atlas не узнаёт.",
                "A day and "+lead+" hours before a flight, on the mornings of check-in and check-out, an hour before a transfer and 2 hours before a restaurant. Worked out on this phone from saved trips; Atlas does not learn about delays or flight changes."));
        if (reminders && !Reminders.permitted(this)) paragraph(tr("Сейчас уведомления Atlas запрещены в настройках телефона.","Notifications for Atlas are currently blocked in the phone settings."));
        add(body,button(reminders?tr("Выключить напоминания","Turn reminders off"):tr("Включить напоминания","Turn reminders on"),!reminders,this::toggleReminders),0,reminders?10:20);
        if (reminders) {
            add(body,text(tr("Второе напоминание о вылете — за:","Second flight reminder — before departure:"),13,MUTED),0,6);
            LinearLayout leads=horizontal();
            for (int i=0;i<TripActions.FLIGHT_LEADS.length;i++) {
                final int hours=TripActions.FLIGHT_LEADS[i];
                Button choice=button(hours+tr(" ч"," h"),hours==lead,()->{
                    if (state.busy || !state.loaded) return;
                    Reminders.setFlightLead(this,hours);syncReminders(state);
                    state.notice=tr("Напоминание о вылете придёт за "+hours+" ч. Если до ближайшего вылета осталось меньше, для него оно уже не придёт.",
                            "The flight reminder will come "+hours+" h before. If the next departure is closer than that, it will not come for that flight.");
                    state.noticeError=false;
                    state.keepScroll=true;redraw();state.keepScroll=false;
                });
                LinearLayout.LayoutParams cell=new LinearLayout.LayoutParams(0,dp(48),1);
                if (i>0) cell.setMarginStart(dp(8));
                leads.addView(choice,cell);
            }
            add(body,leads,0,20);
        }
        section(tr("О приложении","About"));
        paragraph(tr("Atlas хранит зашифрованную копию поездок на устройстве. Импорт и обновление используют сервер Atlas. Изменения бронирований не проверяются автоматически.",
                "Atlas stores an encrypted copy of trips on this device. Importing and refreshing use the Atlas server. Booking changes are not checked automatically."));
        add(body,button(tr("Политика конфиденциальности","Privacy policy"),false,()->openExternal("https://atlas.korsakovgroup.com/privacy")),8,10);
        add(body,button(tr("Что умеет сервер сейчас","What the server can do now"),false,this::checkServer),0,10);
        add(body,button(tr("Сообщить о проблеме или идее","Report a problem or idea"),false,this::reportProblem),0,18);
        String version="";
        try { version=getPackageManager().getPackageInfo(getPackageName(),0).versionName; } catch (Exception ignored) {}
        paragraph("Korsakov Atlas"+(version==null||version.isEmpty()?"":" · "+version));
    }

    private void changeLanguage(String language) {
        if (state.busy) return;
        if (!state.prefs.edit().putString("language",language).commit()) {
            notice(tr("Не удалось сохранить выбор языка.","Could not save your language choice."),true);
            return;
        }
        state.language=language;
        syncReminders(state);
        state.notice=tr("Язык интерфейса изменён. Обновите поездку, чтобы получить тексты сервера на русском.",
                "Interface language changed. Refresh a trip to receive server text in English.");
        state.noticeError=false;redraw();
    }

    private void restoreTrip() { restoreTrip(null); }

    private void restoreTrip(String prefilled) {
        if (!canChange()) return;
        LinearLayout fields=vertical(); fields.setPadding(dp(24),dp(8),dp(24),0);
        EditText label=field(tr("Название поездки","Trip name"),false);
        label.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        add(fields,label,0,12);
        EditText key=field(tr("Ключ доступа","Access key"),false);
        key.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setFilters(new InputFilter[]{new InputFilter.LengthFilter(2048)});
        if (Build.VERSION.SDK_INT>=26) key.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        key.setSaveEnabled(false);
        if (prefilled!=null) key.setText(prefilled);
        add(fields,key,0,8);
        if (prefilled!=null) add(fields,text(tr("Этот ключ пришёл из другого приложения. Открывайте его, только если отправили его себе сами: чужой ключ откроет чужую поездку, и всё, что вы в неё добавите, увидит её владелец.",
                "This key came from another app. Open it only if you sent it to yourself: someone else's key opens their trip, and anything you add to it is visible to them."),13,ERROR),0,8);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle(tr("Восстановить поездку","Restore trip")).setView(fields)
                .setNegativeButton(tr("Отмена","Cancel"),null).setPositiveButton(tr("Открыть","Open"),null).create();
        dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            String typed=key.getText().toString().trim();
            String embedded=keyFrom(typed);
            final String session=embedded!=null?embedded:typed;
            if (session.isEmpty()) {key.setError(tr("Введите ключ","Enter an access key"));return;}
            if (!canChange()) return; // keep the dialog and the typed key until Atlas is free
            String title=label.getText().toString().trim();
            if (title.isEmpty()) title=tr("Восстановленная поездка","Restored trip");
            final String savedTitle=title;
            key.setText("");dialog.dismiss();
            AtlasApi api=api();TripStore store=state.store;
            work(tr("Проверяем доступ…","Checking access…"),false,()->saveResponse(store,savedTitle,api.getTrip(session)),(s,saved)->{
                applySaved(s,saved);s.tab=TRIP;s.notice=tr(s,"Поездка открыта и сохранена на телефоне.","Trip opened and saved on this phone.");
            });
        }));
        dialog.show();
    }

    /** The name lives only on this phone; the server never sees it. */
    private void renameTrip() {
        final TripRecord record=current();
        if (record==null || !canChange()) return;
        LinearLayout fields=vertical(); fields.setPadding(dp(24),dp(8),dp(24),0);
        final EditText name=field(tr("Название поездки","Trip name"),false);
        name.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        name.setText(record.label);
        add(fields,name,0,8);
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle(tr("Переименовать поездку","Rename trip")).setView(fields)
                .setNegativeButton(tr("Отмена","Cancel"),null).setPositiveButton(tr("Сохранить","Save"),null).create();
        dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            final String title=name.getText().toString().trim();
            if (title.isEmpty()) {name.setError(tr("Введите название","Enter a name"));return;}
            if (!canChange()) return;
            dialog.dismiss();
            final TripStore store=state.store;
            work(tr("Сохраняем…","Saving…"),false,()->{
                // Save the snapshot that is on disk now: a silent refresh may have replaced the one the dialog saw.
                JSONObject latest=record.trip;
                for (TripRecord stored:store.list()) if (stored.session.equals(record.session)) latest=stored.trip;
                TripRecord saved=store.save(title,record.session,latest);
                return new Saved(saved,store.list(),null,null);
            },(s,saved)->{
                s.trips=saved.records;
                s.notice=tr(s,"Название изменено.","Trip renamed.");
            });
        }));
        dialog.show();
    }

    private void deleteTrip() {
        TripRecord record=current();
        if (record==null || !canChange()) return;
        new AlertDialog.Builder(this).setTitle(tr("Удалить поездку?","Delete this trip?"))
                .setMessage(record.label+"\n\n"+tr("Atlas получит запрос на удаление поездки и закроет доступ по её ключу. Копия на этом телефоне будет удалена. Сведения о транзакциях у поставщиков могут сохраняться, если такие транзакции были. Это не отменяет билеты и бронирования у поставщиков.",
                        "Atlas will receive a request to delete this trip and revoke its access key. The saved copy on this phone will be removed. Provider transaction records, if any, may be retained. This does not cancel tickets or bookings with providers."))
                .setNegativeButton(tr("Оставить","Keep"),null)
                .setPositiveButton(tr("Удалить поездку","Delete trip"),(d,w)->{
                    AtlasApi api=api();TripStore store=state.store;final Context app=getApplicationContext();
                    work(tr("Удаляем поездку…","Deleting trip…"),false,()->{
                        api.deleteTrip(record.session);
                        store.remove(record.id);
                        app.getSharedPreferences("atlas_checklists",MODE_PRIVATE).edit().remove(record.id).apply();
                        app.getSharedPreferences("atlas_notes",MODE_PRIVATE).edit().remove(record.id).apply();
                        CaptureProvider.clearCalendar(app);
                        return store.list();
                    },(s,records)->{
                        s.trips=records;select(s,records.isEmpty()?null:records.get(0).id);
                        s.tab=TODAY;s.notice=tr(s,"Доступ к поездке закрыт, копия с этого телефона удалена.","Trip access revoked and the saved copy removed from this phone.");
                    });
                }).show();
    }

    private void showTripChooser() {
        if (!canChange()) return;
        List<TripRecord> records=new ArrayList<>(state.trips);
        String[] names=new String[records.size()+1];
        for (int i=0;i<records.size();i++) names[i]=records.get(i).label;
        names[names.length-1]=tr("＋ Новая поездка","＋ New trip");
        new AlertDialog.Builder(this).setTitle(tr("Ваши поездки","Your trips"))
                .setItems(names,(d,which)->{
                    if (which==records.size()) newTrip();
                    else {select(state,records.get(which).id);state.tab=TRIP;state.notice="";state.lastMobility=null;state.mobilityPlanKey=null;redraw();}
                }).setNegativeButton(tr("Закрыть","Close"),null).show();
    }

    private void newTrip() {
        if (!canChange()) return;
        select(state,null);state.tab=IMPORT;state.notice="";state.lastMobility=null;state.mobilityPlanKey=null;
        state.uncertainImport=false;state.uncertainSession=null;
        redraw();
    }

    private boolean canChange() {
        if (state.busy || !state.loaded) return false;
        if (state.uncertainPlan) {notice(tr("Сначала обновите поездку: предыдущий ответ сервера был потерян.","Refresh the trip first: the previous server response was lost."),true);return false;}
        if (state.pendingSave!=null) {notice(tr("Сначала сохраните полученную поездку на телефон.","Save the received trip to this phone first."),true);return false;}
        return true;
    }

    private void showTab(int tab) {
        if (state.busy) return;
        state.tab=tab;state.notice="";redraw();
    }

    private void notice(String message,boolean error) {
        state.notice=message;state.noticeError=error;redraw();
    }

    /**
     * Asks the server for a live reading of this flight. The answer is shown, never saved, and the
     * booking's own status does not change. Without a connected data service a web search opens.
     */
    private void checkFlightStatus(String key,String query) {
        TripRecord record=current();
        final String search="https://www.google.com/search?q="+Uri.encode(query);
        if (record==null||liveStatusOff) { openExternal(search); return; }
        final String session=record.session;
        final AtlasApi api=api();
        work(tr("Запрашиваем статус рейса…","Checking flight status…"),false,()->{
            try { return (Object) api.flightStatus(session,key); }
            catch (AtlasApi.ApiException refused) {
                // No service on this server, or a server from before this route existed: the web search
                // this button used to open is still the useful answer.
                if ("flight_status_unavailable".equals(refused.code)) return Boolean.TRUE;
                if ("http_404".equals(refused.code)||"http_405".equals(refused.code)) return Boolean.FALSE;
                return refused.getMessage()==null?"":refused.getMessage();
            }
        },(s,value)->{
            MainActivity owner=s.owner.get();
            if (owner==null||owner.isFinishing()||owner.isDestroyed()) return;
            owner.showFlightStatus(value,query,search);
        });
    }

    private void showFlightStatus(Object value,String query,String search) {
        if (value instanceof Boolean) { if ((Boolean) value) liveStatusOff=true; openExternal(search); return; }
        String body=value instanceof JSONObject?TripActions.liveStatus((JSONObject) value,ru()):String.valueOf(value);
        if (body.isEmpty()) body=tr("Не удалось получить статус рейса от сервера.","The flight status could not be read from the server.");
        new AlertDialog.Builder(this).setTitle(query).setMessage(body)
                .setPositiveButton(tr("Понятно","OK"),null)
                .setNeutralButton(tr("Искать в интернете","Search the web"),(d,w)->openExternal(search)).show();
    }

    private void openExternal(String address) {
        if (state.busy) return;
        try { startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(address))); }
        catch (ActivityNotFoundException error) {notice(tr("На устройстве нет приложения для открытия этой ссылки.","No app is available to open this link."),true);}
    }

    private void addNavigation() {
        navBar=horizontal();navBar.setPadding(dp(6),dp(7),dp(6),dp(7));
        navBar.setBackground(shape(SURFACE,26,LINE));
        int[] tabs={TODAY,TRIP,IMPORT,EXPLORE,SETTINGS};
        String[] labels={tr("Сегодня","Today"),tr("Поездка","Trip"),tr("Импорт","Import"),tr("Обзор","Explore"),tr("Настройки","Settings")};
        for (int i=0;i<tabs.length;i++) {
            final int tab=tabs[i];
            LinearLayout cell=vertical();cell.setGravity(Gravity.CENTER);
            cell.setPadding(dp(2),dp(8),dp(2),dp(6));
            cell.setBackground(new RippleDrawable(ColorStateList.valueOf(LINE),shape(state.tab==tab?SELECTED:SURFACE,20,Color.TRANSPARENT),null));
            cell.setClickable(true);cell.setFocusable(true);cell.setEnabled(!state.busy);
            cell.setAlpha(state.busy?0.55f:1f);cell.setContentDescription(labels[i]);
            cell.setOnClickListener(v->showTab(tab));
            cell.addView(new AtlasIcon(this,tab,state.tab==tab?INK:MUTED),new LinearLayout.LayoutParams(dp(23),dp(23)));
            TextView label=text(labels[i],10,state.tab==tab?INK:MUTED);label.setGravity(Gravity.CENTER);
            add(cell,label,4,0);
            navBar.addView(cell,new LinearLayout.LayoutParams(0,-2,1));
        }
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(dp(14),dp(6),dp(14),dp(12));
        root.addView(navBar,p);
    }

    private LinearLayout vertical() {LinearLayout v=new LinearLayout(this);v.setOrientation(LinearLayout.VERTICAL);return v;}
    private LinearLayout horizontal() {LinearLayout v=new LinearLayout(this);v.setOrientation(LinearLayout.HORIZONTAL);v.setGravity(Gravity.CENTER_VERTICAL);return v;}
    private GradientDrawable shape(int color,int radius,int border) {
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));
        if (border!=Color.TRANSPARENT) d.setStroke(dp(1),border);
        return d;
    }
    private LinearLayout card() {LinearLayout c=vertical();c.setPadding(dp(18),dp(18),dp(18),dp(18));c.setBackground(shape(SURFACE,20,LINE));return c;}
    private TextView text(String value,float size,int color) {
        TextView v=new TextView(this);v.setText(value);v.setTextSize(size);v.setTextColor(color);
        v.setLineSpacing(dp(3),1);v.setIncludeFontPadding(false);return v;
    }
    private TextView serif(String value,int size) {TextView t=text(value,size,INK);t.setTypeface(Typeface.create("serif",Typeface.NORMAL));return t;}
    private void heading(String value) {add(body,serif(value,33),0,18);}
    private void eyebrow(String value) {TextView v=text(value,11,MUTED);v.setLetterSpacing(.13f);v.setTypeface(Typeface.DEFAULT,Typeface.BOLD);add(body,v,0,14);}
    private void paragraph(String value) {add(body,text(value,15,MUTED),0,15);}
    private void section(String value) {add(body,serif(value,24),18,15);}
    private void label(String value) {add(body,text(value,13,INK),0,8);}
    private void add(LinearLayout parent,View child,int top,int bottom) {
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,dp(top),0,dp(bottom));parent.addView(child,p);
    }
    private void paint(Button b,boolean primary) {
        b.setTextColor(primary?SURFACE:INK);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(primary?0x557a979e:LINE),shape(primary?INK:SURFACE,14,primary?Color.TRANSPARENT:LINE),null));
    }
    private Button button(String title,boolean primary,Runnable action) {
        Button b=new Button(this);b.setText(title);b.setTextSize(15);b.setTextColor(primary?SURFACE:INK);
        b.setAllCaps(false);b.setTypeface(Typeface.DEFAULT,Typeface.NORMAL);b.setMinHeight(dp(50));b.setMinimumHeight(dp(50));
        b.setPadding(dp(16),dp(10),dp(16),dp(10));b.setStateListAnimator(null);
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(primary?0x557a979e:LINE),shape(primary?INK:SURFACE,14,primary?Color.TRANSPARENT:LINE),null));
        b.setEnabled(state==null||!state.busy);b.setAlpha(b.isEnabled()?1f:.55f);b.setOnClickListener(v->{if (action!=null) action.run();});return b;
    }
    private EditText field(String hint,boolean multiline) {
        EditText v=new EditText(this);v.setTextSize(16);v.setTextColor(INK);v.setHintTextColor(MUTED);v.setHint(hint);
        v.setPadding(dp(15),dp(14),dp(15),dp(14));v.setGravity(Gravity.TOP|Gravity.START);
        v.setInputType(InputType.TYPE_CLASS_TEXT|(multiline?InputType.TYPE_TEXT_FLAG_MULTI_LINE:InputType.TYPE_TEXT_FLAG_CAP_SENTENCES));
        v.setSingleLine(!multiline);v.setBackground(shape(SURFACE,14,LINE));v.setEnabled(!state.busy);
        v.setSaveEnabled(false);
        if (Build.VERSION.SDK_INT>=26) v.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        return v;
    }
    private interface Changed {void value(String value);}
    private void watch(EditText field,Changed changed) {
        field.addTextChangedListener(new TextWatcher(){
            @Override public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            @Override public void onTextChanged(CharSequence s,int start,int before,int count){changed.value(s.toString());}
            @Override public void afterTextChanged(Editable e){}
        });
    }
    private void showStorageFailure() {
        LinearLayout view=new LinearLayout(this);view.setOrientation(LinearLayout.VERTICAL);view.setPadding(dp(24),dp(80),dp(24),dp(24));view.setBackgroundColor(BACKGROUND);
        view.addView(text("Atlas",32,INK));
        view.addView(text("Не удалось открыть защищённое хранилище. Проверьте блокировку экрана и свободное место, затем откройте Atlas снова.\n\nSecure storage could not be opened. Check your screen lock and free space, then open Atlas again.",16,ERROR));
        setContentView(view);
    }
}
