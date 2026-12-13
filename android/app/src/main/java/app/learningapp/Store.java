package app.learningapp;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** The phone's own files (the copy of the PC's data, the work done without the PC) and the API keys, which are
 *  encrypted with a key that never leaves the Android Keystore. */
final class Store {
    private static final String ALIAS = "koro-keys";
    private final File dir;
    private final SharedPreferences keys;

    Store(Context c) {
        dir = new File(c.getFilesDir(), "koro");
        dir.mkdirs();
        keys = c.getSharedPreferences("koro-keys", Context.MODE_PRIVATE);
    }

    private File file(String name) { return new File(dir, name.replaceAll("[^a-z0-9._-]", "")); }

    synchronized String read(String name) {
        File f = file(name);
        if (!f.exists()) return null;
        try (FileInputStream in = new FileInputStream(f)) {
            byte[] buf = new byte[(int) f.length()];
            int off = 0;
            while (off < buf.length) { int n = in.read(buf, off, buf.length - off); if (n < 0) break; off += n; }
            return new String(buf, 0, off, StandardCharsets.UTF_8);
        } catch (Exception e) { return null; }
    }

    /** Written to a temporary file first, so a crash never leaves half a file. */
    synchronized void write(String name, String text) {
        File f = file(name), tmp = new File(dir, f.getName() + ".tmp");
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            out.write((text == null ? "" : text).getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        } catch (Exception e) { return; }
        if (!tmp.renameTo(f)) { f.delete(); tmp.renameTo(f); }
    }

    private SecretKey secret() throws Exception {
        KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
        ks.load(null);
        if (ks.containsAlias(ALIAS)) return ((KeyStore.SecretKeyEntry) ks.getEntry(ALIAS, null)).getSecretKey();
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
        return g.generateKey();
    }

    synchronized String key(String provider) {
        String stored = keys.getString(provider, null);
        if (stored == null) return "";
        try {
            byte[] all = Base64.decode(stored, Base64.NO_WRAP);
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.DECRYPT_MODE, secret(), new GCMParameterSpec(128, all, 0, 12));
            return new String(c.doFinal(all, 12, all.length - 12), StandardCharsets.UTF_8);
        } catch (Exception e) { return ""; }
    }

    synchronized void setKey(String provider, String key) {
        if (key == null || key.isEmpty()) { keys.edit().remove(provider).apply(); return; }
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding");
            c.init(Cipher.ENCRYPT_MODE, secret());
            byte[] iv = c.getIV(), enc = c.doFinal(key.getBytes(StandardCharsets.UTF_8));
            byte[] all = new byte[iv.length + enc.length];
            System.arraycopy(iv, 0, all, 0, iv.length);
            System.arraycopy(enc, 0, all, iv.length, enc.length);
            keys.edit().putString(provider, Base64.encodeToString(all, Base64.NO_WRAP)).apply();
        } catch (Exception ignored) { }
    }
}
