package com.bookchive.app;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.MediaPlayer;
import android.os.Handler;
import android.os.PowerManager;
import android.webkit.CookieManager;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Plays text pieces in the online voice: the site makes each clip (POST /api/tts, signed in with the web view's own
 * cookies) and this plays it, so reading goes on with the screen off. Short pieces are asked for together (a request
 * takes seconds and counts against a daily allowance); which piece is being heard is estimated from the clip's time.
 * All methods are called on the main thread.
 */
final class OnlineVoice {
    static final String NAME = "gemini";                       // the voice name the page asks for
    private static final String SITE = "https://your-domain.example/";
    private static final int CLIP_CHARS = 600;                 // as design/data/geminiSpeech.ts
    private static final long CACHE_BYTES = 200L * 1024 * 1024;
    private static final long TICK_MS = 250;

    interface Listener {
        void started(int piece);
        void finished();                                       // the last piece has been heard
        void failed(int piece);
    }

    private final Context context;
    private final Handler main;
    private final AudioAttributes speech;
    private final Listener listener;
    private final ExecutorService network = Executors.newFixedThreadPool(2);
    private final Runnable tick = this::follow;

    private String[] pieces;
    private final List<int[]> clips = new ArrayList<>();       // {first piece, last piece}
    private float rate = 1;
    private MediaPlayer player;
    private int generation;
    private int heard;                                         // the piece being heard
    private int clip;

    OnlineVoice(Context context, Handler main, AudioAttributes speech, Listener listener) {
        this.context = context;
        this.main = main;
        this.speech = speech;
        this.listener = listener;
    }

    void play(String[] texts, float speed, int from) {
        stop();
        pieces = texts;
        rate = speed;
        // grouped over the whole list, not from `from`: the same text gives the same clips, so they are fetched once
        clips.clear();
        int first = 0;
        int length = 0;
        for (int i = 0; i < texts.length; i++) {
            if (i > first && length + 1 + texts[i].length() > CLIP_CHARS) {
                clips.add(new int[]{first, i - 1});
                first = i;
                length = 0;
            }
            length += (i > first ? 1 : 0) + texts[i].length();
        }
        if (texts.length > 0) clips.add(new int[]{first, texts.length - 1});
        int at = 0;
        while (at + 1 < clips.size() && clips.get(at)[1] < from) at++;
        heard = from;
        playClip(at, from, generation);
    }

    void stop() {
        generation++;
        main.removeCallbacks(tick);
        if (player != null) {
            player.release();
            player = null;
        }
    }

    void shutdown() {
        stop();
        network.shutdownNow();
    }

    private String textOf(int index) {
        int[] range = clips.get(index);
        return String.join("\n", Arrays.copyOfRange(pieces, range[0], range[1] + 1));
    }

    /** Characters of a clip before `piece` begins. */
    private int offsetOf(int index, int piece) {
        int offset = 0;
        for (int i = clips.get(index)[0]; i < piece; i++) offset += pieces[i].length() + 1;
        return offset;
    }

    private void playClip(int index, int from, int mine) {
        if (index >= clips.size()) return;
        String text = textOf(index);
        String next = index + 1 < clips.size() ? textOf(index + 1) : null;
        network.execute(() -> {
            File file;
            try {
                file = fetch(text);
            } catch (IOException | org.json.JSONException | NoSuchAlgorithmException error) {
                main.post(() -> {
                    if (mine == generation) listener.failed(heard);
                });
                return;
            }
            main.post(() -> {
                if (mine == generation) start(file, index, from, mine);
            });
            if (next != null) {
                try {
                    fetch(next);                               // ready before it is needed
                } catch (IOException | org.json.JSONException | NoSuchAlgorithmException ignored) {
                    // asked again when its turn comes, and reported then
                }
            }
        });
    }

    private void start(File file, int index, int from, int mine) {
        try {
            if (player != null) player.release();
            player = new MediaPlayer();
            player.setAudioAttributes(speech);
            player.setWakeMode(context, PowerManager.PARTIAL_WAKE_LOCK);
            player.setDataSource(file.getAbsolutePath());
            player.prepare();
            clip = index;
            int first = Math.max(from, clips.get(index)[0]);
            if (first > clips.get(index)[0]) {
                long at = (long) player.getDuration() * offsetOf(index, first) / Math.max(1, textOf(index).length());
                player.seekTo((int) at);
            }
            player.setOnCompletionListener(done -> {
                if (mine != generation) return;
                main.removeCallbacks(tick);
                reach(clips.get(index)[1]);
                if (index + 1 < clips.size()) playClip(index + 1, clips.get(index + 1)[0], mine);
                else listener.finished();
            });
            player.setOnErrorListener((broken, what, extra) -> {
                if (mine == generation) listener.failed(heard);
                return true;
            });
            player.setPlaybackParams(player.getPlaybackParams().setSpeed(rate));
            player.start();
            heard = first;
            listener.started(first);
            main.postDelayed(tick, TICK_MS);
        } catch (IOException | IllegalStateException | IllegalArgumentException error) {
            file.delete();                                     // a broken clip is fetched anew next time
            listener.failed(heard);
        }
    }

    private void follow() {
        if (player == null || !player.isPlaying()) return;
        int length = textOf(clip).length();
        long spoken = (long) player.getCurrentPosition() * length / Math.max(1, player.getDuration());
        int piece = clips.get(clip)[0];
        while (piece < clips.get(clip)[1] && offsetOf(clip, piece + 1) <= spoken) piece++;
        reach(piece);
        main.postDelayed(tick, TICK_MS);
    }

    private void reach(int piece) {
        while (heard < piece) listener.started(++heard);
    }

    /** The clip of `text`, from the app's cache or the site. Runs on a network thread. */
    private File fetch(String text) throws IOException, org.json.JSONException, NoSuchAlgorithmException {
        File folder = new File(context.getCacheDir(), "tts");
        if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("no cache folder");
        StringBuilder name = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8))) {
            name.append(String.format("%02x", b));
        }
        File file = new File(folder, name + ".wav");
        if (file.length() > 0) return file;

        HttpURLConnection call = (HttpURLConnection) new URL(SITE + "api/tts").openConnection();
        try {
            call.setRequestMethod("POST");
            call.setInstanceFollowRedirects(false);            // a redirect is the sign-in page, not a clip
            call.setConnectTimeout(15_000);
            call.setReadTimeout(90_000);
            call.setRequestProperty("Content-Type", "application/json");
            String cookies = CookieManager.getInstance().getCookie(SITE);
            if (cookies != null) call.setRequestProperty("Cookie", cookies);
            call.setDoOutput(true);
            try (OutputStream body = call.getOutputStream()) {
                body.write(new JSONObject().put("text", text).toString().getBytes(StandardCharsets.UTF_8));
            }
            String type = String.valueOf(call.getContentType());
            if (call.getResponseCode() != 200 || !type.startsWith("audio/")) {
                throw new IOException("no clip: HTTP " + call.getResponseCode());
            }
            File part = File.createTempFile("clip", ".part", folder);
            try (InputStream in = call.getInputStream(); OutputStream out = new FileOutputStream(part)) {
                byte[] buffer = new byte[32 * 1024];
                for (int read; (read = in.read(buffer)) > 0; ) out.write(buffer, 0, read);
            }
            if (!part.renameTo(file)) throw new IOException("could not keep the clip");
        } finally {
            call.disconnect();
        }
        prune(folder, file);
        return file;
    }

    /** The oldest clips go once the cache is full. */
    private static synchronized void prune(File folder, File keep) {
        File[] files = folder.listFiles();
        if (files == null) return;
        long total = 0;
        for (File file : files) total += file.length();
        if (total <= CACHE_BYTES) return;
        Arrays.sort(files, Comparator.comparingLong(File::lastModified));
        for (File file : files) {
            if (total <= CACHE_BYTES) break;
            long size = file.length();
            if (!file.equals(keep) && file.delete()) total -= size;
        }
    }
}
