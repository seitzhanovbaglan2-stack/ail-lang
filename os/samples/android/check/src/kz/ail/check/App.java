package kz.ail.check;
public class App extends android.app.Application {
    static App one;
    int made;
    @Override public void onCreate() { super.onCreate(); one = this; made++; }
}
