package app.learningapp;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONObject;

/**
 * LearningApp for Android: a thin native shell around the app running on the user's PC.
 *
 * Everything the user sees is loaded live from the PC (http://PC:8790), so changes made on the PC show up here
 * at once, without updating this app. The shell adds what a browser tab can't: an app icon, full screen and
 * finding the PC on the Wi-Fi by itself.
 */
public class MainActivity extends Activity {
    static final int PORT = 8790;

    private WebView web;
    private FrameLayout root;
    private SharedPreferences prefs;
    private final Handler main = new Handler(Looper.getMainLooper());
    private String server;            // e.g. http://192.168.1.20:8790
    private boolean showingApp;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("la", MODE_PRIVATE);

        // The WebView sits in a frame padded by the system bars and keyboard (a WebView ignores its own padding).
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#000000"));
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#000000"));
        root.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        applyInsets();

        if (BuildConfig.DEBUG_WEBVIEW) WebView.setWebContentsDebuggingEnabled(true);   // test builds only
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);           // always the PC's current version
        s.setUserAgentString(s.getUserAgentString() + " LearningAppApp/1");
        CookieManager.getInstance().setAcceptCookie(true);  // keeps the PIN sign-in

        web.addJavascriptInterface(new Setup(), "ECSetup");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri url = req.getUrl();
                if (server != null && url.toString().startsWith(server)) return false;
                if ("about".equals(url.getScheme())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, url)); } catch (Exception ignored) { }
                return true;        // sources and other links open in the phone's browser
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError error) {
                if (req.isForMainFrame() && showingApp) connect(false);   // the PC went away: look for it again
            }
        });

        if (atLeast(33)) {
            // Android 13+ (and always on 16+) delivers Back here instead of onBackPressed().
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }

        connect(true);
    }

    /* ---------- finding the PC ---------- */

    /** Try the saved address first, then search the Wi-Fi for a PC running LearningApp. */
    void connect(boolean trySaved) {
        showingApp = false;
        showScreen("searching", null);
        final String saved = prefs.getString("server", null);
        new Thread(() -> {
            String found = null;
            if (saved != null && Discovery.isLearningApp(saved, trySaved ? 2500 : 1500)) found = saved;
            if (found == null) found = Discovery.scan();
            final String result = found;
            main.post(() -> {
                if (result != null) open(result);
                else showScreen("notfound", saved);
            });
        }).start();
    }

    void open(String url) {
        server = url;
        prefs.edit().putString("server", url).apply();
        showingApp = true;
        web.loadUrl(url + "/index.html");
    }

    /** Small built-in screens (searching / not found), styled like the app. */
    void showScreen(String kind, String last) {
        String body;
        if ("searching".equals(kind)) {
            body = "<div class=spin></div><h1>Szukam komputera…</h1><p>Szukam LearningApp w tej sieci Wi-Fi.</p>";
        } else {
            body = "<h1>Nie widzę komputera</h1>"
                + "<p>Sprawdź, czy komputer jest włączony, LearningApp działa, a telefon jest w tej samej sieci Wi-Fi.</p>"
                + "<button onclick='ECSetup.retry()'>Spróbuj ponownie</button>"
                + "<p class=small>Albo wpisz adres widoczny w panelu Telefon na komputerze:</p>"
                + "<input id=a inputmode=url placeholder='192.168.1.20' value='" + (last == null ? "" : esc(last.replace("http://", "").replace(":" + PORT, ""))) + "'>"
                + "<button class=ghost onclick='ECSetup.useAddress(document.getElementById(\"a\").value)'>Połącz</button>";
        }
        String html = "<!DOCTYPE html><html><head><meta name=viewport content='width=device-width,initial-scale=1'><style>"
            + "body{margin:0;min-height:100vh;display:grid;place-items:center;background:#000000;color:#ececee;font-family:system-ui,sans-serif;text-align:center}"
            + "div.box{width:min(340px,86vw);display:flex;flex-direction:column;gap:14px}"
            + "h1{font-size:1.35rem;margin:0}p{margin:0;color:#9a9a9a;line-height:1.45}.small{font-size:.9rem;margin-top:10px}"
            + "button{font:inherit;font-weight:650;padding:12px;border:0;border-radius:14px;background:#ececec;color:#000000}"
            + "button.ghost{background:#2a2a2a;color:#ececee;border:1px solid #353535}"
            + "input{font:inherit;font-size:1.1rem;padding:12px;border-radius:14px;border:1px solid #353535;background:#2a2a2a;color:#ececee;text-align:center}"
            + ".spin{width:34px;height:34px;margin:0 auto;border:3px solid #353535;border-top-color:#ececec;border-radius:50%;animation:s .8s linear infinite}"
            + "@keyframes s{to{transform:rotate(360deg)}}</style></head><body><div class=box>" + body + "</div></body></html>";
        web.loadDataWithBaseURL("about:blank", html, "text/html", "utf-8", null);
    }

    private static String esc(String s) { return s.replace("&", "&amp;").replace("'", "&#39;").replace("<", "&lt;"); }

    /** Buttons on the built-in screens. */
    class Setup {
        @JavascriptInterface
        public void retry() { main.post(() -> connect(true)); }

        @JavascriptInterface
        public void useAddress(String typed) {
            String a = typed == null ? "" : typed.trim();
            if (a.isEmpty()) return;
            if (!a.startsWith("http")) a = "http://" + a;
            if (!a.matches("^https?://[^/]+:\\d+.*")) a = a.replaceAll("/+$", "") + ":" + PORT;
            final String url = a.replaceAll("/+$", "");
            new Thread(() -> {
                boolean ok = Discovery.isLearningApp(url, 3000);
                main.post(() -> { if (ok) open(url); else showScreen("notfound", url); });
            }).start();
        }
    }

    /* ---------- system bars and keyboard: keep the page inside the visible area ---------- */

    private void applyInsets() {
        root.setOnApplyWindowInsetsListener((View v, WindowInsets insets) -> {
            if (atLeast(30)) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                Insets ime = insets.getInsets(WindowInsets.Type.ime());
                v.setPadding(bars.left, bars.top, bars.right, Math.max(bars.bottom, ime.bottom));
                return WindowInsets.CONSUMED;
            }
            v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets.consumeSystemWindowInsets();
        });
    }

    /* ---------- lifecycle ---------- */

    @Override
    public void onBackPressed() { handleBack(); }

    private void handleBack() {
        if (showingApp) {
            // Let the page close a drawer or panel first; if nothing was open, leave the app in the background.
            web.evaluateJavascript("(window.ecBack && window.ecBack()) ? 'handled' : ''", r -> {
                if (r == null || !r.contains("handled")) moveTaskToBack(true);
            });
        } else {
            moveTaskToBack(true);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    static String json(String s) { return JSONObject.quote(s == null ? "" : s); }

    static boolean atLeast(int sdk) { return Build.VERSION.SDK_INT >= sdk; }
}
