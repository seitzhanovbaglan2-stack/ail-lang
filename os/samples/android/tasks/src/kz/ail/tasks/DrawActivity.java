package kz.ail.tasks;

import android.app.Activity;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.View;
import android.widget.LinearLayout;

public class DrawActivity extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.draw);
        DrawView board = findViewById(R.id.board);
        LinearLayout row = findViewById(R.id.colors);
        for (int c : new int[]{0xFFFF7043, 0xFF00796B, 0xFF1E88E5, 0xFFFDD835, 0xFF212121}) {
            View v = new View(this);
            GradientDrawable d = new GradientDrawable();
            d.setShape(GradientDrawable.OVAL);
            d.setColor(c);
            v.setBackground(d);
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(36, 36);
            p.setMargins(8, 0, 8, 0);
            row.addView(v, p);
            v.setOnClickListener(q -> {
                board.color(c);
                q.animate().scaleX(1.3f).scaleY(1.3f).setDuration(120).withEndAction(() -> q.animate().scaleX(1).scaleY(1).setDuration(120));
            });
            v.setOnLongClickListener(q -> { board.clear(); return true; });
        }
    }
}
