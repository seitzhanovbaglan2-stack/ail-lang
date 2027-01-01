package kz.ail.check;
public class Queue extends android.app.IntentService {
    static volatile String log = "";
    public Queue() { super("q"); }
    @Override protected void onHandleIntent(android.content.Intent i) { log += i.getAction() + (android.os.Looper.myLooper() == android.os.Looper.getMainLooper() ? "!" : ""); }
}
