package kz.ail.tasks;

import org.json.JSONException;
import org.json.JSONObject;

/** One thing to do. */
class Task {
    String name;
    int kind, part;
    boolean done, important;

    Task(String name) { this.name = name; }

    Task(JSONObject o) throws JSONException {
        name = o.getString("name");
        kind = o.optInt("kind");
        part = o.optInt("part");
        done = o.optBoolean("done");
        important = o.optBoolean("important");
    }

    JSONObject json() throws JSONException {
        return new JSONObject().put("name", name).put("kind", kind).put("part", part).put("done", done).put("important", important);
    }
}
