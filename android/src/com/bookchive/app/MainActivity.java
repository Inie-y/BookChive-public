package com.bookchive.app;

import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.speech.tts.Voice;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** your-domain.example in a WebView, plus one bridge: reading aloud with the phone's speech engine (ReaderService). */
public class MainActivity extends Activity {
    private static final String HOME = "https://your-domain.example/";
    private static final String SITE = "your-domain.example";
    private static final String LOGIN_SUFFIX = ".cloudflareaccess.com";

    private WebView web;
    // The phone's installed Korean voices as JSON [{name, network}], for the reader's voice picker.
    private volatile String voices = "[]";
    private TextToSpeech probe;
    private final ExecutorService pictures = Executors.newSingleThreadExecutor();
    private volatile String artOf = "";
    // The phone's own bars as the page asked for them (Bridge.bars).
    private int barColor = Color.WHITE;
    private boolean hideNav;
    // The bridge is visible to every frame (an embedded video included). Only the site's own top page is told this key.
    private final String key = UUID.randomUUID().toString();

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        web = new WebView(this);
        setContentView(web);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        // As in Chrome: the page's own viewport and text sizes. A WebView otherwise scales text by the phone's font setting.
        settings.setUseWideViewPort(true);
        settings.setTextZoom(100);
        CookieManager.getInstance().setAcceptCookie(true);

        web.addJavascriptInterface(new Bridge(), "BookChiveApp");
        // the page brings the next chapter while hidden: its process is not the first to be dropped then
        web.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                if (!request.isForMainFrame() || stays(url)) return false;
                if (isLogin(Uri.parse(String.valueOf(view.getUrl())))) {
                    // Google and Cloudflare sign-in do not work inside an app, and signing in over in the browser
                    // leaves the app signed out. The e-mail code on the same page does.
                    Toast.makeText(MainActivity.this, "Use the e-mail code below to sign in to the app", Toast.LENGTH_LONG).show();
                    return true;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, url));      // every other site: the browser
                } catch (ActivityNotFoundException ignored) {
                    // no app for this link
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap icon) {
                hideNav = false;               // another page (sign-in, a share): only the reader hides the bar again
                applyBars();
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (isSite(Uri.parse(url))) view.evaluateJavascript("window.__bcAppKey=" + JSONObject.quote(key), null);
            }

            @Override
            public void doUpdateVisitedHistory(WebView view, String url, boolean isReload) {
                if (isSite(Uri.parse(url))) view.evaluateJavascript("window.__bcAppKey=" + JSONObject.quote(key), null);
            }
        });

        ReaderService.listener = (type, job, index, at) -> runOnUiThread(() -> {
            if (web == null) return;
            web.evaluateJavascript("window.__bcSpeech&&window.__bcSpeech(" + JSONObject.quote(type) + ","
                    + JSONObject.quote(job) + "," + index + "," + at + ")", null);
        });

        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[] {Manifest.permission.POST_NOTIFICATIONS}, 1);
        }

        if (saved == null || web.restoreState(saved) == null) web.loadUrl(HOME);
    }

    /** Asked again on every return to the app: a voice may have been installed in the phone's settings meanwhile. */
    private void listVoices() {
        if (probe != null) probe.shutdown();
        probe = new TextToSpeech(this, status -> runOnUiThread(() -> {
            if (status != TextToSpeech.SUCCESS || probe == null) return;
            List<Voice> korean = new ArrayList<>();
            try {
                for (Voice voice : probe.getVoices()) {
                    if ("ko".equals(voice.getLocale().getLanguage())
                            && !voice.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) korean.add(voice);
                }
                korean.sort((a, b) -> a.getName().compareTo(b.getName()));
                JSONArray list = new JSONArray();
                for (Voice voice : korean) {
                    list.put(new JSONObject().put("name", voice.getName()).put("network", voice.isNetworkConnectionRequired()));
                }
                voices = list.toString();
            } catch (RuntimeException | org.json.JSONException ignored) {
                // some engines cannot list their voices: the picker then offers only the default one
            }
        }));
    }

    @Override
    protected void onResume() {
        super.onResume();
        listVoices();
    }

    /** The status and navigation bars in the page's background colour, with icons that stand out on it. */
    @SuppressWarnings("deprecation")           // the colour setters work up to target SDK 34
    private void applyBars() {
        Window window = getWindow();
        window.setStatusBarColor(barColor);
        window.setNavigationBarColor(barColor);
        boolean light = Color.luminance(barColor) > 0.5f;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController bars = window.getInsetsController();
            if (bars == null) return;
            int dark = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                    | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            bars.setSystemBarsAppearance(light ? dark : 0, dark);
            // hidden: a swipe from the edge shows it for a moment
            bars.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            if (hideNav) bars.hide(WindowInsets.Type.navigationBars());
            else bars.show(WindowInsets.Type.navigationBars());
        } else {
            int flags = light ? View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR : 0;
            if (light && Build.VERSION.SDK_INT >= 27) flags |= View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            if (hideNav) flags |= View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
            window.getDecorView().setSystemUiVisibility(flags);
        }
    }

    /** A dialog or the keyboard brings a hidden bar back. */
    @Override
    public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (focused) applyBars();
    }

    private static boolean isSite(Uri url) {
        return "https".equals(url.getScheme()) && SITE.equals(url.getHost());
    }

    private static boolean stays(Uri url) {
        return isSite(url) || isLogin(url);
    }

    private static boolean isLogin(Uri url) {
        String host = url.getHost();
        return "https".equals(url.getScheme()) && host != null && host.endsWith(LOGIN_SUFFIX);
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();     // the login survives the app being killed
    }

    @Override
    public void onBackPressed() {
        // an open sheet, dialog or picture closes first (design/data/backLayers.ts)
        if (!isSite(Uri.parse(String.valueOf(web.getUrl())))) {
            goBackOrAway();
            return;
        }
        web.evaluateJavascript("!!(window.__bcBack&&window.__bcBack())", closed -> {
            if (web != null && !"true".equals(closed)) goBackOrAway();
        });
    }

    private void goBackOrAway() {
        if (web.canGoBack()) web.goBack();
        else moveTaskToBack(true);
    }

    @Override
    protected void onDestroy() {
        ReaderService.listener = null;
        if (probe != null) probe.shutdown();
        probe = null;
        stopService(new Intent(this, ReaderService.class));
        web.destroy();
        web = null;
        pictures.shutdownNow();
        super.onDestroy();
    }

    /** window.BookChiveApp in the page (design/data/nativeSpeech.ts). Called off the UI thread. */
    private final class Bridge {
        private boolean allowed(String given) {
            return key.equals(given);
        }

        @JavascriptInterface
        public void speak(String given, String json) {
            if (!allowed(given)) return;
            try {
                JSONObject data = new JSONObject(json);
                JSONArray texts = data.getJSONArray("texts");
                String[] chunks = new String[texts.length()];
                for (int i = 0; i < chunks.length; i++) chunks[i] = texts.getString(i);
                JSONArray marks = data.optJSONArray("starts");          // the pieces that begin a paragraph
                int[] starts = new int[marks == null ? 0 : marks.length()];
                for (int i = 0; i < starts.length; i++) starts[i] = marks.getInt(i);
                int from = Math.max(0, Math.min(data.optInt("from", 0), chunks.length - 1));
                ReaderService.pending = new ReaderService.Job(data.getString("id"), chunks, (float) data.optDouble("rate", 1),
                        data.optString("voice", ""), starts, from);
                send(ReaderService.ACTION_SPEAK);
            } catch (org.json.JSONException ignored) {
                // a malformed request reads nothing
            }
        }

        /** The page's background ("#RRGGBB") and whether the navigation bar is out of the way (the reader). */
        @JavascriptInterface
        public void bars(String given, String color, boolean hide) {
            if (!allowed(given) || !color.matches("#[0-9a-fA-F]{6}")) return;
            runOnUiThread(() -> {
                barColor = Color.parseColor(color);
                hideNav = hide;
                applyBars();
            });
        }

        /** The text on the clipboard ("" when empty). Android lets only the foreground app read it. */
        @JavascriptInterface
        public String clipboard(String given) {
            if (!allowed(given)) return "";
            try {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                ClipData clip = cm == null ? null : cm.getPrimaryClip();
                if (clip == null || clip.getItemCount() == 0) return "";
                CharSequence text = clip.getItemAt(0).coerceToText(MainActivity.this);
                return text == null ? "" : text.toString();
            } catch (RuntimeException e) {
                return "";
            }
        }

        /** The online voice this app can play itself ("" for a caller without the key). */
        @JavascriptInterface
        public String online(String given) {
            return allowed(given) ? OnlineVoice.NAME : "";
        }

        @JavascriptInterface
        public String voices(String given) {
            return allowed(given) ? voices : "[]";
        }

        @JavascriptInterface
        public void pause(String given) {
            if (allowed(given) && ReaderService.running) send(ReaderService.ACTION_PAUSE);
        }

        @JavascriptInterface
        public void resume(String given) {
            if (allowed(given) && ReaderService.running) send(ReaderService.ACTION_PLAY);
        }

        /** The pictures for the notification ("" = none). */
        @JavascriptInterface
        public void art(String given, String cover, String avatar) {
            if (!allowed(given)) return;
            String wanted = cover + "\n" + avatar;
            if (wanted.equals(artOf)) return;
            artOf = wanted;
            ReaderService.art = null;
            pictures.execute(() -> {
                android.graphics.Bitmap picture = Artwork.compose(cover, avatar, SITE);
                if (!wanted.equals(artOf)) return;               // another book meanwhile
                ReaderService.art = picture;
                if (ReaderService.running) send(ReaderService.ACTION_NOTICE);
            });
        }

        /** Stop talking but keep the notification (the page is pausing, or about to send new text). */
        @JavascriptInterface
        public void halt(String given) {
            if (allowed(given) && ReaderService.running) send(ReaderService.ACTION_HALT);
        }

        @JavascriptInterface
        public void notice(String given, String title, String author, boolean paused) {
            if (!allowed(given)) return;
            ReaderService.title = title;
            ReaderService.author = author;
            if (ReaderService.running) send(ReaderService.ACTION_NOTICE);
        }

        @JavascriptInterface
        public void stop(String given) {
            if (allowed(given) && ReaderService.running) send(ReaderService.ACTION_STOP);
        }

        private void send(String action) {
            Intent intent = new Intent(MainActivity.this, ReaderService.class).setAction(action);
            try {
                if (ACTION_STARTS.equals(action)) startForegroundService(intent);
                else startService(intent);
            } catch (IllegalStateException ignored) {
                // Android refuses to start the service from the background; the next tap in the app works
            }
        }
    }

    private static final String ACTION_STARTS = ReaderService.ACTION_SPEAK;
}
