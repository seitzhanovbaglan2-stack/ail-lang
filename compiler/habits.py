"""What people and models who know other languages write, and how AIL says it: other names of what is there, and advice for the rest."""
import os
import re

START = 'write fn name(a i32, b str) i32 ... end; no word before a call'
VARIABLE = "write x = 5; a variable needs no word before it"
CLASS = "write struct Name, one field per line (x i32), end; functions stay outside: fn show(p Name), called p.show()"
IMPORT = 'write use "std/map" or use "other.ail"; ail help lists the modules, and math needs none'
PRINT = 'print(a, "text", b) or print(f"text {a}"); write(...) does not end the line'
FAILURE = "there are no exceptions: functions return null or false when something fails, so test the result"
CHOICE = "use if x == 1, elif x == 2, else, end"
LOOP = "use while condition ... end, or while true with break"
WORDS = {  # words at the start of a line
    **dict.fromkeys(('def', 'function', 'func', 'fun', 'proc', 'sub', 'void', 'method'), START),
    **dict.fromkeys(('var', 'val', 'auto', 'int', 'float', 'double', 'string', 'bool', 'char', 'long', 'i32', 'i64', 'f64', 'f32', 'str', 'local', 'dim',
                     'nonlocal', 'mut'), VARIABLE),
    **dict.fromkeys(('import', 'from', 'include', 'using', 'require', 'package', 'module', 'namespace'), IMPORT),
    **dict.fromkeys(('class', 'type', 'interface', 'record', 'enum', 'typedef', 'impl', 'trait'), CLASS),
    **dict.fromkeys(('println', 'printf', 'console', 'echo', 'puts', 'cout', 'System', 'fmt', 'print', 'write'), PRINT),
    **dict.fromkeys(('try', 'catch', 'except', 'throw', 'raise', 'finally'), FAILURE),
    **dict.fromkeys(('switch', 'match', 'case', 'select'), CHOICE),
    **dict.fromkeys(('do', 'repeat', 'until', 'loop', 'foreach', 'unless'), LOOP),
    **dict.fromkeys(('public', 'private', 'static', 'export', 'final', 'pub', 'async', 'await', 'unsafe', 'inline'), "leave this word out"),
    'pass': "leave it out; a block may be empty",
    'then': "leave it out, or write if x: statement",
    'del': "write del m[key] or del xs[i]; memory is freed by itself",
}
CALLS = {
    **dict.fromkeys(('println', 'printf', 'puts', 'echo', 'log', 'fprintf', 'console_log'), PRINT),
    **dict.fromkeys(('sprintf', 'format'), 'write f"text {a} {x:.2f}"'),
    **dict.fromkeys(('parseInt', 'atoi', 'stoi', 'Number', 'to_int', 'toInt'), "int(s) makes a whole number of a text"),
    **dict.fromkeys(('parseFloat', 'atof', 'double', 'to_float'), "float(s) makes an f64"),
    **dict.fromkeys(('String', 'toString', 'to_string', 'string', 'repr'), "str(x) makes a text"),
    **dict.fromkeys(('strlen', 'size', 'length', 'sizeof', 'count'), "len(x)"),
    **dict.fromkeys(('setTimeout', 'setInterval'), 'a program runs line by line: sleep(500) waits half a second, then call the function'),
    **dict.fromkeys(('malloc', 'calloc', 'Array', 'list', 'array', 'vector', 'vec'), "xs = [] or xs = new i32[n]; memory is freed by itself"),
    **dict.fromkeys(('dict', 'HashMap', 'Dictionary', 'Object', 'set_new', 'Set'), 'write m = {} or m = {"a": 1}'),
    **dict.fromkeys(('round', 'rint', 'lround'), "int(x + 0.5) is a whole number; fixed(x, 2) a text with two decimals"),
    **dict.fromkeys(('open', 'fopen', 'readFile'), 'read_file("a.txt") gives the whole text or null; write_file("a.txt", text); more in std/file'),
    **dict.fromkeys(('ord', 'charCodeAt'), "s[i] is already the number of a byte"),
    **dict.fromkeys(('chr', 'fromCharCode'), "chr(65)"),
    **dict.fromkeys(('range',), "for i in 0..n, or for i in range(a, b, step)"),
    **dict.fromkeys(('randint', 'rand', 'randrange', 'randInt'), "random(n) gives 0 to n - 1"),
    **dict.fromkeys(('memcpy', 'strcpy', 'strcat'), "assign texts and join them with +; ys = xs[:] copies an array"),
    **dict.fromkeys(('isinstance', 'type', 'typeof'), "types are known before the program runs"),
    **dict.fromkeys(('map', 'any', 'all', 'zip', 'reduce', 'forEach'), 'on an array: xs.map(x => x * 2), any(x > 2 for x in xs), zip(xs, ys)'),
    **dict.fromkeys(('add', 'insert_end', 'push_back', 'append'), "push(xs, x)"),
    'ball': 'sphere(radius, color) of std/3d', 'cube': 'box(width, height, depth, color) of std/3d',
    **dict.fromkeys(('load3d', 'load_obj', 'load_gltf', 'loadModel'), 'load_model("m.obj", color) of std/3d, load_glb("m.glb") of std/glb'),
}
CALL_NAMES = {  # other names of functions that are there
    'println': 'print', 'puts': 'print', 'echo': 'print', 'parseInt': 'int', 'toInt': 'int', 'to_int': 'int', 'atoi': 'int', 'stoi': 'int', 'Int': 'int',
    'parseFloat': 'float', 'atof': 'float', 'to_float': 'float', 'stof': 'float', 'Number': 'float', 'String': 'str', 'toString': 'str', 'to_string': 'str',
    'strlen': 'len', 'size': 'len', 'length': 'len', 'fabs': 'abs', 'fmin': 'min', 'fmax': 'max', 'quit': 'exit', 'readline': 'input', 'readLine': 'input',
    'Println': 'print', 'hex': 'hex_of', 'isNaN': 'isnan', 'trunc': 'int'}
LONGER = {  # functions that have a name of their own when more or fewer values are given: split(s, ",", 1)
    ('split', 3): 'split_some', ('replace', 4): 'replace_some', ('trim', 2): 'trim_of', ('trim_left', 2): 'trim_left_of', ('trim_right', 2): 'trim_right_of', ('starts', 3): 'starts_at',
    ('find', 3): 'find_from', ('map_pop', 2): 'map_take', ('pow', 3): 'pow_mod', ('int', 2): 'from_base', ('log', 2): 'log_of', ('str', 2): 'to_base',
    ('pad_left', 3): 'pad_left_with', ('pad_right', 3): 'pad_right_with'}
OBJECTS = {'console': ('log', 'info', 'error', 'warn', 'debug'), 'fmt': ('Println', 'Print'), 'performance': (), 'Date': (), 'JSON': (), 'Object': (), 'Array': (),
           'heapq': (), 'collections': (), 'functools': (), 'itertools': (), 'strings': (), 'strconv': (), 'copy': (), 'operator': (), 'String': (), 'Number': ()}
HERE = {'round', 'random', 'list', 'range', 'dict', 'set', 'bool', 'ord', 'zip', 'map', 'filter', 'transform', 'min', 'max', 'sort', 'sorted', 'sort_by', 'sorted_by', 'reversed', 'sum',
        'any', 'all', 'enumerate', 'repr', 'isinstance', 'next', 'Counter', 'defaultdict', 'deque', 'tuple', 'frozenset', 'Set', 'HashSet', 'Map', 'HashMap', 'OrderedDict', 'reduce', 'make'}
OF_OBJECTS = {  # what the functions of these modules are called here
    'heapq': {'heappush': 'heap_push', 'heappop': 'heap_pop'}, 'copy': {'copy': 'clone', 'deepcopy': 'clone'},
    'strings': {'ToUpper': 'upper', 'ToLower': 'lower', 'Split': 'split', 'Join': 'join', 'Repeat': 'times', 'TrimSpace': 'trim', 'ReplaceAll': 'replace', 'HasPrefix': 'starts',
                'HasSuffix': 'ends', 'Index': 'find', 'Fields': 'words', 'Title': 'title', 'Count': 'count_text'},
    'String': {'fromCharCode': 'chr', 'fromCodePoint': 'chr'}, 'Number': {'isInteger': 'is_whole', 'isNaN': 'isnan', 'parseInt': 'int', 'parseFloat': 'float'},
    'strconv': {'Itoa': 'str', 'Atoi': 'int', 'ParseFloat': 'float'}, 'Object': {'keys': 'keys', 'values': 'values', 'entries': 'map_items'}}
METHODS = {  # after a point; those of arrays and texts
    'append': 'push', 'push_back': 'push', 'length': 'len', 'size': 'len', 'toString': 'str', 'to_string': 'str', 'strip': 'trim',
    'toUpperCase': 'upper', 'toLowerCase': 'lower', 'to_uppercase': 'upper', 'to_lowercase': 'lower', 'startswith': 'starts', 'startsWith': 'starts',
    'starts_with': 'starts', 'endswith': 'ends', 'endsWith': 'ends', 'ends_with': 'ends', 'indexOf': 'find', 'substring': 'substr',
    'extend': 'append', 'concat': 'append', 'map': 'transform', 'index': 'index_of', 'toFixed': 'fixed', 'trimStart': 'trim_left', 'lstrip': 'trim_left',
    'trimEnd': 'trim_right', 'rstrip': 'trim_right', 'isdigit': 'is_digits', 'isnumeric': 'is_digits', 'isdecimal': 'is_digits', 'isalpha': 'is_letters', 'isspace': 'is_blank',
    'islower': 'is_lower', 'isupper': 'is_upper', 'isalnum': 'is_alnum', 'rfind': 'find_last', 'lastIndexOf': 'find_last', 'chars': 'letters', 'charAt': 'letter_at',
    'codePointAt': 'byte_at', 'toUpper': 'upper', 'toLower': 'lower', 'ToUpper': 'upper', 'ToLower': 'lower', 'to_upper': 'upper', 'to_lower': 'lower', 'uppercase': 'upper',
    'lowercase': 'lower', 'trim_start': 'trim_left', 'trim_end': 'trim_right', 'findIndex': 'find_index', 'is_empty': 'is_blank', 'fields': 'words',
    'padStart': 'pad_left', 'rjust': 'pad_left', 'padEnd': 'pad_right', 'ljust': 'pad_right', 'zfill': 'pad_zeros', 'replaceAll': 'replace', 'some': 'any_of', 'every': 'all_of',
    'copy': 'clone', 'splitlines': 'lines', 'capitalize': 'capital', 'charCodeAt': 'byte_at', 'repeat': 'times', 'localeCompare': 'compare', 'compareTo': 'compare', 'removeprefix': 'remove_prefix', 'removesuffix': 'remove_suffix', 'strip_prefix': 'remove_prefix', 'strip_suffix': 'remove_suffix'}
TYPES = {
    **dict.fromkeys(('list', 'List', 'Vec', 'vector', 'array', 'Array', 'slice'), "write i32[], str[] or Name[]"),
    **dict.fromkeys(('dict', 'Dict', 'map', 'HashMap', 'Dictionary', 'object', 'Object'), "write Map<str, i32>"),
    **dict.fromkeys(('char', 'byte', 'u8', 'i8', 'uint8', 'Char'), "a byte is an i32, a text is str; bytes[100] is memory for bytes"),
    **dict.fromkeys(('u32', 'i16', 'u16', 'short', 'unsigned', 'number', 'Number', 'uint', 'usize', 'size_t'), "write i32, i64 or f64"),
    **dict.fromkeys(('u64', 'int64', 'i128'), "write i64"),
    **dict.fromkeys(('any', 'var', 'auto', 'dynamic'), "write the real type, or fn name<T>(x T) for several"),
    **dict.fromkeys(('function', 'Function', 'callable', 'Callable', 'func'), "write fn(i32, str) bool"),
}
SIMPLE = ('int', 'float', 'double', 'string', 'String', 'bool', 'i32', 'i64', 'f64', 'f32', 'str', 'long', 'char')
BETWEEN = {  # words and signs inside a line
    'is': "compare with ==", 'as': "write float(x), int(x), i64(x) or str(x)", 'mod': "write %", 'div': "write /", 'xor': "write ^",
    'step': "write range(a, b, step)", 'to': "write 0..n", 'then': WORDS['then'], '=': "== compares; one = on a line gives a value"}


def owner(name):
    """The standard module that has `name`, as advice."""
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'std')
    if not re.fullmatch(r'[^\W_]\w*', name):
        return ''
    for file in sorted(os.listdir(folder)):
        if not file.endswith('.ail'):
            continue
        with open(os.path.join(folder, file), encoding='utf-8') as f:
            if re.search(rf'^(?:fn|struct|const|global) {name}\b', f.read(), re.M):
                return f'add this line at the top: use "std/{file[:-4]}"'
    return ''


COMMON = ('text', 'list', 'sort', 'map', 'math', 'file', 'time', 'json')     # these are found without `use`
_found = {}


def is_common(path):
    return os.path.basename(path or '')[:-4] in COMMON and os.path.basename(os.path.dirname(path)) == 'std'


def common(name):
    """The everyday module of std that has `name`, or None."""
    if not _found:
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'std')
        for module in COMMON:
            with open(os.path.join(folder, module + '.ail'), encoding='utf-8') as f:
                for found in re.findall(r'^(?:fn|struct|const|global) ([^\W_]\w*)', f.read(), re.M):
                    _found.setdefault(found, module)
    return _found.get(name)


def namesake(name, count):
    """A function of that name in another standard module that takes `count` arguments: its module and its first line, or None."""
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'std')
    for file in sorted(os.listdir(folder)):
        if file.endswith('.ail'):
            with open(os.path.join(folder, file), encoding='utf-8') as f:
                found = re.search(rf'^fn {re.escape(name)}\(([^()\n]*)\)', f.read(), re.M)
            if found and len([p for p in found[1].split(',') if p.strip()]) == count:
                return file[:-4], f"{name}({found[1]})"
    return None


# Names under which a module of std is looked for by those who know other languages.
MODULES = {
    'app': 'gui ui form forms widgets widget tkinter qt gtk desktop chart charts plot dashboard dialog button',
    'records': 'database db crud table tables orm store storage grid',
    'sql': 'sqlite sqlite3',
    'excel': 'xlsx xls csv spreadsheet sheet',
    'paper': 'pdf print printer printing report document doc docx invoice',
    'text': 'string strings str regex format',
    'list': 'array arrays lists collections itertools',
    'map': 'dict dictionary hashmap hash',
    'file': 'fs io files path os_path folder dir',
    'net': 'http https request requests web fetch url client',
    'server': 'httpd website flask express',
    'staff': 'login users user password passwords permissions rights roles auth accounts employees session',
    'share': 'phone mobile browser lan multiuser remote webapp',
    'qr': 'qrcode barcode',
    'time': 'date datetime clock calendar',
    'process': 'subprocess shell system exec',
    'crypto': 'hashlib security password random_token encryption',
    'png': 'image images picture gzip zlib',
    'zip': 'zipfile archive',
    'sound': 'audio music wav',
    'physics': 'phys collision',
    'person': 'people man woman character',
    'car': 'vehicle',
}


def module(name, there):
    """The hint for a module of std that is not there; '' if nothing fits."""
    word = name.rsplit('/', 1)[-1].lower().removesuffix('.ail')
    for own, others in MODULES.items():
        if word in others.split() and own in there:
            return f'that is in std/{own}: use "std/{own}"'
    if word in ('random', 'core', 'prelude', 'builtin', 'builtins', 'system', 'console'):
        return 'nothing has to be used for that: abs, sqrt, sin, random(n) and the like are always there; ail help lists them'
    import difflib
    near = difflib.get_close_matches(word, there, 1, 0.7)
    return f'did you mean std/{near[0]}?' if near else 'there are: ' + ' '.join(there)
