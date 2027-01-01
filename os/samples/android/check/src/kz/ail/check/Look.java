package kz.ail.check;
import android.app.Activity;
import android.animation.*;
import android.graphics.Color;
import android.os.Bundle;
import android.view.*;
import android.widget.*;
import java.util.*;
public class Look extends Activity {
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        setContentView(R.layout.look);
        LinearLayout side = findViewById(R.id.side);
        for (int i = 0; i < 12; i++) { Button x = new Button(this); x.setText("№ " + i); side.addView(x); }
        List<Map<String, Object>> rows = new ArrayList<>();
        for (int i = 0; i < 30; i++) { Map<String, Object> m = new HashMap<>(); m.put("t", "Ұяшық " + i); m.put("i", android.R.drawable.star_on); rows.add(m); }
        GridView g = findViewById(R.id.grid);
        g.setAdapter(new SimpleAdapter(this, rows, android.R.layout.activity_list_item, new String[]{"t", "i"}, new int[]{android.R.id.text1, android.R.id.icon}));
        g.setOnItemClickListener((p, v, at, id) -> Toast.makeText(this, "" + at, Toast.LENGTH_SHORT).show());
        View pic = findViewById(R.id.pic);
        ObjectAnimator turn = ObjectAnimator.ofFloat(pic, "rotation", 0, 360);
        turn.setDuration(2000);
        turn.setRepeatCount(ValueAnimator.INFINITE);
        turn.start();
        ((ToggleButton) findViewById(R.id.tog)).setChecked(true);
        findViewById(R.id.pop).setOnClickListener(v -> {
            PopupMenu m = new PopupMenu(this, v);
            m.getMenu().add(0, 1, 0, "Бірінші");
            m.getMenu().add(0, 2, 0, "Екінші").setCheckable(true).setChecked(true);
            m.setOnMenuItemClickListener(i -> { setTitle(i.getTitle()); return true; });
            m.show();
        });
        ((RatingBar) findViewById(R.id.stars)).setOnRatingBarChangeListener((r, v, u) -> setTitle("★ " + v));
    }
}
