package com.bookchive.app;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BitmapShader;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.webkit.CookieManager;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/** The notification picture, like the site's "Continue" banner: the cover, darkened below, the author's round picture on it. */
final class Artwork {
    private static final int SIZE = 512;
    private static final int MAX_BYTES = 8 * 1024 * 1024;

    private Artwork() {
    }

    /** Null when neither picture can be loaded. Blocks: call off the UI thread. */
    static Bitmap compose(String coverUrl, String avatarUrl, String siteHost) {
        Bitmap cover = load(coverUrl, siteHost);
        Bitmap avatar = load(avatarUrl, siteHost);
        if (cover == null && avatar == null) return null;
        Bitmap out = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(out);
        Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);
        canvas.drawColor(Color.rgb(58, 56, 53));
        if (cover != null) fill(canvas, paint, cover, new RectF(0, 0, SIZE, SIZE), false);
        paint.setShader(new LinearGradient(0, SIZE * 0.45f, 0, SIZE, 0x00000000, 0xB3000000, Shader.TileMode.CLAMP));
        canvas.drawRect(0, 0, SIZE, SIZE, paint);
        paint.setShader(null);
        if (avatar != null) {
            // alone it sits in the middle; on a cover it sits in the lower left corner
            float d = cover == null ? 260 : 150;
            float left = cover == null ? (SIZE - d) / 2 : 28;
            float top = cover == null ? (SIZE - d) / 2 : SIZE - d - 28;
            paint.setColor(Color.WHITE);
            canvas.drawCircle(left + d / 2, top + d / 2, d / 2 + 6, paint);
            fill(canvas, paint, avatar, new RectF(left, top, left + d, top + d), true);
        }
        return out;
    }

    private static void fill(Canvas canvas, Paint paint, Bitmap picture, RectF box, boolean round) {
        BitmapShader shader = new BitmapShader(picture, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP);
        float scale = Math.max(box.width() / picture.getWidth(), box.height() / picture.getHeight());
        Matrix matrix = new Matrix();
        matrix.setScale(scale, scale);
        matrix.postTranslate(box.centerX() - picture.getWidth() * scale / 2, box.centerY() - picture.getHeight() * scale / 2);
        shader.setLocalMatrix(matrix);
        paint.setShader(shader);
        if (round) canvas.drawOval(box, paint);
        else canvas.drawRect(box, paint);
        paint.setShader(null);
    }

    private static Bitmap load(String address, String siteHost) {
        if (address == null || !address.startsWith("https://")) return null;
        HttpURLConnection connection = null;
        try {
            URL url = new URL(address);
            connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(8000);
            // the site's pictures sit behind the login; the cookie goes to the site only, never along a redirect
            if (siteHost.equals(url.getHost())) {
                connection.setInstanceFollowRedirects(false);
                String signedIn = CookieManager.getInstance().getCookie(address);
                if (signedIn != null) connection.setRequestProperty("Cookie", signedIn);
            }
            if (connection.getResponseCode() != 200) return null;
            try (InputStream in = connection.getInputStream()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] buffer = new byte[16384];
                for (int n; (n = in.read(buffer)) > 0; ) {
                    bytes.write(buffer, 0, n);
                    if (bytes.size() > MAX_BYTES) return null;
                }
                byte[] data = bytes.toByteArray();
                BitmapFactory.Options options = new BitmapFactory.Options();
                options.inJustDecodeBounds = true;
                BitmapFactory.decodeByteArray(data, 0, data.length, options);
                options.inSampleSize = 1;
                while (Math.min(options.outWidth, options.outHeight) / (options.inSampleSize * 2) >= SIZE) options.inSampleSize *= 2;
                options.inJustDecodeBounds = false;
                return BitmapFactory.decodeByteArray(data, 0, data.length, options);
            }
        } catch (IOException | RuntimeException ignored) {
            return null;        // a picture is decoration: the notification shows without it
        } finally {
            if (connection != null) connection.disconnect();
        }
    }
}
