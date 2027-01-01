package kz.ail.check;
import android.content.*;
public class Hear extends BroadcastReceiver {
    static String heard = "";
    @Override public void onReceive(Context c, Intent i) { heard += i.getAction() + ":" + i.getIntExtra("n", -1) + ";"; }
}
