package kz.ail.tasks;

import android.content.Context;
import android.content.res.TypedArray;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.util.AttributeSet;
import android.view.MotionEvent;
import android.view.View;

import java.util.ArrayList;

/** A sheet of paper for a finger. */
public class DrawView extends View {
    private static class Line {
        final Path path = new Path();
        final Paint paint;
        Line(Paint like) { paint = new Paint(like); }
    }

    private final ArrayList<Line> lines = new ArrayList<>();
    private final Paint pen = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint grid = new Paint();
    private float x, y;

    public DrawView(Context c, AttributeSet a) {
        super(c, a);
        TypedArray t = c.obtainStyledAttributes(a, R.styleable.DrawView);
        pen.setStyle(Paint.Style.STROKE);
        pen.setStrokeCap(Paint.Cap.ROUND);
        pen.setStrokeJoin(Paint.Join.ROUND);
        pen.setStrokeWidth(t.getDimension(R.styleable.DrawView_penWidth, 2));
        pen.setColor(t.getColor(R.styleable.DrawView_penColor, Color.BLACK));
        t.recycle();
        grid.setColor(0xFFECEFF1);
    }

    void color(int c) { pen.setColor(c); }
    void clear() { lines.clear(); invalidate(); }

    @Override protected void onDraw(Canvas c) {
        c.drawColor(Color.WHITE);
        for (int i = 0; i < getWidth(); i += 24) c.drawLine(i, 0, i, getHeight(), grid);
        for (int i = 0; i < getHeight(); i += 24) c.drawLine(0, i, getWidth(), i, grid);
        for (Line l : lines) c.drawPath(l.path, l.paint);
    }

    @Override public boolean onTouchEvent(MotionEvent e) {
        switch (e.getAction()) {
            case MotionEvent.ACTION_DOWN:
                Line l = new Line(pen);
                l.path.moveTo(x = e.getX(), y = e.getY());
                l.path.lineTo(x + 0.1f, y);
                lines.add(l);
                break;
            case MotionEvent.ACTION_MOVE:
                Path p = lines.get(lines.size() - 1).path;
                p.quadTo(x, y, (x + e.getX()) / 2, (y + e.getY()) / 2);
                x = e.getX();
                y = e.getY();
                break;
        }
        invalidate();
        return true;
    }
}
