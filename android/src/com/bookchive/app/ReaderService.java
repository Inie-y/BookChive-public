package com.bookchive.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.drawable.Icon;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;

import java.util.Locale;

/**
 * Reads text pieces with the phone's speech engine as a foreground media service, so it goes on with the screen off.
 * The page hands over all pieces at once; pause / play from the notification work without the page running.
 * With the voice "gemini" the pieces are heard in the online voice instead (OnlineVoice).
 */
public class ReaderService extends Service {
    static final String ACTION_SPEAK = "speak";
    static final String ACTION_HALT = "halt";
    static final String ACTION_NOTICE = "notice";
    static final String ACTION_PLAY = "play";
    static final String ACTION_PAUSE = "pause";
    static final String ACTION_STOP = "stop";
    static final String ACTION_PREV = "prev";
    static final String ACTION_NEXT = "next";

    private static final String CHANNEL = "reading";
    private static final int NOTIFICATION = 1;
    // after the last piece or a halt, time for the page to bring the next chapter or file, the screen off included
    private static final long IDLE_STOP_MS = 90_000;
    private static final long WAKE_LIMIT_MS = 4 * 60 * 60 * 1000L;

    interface Listener {
        void event(String type, String job, int index, int at);
    }

    static final class Job {
        final String id;
        final String[] chunks;
        final float rate;

        final String voice;          // "" = the phone's default Korean voice

        final int[] starts;          // pieces that begin a paragraph, ascending
        final int from;              // the piece to begin with

        Job(String id, String[] chunks, float rate, String voice, int[] starts, int from) {
            this.starts = starts;
            this.from = from;
            this.voice = voice;
            this.id = id;
            this.chunks = chunks;
            this.rate = rate;
        }

        boolean online() {
            return OnlineVoice.NAME.equals(voice);
        }
    }

    static volatile Job pending;
    static volatile Listener listener;
    static volatile boolean running;
    static volatile String title = "BookChive";
    static volatile String author = "";
    static volatile Bitmap art;

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Runnable idleStop = this::quit;
    private final Runnable idleRelease = this::release;
    private TextToSpeech tts;
    private OnlineVoice onlineVoice;
    private boolean ready;
    private MediaSession session;
    private PowerManager.WakeLock wake;
    private AudioFocusRequest focus;
    private Job job;
    private int index;
    private int generation;          // events of dropped queues are ignored
    private boolean playing;

    @Override
    public void onCreate() {
        super.onCreate();
        running = true;
        getSystemService(NotificationManager.class)
                .createNotificationChannel(new NotificationChannel(CHANNEL, "Read aloud", NotificationManager.IMPORTANCE_LOW));

        session = new MediaSession(this, "BookChive");
        session.setCallback(new MediaSession.Callback() {
            @Override public void onPlay() { play(); }
            @Override public void onPause() { pause(); }
            @Override public void onStop() { stopByUser(); }
            @Override public void onSkipToPrevious() { skip(-1); }
            @Override public void onSkipToNext() { skip(1); }
            @Override public void onCustomAction(String action, android.os.Bundle extras) { if (ACTION_STOP.equals(action)) stopByUser(); }
        });
        session.setActive(true);

        wake = getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "bookchive:reading");
        wake.setReferenceCounted(false);

        AudioAttributes speech = new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
        focus = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(speech)
                .setWillPauseWhenDucked(true)
                .setOnAudioFocusChangeListener(change -> { if (change < 0) pause(); }, main)   // a call, another player
                .build();

        onlineVoice = new OnlineVoice(this, main, speech, new OnlineVoice.Listener() {
            @Override public void started(int piece) { told(piece, "start", 0); }
            @Override public void finished() { told(job == null ? 0 : job.chunks.length - 1, "end", 0); }
            @Override public void failed(int piece) { told(piece, "error", 0); }
        });

        tts = new TextToSpeech(this, status -> main.post(() -> {
            if (status != TextToSpeech.SUCCESS) {
                emit("error", -1, 0);
                quit();
                return;
            }
            tts.setLanguage(Locale.KOREA);
            tts.setAudioAttributes(speech);
            ready = true;
            if (playing && (job == null || !job.online())) enqueue();     // the online voice did not wait
        }));
        tts.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) { heard(id, "start", 0); }
            @Override public void onRangeStart(String id, int start, int end, int frame) { heard(id, "boundary", start); }
            @Override public void onDone(String id) { heard(id, "end", 0); }
            @Override public void onError(String id) { heard(id, "error", 0); }
        });
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent == null ? ACTION_STOP : String.valueOf(intent.getAction());
        switch (action) {
            case ACTION_SPEAK:
                show();                                   // must happen at once after startForegroundService()
                if (pending != null) {
                    job = pending;
                    pending = null;
                    index = job.from;
                    play();
                }
                break;
            case ACTION_HALT:
                silence();
                playing = false;
                show();
                main.postDelayed(idleRelease, IDLE_STOP_MS);     // awake a little longer: new text may be on its way
                main.postDelayed(idleStop, 30 * 60 * 1000L);     // a forgotten pause does not stay for good
                break;
            case ACTION_PLAY:
                play();
                break;
            case ACTION_PAUSE:
                pause();
                break;
            case ACTION_PREV:
                skip(-1);
                break;
            case ACTION_NEXT:
                skip(1);
                break;
            case ACTION_NOTICE:
                show();
                break;
            default:
                stopByUser();
        }
        return START_NOT_STICKY;
    }

    private void play() {
        if (job == null) return;
        main.removeCallbacks(idleStop);
        main.removeCallbacks(idleRelease);
        getSystemService(AudioManager.class).requestAudioFocus(focus);
        wake.acquire(WAKE_LIMIT_MS);
        playing = true;
        if (canSpeak()) enqueue();
        show();
        emit("playing", index, 0);
    }

    private boolean canSpeak() {
        return ready || (job != null && job.online());
    }

    private void enqueue() {
        silence();
        if (job.online()) {
            onlineVoice.play(job.chunks, job.rate, index);
            return;
        }
        tts.setSpeechRate(job.rate);
        chooseVoice(job.voice);
        for (int i = index; i < job.chunks.length; i++) {
            tts.speak(job.chunks[i], TextToSpeech.QUEUE_ADD, null, generation + ":" + i);
        }
    }

    private void chooseVoice(String name) {
        tts.setLanguage(Locale.KOREA);
        if (name.isEmpty()) return;
        try {
            for (Voice voice : tts.getVoices()) {
                if (voice.getName().equals(name)) {
                    tts.setVoice(voice);
                    return;
                }
            }
        } catch (RuntimeException ignored) {
            // the engine cannot list its voices: read with the default one
        }
    }

    private void silence() {
        main.removeCallbacks(idleStop);
        main.removeCallbacks(idleRelease);
        generation++;
        onlineVoice.stop();
        if (ready) tts.stop();
    }

    private void pause() {
        if (!playing) return;
        silence();
        playing = false;
        release();
        show();
        emit("paused", index, 0);
        main.postDelayed(idleStop, 30 * 60 * 1000L);
    }

    /** To the paragraph before or after the one being read. */
    private void skip(int step) {
        if (job == null || job.starts.length == 0) return;
        int at = 0;
        while (at + 1 < job.starts.length && job.starts[at + 1] <= index) at++;
        int to = job.starts[Math.max(0, Math.min(at + step, job.starts.length - 1))];
        index = to;
        if (!playing) {
            emit("start", index, 0);          // the page moves its place along
            return;
        }
        if (canSpeak()) enqueue();
    }

    private void stopByUser() {
        emit("stopped", index, 0);
        quit();
    }

    private void heard(String id, String type, int at) {
        main.post(() -> {
            String[] parts = id.split(":");
            if (job == null || Integer.parseInt(parts[0]) != generation) return;
            told(Integer.parseInt(parts[1]), type, at);
        });
    }

    /** What either voice reports about a piece; on the main thread. */
    private void told(int piece, String type, int at) {
        if (job == null) return;
        if (type.equals("start")) index = piece;
        emit(type, piece, at);
        if (type.equals("error") || (type.equals("end") && piece == job.chunks.length - 1)) {
            playing = false;
            main.postDelayed(idleStop, IDLE_STOP_MS);       // stays awake until then (quit releases)
        }
    }

    private void emit(String type, int piece, int at) {
        Listener to = listener;
        if (to != null && job != null) to.event(type, job.id, piece, at);
    }

    private void release() {
        if (wake.isHeld()) wake.release();
    }

    private PendingIntent command(String action) {
        return PendingIntent.getService(this, action.hashCode(),
                new Intent(this, ReaderService.class).setAction(action), PendingIntent.FLAG_IMMUTABLE);
    }

    private Notification.Action action(int icon, String label, String command) {
        return new Notification.Action.Builder(Icon.createWithResource(this, icon), label, command(command)).build();
    }

    private void show() {
        Bitmap picture = art;
        MediaMetadata.Builder about = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, author);
        if (picture != null) about.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, picture);
        session.setMetadata(about.build());
        // Android 13+ draws its media buttons from this state, older ones from the notification's actions below.
        session.setPlaybackState(new PlaybackState.Builder()
                .setActions(PlaybackState.ACTION_PLAY | PlaybackState.ACTION_PAUSE | PlaybackState.ACTION_PLAY_PAUSE
                        | PlaybackState.ACTION_STOP | PlaybackState.ACTION_SKIP_TO_PREVIOUS | PlaybackState.ACTION_SKIP_TO_NEXT)
                .addCustomAction(ACTION_STOP, "Stop", R.drawable.ic_stop)
                .setState(playing ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED,
                        PlaybackState.PLAYBACK_POSITION_UNKNOWN, 1f)
                .build());

        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
        Notification notification = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_speaker)
                .setLargeIcon(picture)
                .setContentTitle(title)
                .setContentText(author)
                .setContentIntent(open)
                .setOnlyAlertOnce(true)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .addAction(action(R.drawable.ic_prev, "Previous paragraph", ACTION_PREV))
                .addAction(playing ? action(R.drawable.ic_pause, "Pause", ACTION_PAUSE) : action(R.drawable.ic_play, "Play", ACTION_PLAY))
                .addAction(action(R.drawable.ic_next, "Next paragraph", ACTION_NEXT))
                .addAction(action(R.drawable.ic_stop, "Stop", ACTION_STOP))
                .setStyle(new Notification.MediaStyle().setMediaSession(session.getSessionToken()).setShowActionsInCompactView(0, 1, 2))
                .build();
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        } else {
            startForeground(NOTIFICATION, notification);
        }
    }

    private void quit() {
        silence();
        playing = false;
        release();
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    @Override
    public void onDestroy() {
        running = false;
        main.removeCallbacks(idleStop);
        release();
        getSystemService(AudioManager.class).abandonAudioFocusRequest(focus);
        onlineVoice.shutdown();
        tts.shutdown();
        session.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
