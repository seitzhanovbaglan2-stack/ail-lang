package kz.ail.tasks;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Paint;
import android.os.Bundle;
import android.os.Handler;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.view.ViewGroup;
import android.view.animation.AnimationUtils;
import android.view.inputmethod.EditorInfo;
import android.widget.BaseAdapter;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ListView;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONException;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

public class MainActivity extends Activity {
    private final List<Task> tasks = new ArrayList<>();
    private final Handler handler = new Handler();
    private final Adapter adapter = new Adapter();
    private SharedPreferences saved;
    private TextView count, clock;
    private EditText text;
    private ProgressBar bar;

    private final Runnable tick = new Runnable() {
        @Override public void run() {
            clock.setText(new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date()));
            handler.postDelayed(this, 1000);
        }
    };

    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.main);
        count = findViewById(R.id.count);
        clock = findViewById(R.id.clock);
        text = findViewById(R.id.text);
        bar = findViewById(R.id.bar);
        saved = getSharedPreferences("tasks", MODE_PRIVATE);
        load();
        ListView list = findViewById(R.id.list);
        list.setEmptyView(findViewById(R.id.empty));
        list.setAdapter(adapter);
        list.setOnItemClickListener((parent, view, at, id) -> open(at));
        list.setOnItemLongClickListener((parent, view, at, id) -> { ask(at); return true; });
        text.setOnEditorActionListener((v, action, event) -> {
            if (action == EditorInfo.IME_ACTION_DONE) { add(v); return true; }
            return false;
        });
        count();
    }

    @Override protected void onResume() { super.onResume(); handler.post(tick); }
    @Override protected void onPause() { super.onPause(); handler.removeCallbacks(tick); }

    private void load() {
        try {
            JSONArray all = new JSONArray(saved.getString("all", "[]"));
            for (int i = 0; i < all.length(); i++) tasks.add(new Task(all.getJSONObject(i)));
        } catch (JSONException e) {
            Toast.makeText(this, e.getMessage(), Toast.LENGTH_LONG).show();
        }
        if (tasks.isEmpty() && !saved.contains("all")) {
            tasks.add(new Task("Нан сатып алу"));
            tasks.add(new Task("Ағылшын тілінен үй жұмысы"));
            tasks.get(0).done = true;
            tasks.get(1).kind = 2;
        }
    }

    private void save() {
        JSONArray all = new JSONArray();
        try {
            for (Task t : tasks) all.put(t.json());
        } catch (JSONException e) {
            throw new RuntimeException(e);
        }
        saved.edit().putString("all", all.toString()).apply();
        adapter.notifyDataSetChanged();
        count();
    }

    private void count() {
        int done = 0;
        for (Task t : tasks) if (t.done) done++;
        count.setText(getString(R.string.done_of, done, tasks.size()));
        bar.setProgress(tasks.isEmpty() ? 0 : done * 100 / tasks.size());
    }

    public void add(View v) {
        String s = text.getText().toString().trim();
        if (s.isEmpty()) {
            text.setError("Алдымен жазыңыз");
            return;
        }
        tasks.add(new Task(s));
        text.setText("");
        save();
        count.startAnimation(AnimationUtils.loadAnimation(this, R.anim.grow));
    }

    private void open(int at) {
        Intent i = new Intent(this, TaskActivity.class);
        Task t = tasks.get(at);
        i.putExtra("at", at).putExtra("name", t.name).putExtra("kind", t.kind).putExtra("important", t.important).putExtra("part", t.part);
        startActivityForResult(i, 1);
    }

    @Override protected void onActivityResult(int request, int result, Intent data) {
        if (request != 1 || result != RESULT_OK) return;
        Task t = tasks.get(data.getIntExtra("at", 0));
        t.name = data.getStringExtra("name");
        t.kind = data.getIntExtra("kind", 0);
        t.part = data.getIntExtra("part", 0);
        t.important = data.getBooleanExtra("important", false);
        save();
        Toast.makeText(this, "Сақталды: " + t.name, Toast.LENGTH_SHORT).show();
    }

    private void ask(int at) {
        new AlertDialog.Builder(this)
                .setTitle("Өшіру керек пе?")
                .setMessage("«" + tasks.get(at).name + "» тізімнен алынады.")
                .setPositiveButton("Өшіру", (d, which) -> { tasks.remove(at); save(); })
                .setNegativeButton(android.R.string.cancel, null)
                .show();
    }

    @Override public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main, menu);
        return true;
    }

    @Override public boolean onOptionsItemSelected(MenuItem item) {
        switch (item.getItemId()) {
            case R.id.draw: startActivity(new Intent(this, DrawActivity.class)); return true;
            case R.id.game: startActivity(new Intent(this, GameActivity.class)); return true;
            case R.id.clear:
                tasks.removeIf(t -> t.done);
                save();
                return true;
            case R.id.about:
                new AlertDialog.Builder(this).setTitle(R.string.app).setMessage("AIL жүйесіндегі Android бағдарламасы").setPositiveButton(android.R.string.ok, null).show();
                return true;
        }
        return super.onOptionsItemSelected(item);
    }

    private class Adapter extends BaseAdapter {
        @Override public int getCount() { return tasks.size(); }
        @Override public Task getItem(int at) { return tasks.get(at); }
        @Override public long getItemId(int at) { return at; }

        @Override public View getView(int at, View row, ViewGroup parent) {
            if (row == null) row = getLayoutInflater().inflate(R.layout.row, parent, false);
            Task t = getItem(at);
            TextView name = row.findViewById(R.id.name);
            name.setText(t.name);
            name.setPaintFlags(t.done ? name.getPaintFlags() | Paint.STRIKE_THRU_TEXT_FLAG : name.getPaintFlags() & ~Paint.STRIKE_THRU_TEXT_FLAG);
            name.setTextColor(t.important ? getColor(R.color.accent) : t.done ? 0xFF999999 : 0xFF222222);
            ((TextView) row.findViewById(R.id.kind)).setText(getResources().getStringArray(R.array.kinds)[t.kind] + (t.part > 0 ? " · " + t.part + "%" : ""));
            CheckBox check = row.findViewById(R.id.check);
            check.setOnCheckedChangeListener(null);
            check.setChecked(t.done);
            check.setOnCheckedChangeListener((b, on) -> { t.done = on; save(); });
            return row;
        }
    }
}
