package app.learningapp;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** Finds the PC running LearningApp on the same Wi-Fi by asking every address on the network. */
final class Discovery {
    private Discovery() { }

    /** True if url (http://host:port) answers like LearningApp. */
    static boolean isLearningApp(String url, int timeoutMs) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL(url + "/la-hello").openConnection();
            c.setConnectTimeout(timeoutMs);
            c.setReadTimeout(timeoutMs);
            c.setInstanceFollowRedirects(false);
            if (c.getResponseCode() != 200) return false;
            try (InputStream in = c.getInputStream()) {
                byte[] buf = new byte[256];
                int n = in.read(buf);
                return n > 0 && new String(buf, 0, n, "UTF-8").contains("learning-app");
            }
        } catch (Exception e) {
            return false;
        } finally {
            if (c != null) c.disconnect();
        }
    }

    /** Scan the phone's local /24 network(s) on the app port; returns http://ip:port or null. */
    static String scan(long maxMs) {
        List<String> prefixes = new ArrayList<>();
        try {
            for (NetworkInterface nif : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!nif.isUp() || nif.isLoopback()) continue;
                for (InetAddress a : Collections.list(nif.getInetAddresses())) {
                    if (!(a instanceof Inet4Address) || !a.isSiteLocalAddress()) continue;
                    String ip = a.getHostAddress();
                    String prefix = ip.substring(0, ip.lastIndexOf('.') + 1);
                    if (!prefixes.contains(prefix)) prefixes.add(prefix);
                }
            }
        } catch (Exception ignored) { }

        List<String> candidates = new ArrayList<>();
        candidates.add("10.0.2.2");                      // the PC itself when running in the Android emulator
        for (String prefix : prefixes)
            for (int i = 1; i < 255; i++) candidates.add(prefix + i);

        AtomicReference<String> found = new AtomicReference<>();
        ExecutorService pool = Executors.newFixedThreadPool(48);
        for (String ip : candidates) {
            pool.execute(() -> {
                if (found.get() != null) return;
                String url = "http://" + ip + ":" + MainActivity.PORT;
                if (isLearningApp(url, 700)) found.compareAndSet(null, url);
            });
        }
        pool.shutdown();
        try {
            long end = System.currentTimeMillis() + maxMs;
            while (!pool.isTerminated() && found.get() == null && System.currentTimeMillis() < end)
                pool.awaitTermination(100, TimeUnit.MILLISECONDS);
        } catch (InterruptedException ignored) { }
        pool.shutdownNow();
        return found.get();
    }
}
