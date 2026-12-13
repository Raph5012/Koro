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
 * Koro for Android. Three ways to work:
 *  - "lan": the app running on the PC, found on the home Wi-Fi (loaded live, always the PC's current version);
 *  - "remote": the same, through Tailscale when away from home (the PC tells its Tailscale address at every sync);
 *  - "api": without the PC. A copy of Koro's page is inside this app (assets/web) and works on the data copied
 *    from the PC at the last sync, writing lessons with the learner's own API key. What is done there goes back
 *    to the PC at the next sync.
 * "auto" (the default) tries them in that order: Wi-Fi, then Tailscale, then without the PC.
 */
public class MainActivity extends Activity {
    static final int PORT = 8790;
    static final String OFFLINE_URL = "file:///android_asset/web/index.html";

    private WebView web;
    private FrameLayout root;
    private SharedPreferences prefs;
    private final Handler main = new Handler(Looper.getMainLooper());
    private String server;                  // the PC we show, e.g. http://192.168.1.20:8790
    private volatile boolean showingApp;    // the PC's page is open
    private volatile boolean offline;       // the built-in page (no PC) is open
    private volatile boolean busy;          // looking for the PC
    private Store store;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences("la", MODE_PRIVATE);
        store = new Store(this);
        if (prefs.getString("remote", null) == null) {          // the PC's Tailscale address, known when this app was built
            try (java.io.InputStream in = getAssets().open("pc.json")) {
                JSONObject pc = new JSONObject(Net.readAll(in));
                if (!pc.isNull("remote")) prefs.edit().putString("remote", pc.getString("remote")).apply();
            } catch (Exception ignored) { }
        }

        root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#000000"));
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#000000"));
        root.addView(web, new FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
        setContentView(root);
        applyInsets();
        // Android's start screen stays on top until the page under it has drawn, then fades out: no black blink
        if (atLeast(31)) {
            getSplashScreen().setOnExitAnimationListener(view -> {
                splash = view;
                main.postDelayed(this::dropSplash, 3000);           // never longer than this
                if (firstPage) dropSplash();
            });
        }

        if (BuildConfig.DEBUG_WEBVIEW) WebView.setWebContentsDebuggingEnabled(true);   // test builds only
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(true);                         // the built-in page lives in the app's assets
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);          // always the PC's current version
        s.setUserAgentString(s.getUserAgentString() + " LearningAppApp/3");
        s.setUseWideViewPort(true);                         // honour the page's 90% scale, like Chrome
        s.setLoadWithOverviewMode(false);
        CookieManager.getInstance().setAcceptCookie(true);  // keeps the PIN sign-in

        web.addJavascriptInterface(new Setup(), "ECSetup");
        web.addJavascriptInterface(new Native(), "KoroNative");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri url = req.getUrl();
                String u = url.toString();
                if (server != null && u.startsWith(server)) return false;
                if (u.startsWith("file:///android_asset/") || "about".equals(url.getScheme())) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, url)); } catch (Exception ignored) { }
                return true;        // sources and other links open in the phone's browser
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError error) {
                if (req.isForMainFrame() && showingApp) start();      // the PC went away: try the next way
            }

            @Override
            public void onPageCommitVisible(WebView view, String url) { main.postDelayed(() -> { firstPage = true; dropSplash(); }, 300); }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (showingApp && server != null && url.startsWith(server + "/index.html")) syncInBackground(server);
            }
        });

        if (atLeast(33)) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }

        if (!prefs.getBoolean("chosen", false)) showModes();
        else start();
    }

    private volatile boolean firstPage = false;
    private long attempts = 0;
    private android.window.SplashScreenView splash;

    void dropSplash() {
        if (splash == null) return;
        final android.window.SplashScreenView v = splash;
        splash = null;
        v.animate().alpha(0f).setDuration(250).withEndAction(v::remove).start();
    }

    String mode() { return prefs.getString("mode", "auto"); }

    /* ---------- finding the PC, by mode ---------- */

    void start() {
        final String mode = mode();
        if ("api".equals(mode)) { openOffline(); return; }
        showingApp = false;
        offline = false;
        busy = true;
        // a quick find goes straight to the app; the "searching" page only shows when it takes a moment
        final long attempt = ++attempts;
        main.postDelayed(() -> { if (busy && !showingApp && !offline && attempt == attempts) showScreen("searching", null); },
            firstPage ? 0 : 900);
        final String lan = prefs.getString("server", null), remote = prefs.getString("remote", null);
        new Thread(() -> {
            String found = null;
            if (!"remote".equals(mode) && lan != null && Discovery.isLearningApp(lan, 1800)) found = lan;
            if (found == null && !"lan".equals(mode) && remote != null && Discovery.isLearningApp(remote, 3500)) found = remote;
            if (found == null && !"remote".equals(mode)) found = Discovery.scan("auto".equals(mode) ? 7000 : 15000);
            final String result = found;
            main.post(() -> {
                busy = false;
                if (result != null) open(result);
                else if ("auto".equals(mode)) openOffline();
                else showScreen("notfound", lan);
            });
        }).start();
    }

    void open(String url) {
        server = url;
        if (!url.equals(prefs.getString("remote", null))) prefs.edit().putString("server", url).apply();
        showingApp = true;
        offline = false;
        web.loadUrl(url + "/index.html");
    }

    void openOffline() {
        server = null;
        showingApp = false;
        offline = true;
        web.loadUrl(OFFLINE_URL);
    }

    /* ---------- sync: the phone's changes to the PC, then a fresh copy of everything ---------- */

    void syncInBackground(String url) {
        new Thread(() -> {
            if (Sync.run(url, store)) {
                SharedPreferences.Editor e = prefs.edit().putLong("lastSync", System.currentTimeMillis());
                String ts = Sync.remoteOf(url);
                if (ts != null) e.putString("remote", "http://" + ts + ":" + PORT);
                e.apply();
            }
        }).start();
    }

    @Override
    protected void onResume() {
        super.onResume();
        // Without the PC in "auto": the PC may be back (home again, or Tailscale on). Then send the phone's work and
        // switch to the PC's page.
        if (offline && "auto".equals(mode()) && !busy) {
            final String lan = prefs.getString("server", null), remote = prefs.getString("remote", null);
            new Thread(() -> {
                String found = null;
                if (lan != null && Discovery.isLearningApp(lan, 1500)) found = lan;
                else if (remote != null && Discovery.isLearningApp(remote, 2500)) found = remote;
                if (found == null) return;
                final String url = found;
                if (Sync.run(url, store)) prefs.edit().putLong("lastSync", System.currentTimeMillis()).apply();
                main.post(() -> { if (offline) open(url); });
            }).start();
        }
    }

    /* ---------- built-in screens: choosing the way to connect, searching, not found ---------- */

    void showModes() {
        String m = mode(), remote = prefs.getString("remote", "");
        String ip = remote == null ? "" : remote.replace("http://", "").replace(":" + PORT, "");
        String body = "<h1>Jak łączyć się z Koro?</h1>"
            + card("auto", m, "Automatycznie", "Polecane. W domu przez Wi-Fi, poza domem przez Tailscale, a gdy komputera nie ma: z kluczem API.")
            + card("lan", m, "W domu (Wi-Fi)", "Telefon i komputer w tej samej sieci Wi-Fi.")
            + card("remote", m, "Zdalnie (Tailscale)", "Z każdego miejsca, gdy komputer jest włączony. Zainstaluj Tailscale na komputerze i telefonie i zaloguj się tym samym kontem.")
            + card("api", m, "Bez komputera (klucz API)", "Koro działa w telefonie z Twoim kluczem DeepSeek, ChatGPT lub Claude. Zmiany trafią na komputer, gdy znów go zobaczy.")
            + "<p class=small>Adres Tailscale komputera (sam się uzupełnia po pierwszym połączeniu w domu):</p>"
            + "<input id=r inputmode=url placeholder='100.x.y.z' value='" + esc(ip) + "'>"
            + "<p class=small>Ostatnia synchronizacja: " + esc(lastSync()) + "</p>";
        page(body, "<script>function pick(m){ECSetup.chooseMode(m, document.getElementById('r').value)}</script>");
    }

    private String card(String id, String current, String title, String text) {
        return "<button class='card" + (id.equals(current) && prefs.getBoolean("chosen", false) ? " on" : "") + "' onclick=\"pick('" + id + "')\">"
            + "<b>" + title + "</b><span>" + text + "</span></button>";
    }

    String lastSync() {
        long t = prefs.getLong("lastSync", 0);
        if (t == 0) return "jeszcze nie było";
        long min = (System.currentTimeMillis() - t) / 60000;
        if (min < 1) return "przed chwilą";
        if (min < 60) return min + " min temu";
        if (min < 48 * 60) return (min / 60) + " godz. temu";
        return (min / 1440) + " dni temu";
    }

    void showScreen(String kind, String last) {
        String body;
        String m = mode();
        if ("searching".equals(kind)) {
            String where = "remote".equals(m) ? "Łączę przez Tailscale…" : "auto".equals(m) ? "Szukam komputera w domu i przez Tailscale…" : "Szukam Koro w tej sieci Wi-Fi.";
            body = "<div class=lg><span class=gl></span><svg viewBox='0 0 48 48'><rect width='48' height='48' rx='14' fill='#fff'/><g fill='none' stroke='#000' stroke-width='3' stroke-linecap='round' stroke-linejoin='round'><rect x='11' y='13' width='11' height='22' rx='3'/><rect x='26' y='13' width='11' height='22' rx='3'/><path d='M14.5 20h4M14.5 25h4M29.5 20h4M29.5 25h4'/></g></svg></div><h1>Koro</h1><div class=bar><i></i></div><p>" + where + "</p>";
        } else {
            boolean remote = "remote".equals(m);
            body = "<h1>Nie widzę komputera</h1>"
                + (remote ? "<p>Sprawdź, czy komputer jest włączony, a Tailscale działa na komputerze i na telefonie.</p>"
                          : "<p>Sprawdź, czy komputer jest włączony, Koro działa, a telefon jest w tej samej sieci Wi-Fi.</p>")
                + "<button onclick='ECSetup.retry()'>Spróbuj ponownie</button>"
                + "<button class=ghost onclick='ECSetup.offline()'>Otwórz bez komputera</button>"
                + "<button class=ghost onclick='ECSetup.modes()'>Zmień sposób łączenia</button>"
                + (remote ? "" : "<p class=small>Albo wpisz adres widoczny w panelu Telefon na komputerze:</p>"
                + "<input id=a inputmode=url placeholder='192.168.1.20' value='" + (last == null ? "" : esc(last.replace("http://", "").replace(":" + PORT, ""))) + "'>"
                + "<button class=ghost onclick='ECSetup.useAddress(document.getElementById(\"a\").value)'>Połącz</button>");
        }
        page(body, "");
    }

    void page(String body, String script) {
        String html = "<!DOCTYPE html><html><head><meta name=viewport content='width=device-width,initial-scale=1'><style>"
            + "body{margin:0;min-height:100vh;display:grid;place-items:center;background:#000;color:#fff;font-family:system-ui,sans-serif;text-align:center}"
            + "div.box{width:min(380px,90vw);display:flex;flex-direction:column;gap:12px;padding:24px 0}"
            + "h1{font-size:1.4rem;margin:0 0 6px}p{margin:0;color:#9a9a9a;line-height:1.45}.small{font-size:.88rem;margin-top:8px}"
            + "button{font:inherit;font-weight:650;padding:13px;border:0;border-radius:14px;background:#fff;color:#000}"
            + "button.ghost{background:#111;color:#fff;border:1px solid #2a2a2a}"
            + "button.card{display:flex;flex-direction:column;gap:4px;text-align:left;background:#0b0b0b;color:#fff;border:1px solid #242424;padding:15px 16px;animation:in .45s both}"
            + "button.card:nth-of-type(2){animation-delay:.06s}button.card:nth-of-type(3){animation-delay:.12s}button.card:nth-of-type(4){animation-delay:.18s}"
            + "button.card b{font-size:1.05rem}button.card span{color:#9a9a9a;font-weight:400;font-size:.9rem;line-height:1.4}"
            + "button.card.on{border-color:#fff;box-shadow:0 0 22px rgba(255,255,255,.15)}button.card:active{transform:scale(.98)}"
            + "input{font:inherit;font-size:1.05rem;padding:12px;border-radius:14px;border:1px solid #2a2a2a;background:#111;color:#fff;text-align:center}"
            + ".lg{position:relative;width:96px;height:96px;margin:0 auto 6px;display:grid;place-items:center}.lg svg{width:96px;height:96px;position:relative;animation:pop .8s cubic-bezier(.34,1.56,.64,1) both,br 2.4s ease-in-out .8s infinite;will-change:transform}"
            + ".gl{position:absolute;width:180px;height:180px;left:-42px;top:-42px;border-radius:50%;background:radial-gradient(circle,rgba(255,255,255,.16),transparent 65%);animation:gw 2.4s ease-in-out .8s infinite;will-change:transform,opacity}"
            + ".bar{width:120px;height:3px;margin:2px auto 8px;border-radius:3px;background:#1c1c1c;overflow:hidden}.bar i{display:block;width:40%;height:100%;border-radius:3px;background:#fff;animation:run 1.1s cubic-bezier(.45,0,.55,1) infinite;will-change:transform}"
            + "@keyframes pop{from{transform:scale(.92)}}@keyframes br{50%{transform:scale(1.05)}}@keyframes gw{50%{transform:scale(1.25);opacity:.55}}@keyframes run{from{transform:translateX(-100%)}to{transform:translateX(250%)}}"
            + ".spin{width:34px;height:34px;margin:0 auto;border:3px solid #2a2a2a;border-top-color:#fff;border-radius:50%;animation:s .8s linear infinite}"
            + "@keyframes s{to{transform:rotate(360deg)}}@keyframes in{from{opacity:0;transform:translateY(10px)}}"
            + "</style></head><body><div class=box>" + body + "</div>" + script + "</body></html>";
        showingApp = false;
        offline = false;
        web.loadDataWithBaseURL("about:blank", html, "text/html", "utf-8", null);
    }

    private static String esc(String s) { return s == null ? "" : s.replace("&", "&amp;").replace("'", "&#39;").replace("<", "&lt;"); }

    /** Buttons on the built-in screens. */
    class Setup {
        @JavascriptInterface
        public void retry() { main.post(MainActivity.this::start); }

        @JavascriptInterface
        public void offline() { main.post(MainActivity.this::openOffline); }

        @JavascriptInterface
        public void modes() { main.post(MainActivity.this::showModes); }

        @JavascriptInterface
        public void chooseMode(String m, String remoteTyped) {
            SharedPreferences.Editor e = prefs.edit().putString("mode", m).putBoolean("chosen", true);
            String r = remoteTyped == null ? "" : remoteTyped.trim();
            if (!r.isEmpty()) e.putString("remote", normalize(r));
            e.apply();
            main.post(MainActivity.this::start);
        }

        @JavascriptInterface
        public void useAddress(String typed) {
            String a = typed == null ? "" : typed.trim();
            if (a.isEmpty()) return;
            final String url = normalize(a);
            new Thread(() -> {
                boolean ok = Discovery.isLearningApp(url, 3000);
                main.post(() -> { if (ok) open(url); else showScreen("notfound", url); });
            }).start();
        }
    }

    static String normalize(String a) {
        if (!a.startsWith("http")) a = "http://" + a;
        if (!a.matches("^https?://[^/]+:\\d+.*")) a = a.replaceAll("/+$", "") + ":" + PORT;
        return a.replaceAll("/+$", "");
    }

    /** What the page can ask of the phone. Files, keys and HTTP only for the built-in page (never a page from the
     *  network); the way-to-connect screen for both. */
    class Native {
        private boolean mine() { return offline; }

        @JavascriptInterface
        public String info() {
            try {
                return new JSONObject().put("mode", mode()).put("offline", offline).put("lastSync", lastSync())
                    .put("pc", server == null ? "" : server).toString();
            } catch (Exception e) { return "{}"; }
        }

        @JavascriptInterface
        public void modes() { main.post(MainActivity.this::showModes); }

        @JavascriptInterface
        public void tryPc() { main.post(MainActivity.this::start); }

        @JavascriptInterface
        public String load(String name) { return mine() ? store.read(name) : null; }

        @JavascriptInterface
        public void save(String name, String text) { if (mine()) store.write(name, text); }

        @JavascriptInterface
        public String keyGet(String provider) { return mine() ? store.key(provider) : ""; }

        @JavascriptInterface
        public void keySet(String provider, String key) { if (mine()) store.setKey(provider, key); }

        @JavascriptInterface
        public void http(String id, String method, String url, String headers, String body, boolean stream) {
            if (!mine() || !url.startsWith("https://")) { deliver(id, 0, "blocked"); return; }
            new Thread(() -> {
                Net.Result r = Net.request(method, url, headers, body, stream ? line -> main.post(() ->
                    web.evaluateJavascript("window.KoroHttp&&KoroHttp.line(" + json(id) + "," + json(line) + ")", null)) : null);
                deliver(id, r.status, r.body);
            }).start();
        }

        private void deliver(String id, int status, String body) {
            main.post(() -> web.evaluateJavascript("window.KoroHttp&&KoroHttp.done(" + json(id) + "," + status + "," + json(body) + ")", null));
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
        if (showingApp || offline) {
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
