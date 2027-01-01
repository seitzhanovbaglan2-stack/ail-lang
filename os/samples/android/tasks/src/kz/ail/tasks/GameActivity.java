package kz.ail.tasks;

import android.app.Activity;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Shader;
import android.os.Bundle;
import android.view.MotionEvent;
import android.view.SurfaceHolder;
import android.view.SurfaceView;

/** A ball and a board: drawn by a thread of its own. */
public class GameActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(new Field(this));
    }

    static class Field extends SurfaceView implements SurfaceHolder.Callback, Runnable {
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG), sky = new Paint();
        private volatile boolean running;
        private float x = 100, y = 100, vx = 170, vy = 210, at = 180;
        private int points, w, h;
        private Thread thread;

        Field(Context c) { super(c); getHolder().addCallback(this); }

        @Override public void surfaceCreated(SurfaceHolder s) { running = true; thread = new Thread(this); thread.start(); }
        @Override public void surfaceChanged(SurfaceHolder s, int format, int w, int h) {
            this.w = w;
            this.h = h;
            sky.setShader(new LinearGradient(0, 0, 0, h, 0xFF1A237E, 0xFF7E57C2, Shader.TileMode.CLAMP));
        }
        @Override public void surfaceDestroyed(SurfaceHolder s) {
            running = false;
            try { thread.join(); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        }

        @Override public void run() {
            long last = System.nanoTime();
            while (running) {
                long now = System.nanoTime();
                step(Math.min((now - last) / 1e9f, 0.05f));
                last = now;
                Canvas c = getHolder().lockCanvas();
                if (c == null) continue;
                try { show(c); } finally { getHolder().unlockCanvasAndPost(c); }
                try { Thread.sleep(10); } catch (InterruptedException e) { return; }
            }
        }

        private synchronized void step(float d) {
            x += vx * d;
            y += vy * d;
            if (x < 14 && vx < 0 || x > w - 14 && vx > 0) vx = -vx;
            if (y < 14 && vy < 0) vy = -vy;
            if (vy > 0 && y > h - 54 && y < h - 30 && Math.abs(x - at) < 56) { vy = -vy * 1.03f; points++; }
            if (y > h + 40) { x = w / 2f; y = 40; vy = 210; points = 0; }
        }

        private void show(Canvas c) {
            c.drawRect(0, 0, w, h, sky);
            paint.setColor(Color.YELLOW);
            c.drawCircle(x, y, 14, paint);
            paint.setColor(Color.WHITE);
            c.drawRoundRect(new RectF(at - 50, h - 40, at + 50, h - 28), 6, 6, paint);
            paint.setTextSize(28);
            paint.setTextAlign(Paint.Align.CENTER);
            c.drawText("Ұпай: " + points, w / 2f, 44, paint);
        }

        @Override public synchronized boolean onTouchEvent(MotionEvent e) { at = e.getX(); return true; }
    }
}
