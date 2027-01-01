# AIL

A compact language for AI-written code. It compiles straight to small Windows x64 EXE files ("Hello" is 1024 bytes), to programs
for Linux, or to a program that starts a computer without any system, and needs only Python 3.10+.

```
print("Hello")
```

**Install:** Windows 10 or 11 (64 bit) and Python 3.10 or newer. Download this repository, open a terminal in its folder and type `.\ail hello.ail`.
There is nothing else to install. MIT licence; data made by others: [THIRD_PARTY.md](THIRD_PARTY.md).

## Two examples

**A program for a shop:** goods, sales, customers, charts, Excel, PDF, names with PINs, and the same data on phones. The whole program is
[66 lines](examples/programs/shop.ail); a page with a table, search, a form and sums is one of them:

```
records("people", "Аты, Телефон, Ескерту: long")
```

![A shop program](docs/shop.png)

**A film in 3D:** people, clothes, yurts, fire and grass are calculated by AIL itself, without models or pictures made elsewhere
([75 lines](examples/scenes/kazakh.ail)):

```
grandfather = person("old_man")
wear(grandfather, "kazakh")
sit_on(grandfather, thing("log", 3.4, -1.3, 0))
```

![A family by the fire](docs/kazakh.jpg)

Try them: `.\ail examples/programs/shop.ail` and `.\ail examples/scenes/kazakh.ail`.

**Start from a program that works:** `ail new` lists them (app, window, game, 3d, model, film, movie, game3d, city3d, server, data, tool, os, basic), `ail new game my.ail` writes one,
`ail my.ail` runs it. `ail help` prints the next section, `ail help window` how to use a module.
The next section is the whole language: paste it into a prompt. Code written from habit in the style of Python, JavaScript, C, Go, Rust or Kotlin
[works as well](#if-you-know-another-language).

## The language

One statement per line, `#` comments. Blocks close with `end`; a block of one statement can be `if x < 0: ret 0` with no `end`.

```ail
use "std/map"                  # another file: path relative to this one, or a std module; more on one line: use "std/3d" "std/film"
const LIMIT = 20
global calls = 0               # shared by all functions, which may change it; other variables are local

struct Item
  name str
  price f64
end

fn add(a, b) = a + b           # types not written are i32
fn total(items Item[]) f64     # a result type is needed to return a value
  calls += 1
  sum = 0.0                    # the first assignment declares, for the current block
  for it in items: sum += it.price
  ret sum
end

items = [Item("tea", 2.5)]     # grows; an empty one is new Item[0]
push(items, Item("nut", 4))
print("total", total(items), "calls", calls)

n = add(2, 3)
while n < LIMIT
  if n % 2 == 0: n += 5
  elif n > 10: break
  else: n = n * 2
end
for i in 3: write(i, " ")      # 0 1 2; also: for i in 5..n, for i in range(10, 0, -2)
print(f"n = {n}, half {n / 2.0:.1f}")

m = new_map()                  # from std/map
for w in split("a b a", " "): m.set(w, m.get(w, 0) + 1)
for k, v in m: print(k, v)
for i, w in ["x", "y"]: print(i, w, "first" if i == 0 else "later")

fn first<T>(xs T[], none T) T  # works for every type T; calls need not name it
  if len(xs) == 0: ret none
  ret xs[0]
end
print(first([2.5, 1], 0), first(["a"], ""))
```

- **Types:** `i32`, `i64`, `f64`, `bool`, `str`, structs, arrays `T[]`, functions `fn(i32, str) bool`, `ptr` (raw bytes).
  `f32` takes 4 bytes in arrays, fields and Windows calls, and is an f64 in every calculation.
  i32 becomes i64 or f64 by itself; back with `int(x)`. `0xFFFFFFFF` is -1 as an i32 and 4294967295 beside an i64. Two i32 give an i32 that wraps, so write `i64(a) * b` for a big product.
  `/` on whole numbers drops the fraction.
- **Functions are values:** `f = add` then `f(1, 2)`; pass them, keep them in fields, or give them to Windows as callbacks.
- **Other forms:** `x => x * 2` is a function without a name; `{"a": 1}` a map and `m["a"]` its value; `[x * x for x in xs if x > 1]`; `a, b = b, a`;
  first values `fn f(a, b = 2)` and arguments by name `f(1, b = 3)`.
- **Operators,** loosest first: `a if condition else b`, `or`, `and`, `not`, `== != < <= > >= in`, `|`, `^`, `&`, `<< >>`, `+ -`, `* / %` (`%` also of f64). Shift by 0..31, or 0..63 for i64.
- **Arrays:** `[1, 2]` and `new i32[n]` (zeroed) grow with `push`. `let a i32[100]` and `let b bytes[64]` are faster fixed arrays that vanish
  with their block. Indexes are checked, except on `ptr`; `xs[-1]` is the last element.
- **Parts:** `s[1:3]`, `xs[:2]`, `xs[-3:]` copy a part of a text or an array. `x in xs`, `"b" in text`, `key in map` test.
- **Methods:** `x.f(a)` means `f(x, a)`, or `item_f(x, a)` if x is an `Item` and there is such a function: `m.set(k, v)` is `map_set(m, k, v)`.
- **Generic:** `fn swap<A, B>(p Pair<A, B>) Pair<B, A>`, `struct Pair<A, B>`. The types of a call follow from its arguments or from where the
  result goes; else write them: `none<str>()`, `new Map<str, Item>`.
- **Text:** `s + t`, `==` and `<` compare contents, `s[i]` is a byte, a number (`chr(s[i])` is its letter), `'A'` is 65. `f"{x} and {y:.2f}"` puts values into it, `str(n)` converts one.
  Text never changes in place; build long text with `std/text`.
- **Structs and arrays are references:** a function may `push` to an array it was given. `null` is the empty one. Memory that nothing uses
  any more is reused by itself. Keep a variable for memory that only Windows still points to.
- `let x T = v` states a type, for example `let next Node = null`.
- Statements outside functions are the program; or write `fn main()`. `ret n` there is the exit code.
- A `global` gets any value, `global names = read_lines("a.txt")`, calculated when the program starts, in the order of the lines; below a statement of the main program one that calls a function waits for its line.
- `==` compares what is in arrays and maps; two structs are the same only if they are one.
- Nothing throws: functions give `null`, `false` or -1 when something fails, as their module says.
- An expression continues on the next line only inside parentheses. A file sees its own names and those of the files it uses,
  its own first; names starting with `_` stay private. Only struct names must differ across the whole program.

**Built in:** `print(a, b)` `write(a, b)` (no spaces or newline) `input()` (a line, null at the end) `read_int()` `len` `push` `pop` `free`
`str` `int` `i64` `float` `hash(x)` (text or whole number to i32) `chr` `substr(s, start, count)` `find(s, part)` (-1 if absent) `find_from(s, part, start)` `split(s, sep)` `fixed(x, 2)` (text with decimals) `abs` `min` `max` `sqrt` `pow` `sin` `cos`
`tan` `atan2` `exp` `log` `floor` `ceil` `random(n)` `time_ms()` `sleep(ms)` `read_file(path)` (null if absent) `write_file(path, text)`
`embed("logo.png")` (the file itself, put into the program when it is compiled: it runs without it)
A line `# icon: car.png` in the program gives its EXE and its window that picture (256 x 256 is best).
`args()` (0 is the program) `exit(code)` `alloc(n)` (a ptr) `pixels(n)` (the same for pictures: no addresses in it) `str_from(p, n)`
`wide(s)` `from_wide(p)` (text for Windows functions ending in W) `address(p)` (an i64) `pointer(n)` (back to ptr)
`let x Item = view(p)` (the memory at `p` read and written as a struct, or called as a function)

**Modules** (`ail help NAME` shows how to use one; so do its first lines):

| | |
|---|---|
| [std/text](std/text.ail) [std/list](std/list.ail) [std/sort](std/sort.ail) [std/map](std/map.ail) | join, replace, trim, columns; insert, remove, filter; sorting; from keys to values |
| [std/math](std/math.ail) | gcd, factorial, divmod, is_prime, log10, hypot; numbers in base 2, 8 and 16 |
| [std/file](std/file.ail) [std/time](std/time.ail) [std/process](std/process.ail) | files and folders; dates and clock; running other programs |
| [std/regex](std/regex.ail) [std/csv](std/csv.ail) | patterns in texts (the time never explodes, whatever the pattern); tables as CSV |
| [std/tasks](std/tasks.ail) | several things at the same time: `at_once(urls, u => fetch("GET", u, "", "").body)`, `race`, `within(5000, f)`, other programs beside this one; no locks |
| [std/check](std/check.ail) [std/fake](std/fake.ail) | for tests: all states that something can reach; files, clock, network and programs that exist only in a test |
| [std/json](std/json.ail) [std/net](std/net.ail) [std/server](std/server.ail) [std/sql](std/sql.ail) | JSON, also to and from your structs (`from_json<Item[]>(text)`); HTTP(S) requests; web sites; SQLite databases |
| [std/crypto](std/crypto.ail) | passwords, encryption, SHA-256, random tokens |
| [std/app](std/app.ail) | **programs for people, one line for each thing:** pages, fields, buttons, big numbers, tables, charts; everything finds its own place and looks new, light or dark, in Kazakh, Russian or English |
| [std/records](std/records.ail) | **a page that keeps things in a database, in one line:** `records("goods", "Name, Price: price, Count: number, Day: day")` gives the list, search, new, change, delete, sums, Excel, PDF and printing; calculated columns, columns taken from other tables, who added it and when; the database is copied by itself every day (14 days are kept) and can go back; `history_page()` tells who changed what. To start: `ail new app`; an example: [examples/programs/shop.ail](examples/programs/shop.ail) |
| [std/share](std/share.ail) | **the same program on phones and other computers at the same time, in one line:** `share_app(8080)`; the others open it in a browser with a code or the camera, each with a page and form of their own, all with one database; who changes what another one just changed is told so ([examples/programs/shop.ail](examples/programs/shop.ail)) |
| [std/staff](std/staff.ail) | **who may do what:** `role("Seller", "Sales: add, Goods: see")` and `staff()`; everybody signs in with a name and a PIN, sees only the pages of their role, at the computer and on phones; the chief adds people, sees who changed what and takes it back ([examples/programs/shop.ail](examples/programs/shop.ail)) |
| [std/qr](std/qr.ail) | QR codes: `qr_code("https://...")` |
| [std/excel](std/excel.ail) [std/paper](std/paper.ail) [std/zip](std/zip.ail) | Excel and .csv files, read and written; reports as PDF and on the printer; .zip files; nothing has to be installed |
| [std/window](std/window.ail) | desktop programs with the controls of Windows, or drawn by yourself: buttons, text, lists, menus, dialogs, pictures, drawing, keys, timers |
| [std/tray](std/tray.ail) | a small ring beside the clock for a job that takes a while: `tray("backup")`, `tray_at(0.45, "108 / 240")`, `tray_end()`; a click opens a card with the time that is left and a cross that stops it; nothing comes up on the screen by itself |
| [std/3d](std/3d.ail) | 3D scenes with light, shadows and .obj models |
| [std/film](std/film.ail) | the same scenes as in a film: a story told step by step (`shot_of(3, "close", p.model)`, then what happens, `wait(1)`), cameras that find their place by themselves, moods, materials, lamps, rain, fire, grass, focus; saves .mp4 with its sound, .png, and .wav, without a window, a ring beside the clock says how far it is; slow motion; `ail film.ail check` finds mistakes and shows small pictures of all shots. **`ail help movie` is all that a film can do on one page, with moments to copy; `ail new movie` writes a long film to change** |
| [std/scenes](std/scenes.ail) | ready places in one line: `world("street")`, village, forest, park, beach, room, pier, coast, desert, winter, hill; houses, trees, furniture, traffic, crowds; a hero for games |
| [std/road](std/road.ail) | **a situation on the road out of a few lines of text**, for tests of the road rules and lessons: `road NS 1`, `sign NS 2.4`, `light S go:sr +l`, `car cobalt 8A2A2A S W at 34 speed 40 after 2 me`; roads, lines, signs, traffic lights, trams, who waits for whom, motorcycles and cyclists with riders, people who walk across, bus stops, lanes for buses and bicycles, motorways with guard rails, lanes used in turn with lights over them, earth roads, snow in the mountains, fog, tractors, a car on a rope, an ambulance and the police with a siren, ways of your own for any car (`by x z x z`), arrows that ask a question and show the answer; seen from above, by a camera that glides, or from behind the wheel, with a mirror that works and a screen with the speed and the blinkers. **The easy way:** `asked 4` puts a car 4 m before the line at the moment of the question, `view from SE` finds the place of the camera, `time 3` the end, `row tree` and `grove bush` plant many at once, `words` lie on the road; `program.exe check` says in words what is hidden, too small or hits another, `program.exe look.png 0 3 5 7` shows four moments in one picture. A scene is 100 to 200 bytes and plays in a browser too |
| [std/signs](std/signs.ail) [std/lorry](std/lorry.ail) | road signs of Kazakhstan drawn from a few words each: `sign("3.24:70", 0.45)`; lorries, tankers, sweepers, fire trucks, trams, trailers |
| [std/railway](std/railway.ail) | a railway over a road, its red lamp that goes on and off, a train with wagons: `railway3d(-6, 1, 3.5)`, `train3d(0x2F7FC0, 4)` |
| [std/moto](std/moto.ail) | motorcycles and scooters with their riders: `m = moto("naked", 0x7A2A22)`, `ride_moto(p, m)`, then `m.speed = 12`, `m.steer = 5`, `m.blink = "left"`: the wheels turn, it leans into the bend, its lamps shine |
| [std/person](std/person.ail) | realistic people: bodies with real proportions, skin with pores, hair of strands, clothes with folds. They walk, sit down on what is there (`sit_on(p, bench)`), talk, point, phone, dance, ride a bicycle, fall and get up, with feelings on their faces and every joint and finger to move. Each one looks different; `form(p, "fat", 0.5)`, `form(p, "age", 2)`, `form(p, "south", 1)`, `form(p, "nose long", 1)` change body and face. **One word dresses them:** `wear(p, "suit hat glasses")`, `wear(p, "winter")`, and Kazakh national dress with ornaments `wear(p, "kazakh")` (shapan, kamzol, koilek, saukele, kimeshek, borik, kalpak, tymaq, takiya), in any color: `p.coat.color`, `p.trim.color`; the cloth hangs around the legs and lies on the knees. [examples/scenes/kazakh.ail](examples/scenes/kazakh.ail) is a whole small film: a family before their yurt (`thing("yurt", x, z, 0)`). Nothing has to be installed: the shape is in [std/human.dat](std/human.dat), 166 KB, which every program with people carries |
| [std/town](std/town.ail) [std/shymkent](std/shymkent.ail) | **a real city to walk, drive and fly through**: `t = town(shymkent(), "Тәуке хан")` has every street and house of Shymkent where it really is, on its real hills, with its bridges, day or night; the names of shops and streets on the walls, traffic lights, one-way streets; `town_traffic(t, 40)` with the cars of Kazakhstan, `town_rush(t, true)`, `town_crowd(t, 8)`, `town_sky(t, "night", "rain")`, `town_map(t)` (small map with street names; M opens the whole city, a click travels there), `town_go(t, x, z)`, `town_height`, `town_somewhere`, `town_goal`. A game to start from: `ail new city3d`. Map data: © OpenStreetMap contributors (ODbL), heights: NASA SRTM |
| [std/menu](std/menu.ail) | the menu of a game in a few lines: play, choices, pages, exit, for mouse and keys; Esc holds the game; `loading("GAME", "wait", 0.3)` while it gets ready |
| [std/city](std/city.ail) | the map itself: streets, houses, names, how high the ground is; `city_map` draws it as a picture |
| [std/bird](std/bird.ail) [std/bicycle](std/bicycle.ail) | birds with real feathers that walk, swim, take off, come out of the sky and land (`bird_come(b, x, z, 90)`), fly alone or in a flock, and ride a bicycle whose chain, pedals and wheels turn. Real physics: it jumps, falls, hits things, sinks; who rides it is thrown off and gets up again |
| [std/animal](std/animal.ail) | one word makes a wolf, a dog, a sheep, a camel: `animal("wolf")`, `animal("dog black")`, `animal("nar")`; bodies, long hair, wool and every step are calculated, no file is needed; they walk, trot, gallop, graze, lie, bark, howl, bleat; `herd("sheep", 12, x, z, 6)` grazes by itself, `ride_animal(p, a)` on a camel |
| [std/horse](std/horse.ail) [std/snake](std/snake.ail) | one word makes a horse: `horse("bay")`, `saddle(h, "kazakh")`; body, coat, mane and steps are calculated, no file is needed; it walks, trots, gallops, rears, carries a rider (`ride(p, h)`), can talk, and `save_horse` writes it as a .glb; snakes that crawl, rise like a cobra and look at somebody |
| [std/glb](std/glb.ail) | models made elsewhere (Blender, Meshy, Mixamo): `load_glb("yurt.glb")`, with bones and movements `rig("wolf.glb")`; `person_from("man.glb", "man")` of std/person makes one of them walk and talk like any person. **Saves your own, without any other program:** `save_glb(m, "chair.glb")`, a movement with `glb_move("spin", 2, spin)`, people with bones, face and movements `save_person(p, "aidar.glb", "stand walk wave")`; `ail new model` is a whole program |
| [std/nature](std/nature.ail) | wild and magic places: rocks, cliffs, caves, crystals, shining mushrooms, huge old trees, rivers, ground of any shape |
| [std/sound](std/sound.ail) | sound without any files: `play("coin")`, `loop("rain", 0.5)`, `music("calm", 0.5)`; in 3D scenes steps, motors, blows, rain and fire sound by themselves, from where they are |
| [std/voice](std/voice.ail) | people speak Kazakh aloud with feeling, the lips follow: `speak(p, "Сәлем!", "happy")`; the voice, [KazEmoTTS](https://github.com/IS2AI/KazEmoTTS) of ISSAI, is not part of this repository: without it the lips move silently |
| [std/car](std/car.ail) | cars whose doors, hood, windows, wheels, wipers and lights move; they drive by themselves or by keys, and get dents |
| [std/physics](std/physics.ail) | things that fall, roll, hit, float, hang on ropes and hinges; cloth, explosions, vehicles |
| [std/png](std/png.ail) | pictures as .png files, really packed; `save_picture("a.png")` of std/3d uses it; `gunzip` unpacks .gz files |
| [std/os](std/os.ail) | screen and keys of a computer without Windows |

**Any Windows function:** `extern Beep "kernel32.dll" (i32, i32) i32`, or under another name: `extern copy "msvcrt.dll" "memcpy" (ptr, ptr, i32) ptr`.
Machine code: `extern ticks "code" "0F 31 48 C1 E2 20 48 09 D0 C3" () i64`.

## If you know another language

Write as you are used to. This is a whole program for AIL, and nothing has to be imported:

```python
class Shop:
    def __init__(self, name, goods=None):
        self.name = name
        self.goods = goods or {}

    def add(self, what, price, count=1):
        self.goods[what] = price * count
        return self

shop = Shop("Corner").add("tea", 1.5, count=2).add("nut", 4)
best = max(shop.goods, key=lambda g: shop.goods[g])
print(f"{shop.name}: {sum(shop.goods.values()):.2f}, best {best}")
```

And so is this:

```js
const goods = [{ name: "tea", price: 2.5 }, { name: "nut", price: 4 }];
const dear = goods.filter(g => g.price > 3).map(({ name }) => name.toUpperCase());
let total = 0;
for (const { price } of goods) total += price;
console.log(`total ${total.toFixed(2)}`, dear.join(", "), goods.length > 1 ? "many" : "one");
```

| | What works, beside the forms of AIL |
|---|---|
| Blocks | `end`, `{ }`, or indentation alone |
| Functions | `def`, `function`, `func`, `fun`; `*nums`, `...nums`; `lambda x: x + 1`, `x => x + 1`, `\|x\| x + 1`, `function (x) { ... }`; functions inside of functions that change its variables (`nonlocal`); `yield` gives an array |
| Variables | `let`, `var`, `const`, `int x = 5`, `x: int = 5`, `x := 5`; `const { name, age = 5 } = p`, `[a, b] = [b, a]`, `first, *rest = xs`; `n++`, `a \|\|= b`; types such as `list[int]`, `Vec<i32>`, `[]int`, `number`, `usize`, `Double` |
| Choices and loops | `c ? a : b`, `ready && go()`, `a ?? b`, `p?.name`, `0 < x < 10`, `switch`, `match`, `when`, also as a value; `for (let i = 0; i < n; i++)`, `for (const x of xs)`, `for i, x in enumerate(xs)`, `for i := range xs`, `1..=5`, `do ... while`, `loop`, `for ... else`, `pass`, `del` |
| Texts | `'text'`, `` `${x}` ``, `"%d" % n`, `"{}".format(x)`, `println!("{:.2}", x)`; `s.upper()`, `s.toUpperCase()`, `s.split(",", 1)`, `", ".join(xs)`, `s[::-1]`; `json.dumps(x)`, `JSON.stringify(x)` |
| Lists, maps, sets | `xs.append(x)`, `xs.map(f).filter(g).reduce(h, 0)`, `xs.map((x, i) => x * i)`, `xs[1:3] = [9]`, `Array(3).fill(0)`, `xs.sort(key=...)`, `sorted`, `sum`, `any`, `zip`; `m["a"] += 1`, `m.items()`, `Object.entries(m)`, `defaultdict(list)`, `Counter`, `new Map()`, `set()`; `(1, "a")` |
| Classes | `class` with `__init__`, `constructor` or fields; `self`, `this`, `get`, `static`, `__str__`, `__eq__`, `__lt__`, `Dog.count += 1`, `impl`; two of a `@dataclass` or `data class` are equal when their fields are |
| Modules | `import math`, `random.randint(1, 6)`, `Math.max(a, b)`, `console.log(x)`, `fmt.Println(x)`; an import of these is not needed |

**The same sign may mean another thing.** A file with `def`, `function`, `===`, `console.log` or an import of Python is read as that language: `7 / 2` is 3.5, `s[0]` is
a letter, `'a'` is a text, and for Python `-7 % 3` is 2. In all other files `7 / 2` is 3, `s[0]` is a number, `'a'` is 97 and `-7 % 3` is -1. One file should have
one style.

Words of AIL such as `end`, `fn`, `use` and `new` are names where a file has no other use for them: `start, end = 0, 5`.

This does not work, and the error says what to write:

| Instead of | Write |
|---|---|
| `try`, `except`, `throw` | a test of the result: `if text == null: ...` |
| `class Dog(Animal)` | the fields of both, or one field `base Animal` |
| `{ name: "Ann", greet() { ... } }` | a class |
| `None` where a number is expected, values of different types in one list | -1 or a flag; a struct |
| `**options`, `async`, `setTimeout`, a `yield` without end | arguments by name; a plain call; `sleep(ms)`; a limit |
| `/a+/.test(s)`, `re.search(p, s)` | `regex_test(regex("a+"), s)` of std/regex; or `find`, `split`, `starts`, `replace` |

## Commands

```
.\ail new game my.ail      write a program that works, to change it; without words: the list of them
.\ail help window          how to use a module, or find a word; without words: the language
.\ail prog.ail             compile and run
.\ail check prog.ail       list errors
.\ail test prog.ail        run its tests, and those of the files it uses; a folder or nothing: of all files there
.\ail build prog.ail -o a.exe
.\ail build prog.ail --linux   a program for Linux
```

Each error is one line with its position and a fix, and several are reported at once. A program that crashes, or that `--timeout SECONDS`
stops, reports why and the lines it was in, innermost first; the EXE needs nothing extra for this:

```
runtime error: array index out of range
  shop.ail:9 in total: sum += xs[i]
  shop.ail:14 in main: print(total(prices, 4))
```

`--json` gives all this as data, with the output and exit code of a run.

**Tests** stand beside the code. Only `ail test` compiles them, so the EXE stays as small:

```
fn add(a, b) = a + b
test add(2, 3) == 5

test "a list grows"
  xs = [1]
  push(xs, 2)
  assert len(xs) == 2
end
```

Only failures are shown, with both values (`5 == 6 is false`) or the reason and lines of a crash; the other tests still run.
Each test starts with fresh global variables. A test whose code and everything it calls are as they were when it passed is not run again, unless it
asks for files, time, chance or other programs; `--again` runs all.

**With many values:** a test with parameters runs 100 times (`--cases 5000` for more, `--seed 7` for others) with numbers, texts, arrays and structs.
Of the values that make it fail the simplest are searched and shown:

```
test "all rows fit on the pages" (rows i32)
  if rows >= 0: assert rows / 25 * 25 >= rows
end
```
```
FAILED shop.ail:2 in test "all rows fit on the pages": if rows >= 0: assert rows / 25 * 25 >= rows
  with rows = 1    (the simplest found; first in case 1)
  0 >= 1 is false
```

**Without the real world:** with `use "std/fake"` all code under test, also that in std, sees only what the test gives it. An EXE made by `ail build` is not changed by this:

```
test "the price comes from the file"
  fake_files({"price.txt": "50"})
  fake_clock("2027-01-01 12:00")
  assert price() == 50
end
```

**All states:** `explore(first, next, text, good)` of `std/check` goes through everything that can be reached and gives the shortest way to a state that must not be.

Elsewhere `assert x > 0` ends the program if it is false.

## Security

- **Memory:** indexes, null and array sizes are checked in every program, and memory lives as long as something uses it.
  Only what works with addresses (`ptr`, `bytes`, `alloc`, `load`, `store`, `pointer`) and `extern` goes around this.
- **`--safe`** refuses exactly those, and all that reaches outside: files, network, other programs, unusual calls to Windows.
  Windows and drawing stay possible. `--allow files,net,run,windows` gives back what a program needs. Use it for code you have not read:
  `ail stranger.ail --safe --allow files`. The compiler makes these checks, so run the source, not an EXE that someone built.
- **The EXE** has a random address, no memory that is both writable and executable, unwind data, and loads DLLs only from the Windows folder,
  so a planted DLL beside it is not used.
- **Modules** do the careful thing by default: `std/crypto` uses the functions of Windows (AES-256-GCM, PBKDF2 with 600000 rounds),
  `std/net` checks certificates, `std/sql` keeps values apart from the command (`?`), `std/server` answers only this computer unless `serve_network`
  is used, refuses requests from other sites and paths outside its folder, `std/share` lets in only those with the code, and nobody before the person
  at the computer opened it; `std/staff` refuses on the side of the program whatever a role does not allow, also when a request is made by hand, limits
  wrong PINs and keeps only hashes of them; `escape(text)` is for text put into HTML, `quoted(text)` for commands.

## Without Windows

A program that uses `std/os` starts by itself on a 64-bit computer with UEFI (made after about 2012), without any system. `ail new os my.ail` is a small
one with a desktop, a calculator, notes and a game.

```
.\ail my.ail                             try it in a window (an imitation of such a computer)
.\ail build my.ail -o my.img notes.txt   a disk: write it to a USB stick; files and folders after it go along, --room 200 leaves 200 MB free
.\ail build my.ail -o my.vhd             a disk for a virtual machine (Hyper-V generation 2, VirtualBox with EFI)
.\ail build my.ail -o my.efi             only the program
```

`--os` does the same with a program that does not use `std/os`: `print`, `input`, files, text and maths all work there. For tests,
`--keys "abc{enter}{esc}" --picture screen.png --timeout 3` types keys and saves the screen. Secure Boot has to be off, since the program is not signed.
A mistake (a null value, an index out of range, division by zero, endless recursion, bad memory) stops the program with its reason on the screen; the
imitation also names the line. This was tried on a virtual computer (QEMU with UEFI firmware; IDE, USB, NVMe and VHD disks), not on a real one yet.
The firmware's services do the work, so there is one program at a time and no driver but those of the firmware;
`port_in`, `port_out` and machine code reach further.

How far it goes: [os/](os/README.md) is a whole operating system in AIL, with a desktop like that of Windows; it opens programs made for Windows, Linux,
Android and iOS, small and simple ones. `python os/make/build.py --run` starts it in QEMU.

![The desktop with programs of four systems](docs/os.jpg)

## In a browser

```
.\ail build scene.ail -o scene.html notes.txt   one page with everything in it; files after it are there for read_file("notes.txt")
.\ail build scene.ail -o scene.wasm             only the program, and beside it ail.js, which starts it in a page
.\ail where scene.ail 1037 497                  the lines of an error that the browser reported
```

The code becomes WebAssembly and the pictures of `std/3d` and `std/film` are drawn with WebGL 2, so a scene looks the same as on Windows. In a page of your own:

```html
<canvas id="c"></canvas><script src="ail.js"></script><script>
fetch('scene.wasm').then(r => r.arrayBuffer()).then(b => ailStart(document.getElementById('c'), b, {files: {'scene.txt': 'car red'}}))
  .then(p => { p.play(3); p.onstop = () => { /* ask something, then */ p.play(); }; });
</script>
```

`p.play(3)` stops at second 3, `p.play()` goes on to the end, `p.time = 0` goes back. `ailStart` is done when the first picture can be drawn: a browser that has not
seen a scene yet needs some seconds for the programs of the graphics card, and it keeps them for the next visits. The same .wasm shows any number of scenes when a program reads what to
show from a text file. A page may not wait, so a program ends with `run_film()` or `run3d()`, or gives a function to `web_loop(f)`, which gets the seconds; `action()`
of `std/film` does not work there, there is no sound, and pictures from files and the modules made for Windows (`std/window`, `std/net`, `std/db`, ...) are missing: the
compiler or the console of the browser says so. Memory is collected between pictures and between the lines of the main program, up to 512 MB: a road with cars takes 80 MB, a whole town
(`ail new game3d`) does not fit yet. Tried in Chromium on Windows, not yet on phones.

## Large projects

Split code into files and join them with `use`; each file is loaded once, and circular `use` is fine. Only the main file has
statements outside functions. Every function is cached on its own (in the `ail-cache` temp folder), so an edit recompiles just that function
and those that depend on a changed signature. This works for functions that start with `fn` and end with `end` in the first column.

## For Linux

`.\ail build prog.ail --linux` makes one file, `prog`, for 64-bit Linux on x86-64. It needs no libraries there ("Hello" is about 8 KB).
Take it to the computer and run it:

```
chmod +x prog
./prog
```

On Linux itself `./ail.sh` is the same command as `.\ail`; there `--linux` goes without saying, and `--windows` makes an EXE.
On Windows `.\ail prog.ail --linux` runs the program at once if Linux for Windows (WSL) is installed.

- The language, files, `std/net`, `std/server`, `std/process`, `std/tasks`, `std/crypto`, `std/time` and `std/sql` work as on Windows.
- `https://` needs the program `curl` there, and `std/sql` the library `libsqlite3.so.0`.
- Windows, 3D, sound, printing and the PDF files of `std/paper` are not there yet: the compiler says so (E020), or `std/paper` when it runs.
- `if on_linux` asks where the program is running. Functions of Linux libraries: `extern getpid "libc.so.6" () i32`.
- A crash prints the reason and some numbers. `.\ail where prog.ail --linux NUMBERS` turns them into lines of the source.

## Folders

| | |
|---|---|
| `ail.py` `ail.cmd` `ail.sh` | the command |
| `compiler/` | makes programs out of AIL code: x64 for Windows and Linux, RISC-V for chips, WebAssembly for browsers |
| `runtime/` | what every program can use without `use`: for Windows, for Linux, for computers without a system, for chips, for browsers |
| `std/` | the modules: `use "std/window"` |
| `templates/` | the programs of `ail new` |
| `os/` | an operating system written in AIL |
| `examples/` | the two programs above |

## Changing the compiler

`ail.py` is the command, `compiler/ailc02.py` the driver. The steps are `function_parser.py` → `checker.py` → `function_codegen.py` →
`pe64_compact.py` (`elf64.py` for Linux). `crash.py` (`crash_linux.py`) runs a program and finds the lines of a crash; `testing.py` is `ail test`, `guide.py` is `ail new` and
`ail help`, `friendly.py` and `habits.py` know how other languages say it, `firmware.py` imitates a computer without Windows, `disk.py` makes a disk.
Built-ins are AIL code in `runtime/prelude.ail` and, without Windows, `runtime/uefi.ail`; Linux adds `runtime/linux.ail`; modules are in `std/`, programs of `ail new` in `templates/`.
The people of `std/person` are calculated from `std/human.dat`; it was made once from the human shape of
[MakeHuman](http://www.makehumancommunity.org), which its authors gave to everybody (CC0). Programs do not need MakeHuman.

The older prefix form (`set x (add a b)`, `(call f a b)`) still compiles.
