package app.learningapp;

import android.webkit.CookieManager;

import org.json.JSONArray;
import org.json.JSONObject;

/** With the PC in reach: send what was done on the phone without it, then take a fresh copy of everything. */
final class Sync {
    private Sync() { }
    private static final Object LOCK = new Object();

    static boolean run(String server, Store store) {
        synchronized (LOCK) {
            String cookie = CookieManager.getInstance().getCookie(server);     // the PIN sign-in; without it the PC refuses
            String headers = "{\"Content-Type\":\"application/json\"" + (cookie == null ? "" : ",\"Cookie\":" + JSONObject.quote(cookie)) + "}";
            try {
                String ops = store.read("ops.json");
                if (ops != null && new JSONArray(ops).length() > 0) {
                    // the PC skips what it already has, so sending again after a lost answer adds nothing twice
                    Net.Result r = Net.request("POST", server + "/la-import", headers, "{\"ops\":" + ops + "}", null);
                    if (r.status != 200 || !r.body.contains("applied")) return false;     // try again next time
                    store.write("ops.json", "[]");
                }
                Net.Result r = Net.request("GET", server + "/la-export", headers, null, null);
                if (r.status != 200 || !r.body.startsWith("{")) return false;
                new JSONObject(r.body);                 // only a complete copy replaces the old one
                store.write("data.json", r.body);
                return true;
            } catch (Exception e) {
                return false;
            }
        }
    }

    /** The PC's Tailscale address, from its hello. */
    static String remoteOf(String server) {
        Net.Result r = Net.request("GET", server + "/la-hello", "{}", null, null);
        try {
            JSONObject o = new JSONObject(r.body);
            return o.isNull("remote") ? null : o.getString("remote");
        } catch (Exception e) {
            return null;
        }
    }
}
