package kz.ail.check;
import android.app.Service;
import android.content.Intent;
import android.os.*;
public class Work extends Service {
    static String log = "";
    class Me extends Binder { int twice(int a) { return a * 2; } }
    @Override public void onCreate() { log += "c"; }
    @Override public int onStartCommand(Intent i, int flags, int id) { log += "s" + i.getStringExtra("x"); return START_STICKY; }
    @Override public IBinder onBind(Intent i) { log += "b"; return new Me(); }
    @Override public void onDestroy() { log += "d"; }
}
