package com.korsakovgroup.atlas.data;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.Key;
import java.security.KeyStore;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Encrypted, atomic, device-private snapshot vault. Call on the application's IO executor. */
public final class TripStore {
    public static final int MAX_RECORDS = 100;
    private static final int MAX_FILE_BYTES = 8 * 1024 * 1024;
    private static final byte[] MAGIC = new byte[] { 'A', 'T', 'L', 'A', 'S', 'V', '1', 0 };
    private static final String KEY_ALIAS = "com.korsakovgroup.atlas.native.trips.v1";
    private static final int IV_BYTES = 12;
    private static final Object VAULT_LOCK = new Object();
    private final AtomicFile file;

    public TripStore(Context context) {
        Context app = context.getApplicationContext();
        file = new AtomicFile(new File(app.getNoBackupFilesDir(), "atlas-private-trips.v1"));
    }

    public synchronized List<TripRecord> list() throws IOException {
        synchronized (VAULT_LOCK) {
            List<TripRecord> records = read();
            records.sort(Comparator.comparingLong((TripRecord record) -> record.updatedAt).reversed());
            return Collections.unmodifiableList(records);
        }
    }

    /** Upsert only by the server bearer token; independent trips keep independent access keys. */
    public synchronized TripRecord save(String label, String session, JSONObject trip) throws IOException {
        synchronized (VAULT_LOCK) { return saveLocked(label, session, trip); }
    }

    private TripRecord saveLocked(String label, String session, JSONObject trip) throws IOException {
        if (!WireRules.validToken(session) || trip == null) throw new IOException("Invalid trip record");
        if (trip.toString().getBytes(StandardCharsets.UTF_8).length > WireRules.MAX_RESPONSE_BYTES) {
            throw new IOException("Trip snapshot is too large");
        }
        List<TripRecord> records = read();
        String id = UUID.randomUUID().toString();
        int index = -1;
        for (int i = 0; i < records.size(); i++) {
            if (records.get(i).session.equals(session)) { index = i; id = records.get(i).id; break; }
        }
        if (index < 0 && records.size() >= MAX_RECORDS) throw new IOException("The local trip limit has been reached");
        TripRecord fresh;
        try { fresh = new TripRecord(id, label, session, trip, System.currentTimeMillis()); }
        catch (IllegalArgumentException invalid) { throw new IOException("Invalid trip record"); }
        if (index < 0) records.add(fresh); else records.set(index, fresh);
        write(records);
        return fresh;
    }

    /** The caller must confirm server deletion before invoking this for a server-owned trip. */
    public synchronized void remove(String id) throws IOException {
        synchronized (VAULT_LOCK) {
            if (id == null || id.isEmpty()) throw new IOException("Invalid local trip id");
            List<TripRecord> records = read();
            boolean changed = records.removeIf(record -> record.id.equals(id));
            if (changed) write(records);
        }
    }

    private List<TripRecord> read() throws IOException {
        byte[] encrypted;
        try (FileInputStream input = file.openRead()) {
            encrypted = readBounded(input, MAX_FILE_BYTES);
        } catch (FileNotFoundException absent) {
            if (!file.getBaseFile().exists() && !new File(file.getBaseFile().getPath() + ".bak").exists()) {
                return new ArrayList<>();
            }
            throw new IOException("Saved trips could not be opened");
        }
        if (encrypted.length < MAGIC.length + IV_BYTES + 16
                || !Arrays.equals(MAGIC, Arrays.copyOf(encrypted, MAGIC.length))) {
            throw new IOException("Saved trips are unreadable; existing data has been kept");
        }
        byte[] plain = null;
        try {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(false),
                    new GCMParameterSpec(128, encrypted, MAGIC.length, IV_BYTES));
            cipher.updateAAD(MAGIC);
            plain = cipher.doFinal(encrypted, MAGIC.length + IV_BYTES,
                    encrypted.length - MAGIC.length - IV_BYTES);
            JSONObject root = new JSONObject(new String(plain, StandardCharsets.UTF_8));
            if (root.optInt("version", 0) != 1 || !(root.opt("trips") instanceof JSONArray)) {
                throw new JSONException("Unsupported vault format");
            }
            JSONArray items = root.getJSONArray("trips");
            if (items.length() > MAX_RECORDS) throw new JSONException("Too many saved trips");
            List<TripRecord> records = new ArrayList<>();
            Set<String> ids = new HashSet<>();
            Set<String> sessions = new HashSet<>();
            for (int i = 0; i < items.length(); i++) {
                TripRecord record = TripRecord.fromJson(items.getJSONObject(i));
                if (!ids.add(record.id) || !sessions.add(record.session)) throw new JSONException("Duplicate trip record");
                records.add(record);
            }
            return records;
        } catch (GeneralSecurityException | JSONException | RuntimeException invalid) {
            // Never overwrite, silently reset, or generate a new key for an unreadable vault.
            throw new IOException("Saved trips could not be decrypted; existing data has been kept");
        } finally {
            if (plain != null) Arrays.fill(plain, (byte) 0);
        }
    }

    private void write(List<TripRecord> records) throws IOException {
        byte[] plain = null;
        byte[] encrypted;
        try {
            JSONArray items = new JSONArray();
            for (TripRecord record : records) items.put(record.toJson());
            plain = new JSONObject().put("version", 1).put("trips", items).toString()
                    .getBytes(StandardCharsets.UTF_8);
            if (plain.length > MAX_FILE_BYTES - MAGIC.length - IV_BYTES - 16) throw new IOException("Saved trips exceed the local size limit");
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key(true));
            cipher.updateAAD(MAGIC);
            byte[] iv = cipher.getIV();
            if (iv == null || iv.length != IV_BYTES) throw new GeneralSecurityException("Unexpected nonce length");
            byte[] payload = cipher.doFinal(plain);
            encrypted = new byte[MAGIC.length + iv.length + payload.length];
            System.arraycopy(MAGIC, 0, encrypted, 0, MAGIC.length);
            System.arraycopy(iv, 0, encrypted, MAGIC.length, iv.length);
            System.arraycopy(payload, 0, encrypted, MAGIC.length + iv.length, payload.length);
        } catch (GeneralSecurityException | JSONException | RuntimeException invalid) {
            throw new IOException("Could not secure saved trips; existing data has been kept");
        } finally {
            if (plain != null) Arrays.fill(plain, (byte) 0);
        }
        FileOutputStream output = null;
        try {
            output = file.startWrite();
            output.write(encrypted);
            file.finishWrite(output);
            output = null;
            // AtomicFile reports some sync/rename failures only through platform logging.
            // Read back the encrypted bytes before allowing a success callback.
            try (FileInputStream committed = file.openRead()) {
                if (!Arrays.equals(encrypted, readBounded(committed, MAX_FILE_BYTES))) {
                    throw new IOException("Saved snapshot was not confirmed");
                }
            }
        } catch (IOException failure) {
            if (output != null) file.failWrite(output);
            throw new IOException("Could not save trips; existing data has been kept");
        }
    }

    private SecretKey key(boolean allowCreate) throws GeneralSecurityException, IOException {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        Key existing = store.getKey(KEY_ALIAS, null);
        if (existing instanceof SecretKey) return (SecretKey) existing;
        if (existing != null || !allowCreate) throw new GeneralSecurityException("Trip key is unavailable");
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .setRandomizedEncryptionRequired(true)
                .setUserAuthenticationRequired(false)
                .build());
        return generator.generateKey();
    }

    private static byte[] readBounded(FileInputStream input, int limit) throws IOException {
        ByteArrayOutputStream output = new ByteArrayOutputStream(4096);
        byte[] bytes = new byte[8192];
        int count;
        while ((count = input.read(bytes)) != -1) {
            if (count > limit - output.size()) throw new IOException("Saved trips exceed the local size limit");
            output.write(bytes, 0, count);
        }
        return output.toByteArray();
    }
}
