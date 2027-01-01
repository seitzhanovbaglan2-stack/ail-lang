package kz.ail.tasks;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.MenuItem;
import android.widget.EditText;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;

public class TaskActivity extends Activity implements SeekBar.OnSeekBarChangeListener {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        setContentView(R.layout.task);
        getActionBar().setDisplayHomeAsUpEnabled(true);
        Intent given = getIntent();
        EditText name = findViewById(R.id.name);
        Spinner kind = findViewById(R.id.kind);
        Switch important = findViewById(R.id.important);
        SeekBar seek = findViewById(R.id.seek);
        name.setText(given.getStringExtra("name"));
        name.setSelection(name.length());
        kind.setSelection(given.getIntExtra("kind", 0));
        important.setChecked(given.getBooleanExtra("important", false));
        seek.setOnSeekBarChangeListener(this);
        seek.setProgress(given.getIntExtra("part", 0));
        findViewById(R.id.save).setOnClickListener(v -> {
            Intent back = new Intent();
            back.putExtra("at", given.getIntExtra("at", 0));
            back.putExtra("name", name.getText().toString());
            back.putExtra("kind", kind.getSelectedItemPosition());
            back.putExtra("important", important.isChecked());
            back.putExtra("part", seek.getProgress());
            setResult(RESULT_OK, back);
            finish();
        });
    }

    @Override public void onProgressChanged(SeekBar bar, int part, boolean user) {
        ((TextView) findViewById(R.id.part)).setText("Дайындығы: " + part + "%");
    }
    @Override public void onStartTrackingTouch(SeekBar bar) { }
    @Override public void onStopTrackingTouch(SeekBar bar) { }

    @Override public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == android.R.id.home) { finish(); return true; }
        return super.onOptionsItemSelected(item);
    }
}
