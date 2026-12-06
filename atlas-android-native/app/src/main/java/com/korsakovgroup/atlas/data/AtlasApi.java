package com.korsakovgroup.atlas.data;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.json.JSONTokener;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.TimeZone;

import javax.net.ssl.HttpsURLConnection;

/** Native HTTPS client for the existing Atlas API; no browser, cookies or raw-data logs. */
public final class AtlasApi {
    public static final String ORIGIN = "https://atlas.korsakovgroup.com";
    private final String defaultLanguage;
    private final String defaultTimezone;

    public AtlasApi() {
        this(Locale.getDefault().getLanguage(), TimeZone.getDefault().getID());
    }

    public AtlasApi(String language, String timezone) {
        defaultLanguage = WireRules.language(language);
        defaultTimezone = WireRules.validTimezone(timezone) ? timezone : "UTC";
    }

    public static final class Result {
        public final String session;
        public final JSONObject trip;
        public final JSONArray understood;
        public final JSONObject mobility;
        private Result(String session, JSONObject trip, JSONArray understood, JSONObject mobility) {
            this.session = session;
            this.trip = trip;
            this.understood = understood;
            this.mobility = mobility;
        }
    }

    public static final class ApiException extends IOException {
        public final int status;
        public final String code;
        public final boolean outcomeUncertain;
        /** The server could not read the document itself but offers assisted (AI) reading on request. */
        public final boolean assistAvailable;

        public ApiException(int status, String code, boolean outcomeUncertain, String message) {
            this(status, code, outcomeUncertain, false, message);
        }

        public ApiException(int status, String code, boolean outcomeUncertain, boolean assistAvailable, String message) {
            super(message);
            this.status = status;
            this.code = code;
            this.outcomeUncertain = outcomeUncertain;
            this.assistAvailable = assistAvailable;
        }
    }

    public Result getTrip(String session) throws IOException {
        return getTrip(session, defaultLanguage);
    }

    public Result getTrip(String session, String language) throws IOException {
        requireToken(session, language);
        return result(request("GET", "/demo/trip", null, "application/json", session,
                language, null, false), session, false, language);
    }

    /** What the server can do right now (text recognition, assisted reading, live flight status).
     *  Sends nothing about the traveller; needs no trip. */
    public JSONObject capabilities() throws IOException {
        return request("GET", "/demo/capabilities", null, "application/json", null, defaultLanguage, null, false);
    }

    /** A new server trip filled with Atlas's own fictional sample bookings; nothing is uploaded. */
    public Result sampleTrip() throws IOException {
        return result(request("GET", "/demo/sample", null, "application/json", null,
                defaultLanguage, null, false), null, true, defaultLanguage);
    }

    public Result importText(String session, String text) throws IOException {
        return importText(session, text, defaultLanguage, defaultTimezone);
    }

    public Result importText(String session, String text, String language, String timezone) throws IOException {
        return importText(session, text, language, timezone, false);
    }

    /**
     * {@code assist} states the traveller's explicit consent, for this one request, to send a document
     * Atlas's own parsers cannot read to the AI model configured on the server. Never set it silently.
     */
    public Result importText(String session, String text, boolean assist) throws IOException {
        return importText(session, text, defaultLanguage, defaultTimezone, assist);
    }

    public Result importText(String session, String text, String language, String timezone,
                             boolean assist) throws IOException {
        requireOptionalToken(session, language);
        if (!WireRules.validText(text)) throw error(400, "invalid_text", false, language);
        try {
            JSONObject payload = new JSONObject().put("text", text);
            if (session != null) payload.put("session", session);
            if (WireRules.validTimezone(timezone)) payload.put("client_timezone", timezone);
            if (assist) payload.put("assist", true);
            byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
            if (body.length > WireRules.MAX_TEXT_BYTES + 4096) throw error(413, "text_too_large", false, language);
            return result(request("POST", "/demo/import", body, "application/json; charset=utf-8",
                    null, language, null, assist), session, true, language);
        } catch (JSONException error) {
            throw error(400, "invalid_text", false, language);
        }
    }

    public Result importPdf(String session, byte[] pdf) throws IOException {
        return importPdf(session, pdf, defaultLanguage, defaultTimezone);
    }

    public Result importPdf(String session, byte[] pdf, String language, String timezone) throws IOException {
        return importPdf(session, pdf, language, timezone, false);
    }

    public Result importPdf(String session, byte[] pdf, boolean assist) throws IOException {
        return importPdf(session, pdf, defaultLanguage, defaultTimezone, assist);
    }

    public Result importPdf(String session, byte[] pdf, String language, String timezone,
                            boolean assist) throws IOException {
        requireOptionalToken(session, language);
        if (pdf != null && pdf.length > WireRules.MAX_PDF_BYTES) throw error(413, "pdf_too_large", false, language);
        if (!WireRules.validPdf(pdf)) throw error(422, "pdf_invalid", false, language);
        return result(request("POST", "/demo/import/pdf", pdf, "application/pdf", session,
                language, timezone, assist), session, true, language);
    }

    /** A JPEG, PNG or WebP photo or screenshot; the server reads it with its own text recognition. */
    public Result importImage(String session, byte[] image, boolean assist) throws IOException {
        requireOptionalToken(session, defaultLanguage);
        if (image != null && image.length > WireRules.MAX_IMAGE_BYTES) throw error(413, "image_too_large", false, defaultLanguage);
        String type = WireRules.imageType(image);
        if (type == null) throw error(422, "image_invalid", false, defaultLanguage);
        return result(request("POST", "/demo/import/image", image, type, session,
                defaultLanguage, defaultTimezone, assist), session, true, defaultLanguage);
    }

    /**
     * A live reading for one flight of this trip from the server's flight data service. Read only:
     * the server stores nothing and the trip does not change, so a failure is never "uncertain".
     */
    public JSONObject flightStatus(String session, String key) throws IOException {
        requireToken(session, defaultLanguage);
        if (key == null || key.isEmpty() || key.length() > 512) throw error(404, "flight_status_no_flight", false, defaultLanguage);
        try {
            byte[] body = new JSONObject().put("key", key).toString().getBytes(StandardCharsets.UTF_8);
            JSONObject status = request("POST", "/demo/flight-status", body, "application/json; charset=utf-8",
                    session, defaultLanguage, null, false).optJSONObject("status");
            if (status == null) throw error(0, "invalid_response", false, defaultLanguage);
            return status;
        } catch (ApiException refused) {
            if (!refused.outcomeUncertain) throw refused;
            throw new ApiException(refused.status, refused.code, false, refused.getMessage());
        } catch (JSONException invalid) {
            throw error(0, "invalid_response", false, defaultLanguage);
        }
    }

    /**
     * Erases one booking from the trip on the server at the traveller's explicit request and returns
     * the trip as it is afterwards. Never retried automatically.
     */
    public Result removeItem(String session, String key) throws IOException {
        requireToken(session, defaultLanguage);
        if (key == null || key.isEmpty() || key.length() > 512) throw error(404, "item_not_found", false, defaultLanguage);
        try {
            JSONObject payload = new JSONObject().put("session", session).put("key", key);
            return result(request("POST", "/demo/item/remove", payload.toString().getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", session, defaultLanguage, defaultTimezone, false),
                    session, false, defaultLanguage);
        } catch (JSONException invalid) {
            throw error(400, "invalid_text", false, defaultLanguage);
        }
    }

    public void deleteTrip(String session) throws IOException {
        deleteTrip(session, defaultLanguage);
    }

    public void deleteTrip(String session, String language) throws IOException {
        requireToken(session, language);
        try {
            JSONObject payload = new JSONObject().put("session", session);
            JSONObject reply = request("POST", "/demo/reset",
                    payload.toString().getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", null, language, null, false);
            if (!Boolean.TRUE.equals(reply.opt("ok"))) throw error(0, "reset_unconfirmed", true, language);
        } catch (JSONException error) {
            throw error(0, "reset_unconfirmed", true, language);
        }
    }


    public enum PlanAction { ROLE, DATE, STAY_INTENT, ORIGIN, ARRIVAL_TIME, ROUTE, MOBILITY }

    /** Mutate only a named server plan with explicit user consent; no automatic retry on timeout. */
    public Result updatePlan(String session, String planKey, PlanAction action, Object value) throws IOException {
        requireToken(session, defaultLanguage);
        if (planKey == null || planKey.trim().isEmpty() || planKey.length() > 512 ||
                planKey.indexOf('\n') >= 0 || planKey.indexOf('\r') >= 0 || action == null)
            throw error(400, "invalid_text", false, defaultLanguage);
        final String route;
        final String field;
        switch (action) {
            case ROLE: route="/demo/plan/role"; field="role"; break;
            case DATE: route="/demo/plan/date"; field="value"; break;
            case STAY_INTENT: route="/demo/plan/stay-intent"; field="value"; break;
            case ORIGIN: route="/demo/plan/origin"; field="origin"; break;
            case ARRIVAL_TIME: route="/demo/plan/arrival-time"; field="value"; break;
            case ROUTE: route="/demo/plan/route"; field=null; break;
            case MOBILITY: route="/demo/plan/mobility"; field=null; break;
            default: throw error(400, "invalid_text", false, defaultLanguage);
        }
        if (action == PlanAction.STAY_INTENT) {
            if (!(value instanceof Boolean)) throw error(400, "invalid_text", false, defaultLanguage);
        } else if (field != null) {
            if (!(value instanceof String) || ((String) value).trim().isEmpty() ||
                    ((String) value).length()>240) throw error(400, "invalid_text", false, defaultLanguage);
        }
        try {
            JSONObject payload=new JSONObject().put("session",session).put("plan_key",planKey);
            if(field!=null)payload.put(field,value);
            return result(request("POST",route,payload.toString().getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8",session,defaultLanguage,defaultTimezone,false),session,false,defaultLanguage);
        } catch(ApiException rejected) {
            if (action == PlanAction.DATE && rejected.status == 400)
                throw error(400, "plan_date_invalid", false, defaultLanguage);
            throw rejected;
        } catch(JSONException exception) {
            throw error(400, "invalid_text", false, defaultLanguage);
        }
    }

    private static void requireToken(String token, String language) throws ApiException {
        if (!WireRules.validToken(token)) throw error(400, "invalid_session", false, language);
    }

    private static void requireOptionalToken(String token, String language) throws ApiException {
        if (token != null) requireToken(token, language);
    }

    private static Result result(JSONObject envelope, String expectedSession, boolean isImport,
                                 String language) throws ApiException {
        JSONArray outcomes = new JSONArray();
        if (isImport) {
            Object value = envelope.opt("understood");
            if (value instanceof JSONObject) outcomes.put(value);
            else if (value instanceof JSONArray) outcomes = (JSONArray) value;
            else throw error(0, "invalid_response", true, language);
            String[] dispositionValues = new String[outcomes.length()];
            String refusedCode = "unreadable";
            boolean assistOffered = false;
            for (int i = 0; i < outcomes.length(); i++) {
                JSONObject card = outcomes.optJSONObject(i);
                String outcome = card == null ? "" : card.optString("outcome", "");
                dispositionValues[i] = outcome;
                if ("ambiguous".equals(outcome)) refusedCode = "ambiguous";
                if ("unreadable".equals(outcome) && Boolean.TRUE.equals(card.opt("assist_available"))) assistOffered = true;
            }
            WireRules.ImportDisposition disposition = WireRules.importDisposition(dispositionValues);
            if (disposition == WireRules.ImportDisposition.INVALID) throw error(0, "invalid_response", true, language);
            if (disposition == WireRules.ImportDisposition.REFUSED) {
                ApiException refused = error(422, refusedCode, false, language);
                if (!assistOffered || !"unreadable".equals(refusedCode)) throw refused;
                throw new ApiException(422, refusedCode, false, true, refused.getMessage());
            }
        }
        Object rawSession = envelope.opt("session");
        String session = rawSession instanceof String ? (String) rawSession : null;
        JSONObject trip = envelope.optJSONObject("trip");
        if (!WireRules.validToken(session) || trip == null
                || (expectedSession != null && !expectedSession.equals(session))
                || !(trip.opt("bookings") instanceof JSONArray)
                || !(trip.opt("days") instanceof JSONArray)
                || !(trip.opt("attention") instanceof JSONArray)) {
            throw error(0, "invalid_response", isImport, language);
        }
        return new Result(session, trip, outcomes, envelope.optJSONObject("mobility"));
    }

    private static JSONObject request(String method, String path, byte[] body, String contentType,
                                      String session, String language, String timezone,
                                      boolean assist) throws IOException {
        HttpsURLConnection connection = null;
        boolean mutation = !"GET".equals(method);
        try {
            // Paths are internal constants. Never accept a caller-supplied destination or redirect.
            connection = (HttpsURLConnection) new URL(ORIGIN + path).openConnection();
            connection.setInstanceFollowRedirects(false);
            connection.setConnectTimeout(12_000);
            // Text recognition and assisted reading are slower than the deterministic parsers.
            boolean slow = assist || (body != null && !contentType.startsWith("application/json"));
            connection.setReadTimeout(slow ? 150_000 : 30_000);
            connection.setUseCaches(false);
            connection.setRequestMethod(method);
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("Accept-Encoding", "identity");
            connection.setRequestProperty("X-Atlas-Language", WireRules.language(language));
            connection.setRequestProperty("Cache-Control", "no-store");
            connection.setRequestProperty("Cookie", "");
            connection.setRequestProperty("Referer", "");
            if (session != null) connection.setRequestProperty("Authorization", "Bearer " + session);
            if (WireRules.validTimezone(timezone)) connection.setRequestProperty("X-Atlas-Timezone", timezone);
            if (assist && body != null && !contentType.startsWith("application/json")) connection.setRequestProperty("X-Atlas-Assist", "allow");
            if (body != null) {
                connection.setRequestProperty("Content-Type", contentType);
                connection.setFixedLengthStreamingMode(body.length);
                connection.setDoOutput(true);
                try (OutputStream output = connection.getOutputStream()) { output.write(body); }
            }
            int status = connection.getResponseCode();
            if (status >= 300 && status < 400) throw error(status, "redirect_refused", mutation, language);
            String mime = connection.getContentType();
            if (status < 200 || status >= 300) {
                String code = "http_" + status;
                if (mime != null && mime.toLowerCase(Locale.ROOT).startsWith("application/json")) {
                    try (InputStream input = connection.getErrorStream()) {
                        if (input != null) {
                            JSONObject json = parse(readBounded(input, 16 * 1024));
                            Object supplied = json.opt("code");
                            if (supplied instanceof String && knownErrorCode((String) supplied)) code = (String) supplied;
                        }
                    } catch (IOException | JSONException ignored) {
                        // Never echo untrusted HTML, stack traces or request bodies in an error.
                    }
                }
                // A named refusal is the server's own statement that nothing was changed.
                boolean named = code.startsWith("ocr_") || code.startsWith("image_") || code.startsWith("flight_status_") || "assist_unavailable".equals(code);
                throw error(status, code, mutation && status >= 500 && !named, language);
            }
            if (mime == null || !mime.toLowerCase(Locale.ROOT).startsWith("application/json")) {
                throw error(status, "invalid_response", mutation, language);
            }
            long declared = connection.getContentLengthLong();
            if (declared > WireRules.MAX_RESPONSE_BYTES) throw error(status, "invalid_response", mutation, language);
            try (InputStream input = connection.getInputStream()) {
                return parse(readBounded(input, WireRules.MAX_RESPONSE_BYTES));
            } catch (JSONException invalid) {
                throw error(status, "invalid_response", mutation, language);
            }
        } catch (ApiException explicit) {
            throw explicit;
        } catch (IOException transport) {
            // The server may already have committed a POST even when its reply was lost.
            throw error(0, "network", mutation, language);
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static JSONObject parse(byte[] bytes) throws JSONException {
        JSONTokener tokener = new JSONTokener(new String(bytes, StandardCharsets.UTF_8));
        Object value = tokener.nextValue();
        if (!(value instanceof JSONObject) || tokener.nextClean() != 0) throw new JSONException("Invalid response");
        return (JSONObject) value;
    }

    private static byte[] readBounded(InputStream input, int limit) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream(Math.min(limit, 8192));
        byte[] chunk = new byte[8192];
        int count;
        while ((count = input.read(chunk)) != -1) {
            if (count > limit - output.size()) throw new IOException("Response exceeds limit");
            output.write(chunk, 0, count);
        }
        return output.toByteArray();
    }

    private static boolean knownErrorCode(String code) {
        return "pdf_invalid".equals(code) || "pdf_too_large".equals(code)
                || "pdf_too_many_pages".equals(code) || "pdf_encrypted".equals(code)
                || "pdf_no_text".equals(code) || "pdf_too_much_text".equals(code)
                || "pdf_timeout".equals(code) || "pdf_busy".equals(code)
                || "pdf_content_type".equals(code)
                || "image_invalid".equals(code) || "image_too_large".equals(code)
                || "image_content_type".equals(code) || "ocr_too_many_pages".equals(code)
                || "ocr_no_text".equals(code) || "ocr_timeout".equals(code) || "ocr_busy".equals(code)
                || "ocr_unavailable".equals(code) || "ocr_failed".equals(code)
                || "assist_unavailable".equals(code)
                || "flight_status_unavailable".equals(code) || "flight_status_no_flight".equals(code)
                || "flight_status_not_identified".equals(code) || "flight_status_window".equals(code)
                || "flight_status_failed".equals(code) || "flight_status_not_found".equals(code)
                || "item_not_found".equals(code) || "item_not_removable".equals(code)
                || "plan_date_invalid".equals(code);
    }

    private static ApiException error(int status, String code, boolean uncertain, String language) {
        boolean ru = "ru".equals(WireRules.language(language));
        String message;
        switch (code) {
            case "invalid_session": message = ru ? "Неверный ключ доступа к поездке." : "The trip access key is invalid."; break;
            case "invalid_text": message = ru ? "Вставьте текст подтверждения, не более 150 КБ." : "Paste booking text of up to 150 KB."; break;
            case "text_too_large": message = ru ? "Текст слишком большой: предел 150 КБ." : "The text exceeds the 150 KB limit."; break;
            case "unreadable": message = ru ? "Atlas пока не распознал этот формат. Поездка не изменена." : "Atlas could not read this format. No trip data changed."; break;
            case "ambiguous": message = ru ? "Не удалось определить, к какой брони относится изменение. Поездка не изменена." : "Atlas could not identify which booking this changes. No trip data changed."; break;
            case "plan_date_invalid": message = ru ? "Не удалось сохранить дату поездки." : "The trip date could not be saved."; break;
            case "pdf_too_large": message = ru ? "PDF больше 5 МБ." : "The PDF exceeds the 5 MB limit."; break;
            case "pdf_too_many_pages": message = ru ? "В PDF больше 20 страниц." : "The PDF exceeds the 20-page limit."; break;
            case "pdf_no_text": message = ru ? "В PDF нет читаемого текста. Вставьте текст подтверждения вручную." : "The PDF has no readable text. Paste the booking text instead."; break;
            case "pdf_encrypted": message = ru ? "PDF защищён паролем. Вставьте текст подтверждения вручную." : "The PDF is password protected. Paste its booking text instead."; break;
            case "pdf_busy": message = ru ? "Обработка PDF занята. Повторите позже." : "PDF processing is busy. Try again later."; break;
            case "pdf_timeout": message = ru ? "Не удалось обработать PDF вовремя. Вставьте текст подтверждения." : "PDF processing timed out. Paste the booking text instead."; break;
            case "pdf_invalid": case "pdf_content_type": case "pdf_too_much_text":
                message = ru ? "Не удалось прочитать этот PDF. Вставьте текст подтверждения." : "This PDF could not be read. Paste the booking text instead."; break;
            case "image_too_large": message = ru ? "Изображение больше 8 МБ." : "The picture exceeds the 8 MB limit."; break;
            case "image_invalid": case "image_content_type":
                message = ru ? "Не удалось открыть изображение. Выберите фото в формате JPEG, PNG или WebP." : "This picture could not be opened. Choose a JPEG, PNG or WebP photo."; break;
            case "ocr_no_text": message = ru ? "На изображении не найден читаемый текст. Сделайте более чёткое фото при хорошем освещении." : "No readable text was found. Try a sharper, well-lit photo."; break;
            case "ocr_too_many_pages": message = ru ? "В отсканированном PDF может быть не больше 10 страниц." : "A scanned PDF can have at most 10 pages."; break;
            case "ocr_timeout": message = ru ? "Распознавание текста заняло слишком много времени. Попробуйте изображение меньше или чётче." : "Text recognition took too long. Try a smaller or sharper picture."; break;
            case "ocr_busy": message = ru ? "Распознавание текста занято. Повторите немного позже." : "Text recognition is busy. Try again shortly."; break;
            case "ocr_unavailable": message = ru ? "Распознавание фото и сканов сейчас недоступно на сервере. Вставьте текст подтверждения." : "Photo and scan recognition is not available on the server right now. Paste the booking text instead."; break;
            case "ocr_failed": message = ru ? "Не удалось распознать текст в документе. Поездка не изменена." : "The text in this document could not be recognised. No trip data changed."; break;
            case "assist_unavailable": message = ru ? "Распознавание с помощью ИИ сейчас недоступно. Поездка не изменена." : "Assisted (AI) reading is not available right now. No trip data changed."; break;
            case "flight_status_unavailable": message = ru ? "Живой статус рейсов на сервере не подключён." : "Live flight status is not connected on the server."; break;
            case "flight_status_no_flight": message = ru ? "Этого рейса больше нет в поездке. Обновите поездку." : "That flight is no longer in this trip. Refresh the trip."; break;
            case "flight_status_not_identified": message = ru ? "В этой брони рейс и аэропорты указаны недостаточно точно для живого статуса." : "This booking does not name the flight and airports precisely enough for a live status."; break;
            case "flight_status_window": message = ru ? "Живой статус доступен за два дня до вылета и до следующего дня после него." : "Live status is available from two days before departure until the day after."; break;
            case "flight_status_failed": message = ru ? "Сервис данных о рейсах не ответил. Повторите через несколько минут." : "The flight data service did not answer. Try again in a few minutes."; break;
            case "flight_status_not_found": message = ru ? "Сервис данных о рейсах не нашёл однозначно подходящий рейс для этой брони." : "The flight data service has no single matching flight for this booking."; break;
            case "item_not_found": message = ru ? "Этой брони уже нет в поездке. Обновите поездку." : "That booking is no longer in this trip. Refresh the trip."; break;
            case "item_not_removable": message = ru ? "Эту запись нельзя убрать таким способом." : "This entry cannot be removed here."; break;
            case "remove_uncertain": message = ru ? "Не удалось подтвердить, что бронь убрана. Обновите поездку и проверьте." : "Atlas could not confirm the booking was removed. Refresh the trip and check."; break;
            case "invalid_response": case "redirect_refused":
                message = ru ? "Сервис вернул неподходящий ответ. Результат не подтверждён." : "The service returned an unexpected response. The result is unconfirmed."; break;
            case "reset_unconfirmed": message = ru ? "Удаление не подтверждено. Доступ к поездке сохранён." : "Deletion was not confirmed. Access to this trip is kept."; break;
            default:
                if (status == 401 || status == 403 || status == 404) {
                    message = ru ? "Доступ к поездке недоступен или истёк." : "Access to this trip is unavailable or has expired.";
                } else if (status == 429) {
                    message = ru ? "Слишком много запросов. Подождите минуту." : "Too many requests. Please wait a minute.";
                } else if (status == 413) {
                    message = ru ? "Документ превышает размер, разрешённый сервером." : "The document exceeds the server's size limit.";
                } else if (status >= 400 && status < 500) {
                    message = ru ? "Сервис не принял документ. Проверьте исходный текст или PDF." : "The service did not accept this document. Check its text or PDF.";
                } else {
                    message = ru ? "Не удалось связаться с Atlas. Проверьте подключение." : "Atlas could not be reached. Check your connection.";
                }
        }
        return new ApiException(status, code, uncertain, message);
    }
}
