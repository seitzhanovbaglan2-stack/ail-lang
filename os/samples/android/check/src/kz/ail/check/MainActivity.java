package kz.ail.check;

import android.animation.*;
import android.app.*;
import android.content.*;
import android.content.res.*;
import android.graphics.*;
import android.net.Uri;
import android.os.*;
import android.text.*;
import android.util.*;
import android.view.*;
import android.widget.*;
import java.io.*;
import java.math.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.text.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.*;
import java.util.regex.*;
import java.util.stream.*;

/** Every check writes "ok" or what went wrong into the log and on the screen. */
public class MainActivity extends Activity {
    interface Body { Object run() throws Throwable; }
    enum Color3 { RED, GREEN { @Override int n() { return 7; } }, BLUE; int n() { return ordinal(); } }
    static class Node<T extends Comparable<T>> { T v; Node<T> l, r; Node(T v) { this.v = v; } void add(T x) { if (x.compareTo(v) < 0) { if (l == null) l = new Node<>(x); else l.add(x); } else if (r == null) r = new Node<>(x); else r.add(x); } void walk(Consumer<T> c) { if (l != null) l.walk(c); c.accept(v); if (r != null) r.walk(c); } }
    static class Mine extends Exception { Mine(String s, Throwable t) { super(s, t); } }
    static class Data implements Serializable { int a = 5; String b = "x"; }

    private int good, bad;
    private final StringBuilder text = new StringBuilder();
    private TextView view;

    void is(String name, Object want, Body b) {
        Object got;
        try { got = b.run(); } catch (Throwable e) { StringWriter w = new StringWriter(); e.printStackTrace(new PrintWriter(w)); got = "threw " + w.toString().split("\n\tat android")[0].replace("\n", " | "); }
        String s = String.valueOf(got);
        if (s.equals(String.valueOf(want))) { good++; return; }
        bad++;
        String line = "BAD " + name + ": " + s + "  (wanted " + want + ")";
        Log.e("check", line);
        text.append(line).append('\n');
    }

    void sums() {                                // the same as in the Java of a computer
        List<String> want = new ArrayList<>();
        try (BufferedReader r = new BufferedReader(new InputStreamReader(getAssets().open("sums.txt"), "UTF-8"))) { String l; while ((l = r.readLine()) != null) want.add(l); } catch (IOException e) { throw new RuntimeException(e); }
        List<String> got = new Sums().run();
        for (int i = 0; i < want.size(); i++) { String g = i < got.size() ? got.get(i) : "nothing"; is("sum", want.get(i), () -> g); }
    }

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        ScrollView s = new ScrollView(this);
        view = new TextView(this);
        view.setPadding(16, 16, 16, 16);
        s.addView(view);
        setContentView(s);
        long t = SystemClock.elapsedRealtime();
        language(); texts(); collections(); streams(); numbers(); files(); threads(); sums(); android(); views();
        Log.i("check", "time " + (SystemClock.elapsedRealtime() - t));
        later();
    }

    void show() {
        Log.i("check", "good " + good + " bad " + bad);
        view.setText("Дұрыс: " + good + ", қате: " + bad + "\n\n" + text);
    }

    void language() {
        is("switch string", "two", () -> { String q = "b"; switch (q) { case "a": return "one"; case "b": return "two"; default: return "?"; } });
        is("enum", "GREEN 7 2 BLUE", () -> Color3.valueOf("GREEN") + " " + Color3.GREEN.n() + " " + Color3.BLUE.n() + " " + Color3.values()[2]);
        is("enum switch", 2, () -> { switch (Color3.GREEN) { case RED: return 1; case GREEN: return 2; default: return 3; } });
        is("enum map", "{RED=1, BLUE=3}", () -> { EnumMap<Color3, Integer> m = new EnumMap<>(Color3.class); m.put(Color3.BLUE, 3); m.put(Color3.RED, 1); return m; });
        is("enum set", "[RED, GREEN]", () -> EnumSet.of(Color3.GREEN, Color3.RED));
        is("bad enum", "java.lang.IllegalArgumentException", () -> { try { return Color3.valueOf("X"); } catch (IllegalArgumentException e) { return e.getClass().getName(); } });
        is("cause", "out in", () -> { try { try { throw new IllegalStateException("in"); } catch (Exception e) { throw new Mine("out", e); } } catch (Mine e) { return e.getMessage() + " " + e.getCause().getMessage(); } });
        is("finally", "abc", () -> { StringBuilder x = new StringBuilder("a"); try { try { throw new Error(); } finally { x.append("b"); } } catch (Error e) { x.append("c"); } return x; });
        is("null", "npe", () -> { String q = null; try { return q.length(); } catch (NullPointerException e) { return "npe"; } });
        is("bounds", "java.lang.ArrayIndexOutOfBoundsException", () -> { int[] a = new int[2]; try { return a[good + 100]; } catch (RuntimeException e) { return e.getClass().getName(); } });
        is("zero", "divide by zero", () -> { try { return 5 / (good - good); } catch (ArithmeticException e) { return e.getMessage(); } });
        is("cast", "cce", () -> { Object o = "s"; try { return ((Integer) o).intValue(); } catch (ClassCastException e) { return "cce"; } });
        is("generic tree", "[1, 3, 4, 7, 9]", () -> { Node<Integer> n = new Node<>(4); for (int i : new int[]{7, 1, 9, 3}) n.add(i); List<Integer> l = new ArrayList<>(); n.walk(l::add); return l; });
        is("arrays", "[[1, 2], [0, 5]]", () -> { int[][] a = new int[2][2]; a[0][0] = 1; a[0][1] = 2; a[1][1] = 5; return Arrays.deepToString(a); });
        is("long math", -6148914691236517206L, () -> 0x5555555555555555L << 1);
        is("shifts", "-1 2147483647 -16", () -> (-1 >> 5) + " " + (-1 >>> 1) + " " + (-1 << 4));
        is("char", "b98", () -> { char c = 'a'; c++; return "" + c + (int) c; });
        is("int cast", "2147483647 -128 0", () -> (int) 1e20 + " " + (byte) 128 + " " + (int) Double.NaN);
        is("float text", "0.1 1.0E10 100.0 3.4028235E38 1.0E-5 NaN", () -> 0.1f + " " + 1e10 + " " + 100.0 + " " + Float.MAX_VALUE + " " + 0.00001 + " " + 0.0 / 0);
        is("sync", 5, () -> { synchronized (this) { return 5; } });
        is("instance", "true false", () -> { Object o = new ArrayList<String>(); return (o instanceof List) + " " + (o instanceof Map); });
        is("reflect", "kz.ail.check.MainActivity$Data Data 5", () -> { Class<?> c = Class.forName("kz.ail.check.MainActivity$Data"); java.lang.reflect.Constructor<?> k = c.getDeclaredConstructor(); k.setAccessible(true); java.lang.reflect.Field f = c.getDeclaredField("a"); f.setAccessible(true); return c.getName() + " " + c.getSimpleName() + " " + f.getInt(k.newInstance()); });
        is("invoke", 12, () -> { java.lang.reflect.Method m = Math.class.getMethod("max", int.class, int.class); return m.invoke(null, 12, 3); });
        is("proxy", "hi", () -> ((Callable<?>) java.lang.reflect.Proxy.newProxyInstance(getClassLoader(), new Class[]{Callable.class}, (p, m, a) -> "hi")).call());
        is("varargs", "3", () -> String.format("%d", Arrays.asList(1, 2, 3).size()));
        is("interned", true, () -> "a" + 1 == ("a" + good).replace("" + good, "1").intern());
    }

    void texts() {
        is("format", "  7|007|ff|3.14|1,234,567|+5|abc  |50%", () -> String.format(Locale.US, "%3d|%03d|%x|%.2f|%,d|%+d|%-5s|%d%%", 7, 7, 255, Math.PI, 1234567, 5, "abc", 50));
        is("format2", "1.50e+03 true A null X", () -> String.format(Locale.US, "%.2e %b %c %s %S", 1500.0, true, 'A', null, "x"));
        is("split", "[a, b, , c]", () -> Arrays.toString("a,b,,c,,".split(",")));
        is("regex", "2026/12 john", () -> { Matcher m = Pattern.compile("(\\d{4})-(\\d+)").matcher("on 2026-12 ok"); m.find(); return m.group(1) + "/" + m.group(2) + " " + "JOHN".replaceAll("[A-Z]", "$0").toLowerCase(); });
        is("named", "ab", () -> { Matcher m = Pattern.compile("(?<k>\\w+)=").matcher("ab=3"); return m.find() ? m.group("k") : ""; });
        is("replace", "a-b-c", () -> "a b  c".replaceAll("\\s+", "-"));
        is("builder", "cba!0", () -> new StringBuilder("abc").reverse().append('!').append(0).toString());
        is("builder2", "hexlo", () -> { StringBuilder x = new StringBuilder("hello"); x.setCharAt(2, 'x'); x.deleteCharAt(3); x.insert(3, "l"); x.replace(3, 4, "l"); return x.toString(); });
        is("kazakh", "ҚАЗАҚСТАН 9 ә", () -> "Қазақстан".toUpperCase() + " " + "Қазақстан".length() + " " + "Ә".toLowerCase());
        is("bytes", "18 Қазақстан", () -> { byte[] x = "Қазақстан".getBytes(StandardCharsets.UTF_8); return x.length + " " + new String(x, "UTF-8"); });
        is("join", "a/b", () -> String.join("/", Arrays.asList("a", "b")) );
        is("compare", "-1 0 true", () -> "a".compareTo("b") + " " + "A".compareToIgnoreCase("a") + " " + "Ab".equalsIgnoreCase("aB"));
        is("hash", 96354, () -> "abc".hashCode());
        is("trim", "[x y]", () -> "[" + "  x y \n".trim() + "]");
        is("chars", "HeLLo", () -> { char[] a = "hello".toCharArray(); a[0] = Character.toUpperCase(a[0]); a[2] = a[3] = 'L'; return new String(a); });
        is("emoji", "2 1 128512", () -> "😀".length() + " " + "😀".codePointCount(0, 2) + " " + "😀".codePointAt(0));
        is("tokens", "3", () -> "" + new StringTokenizer("a b c").countTokens());
        is("scanner", "5 hi 2.5", () -> { Scanner q = new Scanner("5 hi 2.5").useLocale(Locale.US); return q.nextInt() + " " + q.next() + " " + q.nextDouble(); });
        is("base64", "0prQsNC3 Қаз", () -> android.util.Base64.encodeToString("Қаз".getBytes("UTF-8"), android.util.Base64.NO_WRAP) + " " + new String(java.util.Base64.getDecoder().decode("0prQsNC3"), "UTF-8"));
        is("sha", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", () -> { StringBuilder o = new StringBuilder(); for (byte x : MessageDigest.getInstance("SHA-256").digest("abc".getBytes())) o.append(String.format("%02x", x)); return o; });
        is("md5", "900150983cd24fb0d6963f7d28e17f72", () -> new BigInteger(1, MessageDigest.getInstance("MD5").digest("abc".getBytes())).toString(16));
        is("message", "5 x", () -> MessageFormat.format("{0} {1}", 5, "x"));
        is("uuid", 36, () -> UUID.randomUUID().toString().length());
        is("url", "a+b%3D host /p", () -> { java.net.URL u = new java.net.URL("http://host:80/p?q=1"); return java.net.URLEncoder.encode("a b=", "UTF-8") + " " + u.getHost() + " " + u.getPath(); });
    }

    void collections() {
        is("list", "[5, 1, 9] 1 true", () -> { List<Integer> l = new ArrayList<>(Arrays.asList(5, 3, 1)); l.remove(1); l.add(9); l.remove((Integer) 7); return l + " " + l.indexOf(1) + " " + l.contains(9); });
        is("sort", "[ccc, bb, a] [a, bb, ccc]", () -> { List<String> l = new ArrayList<>(Arrays.asList("bb", "a", "ccc")); l.sort(Comparator.comparing(String::length).reversed()); String x = l.toString(); Collections.sort(l); return x + " " + l; });
        is("then", "[b1, a2, c2]", () -> { List<String> l = Arrays.asList("c2", "b1", "a2"); Collections.sort(l, Comparator.comparing((String s) -> s.charAt(1)).thenComparing(Comparator.naturalOrder())); return l; });
        is("hashmap", "3 null 9 {a=1}", () -> { Map<String, Integer> m = new HashMap<>(); for (String s : "x y x x".split(" ")) m.merge(s, 1, Integer::sum); Map<String, Integer> k = new HashMap<>(); k.put("a", 1); return m.get("x") + " " + m.get("q") + " " + m.getOrDefault("z", 9) + " " + k; });
        is("treemap", "{a=1, b=2, c=3} a c b", () -> { TreeMap<String, Integer> m = new TreeMap<>(); m.put("c", 3); m.put("a", 1); m.put("b", 2); return m + " " + m.firstKey() + " " + m.lastKey() + " " + m.ceilingKey("aa"); });
        is("linked", "[b, a]", () -> { LinkedHashMap<String, Integer> m = new LinkedHashMap<>(); m.put("b", 1); m.put("a", 2); return m.keySet(); });
        is("compute", "{k=[1, 2]}", () -> { Map<String, List<Integer>> m = new HashMap<>(); m.computeIfAbsent("k", q -> new ArrayList<>()).add(1); m.computeIfAbsent("k", q -> new ArrayList<>()).add(2); return m; });
        is("iterator", "[1, 3]", () -> { List<Integer> l = new LinkedList<>(Arrays.asList(1, 2, 3)); for (Iterator<Integer> i = l.iterator(); i.hasNext(); ) if (i.next() == 2) i.remove(); return l; });
        is("deque", "2 1 3", () -> { ArrayDeque<Integer> d = new ArrayDeque<>(); d.push(1); d.push(2); d.addLast(3); return d.pop() + " " + d.peekFirst() + " " + d.pollLast(); });
        is("priority", "1 2 5", () -> { PriorityQueue<Integer> q = new PriorityQueue<>(Arrays.asList(5, 1, 2)); return q.poll() + " " + q.poll() + " " + q.poll(); });
        is("set", "[1, 2] 2", () -> { Set<Integer> s = new TreeSet<>(Arrays.asList(2, 1, 2)); return s + " " + s.size(); });
        is("entries", "ab6", () -> { Map<String, Integer> m = new TreeMap<>(); m.put("a", 2); m.put("b", 4); String s = ""; int n = 0; for (Map.Entry<String, Integer> e : m.entrySet()) { s += e.getKey(); n += e.getValue(); } return s + n; });
        is("cme", "cme", () -> { List<Integer> l = new ArrayList<>(Arrays.asList(1, 2, 3)); try { for (Integer i : l) l.remove(i); } catch (ConcurrentModificationException e) { return "cme"; } return "no"; });
        is("fixed", "uoe", () -> { try { Collections.unmodifiableList(new ArrayList<>()).add(null); return ""; } catch (UnsupportedOperationException e) { return "uoe"; } });
        is("arrays2", "[1, 2, 3] 1 [2, 3, 0] true", () -> { int[] a = {3, 1, 2}; Arrays.sort(a); return Arrays.toString(a) + " " + Arrays.binarySearch(a, 2) + " " + Arrays.toString(Arrays.copyOfRange(a, 1, 4)) + " " + Arrays.equals(a, new int[]{1, 2, 3}); });
        is("bitset", "{1, 5} 2", () -> { BitSet s = new BitSet(); s.set(5); s.set(1); return s + " " + s.cardinality(); });
        is("sub", "[2, 3]", () -> Arrays.asList(1, 2, 3, 4).subList(1, 3));
        is("shuffle", "[1, 2, 3]", () -> { List<Integer> l = new ArrayList<>(Arrays.asList(1, 2, 3)); Collections.shuffle(l, new Random(5)); Collections.sort(l); return l; });
        is("random", "-1170105035 234785527", () -> { Random r = new Random(42); return r.nextInt() + " " + r.nextInt(); });
        is("own key", "v", () -> { class K { int i; K(int i) { this.i = i; } public boolean equals(Object o) { return ((K) o).i == i; } public int hashCode() { return i; } } Map<K, String> m = new HashMap<>(); m.put(new K(3), "v"); return m.get(new K(3)); });
    }

    void streams() {
        is("stream", "[4, 16]", () -> Stream.of(1, 2, 3, 4).filter(x -> x % 2 == 0).map(x -> x * x).collect(Collectors.toList()));
        is("sum", "55 10 5.5", () -> IntStream.rangeClosed(1, 10).sum() + " " + IntStream.range(0, 10).count() + " " + IntStream.rangeClosed(1, 10).average().getAsDouble());
        is("joining", "[a-b]", () -> Stream.of("a", "b").collect(Collectors.joining("-", "[", "]")));
        is("group", "{1=[a, b], 2=[cc]}", () -> Stream.of("a", "cc", "b").collect(Collectors.groupingBy(String::length)));
        is("reduce", "Optional[6] 6", () -> Stream.of(1, 2, 3).reduce(Integer::sum) + " " + Stream.of(1, 2, 3).mapToInt(x -> x).sum());
        is("sorted", "c", () -> Stream.of("b", "c", "a").sorted(Comparator.reverseOrder()).findFirst().get());
        is("optional", "none 4", () -> Optional.empty().map(Object::toString).orElse("none") + " " + Optional.of(3).map(x -> x + 1).get());
        is("any", "true false", () -> Stream.of(1, 2).anyMatch(x -> x > 1) + " " + Stream.of(1, 2).allMatch(x -> x > 1));
        is("to map", "{a=1, bb=2}", () -> Stream.of("a", "bb").collect(Collectors.toMap(s -> s, String::length)));
        is("functions", "11 true", () -> { Function<Integer, Integer> f = x -> x + 1; Predicate<String> p = String::isEmpty; return f.andThen(x -> x * 1 + 5).apply(5) + " " + p.negate().test("a"); });
    }

    void numbers() {
        is("big", "2432902008176640000 1267650600228229401496703205376", () -> { BigInteger f = BigInteger.ONE; for (int i = 1; i <= 20; i++) f = f.multiply(BigInteger.valueOf(i)); return f + " " + BigInteger.valueOf(2).pow(100); });
        is("decimal", "0.3 3.33 1.25", () -> new BigDecimal("0.1").add(new BigDecimal("0.2")) + " " + new BigDecimal("10").divide(new BigDecimal("3"), 2, RoundingMode.HALF_UP) + " " + new BigDecimal("1.250").stripTrailingZeros());
        is("math", "3.0 8.0 5 -2 -1 3 1.0", () -> Math.sqrt(9) + " " + Math.pow(2, 3) + " " + Math.abs(-5) + " " + Math.round(-1.6) + " " + (long) Math.ceil(-1.5) + " " + Math.round(2.5f) + " " + Math.sin(Math.PI / 2));
        is("parse", "255 -12 3.5 true nfe", () -> { String s = Integer.parseInt("ff", 16) + " " + Long.parseLong("-12") + " " + Double.parseDouble("3.5") + " " + Boolean.parseBoolean("TRUE"); try { Integer.parseInt("x"); } catch (NumberFormatException e) { s += " nfe"; } return s; });
        is("radix", "101 ff 3 10", () -> Integer.toBinaryString(5) + " " + Integer.toHexString(255) + " " + Integer.bitCount(7) + " " + Integer.toString(16, 16));
        is("box", "true false true", () -> { int k = Integer.parseInt("1000"), j = Integer.parseInt("100"); Integer a = j, b = j / 1, c = k, d = k + a - b; return (a == b) + " " + (c == d) + " " + c.equals(d); });
        is("decimal format", "1,234.50 07 12%", () -> { DecimalFormatSymbols y = new DecimalFormatSymbols(Locale.US); return new DecimalFormat("#,##0.00", y).format(1234.5) + " " + new DecimalFormat("00").format(7) + " " + new DecimalFormat("0%", y).format(0.12); });
        is("date", "2024-02-29 13:05 Thu", () -> { SimpleDateFormat f = new SimpleDateFormat("yyyy-MM-dd HH:mm EEE", Locale.US); f.setTimeZone(TimeZone.getTimeZone("UTC")); return f.format(new Date(1709211900000L)); });
        is("date parse", 1709164800000L, () -> { SimpleDateFormat f = new SimpleDateFormat("dd.MM.yyyy", Locale.US); f.setTimeZone(TimeZone.getTimeZone("UTC")); return f.parse("29.02.2024").getTime(); });
        is("calendar", "2024 1 29 5 60", () -> { Calendar c = Calendar.getInstance(TimeZone.getTimeZone("UTC")); c.setTimeInMillis(1709211900000L); return c.get(Calendar.YEAR) + " " + c.get(Calendar.MONTH) + " " + c.get(Calendar.DAY_OF_MONTH) + " " + c.get(Calendar.DAY_OF_WEEK) + " " + c.get(Calendar.DAY_OF_YEAR); });
        is("calendar add", "31 0", () -> { Calendar c = new GregorianCalendar(2023, Calendar.DECEMBER, 31); c.add(Calendar.MONTH, 1); return c.get(Calendar.DAY_OF_MONTH) + " " + c.get(Calendar.MONTH); });
        is("crc", 891568578L, () -> { java.util.zip.CRC32 c = new java.util.zip.CRC32(); c.update("abc".getBytes()); return c.getValue(); });
    }

    void files() {
        is("file", "true 11 [salem, alem]", () -> {
            File f = new File(getFilesDir(), "a.txt");
            try (Writer w = new OutputStreamWriter(new FileOutputStream(f), "UTF-8")) { w.write("salem\nalem\n"); }
            List<String> l = new ArrayList<>();
            try (BufferedReader r = new BufferedReader(new FileReader(f))) { String s; while ((s = r.readLine()) != null) l.add(s); }
            return f.exists() + " " + f.length() + " " + l;
        });
        is("folder", "[a.txt] false", () -> { File d = getFilesDir(); String s = Arrays.toString(d.list()); new File(d, "a.txt").delete(); return s + " " + new File(d, "a.txt").exists(); });
        is("private", "xyz", () -> { try (FileOutputStream o = openFileOutput("p", MODE_PRIVATE)) { o.write("xyz".getBytes()); } try (InputStream i = openFileInput("p")) { byte[] x = new byte[10]; return new String(x, 0, i.read(x)); } });
        is("missing", "fnf", () -> { try { new FileInputStream("/no/such"); return ""; } catch (FileNotFoundException e) { return "fnf"; } });
        is("asset", "Мәтін файлы", () -> { try (BufferedReader r = new BufferedReader(new InputStreamReader(getAssets().open("hello.txt")))) { return r.readLine(); } });
        is("data", "7 2.5 hey", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); DataOutputStream d = new DataOutputStream(o); d.writeInt(7); d.writeDouble(2.5); d.writeUTF("hey"); DataInputStream i = new DataInputStream(new ByteArrayInputStream(o.toByteArray())); return i.readInt() + " " + i.readDouble() + " " + i.readUTF(); });
        is("gzip", "aaaaaaaaaa", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); try (java.util.zip.GZIPOutputStream g = new java.util.zip.GZIPOutputStream(o)) { g.write("aaaaaaaaaa".getBytes()); } return new BufferedReader(new InputStreamReader(new java.util.zip.GZIPInputStream(new ByteArrayInputStream(o.toByteArray())))).readLine(); });
        is("properties", "v", () -> { Properties p = new Properties(); p.load(new StringReader("# c\nk = v\n")); return p.getProperty("k"); });
        is("json", "{\"a\":1,\"b\":[true,null,\"q\\\"\"]} 1 3", () -> { org.json.JSONObject o = new org.json.JSONObject("{\"a\":1, \"b\":[true,null,\"q\\\"\"]}"); return o + " " + o.getInt("a") + " " + o.getJSONArray("b").length(); });
        is("bytebuffer", "258 1", () -> { java.nio.ByteBuffer x = java.nio.ByteBuffer.allocate(8); x.putShort((short) 258); x.flip(); int v = x.getShort(); x.clear(); x.order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(1); return v + " " + x.get(0); });
    }

    void threads() {
        is("join", 1000, () -> { AtomicInteger n = new AtomicInteger(); Thread[] ts = new Thread[4]; for (int i = 0; i < 4; i++) { ts[i] = new Thread(() -> { for (int k = 0; k < 250; k++) n.incrementAndGet(); }); ts[i].start(); } for (Thread t : ts) t.join(); return n.get(); });
        is("executor", "10 [0, 1, 4]", () -> { ExecutorService e = Executors.newFixedThreadPool(2); Future<Integer> f = e.submit(() -> 10); List<Integer> l = new ArrayList<>(); List<Future<Integer>> q = new ArrayList<>(); for (int i = 0; i < 3; i++) { int k = i; q.add(e.submit(() -> k * k)); } for (Future<Integer> x : q) l.add(x.get()); e.shutdown(); return f.get() + " " + l; });
        is("latch", true, () -> { CountDownLatch c = new CountDownLatch(2); for (int i = 0; i < 2; i++) new Thread(c::countDown).start(); return c.await(2, TimeUnit.SECONDS); });
        is("wait", "got", () -> { Object lock = new Object(); String[] box = {null}; new Thread(() -> { synchronized (lock) { box[0] = "got"; lock.notifyAll(); } }).start(); synchronized (lock) { while (box[0] == null) lock.wait(1000); } return box[0]; });
        is("queue", "6", () -> { BlockingQueue<Integer> q = new LinkedBlockingQueue<>(); new Thread(() -> { for (int i = 1; i < 4; i++) q.add(i); }).start(); int s = 0; for (int i = 0; i < 3; i++) s += q.take(); return "" + s; });
        is("cht", "{1=2}", () -> { ConcurrentHashMap<Integer, Integer> m = new ConcurrentHashMap<>(); m.putIfAbsent(1, 2); m.putIfAbsent(1, 3); return m; });
        is("lock", 3, () -> { java.util.concurrent.locks.ReentrantLock l = new java.util.concurrent.locks.ReentrantLock(); l.lock(); try { return 3; } finally { l.unlock(); } });
        is("local", "a", () -> { ThreadLocal<String> t = ThreadLocal.withInitial(() -> "a"); return t.get(); });
        is("interrupt", "int", () -> { String[] r = {""}; Thread t = new Thread(() -> { try { Thread.sleep(5000); } catch (InterruptedException e) { r[0] = "int"; } }); t.start(); Thread.sleep(20); t.interrupt(); t.join(1000); return r[0]; });
        is("future", "8", () -> CompletableFuture.supplyAsync(() -> 4).thenApply(x -> "" + x * 2).get());
    }

    void android() {
        is("app", "1 true", () -> App.one.made + " " + (getApplicationContext() == App.one));
        is("version", "1.7 7 kz.ail.check", () -> { android.content.pm.PackageInfo p = getPackageManager().getPackageInfo(getPackageName(), 0); return p.versionName + " " + p.versionCode + " " + p.packageName; });
        is("prefs", "x 5 true 1.5 [a] 99", () -> { SharedPreferences p = getSharedPreferences("t", 0); p.edit().clear().putString("s", "x").putInt("i", 5).putBoolean("b", true).putFloat("f", 1.5f).putStringSet("set", Collections.singleton("a")).commit(); return p.getString("s", "") + " " + p.getInt("i", 0) + " " + p.getBoolean("b", false) + " " + p.getFloat("f", 0) + " " + p.getStringSet("set", null) + " " + p.getLong("none", 99); });
        is("bundle", "7 z [1, 2] true", () -> { Bundle b = new Bundle(); b.putInt("i", 7); b.putString("s", "z"); b.putIntArray("a", new int[]{1, 2}); return b.getInt("i") + " " + b.getString("s") + " " + Arrays.toString(b.getIntArray("a")) + " " + b.containsKey("i"); });
        is("resources", "1 day 2 days 5 true 11 10 [3, 4]", () -> { Resources r = getResources(); return r.getQuantityString(R.plurals.days, 1, 1) + " " + r.getQuantityString(R.plurals.days, 2, 2) + " " + r.getInteger(R.integer.five) + " " + r.getBoolean(R.bool.yes) + " " + r.getDimensionPixelSize(R.dimen.wide) + " " + r.getDimensionPixelOffset(R.dimen.wide) + " " + Arrays.toString(r.getIntArray(R.array.nums)); });
        is("identifier", true, () -> getResources().getIdentifier("five", "integer", getPackageName()) == R.integer.five && getResources().getResourceEntryName(R.integer.five).equals("five"));
        is("no resource", "nf", () -> { try { getString(0x7f990001); return ""; } catch (Resources.NotFoundException e) { return "nf"; } });
        is("uri", "https a.kz /b/c c 1", () -> { Uri u = Uri.parse("https://a.kz/b/c?x=1#f"); return u.getScheme() + " " + u.getHost() + " " + u.getPath() + " " + u.getLastPathSegment() + " " + u.getQueryParameter("x"); });
        is("sparse", "b 2 5", () -> { SparseArray<String> s = new SparseArray<>(); s.put(9, "b"); s.put(5, "a"); return s.get(9) + " " + s.size() + " " + s.keyAt(0); });
        is("pair", "Pair{1 a}", () -> Pair.create(1, "a"));
        is("lru", "null 2", () -> { LruCache<Integer, Integer> c = new LruCache<>(2); c.put(1, 1); c.put(2, 2); c.put(3, 3); return c.get(1) + " " + c.get(2); });
        is("text utils", "true a,b", () -> TextUtils.isEmpty("") + " " + TextUtils.join(",", new String[]{"a", "b"}));
        is("span", "abc", () -> { SpannableString s = new SpannableString("abc"); s.setSpan(new android.text.style.ForegroundColorSpan(Color.RED), 0, 1, 0); return s.toString(); });
        is("html", "a b", () -> Html.fromHtml("<b>a</b> b").toString().trim());
        is("color", "-65536 255 16711935 -16744193", () -> Color.RED + " " + Color.green(0xFF00FF00) + " " + (Color.rgb(255, 0, 255) & 0xFFFFFF) + " " + Color.parseColor("#0080FF"));
        is("bitmap", "4 3 -65536 0", () -> { Bitmap b = Bitmap.createBitmap(4, 3, Bitmap.Config.ARGB_8888); b.setPixel(1, 1, Color.RED); return b.getWidth() + " " + b.getHeight() + " " + b.getPixel(1, 1) + " " + b.getPixel(0, 0); });
        is("canvas", "-16776961 -1", () -> { Bitmap b = Bitmap.createBitmap(10, 10, Bitmap.Config.ARGB_8888); Canvas c = new Canvas(b); c.drawColor(Color.WHITE); Paint p = new Paint(); p.setColor(Color.BLUE); c.save(); c.translate(5, 5); c.drawRect(0, 0, 3, 3, p); c.restore(); return b.getPixel(6, 6) + " " + b.getPixel(1, 1); });
        is("png", "5 5", () -> { Bitmap b = Bitmap.createBitmap(5, 5, Bitmap.Config.ARGB_8888); ByteArrayOutputStream o = new ByteArrayOutputStream(); b.compress(Bitmap.CompressFormat.PNG, 100, o); Bitmap q = BitmapFactory.decodeByteArray(o.toByteArray(), 0, o.size()); return q.getWidth() + " " + q.getHeight(); });
        is("matrix", "[12.0, 24.0]", () -> { Matrix m = new Matrix(); m.setScale(2, 2); m.postTranslate(10, 20); float[] p = {1, 2}; m.mapPoints(p); return Arrays.toString(p); });
        is("rect", "true Rect(5, 5 - 10, 10)", () -> { Rect r = new Rect(0, 0, 10, 10); boolean x = r.contains(3, 3); r.intersect(5, 5, 20, 20); return x + " " + r; });
        is("measure", true, () -> { Paint p = new Paint(); p.setTextSize(20); return p.measureText("hello") > 30 && p.measureText("hello") < 60; });
        is("build", "29 true", () -> Build.VERSION.SDK_INT + " " + (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O));
        is("clip", "salem", () -> { android.content.ClipboardManager c = (android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE); c.setPrimaryClip(ClipData.newPlainText("a", "salem")); return c.getPrimaryClip().getItemAt(0).getText(); });
        is("sql", "2 [b=20, a=10] 30 c", () -> {
            android.database.sqlite.SQLiteDatabase d = openOrCreateDatabase("t.db", 0, null);
            d.execSQL("DROP TABLE IF EXISTS t");
            d.execSQL("CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, n INTEGER DEFAULT 0)");
            d.execSQL("INSERT INTO t (name, n) VALUES ('a', 10), ('b', 20)");
            List<String> l = new ArrayList<>();
            android.database.Cursor c = d.rawQuery("SELECT name, n FROM t WHERE n >= ? ORDER BY n DESC", new String[]{"5"});
            int count = c.getCount();
            while (c.moveToNext()) l.add(c.getString(0) + "=" + c.getInt(c.getColumnIndex("n")));
            c.close();
            android.database.Cursor q = d.rawQuery("SELECT SUM(n) FROM t", null); q.moveToFirst(); int sum = q.getInt(0); q.close();
            ContentValues v = new ContentValues(); v.put("name", "c"); long id = d.insert("t", null, v); v.put("n", 5); d.update("t", v, "id=?", new String[]{"" + id});
            android.database.Cursor w = d.query("t", new String[]{"name"}, "n=5", null, null, null, null); w.moveToFirst(); String s = w.getString(0);
            d.close();
            return count + " " + l + " " + sum + " " + s;
        });
        is("no activity", "anf", () -> { try { startActivity(new Intent("no.such.ACTION")); return ""; } catch (ActivityNotFoundException e) { return "anf"; } });
    }

    void views() {
        is("inflate", "Абай 4", () -> { View v = getLayoutInflater().inflate(R.layout.look, null); return ((EditText) v.findViewById(R.id.a)).getText() + " " + ((TableLayout) ((ViewGroup) v).getChildAt(0)).getChildCount() * 2; });
        is("measure view", "100 50 20", () -> { FrameLayout f = new FrameLayout(this); View v = new View(this); f.addView(v, new FrameLayout.LayoutParams(20, 20, Gravity.RIGHT | Gravity.BOTTOM)); f.measure(View.MeasureSpec.makeMeasureSpec(100, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(50, View.MeasureSpec.EXACTLY)); f.layout(0, 0, 100, 50); return v.getRight() + " " + v.getBottom() + " " + v.getWidth(); });
        is("weights", "25 75", () -> { LinearLayout l = new LinearLayout(this); View a = new View(this), b = new View(this); l.addView(a, new LinearLayout.LayoutParams(0, 10, 1)); l.addView(b, new LinearLayout.LayoutParams(0, 10, 3)); l.measure(View.MeasureSpec.makeMeasureSpec(100, View.MeasureSpec.EXACTLY), 0); l.layout(0, 0, 100, 10); return a.getWidth() + " " + b.getWidth(); });
        is("watcher", "ab|b", () -> { EditText e = new EditText(this); String[] s = {""}; e.addTextChangedListener(new TextWatcher() { public void beforeTextChanged(CharSequence c, int a, int b, int d) { } public void onTextChanged(CharSequence c, int a, int b, int d) { } public void afterTextChanged(Editable x) { s[0] = x.toString(); } }); e.setText("ab"); String one = s[0]; e.getText().delete(0, 1); return one + "|" + e.getText(); });
        is("click", "hit true", () -> { Button b = new Button(this); b.setTag("hit"); String[] s = {""}; b.setOnClickListener(v -> s[0] = (String) v.getTag()); boolean r = b.performClick(); return s[0] + " " + r; });
        is("own view", "3", () -> { int[] n = {0}; View v = new View(this) { @Override protected void onMeasure(int w, int h) { n[0]++; setMeasuredDimension(30, 40); } @Override protected void onLayout(boolean c, int l, int t, int r, int b) { n[0]++; } @Override protected void onSizeChanged(int w, int h, int ow, int oh) { n[0]++; } }; v.measure(0, 0); v.layout(0, 0, v.getMeasuredWidth(), v.getMeasuredHeight()); return "" + n[0]; });
        is("radio", 2, () -> { RadioGroup g = new RadioGroup(this); for (int i = 1; i < 4; i++) { RadioButton r = new RadioButton(this); r.setId(i); g.addView(r); } g.check(1); ((RadioButton) g.getChildAt(1)).setChecked(true); return g.getCheckedRadioButtonId(); });
        is("tag", "null 5", () -> { View v = new View(this); String s = v.getTag(R.id.a) + ""; v.setTag(R.id.a, 5); return s + " " + v.getTag(R.id.a); });
    }

    void later() {
        Handler h = new Handler(Looper.getMainLooper());
        StringBuilder order = new StringBuilder();
        h.postDelayed(() -> order.append("3"), 60);
        h.postDelayed(() -> order.append("2"), 30);
        h.post(() -> order.append("1"));
        Runnable never = () -> order.append("x");
        h.postDelayed(never, 40);
        h.removeCallbacks(never);
        Handler m = new Handler(Looper.getMainLooper()) { @Override public void handleMessage(Message q) { order.append("m" + q.what + q.obj); } };
        m.sendMessage(m.obtainMessage(4, "o"));
        String[] async = {""};
        new AsyncTask<Integer, Integer, String>() {
            @Override protected void onPreExecute() { async[0] += "p"; }
            @Override protected String doInBackground(Integer... a) { publishProgress(1); return "r" + a[0]; }
            @Override protected void onProgressUpdate(Integer... a) { async[0] += "u" + a[0]; }
            @Override protected void onPostExecute(String s) { async[0] += s; show(); }
        }.execute(9);
        startService(new Intent(this, Work.class).putExtra("x", "1"));
        int[] twice = {0};
        bindService(new Intent(this, Work.class), new ServiceConnection() { public void onServiceConnected(ComponentName n, IBinder b) { twice[0] = ((Work.Me) b).twice(21); } public void onServiceDisconnected(ComponentName n) { } }, BIND_AUTO_CREATE);
        startService(new Intent(this, Queue.class).setAction("job"));
        BroadcastReceiver own = new BroadcastReceiver() { @Override public void onReceive(Context c, Intent i) { Hear.heard += "own;"; } };
        registerReceiver(own, new IntentFilter("kz.A"));
        sendBroadcast(new Intent("kz.A").putExtra("n", 1));
        sendBroadcast(new Intent(this, Hear.class).setAction("kz.B").putExtra("n", 2));
        float[] moved = {0};
        ValueAnimator a = ValueAnimator.ofFloat(0, 10);
        a.setDuration(200);
        a.addUpdateListener(v -> moved[0] = (float) v.getAnimatedValue());
        boolean[] ended = {false};
        a.addListener(new AnimatorListenerAdapter() { @Override public void onAnimationEnd(Animator x) { ended[0] = true; } });
        a.start();
        HandlerThread side = new HandlerThread("side");
        side.start();
        String[] there = {""};
        new Handler(side.getLooper()).post(() -> there[0] = Thread.currentThread().getName());
        new Thread(() -> runOnUiThread(() -> there[0] += Looper.myLooper() == Looper.getMainLooper() ? "+ui" : "-")).start();
        h.postDelayed(() -> {
            is("handler", "1m4o23", () -> order);
            is("async", "pu1r9", () -> async[0]);
            is("service", "cs1b 42", () -> Work.log + " " + twice[0]);
            is("intent service", "job", () -> Queue.log);
            is("receivers", "own;kz.B:2;", () -> Hear.heard);
            is("animator", "10.0 true", () -> moved[0] + " " + ended[0]);
            is("handler thread", true, () -> there[0].contains("side") && there[0].contains("+ui"));
            is("shown", true, () -> view.getWidth() > 300 && view.isShown());
            stopService(new Intent(this, Work.class));
            show();
            h.postDelayed(() -> { is("stopped", "cs1bd", () -> Work.log); show(); startActivity(new Intent(this, Look.class)); }, 500);
        }, 1200);
    }
}
