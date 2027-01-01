package kz.ail.check;

import java.io.*;
import java.math.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.text.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.*;
import java.util.regex.*;
import java.util.stream.*;
import java.util.zip.*;

/** The same lines must come out here and in the Java of a real computer (assets/sums.txt was made there). */
public class Sums {
    interface Body { Object run() throws Exception; }
    private final List<String> lines = new ArrayList<>();

    private void p(String name, Body b) {
        String s;
        try { s = String.valueOf(b.run()); } catch (NullPointerException | ClassCastException | IndexOutOfBoundsException | ArrayStoreException | NegativeArraySizeException e) { s = "threw " + e.getClass().getName(); }  // the words differ from one system to the other
        catch (Throwable e) { s = "threw " + e.getClass().getName() + ": " + e.getMessage(); }
        lines.add(name + " = " + s.replace("\n", "\\n").replace("HeapByteBuffer", "ByteBuffer"));
    }
    static String hex(byte[] b) { StringBuilder s = new StringBuilder(); for (byte x : b) s.append(String.format("%02x", x)); return s.toString(); }

    enum Color { RED, GREEN { @Override int k() { return 7; } }, BLUE; int k() { return 1; } }
    static class Node<T extends Comparable<T>> { T v; Node<T> l, r; Node(T v) { this.v = v; }
        void add(T x) { if (x.compareTo(v) < 0) { if (l == null) l = new Node<>(x); else l.add(x); } else { if (r == null) r = new Node<>(x); else r.add(x); } }
        void walk(Consumer<T> c) { if (l != null) l.walk(c); c.accept(v); if (r != null) r.walk(c); } }
    static class Res implements AutoCloseable { static StringBuilder log = new StringBuilder(); String n; Res(String n) { this.n = n; log.append("+").append(n); } public void close() { log.append("-").append(n); } }
    static class Person { String name; int age; Person(String n, int a) { name = n; age = a; } String getName() { return name; } int getAge() { return age; } public String toString() { return name + ":" + age; }
        @Override public boolean equals(Object o) { return o instanceof Person && ((Person) o).name.equals(name); } @Override public int hashCode() { return name.hashCode(); } }

    List<String> run() {
        numbers(); texts(); lists(); maps(); streams(); big(); time(); bytes(); threads(); language();
        return lines;
    }

    void numbers() {
        p("int over", () -> Integer.MAX_VALUE + 1);
        p("div", () -> (-7 / 2) + " " + (-7 % 2) + " " + Math.floorDiv(-7, 2) + " " + Math.floorMod(-7, 2));
        p("shift", () -> (-17 >> 2) + " " + (-17 >>> 28) + " " + (1 << 33) + " " + (1L << 33) + " " + (-1L >>> 60));
        p("casts", () -> (byte) 200 + " " + (short) 70000 + " " + (int) 3.99e10 + " " + (int) Double.NaN + " " + (long) -1.5f + " " + (char) 1178 + " " + (int) 'z');
        p("doubles", () -> 0.1 + 0.2 + " " + 1.0 / 3 + " " + 1e21 + " " + 1e-5 + " " + 100.0 + " " + 123456789.125 + " " + 1.0 / 0 + " " + -0.0);
        p("floats", () -> 0.1f + 0.2f + " " + 1f / 3 + " " + 1e10f + " " + 3.4e38f * 10 + " " + 16777217f);
        p("double more", () -> Double.MAX_VALUE + " " + Double.MIN_VALUE + " " + Math.PI + " " + Math.E + " " + 4.35 * 100 + " " + 1.1 * 1.1);
        p("round", () -> Math.round(2.5) + " " + Math.round(-2.5) + " " + Math.round(1.49f) + " " + Math.rint(2.5) + " " + Math.ceil(-0.5) + " " + Math.floor(-1.1));
        p("math", () -> Math.hypot(3, 4) + " " + Math.pow(2, 0.5) + " " + Math.cbrt(27) + " " + Math.log10(1000) + " " + Math.exp(1) + " " + Math.log(10) + " " + Math.signum(-3.0));
        p("trig", () -> String.format("%.12f %.12f %.12f", Math.sin(1), Math.tan(2), Math.atan2(1, -2)));
        p("exact", () -> { try { return Math.addExact(Integer.MAX_VALUE, 1); } catch (ArithmeticException e) { return "too much"; } });
        p("exact2", () -> { try { return Math.multiplyExact(1L << 40, 1L << 40); } catch (ArithmeticException e) { return "too much"; } });
        p("bits", () -> Integer.bitCount(255) + " " + Integer.reverse(1) + " " + Integer.highestOneBit(100) + " " + Integer.numberOfLeadingZeros(1) + " " + Long.numberOfTrailingZeros(1024) + " " + Integer.rotateLeft(0x80000001, 1));
        p("bases", () -> Integer.toBinaryString(10) + " " + Integer.toHexString(-1) + " " + Integer.toOctalString(64) + " " + Long.toHexString(-2L) + " " + Integer.toString(-255, 16) + " " + Integer.parseInt("-7f", 16) + " " + Integer.parseUnsignedInt("4294967295"));
        p("parse", () -> Integer.parseInt("12a"));
        p("parse2", () -> Double.parseDouble(" 1.5e3 ") + " " + Float.parseFloat("0x1p3") + " " + Double.valueOf("-.5"));
        p("parse3", () -> Integer.parseInt(""));
        p("parse4", () -> Long.parseLong("9223372036854775808"));
        p("compare", () -> Integer.compare(3, 5) + " " + Double.compare(0.0, -0.0) + " " + Boolean.compare(true, false) + " " + "b".compareTo("abc") + " " + Character.compare('a', 'c'));
        p("bits of", () -> Double.doubleToLongBits(1.5) + " " + Float.floatToIntBits(-2f) + " " + Float.intBitsToFloat(0x40490fdb) + " " + Double.longBitsToDouble(1));
        p("char", () -> Character.isLetter('ң') + " " + Character.isDigit('5') + " " + Character.toUpperCase('ғ') + " " + Character.isWhitespace(' ') + " " + Character.getNumericValue('7') + " " + Character.isLetterOrDigit('_') + " " + Character.isUpperCase('Ә'));
        p("format", () -> String.format("|%5d|%-5d|%05d|%+d|%,d|%x|%X|%o|%c|%b|%%|%n", 42, 42, 42, 42, 1234567, 255, 255, 8, 'x', true));
        p("format2", () -> String.format("|%.2f|%8.3f|%-8.1f|%e|%g|%s|%10s|%-10s|%.3s|", 3.14159, 2.71828, 1.05, 12345.678, 0.00012345, null, "ab", "ab", "abcdef"));
        p("format3", () -> String.format("%2$s %1$s %1$s %S", "a", "b"));
        p("format4", () -> String.format("%(d %d %08.2f %#x % d", -5, Long.MIN_VALUE, -3.14159, 255, 42));
        p("format5", () -> String.format("%d", "x"));
        p("format6", () -> String.format("%tY-%<tm-%<td", new GregorianCalendar(2024, 0, 5)));
        p("random", () -> { Random r = new Random(42); return r.nextInt(100) + " " + r.nextInt() + " " + r.nextDouble() + " " + r.nextLong() + " " + r.nextBoolean() + " " + r.nextGaussian() + " " + r.nextFloat(); });
        p("decimal", () -> { DecimalFormatSymbols y = new DecimalFormatSymbols(Locale.US); return new DecimalFormat("#.##", y).format(3.14159) + " " + new DecimalFormat("0.000", y).format(2) + " " + new DecimalFormat("#,###", y).format(1234567) + " " + new DecimalFormat("$#,##0.00;($#,##0.00)", y).format(-5.5) + " " + new DecimalFormat("#.#", y).format(0.25) + " " + new DecimalFormat("#.#", y).format(0.35); });
        p("number format", () -> NumberFormat.getInstance(Locale.US).format(1234567.891) + " " + NumberFormat.getPercentInstance(Locale.US).format(0.256) + " " + NumberFormat.getIntegerInstance(Locale.US).format(2.5));
    }

    void texts() {
        p("text", () -> "Hello, World".substring(7) + " " + "abc".indexOf('c') + " " + "a,b,,c,,".split(",").length + " " + Arrays.toString("a1b22c".split("\\d+")) + " " + "  x ".trim() + "|");
        p("split", () -> Arrays.toString("a:b:c".split(":", 2)) + Arrays.toString("abc".split("")) + Arrays.toString(",a".split(",")) + Arrays.toString("".split(",")) + Arrays.toString("a,b,,".split(",", -1)));
        p("replace", () -> "aaa".replace("a", "bb") + " " + "a.b.c".replaceAll("\\.", "-") + " " + "x1y2".replaceAll("([a-z])(\\d)", "$2$1") + " " + "foo".replaceFirst("o", "0"));
        p("cases", () -> "Қазақстан".toUpperCase() + " " + "ӘҢҒҮҰҚӨҺІ".toLowerCase() + " " + "straße".toUpperCase() + " " + "Қазақ".length() + " " + "Қазақ".charAt(1));
        p("chars", () -> { StringBuilder s = new StringBuilder(); for (char c : "abc".toCharArray()) s.append((int) c).append(' '); return s.reverse().toString() + "x".repeat(3) + String.valueOf(new char[]{'o', 'k'}) + " " + String.join("/", "a", "b") + String.join("-", List.of("q", "w")); });
        p("builder", () -> { StringBuilder s = new StringBuilder("hello"); s.insert(0, 12).setCharAt(2, 'H'); s.deleteCharAt(s.length() - 1).append(1.5f).append('c').append(true).append((Object) null).replace(0, 2, "<>"); s.setLength(9); return s + " " + s.indexOf("l") + " " + s.length(); });
        p("compare text", () -> "apple".compareTo("banana") + " " + "a".compareToIgnoreCase("B") + " " + "Abc".equalsIgnoreCase("aBC") + " " + "abc".contains("bc") + " " + "abcabc".lastIndexOf("bc") + " " + "abc".startsWith("bc", 1) + " " + "abc".endsWith("") + " " + "abc".hashCode() + " " + "".isEmpty() + " " + " ".isBlank());
        p("bounds", () -> "abc".substring(5));
        p("bounds2", () -> "abc".charAt(3));
        p("emoji", () -> { String s = "a😀b"; return s.length() + " " + s.codePointCount(0, s.length()) + " " + s.codePointAt(1) + " " + new StringBuilder(s).reverse() + " " + s.getBytes(StandardCharsets.UTF_8).length + " " + Character.charCount(0x1F600) + " " + new String(Character.toChars(0x1F601)); });
        p("strip", () -> "  a b ".strip() + "|" + " a ".stripLeading() + "|" + "a\nb\n".lines().count() + " " + "a-b".chars().sum() + " " + "b,a".indexOf(",", 1) + " " + "abc".matches("[a-c]+") + " " + "%d-%s".formatted(1, "z"));
        p("utf16", () -> hex("Қы".getBytes("UTF-16BE")) + " " + hex("é".getBytes("ISO-8859-1")) + " " + new String(new byte[]{(byte) 0xD2, (byte) 0x9B}, "UTF-8") + " " + "é".getBytes().length);
        p("regex", () -> { Matcher m = Pattern.compile("(?<k>\\w+)=(\\d+)").matcher("a=1, bb=22"); StringBuilder s = new StringBuilder(); while (m.find()) s.append(m.group("k")).append(m.group(2)).append("@").append(m.start()).append("-").append(m.end(2)).append(";"); return s; });
        p("regex2", () -> Pattern.compile("^\\s*#", Pattern.MULTILINE).matcher("a\n #b\n#c").results().count() + " " + Pattern.matches("(?i)ABC", "abc") + " " + "2024-01-05".replaceAll("(\\d+)-(\\d+)-(\\d+)", "$3.$2.$1") + " " + Pattern.quote("a.b") + " " + Arrays.toString(Pattern.compile("\\s*,\\s*").split("a , b,c")));
        p("regex3", () -> { Matcher m = Pattern.compile("(a+)(b)?").matcher("aac"); return m.lookingAt() + " " + m.group(1) + " " + m.group(2) + " " + m.matches() + " " + m.groupCount() + " " + m.hitEnd(); });
        p("regex4", () -> { StringBuffer b = new StringBuffer(); Matcher m = Pattern.compile("\\d+").matcher("a1b22c"); while (m.find()) m.appendReplacement(b, String.valueOf(Integer.parseInt(m.group()) * 2)); m.appendTail(b); return b; });
        p("regex bad", () -> { try { Pattern.compile("(a"); return "no"; } catch (PatternSyntaxException e) { return e.getDescription() + " " + e.getIndex(); } });
        p("tokens", () -> { StringTokenizer t = new StringTokenizer("a b;c", " ;"); StringBuilder s = new StringBuilder(); s.append(t.countTokens()); while (t.hasMoreTokens()) s.append(t.nextToken()); return s; });
        p("scanner", () -> { Scanner s = new Scanner("12 abc 3.5\nline two\n7"); s.useLocale(Locale.US); String r = s.nextInt() + s.next() + s.nextDouble() + s.nextLine() + "|" + s.nextLine() + "|" + s.nextInt() + s.hasNext(); return r; });
        p("message", () -> MessageFormat.format("{0} it''s {1} '{x}' {0}", "a", 12));
        p("intern", () -> ("a" + "b") == "ab".intern());
        p("join", () -> new StringJoiner(", ", "[", "]").add("x").add("y") + " " + new StringJoiner("-").setEmptyValue("none"));
        p("base64", () -> Base64.getEncoder().encodeToString("Сәлем!".getBytes("UTF-8")) + " " + new String(Base64.getDecoder().decode("aGk="), "UTF-8") + " " + Base64.getUrlEncoder().withoutPadding().encodeToString(new byte[]{-1, -2, -3, -4}));
        p("url", () -> java.net.URLEncoder.encode("a b&ң=1", "UTF-8") + " " + java.net.URLDecoder.decode("a+b%26", "UTF-8"));
        p("uri", () -> { java.net.URI u = new java.net.URI("https://user@host.kz:8080/a/b?q=1&r=2#top"); return u.getScheme() + " " + u.getHost() + " " + u.getPort() + " " + u.getPath() + " " + u.getQuery() + " " + u.getFragment() + " " + u.getUserInfo() + " " + u.resolve("c"); });
    }

    void lists() {
        p("list", () -> { List<Integer> l = new ArrayList<>(List.of(5, 3, 9, 1)); Collections.sort(l); l.remove(Integer.valueOf(9)); l.remove(0); l.add(1, 77); return l + " " + l.indexOf(5) + " " + l.contains(3) + " " + Collections.max(l) + " " + l.hashCode() + " " + l.equals(Arrays.asList(3, 77, 5)); });
        p("list bad", () -> new ArrayList<>(List.of(1, 2)).get(2));
        p("list of", () -> { List.of(1).add(2); return ""; });
        p("as list", () -> { Integer[] a = {1, 2}; List<Integer> l = Arrays.asList(a); l.set(0, 9); return a[0] + " " + l; });
        p("sub list", () -> { List<Integer> l = new ArrayList<>(List.of(1, 2, 3, 4, 5)); l.subList(1, 3).clear(); return l; });
        p("fixed view", () -> { List<Integer> l = new ArrayList<>(); List<Integer> v = Collections.unmodifiableList(l); l.add(4); return v + " " + v.size() + v.equals(l); });
        p("iterator", () -> { List<Integer> l = new LinkedList<>(List.of(1, 2, 3, 4)); for (Iterator<Integer> i = l.iterator(); i.hasNext(); ) if (i.next() % 2 == 0) i.remove(); ListIterator<Integer> k = l.listIterator(); k.next(); k.add(8); k.next(); k.set(0); return l; });
        p("concurrent change", () -> { List<Integer> l = new ArrayList<>(List.of(1, 2, 3)); for (Integer x : l) l.add(x); return l; });
        p("concurrent change map", () -> { Map<Integer, Integer> m = new HashMap<>(Map.of(1, 1, 2, 2, 3, 3)); for (Integer x : m.keySet()) m.put(x + 10, x); return m; });
        p("removeIf", () -> { List<Integer> l = new ArrayList<>(List.of(1, 2, 3, 4)); l.removeIf(x -> x > 2); l.replaceAll(x -> x * 10); l.addAll(1, List.of(7, 8)); return l + " " + l.retainAll(List.of(10, 7)) + l; });
        p("sorts", () -> { List<Person> l = new ArrayList<>(List.of(new Person("Дана", 30), new Person("Әли", 25), new Person("Bob", 30))); l.sort(Comparator.comparingInt(Person::getAge).thenComparing(Person::getName, Comparator.reverseOrder())); String a = l.toString(); l.sort(Comparator.comparing(Person::getName)); return a + l; });
        p("nulls", () -> { List<String> l = new ArrayList<>(Arrays.asList("b", null, "a")); l.sort(Comparator.nullsFirst(Comparator.naturalOrder())); return l; });
        p("collections", () -> { List<Integer> l = new ArrayList<>(List.of(1, 2, 3, 4, 5)); Collections.reverse(l); Collections.swap(l, 0, 4); Collections.rotate(l, 2); return l + " " + Collections.frequency(l, 3) + Collections.nCopies(2, "z") + Collections.binarySearch(List.of(1, 3, 5), 4) + Collections.disjoint(l, List.of(9)); });
        p("shuffle", () -> { List<Integer> l = new ArrayList<>(List.of(1, 2, 3, 4, 5, 6)); Collections.shuffle(l, new Random(7)); return l; });
        p("deque", () -> { Deque<Integer> d = new ArrayDeque<>(); d.push(1); d.addLast(2); d.offerFirst(0); return d + " " + d.peekFirst() + d.pollLast() + d.pop() + d.size() + d.peekLast(); });
        p("queue", () -> { PriorityQueue<Integer> q = new PriorityQueue<>(Comparator.reverseOrder()); q.addAll(List.of(3, 9, 4)); return q.poll() + " " + q.peek() + " " + q.size(); });
        p("stack", () -> { Stack<String> s = new Stack<>(); s.push("a"); s.push("b"); return s.peek() + s.pop() + s + s.search("a") + s.empty(); });
        p("arrays", () -> { int[] a = {5, 2, 8}; int[] b = Arrays.copyOf(a, 5); Arrays.sort(a); return Arrays.toString(a) + Arrays.toString(b) + Arrays.binarySearch(a, 5) + Arrays.equals(a, new int[]{2, 5, 8}) + Arrays.hashCode(a) + Arrays.stream(a).sum() + Arrays.deepToString(new int[][]{{1}, {2, 3}}) + Arrays.toString(Arrays.copyOfRange(b, 1, 4)); });
        p("arrays2", () -> { Integer[] a = {5, 2, 8}; Arrays.sort(a, Collections.reverseOrder()); char[] c = "hello".toCharArray(); Arrays.sort(c); boolean[] f = new boolean[2]; Arrays.fill(f, true); long[] q = new long[3]; Arrays.setAll(q, i -> i * i); return Arrays.toString(a) + new String(c) + Arrays.toString(f) + Arrays.toString(q); });
        p("array clone", () -> { int[][] a = {{1, 2}, {3}}; int[][] b = a.clone(); b[0][0] = 9; b[1] = new int[]{7}; return a[0][0] + " " + a[1][0] + " " + a.getClass().getName() + " " + new String[0].getClass().getSimpleName(); });
        p("store", () -> { Object[] a = new String[1]; a[0] = 1; return ""; });
        p("negative", () -> new int[-1]);
        p("bitset", () -> { BitSet b = new BitSet(); b.set(1); b.set(5, 8); b.clear(6); BitSet c = new BitSet(); c.set(5); c.set(9); b.xor(c); return b + " " + b.cardinality() + " " + b.length() + " " + b.nextClearBit(1); });
    }

    void maps() {
        p("map", () -> { Map<String, Integer> m = new TreeMap<>(); for (String w : "to be or not to be".split(" ")) m.merge(w, 1, Integer::sum); return m + " " + m.getOrDefault("x", -1) + m.containsValue(2) + m.keySet() + m.values(); });
        p("linked", () -> { Map<Integer, String> m = new LinkedHashMap<>(); m.put(3, "c"); m.put(1, "a"); m.put(3, "z"); m.putIfAbsent(1, "q"); m.computeIfAbsent(5, k -> "v" + k); m.computeIfPresent(1, (k, v) -> null); return m + " " + m.entrySet().iterator().next().getValue(); });
        p("lru", () -> { Map<Integer, Integer> m = new LinkedHashMap<Integer, Integer>(4, 0.75f, true) { protected boolean removeEldestEntry(Map.Entry<Integer, Integer> e) { return size() > 2; } }; m.put(1, 1); m.put(2, 2); m.get(1); m.put(3, 3); return m; });
        p("tree", () -> { TreeMap<Integer, String> m = new TreeMap<>(Map.of(1, "a", 5, "b", 9, "c")); return m.firstKey() + " " + m.floorKey(6) + " " + m.ceilingEntry(6) + " " + m.higherKey(9) + " " + m.headMap(5) + m.tailMap(5) + m.descendingMap() + m.pollFirstEntry() + m.lastEntry().getValue() + m.subMap(2, 9); });
        p("tree set", () -> { TreeSet<Integer> s = new TreeSet<>(List.of(5, 1, 9)); return s.first() + " " + s.last() + " " + s.lower(5) + s.higher(5) + s.headSet(5) + s.tailSet(5) + s.descendingSet() + s.pollFirst() + s; });
        p("set ops", () -> { Set<Integer> a = new TreeSet<>(List.of(1, 2, 3)), b = new HashSet<>(List.of(2, 3, 4)); a.retainAll(b); return a + " " + a.addAll(b) + a + a.removeAll(List.of(2)) + a + a.containsAll(List.of(3, 4)) + a.equals(Set.of(3, 4)); });
        p("entries", () -> { Map<String, Integer> m = new TreeMap<>(Map.of("a", 1, "b", 2)); for (Map.Entry<String, Integer> e : m.entrySet()) e.setValue(e.getValue() * 10); m.entrySet().removeIf(e -> e.getValue() == 10); m.replaceAll((k, v) -> v + k.length()); return m + " " + m.hashCode() + " " + m.equals(Map.of("b", 21)); });
        p("key view", () -> { Map<Integer, Integer> m = new TreeMap<>(Map.of(1, 1, 2, 2, 3, 3)); m.keySet().remove(2); m.values().remove(3); return m; });
        p("own keys", () -> { Map<Person, Integer> m = new HashMap<>(); m.put(new Person("a", 1), 1); m.put(new Person("a", 2), 2); return m.size() + " " + m.get(new Person("a", 9)); });
        p("enum map", () -> { Map<Color, Integer> m = new EnumMap<>(Color.class); m.put(Color.BLUE, 1); m.put(Color.RED, 2); return m + " " + EnumSet.complementOf(EnumSet.of(Color.RED)) + " " + EnumSet.range(Color.RED, Color.GREEN); });
        p("tree null", () -> { new TreeMap<String, Integer>().put(null, 1); return ""; });
    }

    void streams() {
        p("stream", () -> Stream.of(5, 3, 8, 1).filter(x -> x > 2).map(x -> x * x).sorted().collect(Collectors.toList()));
        p("int stream", () -> IntStream.rangeClosed(1, 5).sum() + " " + IntStream.range(0, 5).average().getAsDouble() + " " + IntStream.of(3, 1, 2).max().getAsInt() + " " + IntStream.range(0, 4).boxed().collect(Collectors.toList()) + " " + IntStream.range(0, 10).summaryStatistics());
        p("joining", () -> Stream.of("a", "b", "c").collect(Collectors.joining(", ", "<", ">")) + " " + new TreeMap<>(Stream.of("x", "yy", "zz").collect(Collectors.toMap(s -> s, String::length))));
        p("grouping", () -> new TreeMap<>(Stream.of("aa", "b", "cc", "ddd").collect(Collectors.groupingBy(String::length, Collectors.counting()))) + " " + Stream.of(1, 2, 3, 4).collect(Collectors.partitioningBy(x -> x % 2 == 0)));
        p("grouping2", () -> Stream.of("aa", "b", "cc").collect(Collectors.groupingBy(String::length, TreeMap::new, Collectors.mapping(String::toUpperCase, Collectors.joining("+")))));
        p("reduce", () -> Stream.of(1, 2, 3).reduce(0, Integer::sum) + " " + Stream.of(1, 2, 3).reduce((a, b) -> a * b) + " " + Stream.<Integer>empty().findFirst() + " " + Stream.of(1, 2).anyMatch(x -> x == 2) + Stream.of(1).allMatch(x -> x == 2) + Stream.of(1).noneMatch(x -> x == 2));
        p("flat", () -> Stream.of(List.of(1, 2), List.of(3)).flatMap(List::stream).map(String::valueOf).collect(Collectors.joining()) + " " + Stream.iterate(1, x -> x * 2).limit(6).collect(Collectors.toList()) + " " + Stream.of(1, 1, 2).distinct().count() + " " + Stream.of(1, 2, 3, 4).skip(2).findFirst().get());
        p("peek", () -> { StringBuilder s = new StringBuilder(); Stream.of(3, 1, 2).peek(s::append).filter(x -> x > 1).findFirst(); return s; });
        p("take", () -> Stream.of(1, 2, 3, 1).takeWhile(x -> x < 3).collect(Collectors.toList()) + "" + Stream.of(1, 2, 3, 1).dropWhile(x -> x < 3).collect(Collectors.toList()) + Stream.of("b", "a").sorted(Comparator.reverseOrder()).collect(Collectors.toList()) + Stream.of("bb", "a").min(Comparator.comparing(String::length)).get());
        p("to array", () -> Arrays.toString(Stream.of("a", "b").toArray(String[]::new)) + Arrays.toString(IntStream.of(1, 2).map(x -> x + 1).toArray()) + Stream.of(1, 2, 3).mapToInt(Integer::intValue).sum() + " " + Stream.of(1.5, 2.5).mapToDouble(x -> x).sum() + " " + Stream.of(1, 2, 3).collect(Collectors.averagingInt(x -> x)));
        p("twice", () -> { Stream<Integer> s = Stream.of(1); s.count(); return s.count(); });
        p("optional", () -> Optional.of(5).map(x -> x + 1) + " " + Optional.ofNullable((Integer) null).orElse(9) + " " + Optional.empty() + " " + Optional.of("a").filter(x -> x.isEmpty()).isPresent() + OptionalInt.of(3));
        p("optional bad", () -> Optional.empty().get());
        p("functions", () -> { Function<Integer, Integer> f = x -> x + 1, g = x -> x * 2; Predicate<Integer> q = x -> x > 3; Supplier<String> s = () -> "s"; BiFunction<Integer, Integer, Integer> b = Math::max; UnaryOperator<String> u = String::trim; return f.andThen(g).apply(3) + " " + f.compose(g).apply(3) + " " + q.negate().or(x -> x == 9).test(9) + s.get() + b.andThen(f).apply(3, 8) + u.apply(" k ") + Function.<String>identity().apply("i"); });
    }

    void big() {
        p("big", () -> { BigInteger a = new BigInteger("123456789012345678901234567890"), b = BigInteger.valueOf(987654321987654321L); return a.add(b) + " " + a.subtract(b).negate() + " " + a.multiply(b) + " " + a.divide(b) + " " + a.mod(b) + " " + a.negate().divide(b) + " " + a.negate().mod(b) + " " + a.negate().remainder(b); });
        p("big fact", () -> { BigInteger f = BigInteger.ONE; for (int i = 2; i <= 60; i++) f = f.multiply(BigInteger.valueOf(i)); return f + " " + f.bitLength() + " " + f.toString(36) + " " + f.divide(BigInteger.TEN.pow(40)) + " " + f.sqrt(); });
        p("big div", () -> { BigInteger a = new BigInteger("ffffffffffffffffffffffffffffffff000000000000000000000001", 16), b = new BigInteger("ffffffffffffffff000000000001", 16); return Arrays.toString(a.divideAndRemainder(b)) + " " + a.gcd(b); });
        p("big mod", () -> BigInteger.valueOf(3).modPow(new BigInteger("1000000007"), new BigInteger("1000000000000000003")) + " " + BigInteger.valueOf(17).modInverse(BigInteger.valueOf(3120)) + " " + new BigInteger("170141183460469231731687303715884105727").isProbablePrime(10) + " " + BigInteger.valueOf(100).nextProbablePrime());
        p("big bits", () -> { BigInteger a = new BigInteger("-12345678901234567890"), b = new BigInteger("987654321098765432109"); return a.and(b) + " " + a.or(b) + " " + a.xor(b) + " " + a.not() + " " + a.shiftRight(10) + " " + a.shiftLeft(70) + " " + a.bitLength() + " " + b.testBit(3) + " " + hex(a.toByteArray()) + " " + hex(BigInteger.valueOf(-128).toByteArray()) + " " + hex(BigInteger.valueOf(128).toByteArray()) + " " + new BigInteger(new byte[]{-1, 0}) + " " + new BigInteger(1, new byte[]{-1, 0}); });
        p("big values", () -> { BigInteger a = new BigInteger("-12345678901234567890"); return a.intValue() + " " + a.longValue() + " " + a.doubleValue() + " " + a.signum() + " " + a.compareTo(BigInteger.ZERO) + " " + a.equals(new BigInteger("-12345678901234567890")) + " " + a.max(BigInteger.ONE); });
        p("big zero", () -> BigInteger.ONE.divide(BigInteger.ZERO));
        p("big bad", () -> new BigDecimal("1").divide(new BigDecimal("3")));
        p("dec", () -> { BigDecimal a = new BigDecimal("10.25"), b = new BigDecimal("3"); return a.add(b) + " " + a.subtract(b) + " " + a.multiply(b) + " " + a.divide(b, 5, RoundingMode.HALF_UP) + " " + a.divide(new BigDecimal("0.5")) + " " + a.remainder(b) + " " + a.negate().setScale(1, RoundingMode.HALF_EVEN) + " " + a.pow(3) + " " + a.divide(b, MathContext.DECIMAL32) + " " + a.divide(b, RoundingMode.DOWN); });
        p("dec text", () -> new BigDecimal("1E+3") + " " + new BigDecimal("1E+3").toPlainString() + " " + new BigDecimal("0.0000001") + " " + new BigDecimal("0.000001") + " " + new BigDecimal("100").stripTrailingZeros() + " " + new BigDecimal("1.200").stripTrailingZeros() + " " + BigDecimal.valueOf(2.50) + " " + new BigDecimal("123.456").round(new MathContext(4)) + " " + new BigDecimal(0.5) + " " + new BigDecimal("12.50").scale() + new BigDecimal("12.50").precision() + " " + new BigDecimal("12.50").unscaledValue());
        p("dec round", () -> { StringBuilder s = new StringBuilder(); for (RoundingMode r : new RoundingMode[]{RoundingMode.UP, RoundingMode.DOWN, RoundingMode.CEILING, RoundingMode.FLOOR, RoundingMode.HALF_UP, RoundingMode.HALF_DOWN, RoundingMode.HALF_EVEN}) s.append(new BigDecimal("-2.5").setScale(0, r)).append(new BigDecimal("1.1").setScale(0, r)).append(' '); return s; });
        p("dec compare", () -> new BigDecimal("2.0").equals(new BigDecimal("2.00")) + " " + new BigDecimal("2.0").compareTo(new BigDecimal("2.00")) + " " + new BigDecimal("2.7").intValue() + " " + new BigDecimal("1234.5678").doubleValue() + " " + new BigDecimal("-7.9").toBigInteger() + " " + new BigDecimal("3.14").movePointRight(1) + " " + new BigDecimal("3.14").movePointLeft(3));
    }

    void time() {
        p("local date", () -> { LocalDate d = LocalDate.of(2024, 1, 31); return d + " " + d.plusMonths(1) + " " + d.plusDays(30) + " " + d.minusYears(1).getDayOfWeek() + " " + d.isLeapYear() + " " + d.withDayOfMonth(1) + " " + d.getDayOfYear() + " " + d.lengthOfMonth() + " " + d.getMonth() + " " + d.isBefore(LocalDate.of(2024, 2, 1)) + " " + ChronoUnit.DAYS.between(d, LocalDate.of(2025, 1, 1)) + " " + d.toEpochDay(); });
        p("date time", () -> { LocalDateTime t = LocalDateTime.of(2024, 2, 28, 23, 59, 30); return t.plusSeconds(45) + " " + t.format(DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm")) + " " + t.toLocalDate() + " " + t.toLocalTime() + " " + LocalDateTime.parse("2024-02-28T10:15") + " " + LocalDate.parse("05/03/2023", DateTimeFormatter.ofPattern("dd/MM/yyyy")) + " " + LocalTime.of(9, 5).plusHours(20) + " " + Duration.between(t, t.plusMinutes(90)) + " " + Duration.ofSeconds(3725).toMinutes(); });
        p("instant", () -> Instant.ofEpochMilli(1700000000000L) + " " + Instant.ofEpochSecond(0) + " " + DayOfWeek.MONDAY.plus(8) + " " + Month.of(2) + " " + LocalDate.of(1969, 12, 31).toEpochDay() + " " + LocalDate.ofEpochDay(-1));
        p("simple", () -> { SimpleDateFormat f = new SimpleDateFormat("EEEE, d MMMM yyyy 'at' h:mm a z", Locale.US); f.setTimeZone(TimeZone.getTimeZone("UTC")); return f.format(new Date(1709211900000L)); });
        p("calendar", () -> { Calendar c = Calendar.getInstance(TimeZone.getTimeZone("UTC")); c.setTimeInMillis(1709211900000L); c.add(Calendar.YEAR, 1); String a = c.get(Calendar.YEAR) + "-" + c.get(Calendar.MONTH) + "-" + c.get(Calendar.DAY_OF_MONTH) + " " + c.get(Calendar.HOUR_OF_DAY) + ":" + c.get(Calendar.MINUTE) + " " + c.get(Calendar.DAY_OF_WEEK); c.set(2023, Calendar.DECEMBER, 31, 0, 0, 0); c.add(Calendar.DATE, 1); return a + " " + c.get(Calendar.YEAR) + c.get(Calendar.DAY_OF_YEAR) + " " + c.getActualMaximum(Calendar.DAY_OF_MONTH); });
        p("parse date", () -> { SimpleDateFormat f = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ", Locale.US); return f.parse("2024-02-29T13:05:00+0300").getTime(); });
        p("parse date bad", () -> new SimpleDateFormat("yyyy", Locale.US).parse("x"));
        p("units", () -> TimeUnit.HOURS.toMillis(2) + " " + TimeUnit.MILLISECONDS.toSeconds(5999) + " " + TimeUnit.DAYS.toMinutes(1) + " " + TimeUnit.SECONDS.convert(3, TimeUnit.MINUTES));
    }

    void bytes() {
        p("digests", () -> hex(MessageDigest.getInstance("MD5").digest("қазақ".getBytes("UTF-8"))) + " " + hex(MessageDigest.getInstance("SHA-1").digest(new byte[200])) + " " + hex(MessageDigest.getInstance("SHA-256").digest("".getBytes())) + " " + hex(MessageDigest.getInstance("SHA-512").digest("abc".getBytes())));
        p("mac", () -> { javax.crypto.Mac m = javax.crypto.Mac.getInstance("HmacSHA256"); m.init(new javax.crypto.spec.SecretKeySpec("key".getBytes(), "HmacSHA256")); return hex(m.doFinal("The quick brown fox jumps over the lazy dog".getBytes())); });
        p("crc", () -> { CRC32 c = new CRC32(); c.update("123456789".getBytes()); Adler32 a = new Adler32(); a.update("Wikipedia".getBytes()); return Long.toHexString(c.getValue()) + " " + Long.toHexString(a.getValue()); });
        p("gzip", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); GZIPOutputStream g = new GZIPOutputStream(o); byte[] d = "abc қ ".repeat(500).getBytes("UTF-8"); g.write(d); g.close(); ByteArrayOutputStream r = new ByteArrayOutputStream(); GZIPInputStream i = new GZIPInputStream(new ByteArrayInputStream(o.toByteArray())); byte[] b = new byte[100]; int n; while ((n = i.read(b)) > 0) r.write(b, 0, n); return Arrays.equals(d, r.toByteArray()) + " " + (o.size() < 200); });
        p("zip", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); ZipOutputStream z = new ZipOutputStream(o); z.putNextEntry(new ZipEntry("a.txt")); z.write("hello".getBytes()); z.closeEntry(); z.putNextEntry(new ZipEntry("d/b.txt")); z.write(new byte[1000]); z.closeEntry(); z.close(); ZipInputStream i = new ZipInputStream(new ByteArrayInputStream(o.toByteArray())); StringBuilder s = new StringBuilder(); ZipEntry e; while ((e = i.getNextEntry()) != null) { int n = 0; while (i.read() >= 0) n++; s.append(e.getName()).append(n).append(' '); } return s; });
        p("data", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); DataOutputStream d = new DataOutputStream(o); d.writeInt(-5); d.writeUTF("әй"); d.writeLong(1L << 40); d.writeDouble(1.5); d.writeBoolean(true); d.writeShort(-2); d.writeByte(300); d.writeChar('q'); d.writeFloat(2.5f); DataInputStream i = new DataInputStream(new ByteArrayInputStream(o.toByteArray())); return o.size() + " " + i.readInt() + i.readUTF() + i.readLong() + " " + i.readDouble() + i.readBoolean() + i.readShort() + i.readUnsignedByte() + i.readChar() + i.readFloat() + i.available(); });
        p("eof", () -> new DataInputStream(new ByteArrayInputStream(new byte[2])).readInt());
        p("readers", () -> { BufferedReader r = new BufferedReader(new StringReader("a\r\nb\n\nc")); StringBuilder s = new StringBuilder(); String l; while ((l = r.readLine()) != null) s.append(l).append('|'); return s; });
        p("writers", () -> { StringWriter w = new StringWriter(); PrintWriter q = new PrintWriter(w); q.printf("%d-%s", 5, "x"); q.println(); q.print(1.5); q.print('c'); q.flush(); return w; });
        p("streams", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); OutputStreamWriter w = new OutputStreamWriter(o, "UTF-8"); w.write("қ"); w.write(65); w.flush(); PrintStream s = new PrintStream(o, true); s.print("z"); s.println(3); return hex(o.toByteArray()) + " " + o.toString("UTF-8").length(); });
        p("buffer", () -> { ByteBuffer b = ByteBuffer.allocate(32); b.putInt(1).putLong(-2).putFloat(1.5f).put((byte) 9).putChar('я').putDouble(2.25); b.flip(); String s = b.remaining() + " " + b.getInt() + b.getLong() + " " + b.getFloat() + b.get() + b.getChar() + b.getDouble() + b.hasRemaining(); b.clear(); b.order(ByteOrder.LITTLE_ENDIAN).putShort(2, (short) 513); return s + " " + b.get(2) + " " + b + " " + ByteBuffer.wrap(new byte[]{1, 2, 3, 4}).asIntBuffer().get(0); });
        p("buffer bad", () -> ByteBuffer.allocate(2).getInt());
        p("object stream", () -> { ByteArrayOutputStream o = new ByteArrayOutputStream(); ObjectOutputStream s = new ObjectOutputStream(o); s.writeObject(new ArrayList<>(List.of("a", 5, 2.5))); s.writeInt(7); s.close(); ObjectInputStream i = new ObjectInputStream(new ByteArrayInputStream(o.toByteArray())); return i.readObject() + " " + i.readInt(); });
        p("properties", () -> { Properties q = new Properties(); q.load(new StringReader("# c\na = b\nx:y\nk v\nlong = one \\\n  two\nempty=\n")); return new TreeMap<>(q) + q.getProperty("none", "d"); });
        p("uuid", () -> UUID.fromString("123e4567-e89b-12d3-a456-426614174000") + " " + UUID.nameUUIDFromBytes("a".getBytes()) + " " + UUID.randomUUID().toString().length() + " " + new UUID(1, 2));
    }

    void threads() {
        p("executor", () -> { ExecutorService e = Executors.newFixedThreadPool(3); List<Future<Integer>> f = new ArrayList<>(); for (int i = 0; i < 20; i++) { int k = i; f.add(e.submit(() -> { Thread.sleep(1); return k * k; })); } int s = 0; for (Future<Integer> x : f) s += x.get(); e.shutdown(); return s + " " + e.awaitTermination(2, TimeUnit.SECONDS) + e.isShutdown() + e.isTerminated(); });
        p("rejected", () -> { ExecutorService e = Executors.newSingleThreadExecutor(); e.shutdown(); try { e.submit(() -> 1); return "no"; } catch (RejectedExecutionException x) { return "yes"; } });
        p("in task", () -> { ExecutorService e = Executors.newSingleThreadExecutor(); try { e.submit(() -> { throw new IllegalStateException("oops"); }).get(); return ""; } catch (ExecutionException x) { return x.getMessage() + " | " + x.getCause(); } finally { e.shutdown(); } });
        p("latch", () -> { CountDownLatch l = new CountDownLatch(3); AtomicInteger n = new AtomicInteger(); for (int i = 0; i < 3; i++) new Thread(() -> { n.addAndGet(5); l.countDown(); }).start(); l.await(); return n; });
        p("sync", () -> { int[] c = {0}; Object lock = new Object(); Thread[] t = new Thread[4]; for (int i = 0; i < 4; i++) { t[i] = new Thread(() -> { for (int k = 0; k < 500; k++) synchronized (lock) { c[0]++; } }); t[i].start(); } for (Thread x : t) x.join(); return c[0]; });
        p("wait notify", () -> { LinkedList<Integer> q = new LinkedList<>(); int[] s = {0}; Thread t = new Thread(() -> { for (int i = 0; i < 5; i++) synchronized (q) { while (q.isEmpty()) try { q.wait(); } catch (InterruptedException e) { return; } s[0] += q.poll(); } }); t.start(); for (int i = 1; i <= 5; i++) { synchronized (q) { q.add(i); q.notifyAll(); } Thread.sleep(1); } t.join(); return s[0]; });
        p("interrupt", () -> { String[] r = {"?"}; Thread t = new Thread(() -> { try { Thread.sleep(5000); r[0] = "slept"; } catch (InterruptedException e) { r[0] = "woken " + Thread.currentThread().isInterrupted(); } }); t.start(); Thread.sleep(5); t.interrupt(); t.join(); return r[0] + t.isAlive(); });
        p("queue threads", () -> { BlockingQueue<Integer> q = new LinkedBlockingQueue<>(); new Thread(() -> { for (int i = 0; i < 3; i++) q.add(i); }).start(); return q.take() + q.take() + q.take() + " " + q.poll(5, TimeUnit.MILLISECONDS); });
        p("future", () -> CompletableFuture.supplyAsync(() -> 4).thenApply(x -> x * 2).thenCombine(CompletableFuture.supplyAsync(() -> 3), (a, b) -> a - b).thenCompose(x -> CompletableFuture.completedFuture("r" + x)).get());
        p("future wrong", () -> CompletableFuture.supplyAsync(() -> { if (true) throw new RuntimeException("bad"); return 1; }).handle((v, e) -> v + " " + e).get());
        p("future wrong2", () -> CompletableFuture.supplyAsync(() -> Integer.parseInt("x")).exceptionally(e -> -1).thenAccept(x -> { }).thenApply(x -> "null? " + x).join());
        p("future all", () -> { List<CompletableFuture<Integer>> l = IntStream.range(0, 5).mapToObj(i -> CompletableFuture.supplyAsync(() -> i)).collect(Collectors.toList()); CompletableFuture.allOf(l.toArray(new CompletableFuture[0])).join(); return l.stream().mapToInt(CompletableFuture::join).sum(); });
        p("local", () -> { ThreadLocal<Integer> l = ThreadLocal.withInitial(() -> 5); l.set(6); int[] r = {0}; Thread t = new Thread(() -> r[0] = l.get()); t.start(); t.join(); return l.get() + " " + r[0]; });
        p("atomic", () -> { AtomicInteger a = new AtomicInteger(5); AtomicReference<String> r = new AtomicReference<>("a"); AtomicLong l = new AtomicLong(); return a.getAndIncrement() + " " + a.incrementAndGet() + a.compareAndSet(7, 1) + a + a.updateAndGet(x -> x + 9) + a.getAndSet(3) + a.accumulateAndGet(4, Math::max) + r.getAndSet("b") + r + l.addAndGet(-3); });
        p("scheduled", () -> { ScheduledExecutorService e = Executors.newScheduledThreadPool(1); AtomicInteger n = new AtomicInteger(); ScheduledFuture<?> f = e.scheduleAtFixedRate(n::incrementAndGet, 0, 5, TimeUnit.MILLISECONDS); Thread.sleep(80); f.cancel(false); e.shutdownNow(); return n.get() > 3; });
    }

    static int depth(int n) { return depth(n + 1) + 1; }
    static int fin() { int x = 1; try { return x; } finally { x = 5; } }
    static String sw(Object o) { String s = String.valueOf(o); switch (s) { case "a": return "A"; case "bb": case "c": return "BC"; default: return "?"; } }
    static <T> T first(T... a) { return a.length > 0 ? a[0] : null; }

    void language() {
        p("enum", () -> Color.valueOf("GREEN").k() + " " + Arrays.toString(Color.values()) + " " + Color.BLUE.ordinal() + " " + Color.RED.compareTo(Color.BLUE) + " " + Color.GREEN.getDeclaringClass().getSimpleName());
        p("enum bad", () -> Color.valueOf("PINK"));
        p("generic", () -> { Node<String> n = new Node<>("m"); for (String s : "q c x a".split(" ")) n.add(s); StringBuilder b = new StringBuilder(); n.walk(b::append); return b; });
        p("resources", () -> { Res.log.setLength(0); try (Res a = new Res("a"); Res b = new Res("b")) { Res.log.append("!"); throw new IOException("x"); } catch (IOException e) { Res.log.append(e.getMessage()); } return Res.log; });
        p("finally", () -> fin() + " " + sw("bb") + sw('a') + sw(null) + first(3, 4) + first());
        p("npe", () -> { String s = null; return s.length(); });
        p("cast bad", () -> { Object o = "x"; return (Integer) o; });
        p("index bad", () -> new int[3][2][1].length + new int[2][3][5].length);
        p("overflow", () -> { try { return depth(0); } catch (StackOverflowError e) { return "deep"; } });
        p("cause", () -> { try { try { throw new IllegalArgumentException("in"); } catch (Exception e) { throw new RuntimeException("out", e); } } catch (RuntimeException e) { return e.getCause().getMessage() + e.getStackTrace().length / 1000 + e; } });
        p("suppressed", () -> { Exception e = new Exception("a"); e.addSuppressed(new IOException("b")); return e.getSuppressed()[0].toString() + new RuntimeException(new IOException("c")).getMessage(); });
        p("instanceof", () -> { Object[] a = {1, "s", 2.0, 'c', null, new int[1], List.of()}; StringBuilder b = new StringBuilder(); for (Object o : a) b.append(o instanceof Number ? "N" : o instanceof CharSequence ? "S" : o instanceof List ? "L" : o == null ? "0" : o instanceof int[] ? "A" : "?"); return b; });
        p("inner", () -> { class L { int v = 3; int twice() { return new Object() { int q() { return v * 2; } }.q(); } } return new L().twice() + new L().getClass().getSimpleName(); });
        p("ternary box", () -> { Integer n = 5; Object o = true ? 1 : 2.0; return o + " " + (n == 5) + " " + new Object().equals(null) + " " + Objects.hash(1, "a", null) + " " + Objects.requireNonNullElse(null, "d") + Objects.toString(null) + " " + Objects.equals(null, null); });
        p("require", () -> Objects.requireNonNull(null, "must be"));
        p("labels", () -> { int n = 0; out: for (int i = 0; i < 5; i++) for (int j = 0; j < 5; j++) { if (j == 3) continue out; if (i == 3) break out; n += i * j; } return n; });
        p("long math", () -> { long h = 1125899906842597L; for (char c : "hashing".toCharArray()) h = 31 * h + c; return h + " " + (h ^ h >>> 17) + " " + Long.compareUnsigned(-1, 1) + " " + Long.toUnsignedString(-1) + " " + Integer.toUnsignedLong(-1) + " " + Integer.divideUnsigned(-1, 2) + " " + (5 & 3 | 8 ^ 2) + " " + ~7; });
        p("compound", () -> { byte b = 127; b++; short s = 10; s *= 1.5; int i = 'a' + 1; i <<= 2; char c = 'a'; c += 2; int k = 5; k = k++ + ++k; float f = 7; f /= 2; long q = 5; q -= 2.7; return b + " " + s + " " + i + " " + c + " " + k + " " + f + " " + q; });
        p("reflection", () -> { Object q = Class.forName("java.util.ArrayList").getConstructor().newInstance(); q.getClass().getMethod("add", Object.class).invoke(q, "r"); return q + " " + Person.class.getDeclaredField("age").getType() + " " + Person.class.getDeclaredMethod("getName").getReturnType().getSimpleName() + " " + int[].class + " " + Integer.class.getName() + " " + Runnable.class.isInterface() + " " + Number.class.isAssignableFrom(Integer.class) + " " + Color.class.isEnum(); });
        p("hash", () -> List.of(1, 2).hashCode() + " " + Map.of("a", 1).hashCode() + " " + Boolean.hashCode(true) + " " + Double.hashCode(1.5) + " " + Long.hashCode(1L << 33) + " " + "".hashCode() + " " + Character.hashCode('a') + " " + new AbstractMap.SimpleEntry<>("k", 2).hashCode() + " " + Arrays.asList(1, null).hashCode());
    }

    public static void main(String[] a) throws Exception {
        PrintStream o = new PrintStream(new FileOutputStream(a[0]), false, "UTF-8");
        for (String s : new Sums().run()) o.print(s + "\n");
        o.close();
    }
}
