"""AIL checker: resolves names, checks types and lowers built-ins, one function at a time.

After `Checker.check_function` succeeds, every expression has `.type`, variables
have `.sym`, calls have `.fn`, and constants are folded. Every top-level name a
function looks up is recorded in `deps`, so its machine code can be reused until
one of those names changes.
"""
import copy
import math
import difflib
import re
import struct

import habits
from friendly import ASIDE, LISTED, MAPS, MODULES, OF_MODULE, OPEN_VALUES, SETS, Better, Friendly, Local, is_byte, names_in, same_place, type_is_letter, vague
from function_parser import AilError, Bits, Char, Node, declared, utf8

MAX_FRAME = 500_000
BUILTINS = {'print', 'write', 'read_line', 'len', 'addr', 'load', 'store', 'push', 'pop', 'free', 'address', 'pointer', 'view',
            'int', 'i64', 'float', 'str', 'abs', 'min', 'max', 'hash'}
ADDRESSES = {'addr', 'buf_addr', 'address', 'pointer', 'view', 'load', 'store', 'byte_load', 'byte_store'}
COMPARE = ('==', '!=', '<', '<=', '>', '>=')
PLAIN = ('i32', 'i64', 'bool', 'f64', 'f32')
INTEGERS = ('i32', 'i64', 'bool')
ARITHMETIC = ('+', '-', '*', '/')
ADAPTING = {'merged', 'array', 'pick', 'call', 'map', 'set', 'comp', 'lambda', 'tuple', 'default', 'named', 'hidden', 'typed', 'spread'}     # their type may follow from where they go
SHOWN = ('i32', 'i64', 'f64', 'bool', 'str')     # what a failed test can print
NUMBERS = ('bool', 'i32', 'i64', 'f32', 'f64')  # each can become the next
WORD = re.compile(r'[^\W\d]\w*')


def letter(value):
    """The text of 'a'."""
    return chr(value if value < 128 else 0xDC00 + value)


class CompileErrors(Exception):
    def __init__(self, errors):
        self.errors = errors
        super().__init__('\n'.join(map(str, errors)))


class Symbol:
    """A variable. `array` is None or (element size, count); `place` names a global."""
    def __init__(self, name, type, array=None, place=None):
        self.name, self.type, self.array, self.place, self.offset = name, type, array, place, None
        self.register = None  # set by the code generator
        self.leaks = False    # a stack array that something else may keep: it moves to the heap
        self.escapes = 0      # uses of a stack array other than indexing; if any, it needs a length header
        self.narrow = False   # declared as f32, though a single variable is kept as f64
        self.guessed = None   # where an assignment declared it, until it is read
        self.does = False     # its value came from a call
        self.vague = None     # what its first value left open, see friendly.vague; then `owner` and `key` say which variable it is
        self.owner = self.key = None
        self.local = None     # a function inside of this one
        self.letter = False   # it holds one byte of a text, or an array of these


def constant(node):
    """A number that is known without looking anything up."""
    return node.kind in ('num', 'bool') or node.kind == 'un' and constant(node.operand)


def clone(node):
    """A tree of its own, as checking changes it."""
    if isinstance(node, list):
        return [clone(x) for x in node]
    if node.__class__ is not Node:
        return node
    copy = Node.__new__(Node)
    copy.__dict__.update((k, clone(v)) for k, v in node.__dict__.items())
    return copy


def is_ref(type_):
    """Stored as an address."""
    return type_ not in PLAIN and type_ != 'void'


ADDRESS = 8             # bytes of an address; 4 while a program for a chip is compiled


def size_of(type_):
    return 4 if type_ in ('i32', 'bool', 'f32') else 8 if type_ in ('i64', 'f64') else ADDRESS


def memory_size(type_):
    """For the functions that make arrays: below the size of an address says that none are looked for in them (see __new_array)."""
    return -8 if type_ == 'f64' else -4 if ADDRESS == 4 and type_ in ('i32', 'bool', 'f32') else size_of(type_)


def ready(node):
    """A checked expression as part of a new one."""
    return Node('ready', node, node=node)


def is_number(e):
    """An integer, bool or null constant that fits a 32-bit immediate."""
    return e.kind in ('num', 'bool') and e.type != 'f64' and -0x80000000 <= e.value < 0x80000000


def wrap(value, type_='i32'):
    half = 1 << 63 if type_ == 'i64' else 1 << 31
    return (value + half) % (2 * half) - half


def fn_parts(type_):
    """Split 'fn(i32,str)bool;' into (['i32', 'str'], 'bool')."""
    depth, start, params = 0, 3, []
    for i, c in enumerate(type_):
        if c in '(<':
            depth += 1
        elif c in ')>':
            depth -= 1
        if depth == 0 and c == ')' or depth == 1 and c == ',':
            if i > start:
                params.append(type_[start:i])
            start = i + 1
            if c == ')':
                return params, type_[start:-1]


def type_args(type_):
    """Split 'Map<str,i32>' into ('Map', ['str', 'i32'])."""
    start = type_.index('<')
    return type_[:start], fn_parts(f'fn({type_[start + 1:-1]});')[0]


def substitute(type_, binding):
    """Replace type parameters by the types they stand for."""
    return WORD.sub(lambda m: binding.get(m.group(), m.group()), type_) if binding else type_


def widest(types):
    """The type of a list with items of these types: numbers become the widest kind."""
    if all(t in PLAIN for t in types):
        return max(types, key=NUMBERS.index, default='i32')
    return next((t for t in types if t != 'null'), 'null')


def match(pattern, type_, names, strong, weak):
    """Learn what the type parameters `names` stand for if `pattern` is to become `type_`. Inside an array or another
    type nothing converts, so what is found there is `strong`; a plain number may still become a wider one."""
    if pattern in names:
        if type_ in ('null', 'any', 'void'):
            return
        known = weak.get(pattern)
        if known in PLAIN and type_ in PLAIN:
            type_ = widest([known, type_])
        elif known:
            return
        weak[pattern] = type_
    elif pattern[-2:] == '[]':
        if type_[-2:] == '[]':
            match(pattern[:-2], type_[:-2], names, strong, strong)
    elif pattern[-1:] == ';' == type_[-1:]:
        (a, x), (b, y) = fn_parts(pattern), fn_parts(type_)
        for p, t in zip(a + [x], b + [y]):
            match(p, t, names, strong, strong)
    elif pattern[-1:] == '>' == type_[-1:]:
        (a, xs), (b, ys) = type_args(pattern), type_args(type_)
        if a == b:
            for p, t in zip(xs, ys):
                match(p, t, names, strong, strong)


def show(type_):
    """A type as written in source."""
    base = type_.rstrip('[]')
    if base[-1:] == '>':
        name, args = type_args(base)
        if name[:5] == 'Obj__':
            return '{' + ', '.join(f'{n}: {show(t)}' for n, t in zip(name[5:].split('__'), args)) + '}' + type_[len(base):]
        return f"{name}<{', '.join(map(show, args))}>{type_[len(base):]}"
    if base[-1:] != ';':
        return type_
    params, ret = fn_parts(base)
    text = f"fn({', '.join(map(show, params))})" + ('' if ret == 'void' else ' ' + show(ret))
    return f"({text}){type_[len(base):]}" if type_ != base else text


def single(value):
    """The nearest number an f32 can hold."""
    try:
        return struct.unpack('<f', struct.pack('<f', value))[0]
    except OverflowError:
        return float('inf') if value > 0 else float('-inf')


def truncated_div(a, b):
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


FOLD = {'+': lambda a, b: a + b, '-': lambda a, b: a - b, '*': lambda a, b: a * b,
        '/': truncated_div, '%': lambda a, b: a - b * truncated_div(a, b),
        '&': lambda a, b: a & b, '|': lambda a, b: a | b, '^': lambda a, b: a ^ b,
        '<<': lambda a, b: a << b, '>>': lambda a, b: a >> b,  # the caller limits b
        '==': lambda a, b: a == b, '!=': lambda a, b: a != b, '<': lambda a, b: a < b,
        '<=': lambda a, b: a <= b, '>': lambda a, b: a > b, '>=': lambda a, b: a >= b}


def has_call(node):
    """True if evaluating `node` could change a variable."""
    if isinstance(node, list):
        return any(map(has_call, node))
    if not isinstance(node, Node):
        return False
    return node.kind in ('call', 'new', 'new_array', 'comp', 'map', 'set') or any(
        has_call(v) for k, v in node.__dict__.items() if v.__class__ in (Node, list) and k != 'fn')


def terminates(body):
    """True if control never runs past the end of `body`."""
    for s in body:
        if s.kind in ('ret', 'break', 'continue'):
            return True
        if s.kind == 'if' and s.other and terminates(s.then) and terminates(s.other):
            return True
        if s.kind == 'while' and s.cond.kind in ('num', 'bool') and s.cond.value and not breaks(s.body):
            return True
        if s.kind == 'expr' and s.expr.kind == 'call' and s.expr.name == 'exit':
            return True
    return False


def breaks(body):
    return any(s.kind == 'break' or (s.kind == 'if' and (breaks(s.then) or breaks(s.other))) for s in body)


def shared_names(node, found, seen):
    """Collect names used for more than x[i], len(x) and `for y in x`, or assigned twice. A variable that starts as a
    [..] list and is not among them can live on the stack."""
    if node.__class__ is list:
        for n in node:
            shared_names(n, found, seen)
    elif node.__class__ is Node:
        kind, skip = node.kind, None
        if kind == 'var':
            found.add(node.name)
        elif kind == 'index':
            skip = 'base'
        elif kind == 'for':
            skip = 'start'
        elif kind == 'call' and node.name == 'len' and node.args and node.args[0].kind == 'var':
            return
        elif kind == 'assign' and node.target.kind == 'var':
            if node.target.name in seen:
                found.add(node.target.name)
            seen.add(node.target.name)
            skip = 'target'
        for key, value in node.__dict__.items():
            if value.__class__ in (Node, list) and not (key == skip and value.kind == 'var'):
                shared_names(value, found, seen)


class Checker(Friendly):
    """`find(name)` returns the top-level declaration a file sees under `name`, or None."""
    def __init__(self, find, library, raw=False, trusted=False, safe=False):
        self.find, self.library = find, library
        self.trusted = raw or trusted    # part of std: its functions keep no array that they are given
        self.safe = safe and not self.trusted
        self.raw = raw  # in the library a ptr given as str already has a length in front
        self.errors, self.deps, self.scopes, self.non_ascii = [], {}, [{}], False
        self.fn = Node('fn', AilError('', ''), name='', ret='void', out_args=-1)
        self.item, self.lists = None, {}
        self.id, self.known, self.gone, self.outside, self.root, self.style = '', {}, {}, {}, None, ''
        self.nested, self.slots, self.made, self.hidden_count, self.results = [], [], {}, 0, []

    def fail(self, error_id, message, at, hint=''):
        raise AilError(error_id, message, at.line, at.col, hint)

    def guard(self, action, *args):
        try:
            return action(*args)
        except AilError as e:
            self.errors.append(e)

    def lookup(self, name, at=None):
        d = self.find(name)
        self.deps[name] = d and d.signature
        if at and d and d.kind == 'conflict':
            self.fail('E009', f"'{name}' is defined in {d.both}", at, "rename one of them, or define it in this file")
        return d

    def is_builtin(self, name):
        return name in BUILTINS and not self.lookup(name)

    # --- declarations ---
    def check_type(self, type_, at):
        if type_.rstrip('[]')[-1:] == ';':
            type_ = type_.rstrip('[]')
            params, ret = fn_parts(type_)
            for t in params + [ret]:
                self.check_type(t, at)
            return
        base = type_.rstrip('[]')
        if base[-1:] == '>':
            d = self.generic(base, at)
            if d.kind != 'struct':
                self.fail('E002', f"'{d.name}' is not a type", at)
        elif base not in PLAIN + ('ptr', 'str', 'void'):
            d = self.lookup(base, at)
            if not d:
                self.wanted(base)
            if not d or d.kind != 'struct':
                self.fail('E002', f"Unknown type '{base}'", at,
                          habits.owner(base) or habits.TYPES.get(base) or self.suggest(base, [*PLAIN, 'ptr', 'str']) or "types: i32, i64, f64, f32, bool, str, ptr, a struct, T[], fn(T) T")
            if d.generics:
                self.fail('E002', f"{base} needs its types", at, f"for example {base}<{', '.join(t for _, t in d.generics)}>")
        elif base == 'void' and type_ != 'void':
            self.fail('E002', "An array of void is not possible", at)

    def unsafe(self, what, at):
        """In safe programs a ptr is only a handle, such as that of a window: kept, compared and given back to its module."""
        self.fail('E021', f"{what} is not allowed with --safe", at, "use str, T[] and structs, which are always checked")

    def generic(self, name, at):
        """The declaration of 'Map<str,i32>' or 'first<i32>'."""
        base, args = type_args(name)
        d = self.lookup(base, at)
        if not d:
            self.wanted(base)
        if not d or not d.generics:
            self.fail('E002', f"'{base}' takes no types" if d else f"Unknown type '{base}'", at,
                      not d and (habits.owner(base) or habits.TYPES.get(base)) or '')
        if len(args) != len(d.generics):
            self.fail('E008', f"{base} takes {len(d.generics)} types, got {len(args)}", at, f"{base}<{', '.join(g for g, _ in d.generics)}>")
        for a in args:
            self.check_type(a, at)
        if len(name) > 120:
            self.fail('E014', f"The types of '{base}' grow without end", at)
        return self.lookup(name)

    def infer(self, e, d, types, result, want):
        """Choose the types for a call of a generic function or struct. Return its declaration and the checked arguments."""
        names = [g for g, _ in d.generics]
        strong, weak, hint, args = {}, {}, {}, [None] * len(e.args)
        if want:
            match(result, want, names, hint, hint)
        for i in sorted(range(len(args)), key=lambda i: 2 if self.is_nameless(e.args[i]) else e.args[i].kind == 'array'):  # a [..] adapts to the others
            known = {**hint, **weak, **strong}
            if types[i][-1:] == ';' and self.is_nameless(e.args[i]):        # its parameters follow from the others, and its result is learned
                params, back = fn_parts(types[i])
                open_ = any(w in names and w not in known for w in WORD.findall(back))
                wish = f"fn({','.join(self.filled(p, names, known) for p in params)}){'?' if open_ else substitute(back, known)};"
                args[i] = self.expr(e.args[i], wish)
                match(types[i], args[i].type, names, strong, weak)
                continue
            if e.args[i].kind == 'array' and types[i][:-2] in names and types[i][:-2] not in strong:
                args[i] = self.expr_array(e.args[i], None, known.get(types[i][:-2]))
                match(types[i], args[i].type, names, strong, weak)
                continue
            wish = substitute(types[i], known) if all(w in known for w in WORD.findall(types[i]) if w in names) else None
            args[i] = self.expr(e.args[i], wish)
            match(types[i], args[i].type, names, strong, weak)
        for i, a in enumerate(args):          # filter(xs, ..) with xs = [] so far: the others may say what is in it
            for j, b in enumerate(args):
                if i != j and types[i] in names and types[j] == types[i] + '[]' and not self.becomes(a.type, b.type[:-2]):
                    self.improve(b, a.type + '[]')
                elif i != j and types[i] == types[j] and types[i][-2:] == '[]' and types[i][:-2] in names and a.type != b.type:
                    self.improve(b, a.type)
        chosen = {**dict(d.generics), **hint, **weak, **strong}
        own = '$' if e.__dict__.get('name', '')[:1] == '$' else ''                    # see of_std
        return self.generic(f"{own}{d.name}<{','.join(chosen[g] for g in names)}>", e), args

    def filled(self, type_, names, known):
        return WORD.sub(lambda m: known.get(m.group(), 'i32') if m.group() in names else m.group(), type_)

    def is_nameless(self, e):
        """A function without a name, one inside of this function, or a name that needs to know for which types it is wanted."""
        if e.kind != 'var':
            return e.kind == 'lambda'
        sym = self.known_symbol(e.name)
        if sym:
            return sym.local is not None
        d = self.lookup(e.name)
        return bool(d.kind == 'extern' or d.kind == 'fn' and (d.generics or d.loose)) if d else e.name in BUILTINS or e.name in habits.CALL_NAMES

    def check_const(self, c):
        """Return the constant's folded value node."""
        value = self.expr(c.value)
        if value.kind not in ('num', 'bool', 'str'):
            self.fail('E011', f"Constant '{c.name}' needs a value known at compile time", c, "use global, or let inside a function")
        return value

    def check_global(self, g):
        """Return (type, array, constant initial values). The values are None if they have to be calculated when the program starts."""
        type_, value = g.type, g.value
        late = value is not None and not isinstance(type_, tuple) and (type_ or '')[-2:] == '[]'     # a list that can grow
        if value is not None and value.kind == 'array' and not type_:
            late = not value.items or not all(constant(i) for i in value.items)
        if not late and (isinstance(type_, tuple) or (value is not None and value.kind == 'array')):
            items = [self.expr(i) for i in value.items] if value is not None and value.kind == 'array' else []
            if value is not None and value.kind != 'array':
                self.fail('E011', "A sized array starts zeroed and takes only a [..] value", g)
            item = type_[0] if isinstance(type_, tuple) else type_[:-2] if type_ else widest([i.type for i in items])
            size = self.array_size(type_[1]) if isinstance(type_, tuple) else len(items)
            items = [self.need(i, item, "array item") for i in items]
            if any(i.kind not in ('num', 'bool') for i in items):
                self.fail('E011', "A global array of a fixed size can start only with number constants", g,
                          f"for a list that grows: global {g.name} {item}[] = [...]")
            if not 0 < size or size < len(items):
                self.fail('E004', f"{len(items)} items do not fit an array of {size}", g)
            if item == 'bytes':
                if self.safe:
                    self.unsafe("bytes", g)
                return 'ptr', (1, size), items
            self.check_type(item, g)
            return item + '[]', (size_of(item), size), items
        value = self.expr(clone(value), type_) if value is not None else None
        if value and not type_:
            self.typed(value, g)
        type_ = type_ or value.type
        self.check_type(type_, g)
        type_ = 'f64' if type_ == 'f32' else type_
        if value is not None:
            value = self.need(value, type_, f"'{g.name}'")
            if value.kind not in ('num', 'bool'):
                return type_, None, None
        return type_, None, [value] if value is not None else []

    def check_function(self, f, again=None):
        """Check a function; return its tree. `again()` gives the tree once more, for another turn with a better type for a variable."""
        self.again = again
        for turn in range(200):
            try:
                self.check_once(f)
                return f
            except Better as b:
                if b.owner is not self or not again:
                    raise
                self.known[b.key] = b.type, b.vague
                if not self.root:
                    self.nested, self.slots, self.made = [], [], {}
                f = again()
                self.errors.clear()
        self.fail('E014', f"The types of the variables in '{f.name}' cannot be found out", f, "write them: let x i32 = 0")

    def check_once(self, f):
        self.fn, self.loops, self.counting, self.gone, self.results = f, 0, [], {}, []
        if f.name == 'main' and f.ret == 'void':
            f.ret = 'i32'  # the exit code; 0 unless returned
        f.out_args = -1  # most arguments passed by any call here; -1 = calls nothing
        around = {n: x for n, x in self.outside.items() if x.local or x.place}
        self.scopes, f.symbols, self.shared, self.fixed = [around, {}], [], set(), []
        shared_names(f.body, self.shared, set())
        self.mine = set()
        if not self.trusted:
            self.style = f.__dict__.get('style') or (self.root.style if self.root else '')
        shared, outer = getattr(self.find, 'promoted', ()), getattr(self.find, 'main_names', ())
        if f.name != 'main' and (shared or outer and self.style == 'js'):        # as in Python, a function that begins with giving such a name a value has its own
            found = {}
            names_in(f.body, found, [])
            own = {n for n, how in found.items() if how == 'write'}
            if self.style == 'js':                                               # there only `let` makes a variable of its own
                own &= declared(f.body)
                for n in found:
                    if n in outer and n not in own and n not in [p[0] for p in f.params] and n not in self.outside:
                        self.share(n)
            self.mine = own.intersection(shared)
        if f.ret != '?':
            self.guard(self.check_type, f.ret, f)
        for name, type_, at in f.params:
            type_ == 'null' or self.guard(self.check_type, type_, at)
            if name in self.scopes[-1]:
                self.errors.append(AilError('E009', f"Parameter '{name}' is repeated", at.line, at.col))
            sym = self.scopes[-1][name] = Symbol(name, 'f64' if type_ == 'f32' else type_)
            sym.narrow = type_ == 'f32'
            outer = self.outside.get(name) or self.lists.get(name)
            if outer and not outer.local:
                sym.vague, sym.owner, sym.key = outer.vague, outer.owner, outer.key
            source = self.item and not self.root and self.item.__dict__.get('sources', {}).get(name)
            if source:                         # walk(node, found) with found = [] outside: what is pushed here says what it holds
                sym.vague, sym.key = source[2], ('arg', self.item, name)
            f.symbols.append(sym)
        first = []
        for key, (type_, open_) in self.known.items():
            if key[0] == 'hoist':              # first assigned in a block, but read after it
                sym = self.scopes[-1][key[1]] = Symbol(key[1], type_)
                sym.vague, sym.owner, sym.key = open_, self, key
                first.append(Node('let', f, sym=sym, value=Node('num', f, value=0.0 if type_ == 'f64' else 0, type=type_), items=None))
        f.body = first + self.block(f.body, new_scope=False)
        if f.ret not in ('void', '?') and f.name != 'main' and not terminates(f.body):
            self.errors.append(AilError('E013', f"Function '{f.name}' can finish without returning {f.ret}", f.line, f.col,
                                        "add 'ret value' before its 'end'"))
        for s in self.fixed:
            if s.sym.leaks:
                item, count = s.sym.array
                count, size = Node('num', s, value=count, type='i32'), Node('num', s, value=item, type='i32')
                s.value = Node('new', s, memory=self.make_call('__fixed_array', [count, size], s), type=s.sym.type,
                               parts=[(i * item, v) for i, v in enumerate(s.items or [])])
                s.items = s.sym.array = None

    def leak(self, value):
        """A stack array gets a second name, which may live longer: note that it has to be on the heap."""
        if value.kind == 'var' and value.sym.array and not value.sym.place and value.type != 'ptr' and not self.trusted:
            value.sym.leaks = True

    # --- statements ---
    def block(self, body, new_scope=True):
        if new_scope:
            self.scopes.append({})
        out = []
        for s in body:
            result = self.guard(getattr(self, 'stmt_' + s.kind), s)
            if isinstance(result, list):
                out += result
                if s.__dict__.get('nothing') and terminates(result):          # after `if x == null: ret 0`, x being null
                    break
            else:
                out.append(result or s)
        scope = self.scopes[-1]
        self.gone.update(scope)
        for sym in scope.values():
            if sym.local and not sym.local.made and not sym.local.tree.loose and not self.errors:
                self.make_local(sym.local, [p[1] for p in sym.local.tree.params])       # nobody calls it, but its mistakes are shown
            if sym.guessed and not self.errors:
                others = [n for level in self.scopes for n, v in level.items() if v is not sym]
                if not (self.trusted and not sym.does) and not difflib.get_close_matches(sym.name, others, 1, 0.76):
                    continue                           # it is no slip of the pen
                self.errors.append(AilError('E019', f"'{sym.name}' is assigned but never read", sym.guessed.line, sym.guessed.col,
                                            self.suggest(sym.name, others) or "use it, remove it, or declare it with let"))
        if new_scope:
            self.scopes.pop()
        return out

    def declare(self, name, type_, at, array=None):
        if any(name in scope for scope in self.scopes):
            self.fail('E009', f"Variable '{name}' already exists", at, f"to change it write {name} = ...")
        d = self.lookup(name)
        if d and d.kind in ('const', 'global'):
            self.fail('E009', f"'{name}' is already a {d.kind}", at, "choose another name")
        sym = self.scopes[-1][name] = Symbol(name, type_, array)
        if self.fn.name == 'main':
            self.fn.__dict__.setdefault('own', {}).setdefault(name, sym)        # functions may need them, too
        return sym

    def hidden(self, value, at):
        """A `let` of a nameless variable, and an expression reading it."""
        sym = Symbol('', value.type)
        return Node('let', at, sym=sym, value=value, items=None), Node('var', at, name='', sym=sym, type=value.type)

    def stmt_let(self, s):
        type_, s.items, value = s.type, None, s.value
        if value is not None and value.kind == 'typed' and type_ is None:
            type_, value = value.type, value.value
        if value is None and type_ is None:                                        # let x; its type follows from what it is given
            value = Node('var', s, name='null')
            s.bare = True
        if value is not None and value.kind == 'array' and any(i.kind == 'spread' for i in value.items):
            value = self.spread_out(value)
        if type_ is None and value is not None and value.kind == 'lambda':          # double = x => x * 2
            value.tree.name = s.name                                                 # it may call itself
            return self.stmt_local(Node('local', s, name=s.name, tree=value.tree))
        if value is not None and type_ is None and ('hoist', s.name) in self.known and self.style and any(s.name in scope for scope in self.scopes):            # var y = 2 in a block, and y read after it
            node = Node('assign', s, target=Node('var', s, name=s.name), value=value)
            return self.stmt_assign(node) or node
        key, guess = (s.line, s.col, s.name), None
        open_ = vague(value) if type_ is None and value is not None and self.again else None
        if (open_ or self.style and type_ is None) and key in self.known:
            guess, open_ = self.known[key]
            if s.__dict__.get('bare') and guess in NUMBERS:
                value = Node('num', s, value=0.0 if guess == 'f64' else 0) if guess != 'bool' else Node('bool', s, value=False)
        if isinstance(type_, tuple) or (type_ is None and value is not None and value.kind == 'array' and value.items and s.name not in self.shared):
            # A fixed array on the stack.
            if value is not None and value.kind != 'array':
                self.fail('E011', "A sized array starts zeroed and takes only a [..] value", s, f"let {s.name} {type_[0]}[N]")
            items = [self.expr(i, guess and guess[:-2]) for i in value.items] if value is not None else []
            item, items = (type_[0], items) if type_ else (guess[:-2], items) if guess else self.same_lists(self.common(items), items)
            size = self.array_size(type_[1]) if type_ else len(items)
            if item != 'bytes':
                self.check_type(item, s)
            items = [self.need(i, 'i32' if item == 'bytes' else item, "array item") for i in items]
            if value is not None and (not items or size < len(items)):
                self.fail('E004', f"{len(items)} items do not fit an array of {size}", s, "for an empty growable array: new i32[0]")
            if item == 'bytes' and items:
                self.fail('E011', "bytes cannot take a [..] value", s, "assign its elements")
            s.items, s.value, s.full = items or None, None, size == len(items)
            if item == 'bytes' and self.safe:
                self.unsafe("A bare address (ptr, bytes)", s)
            s.sym = self.declare(s.name, 'ptr' if item == 'bytes' else item + '[]', s, (1 if item == 'bytes' else size_of(item), size))
            if not open_ and self.style and self.again and s.type is None and item == 'i32':        # numbers there become fractions when they have to
                open_ = '?n[]'
            s.sym.vague, s.sym.owner, s.sym.key = open_, self, key
            self.fixed.append(s)
            return
        type_ = type_ or guess
        narrow = type_ == 'f32'
        if narrow:
            type_ = 'f64'
        error = None  # declare even if the value is bad, so later uses do not cascade
        try:
            if type_:
                self.check_type(type_, s)
                if type_ == 'void':
                    self.fail('E002', "A variable cannot be void", s)
            if value is None:
                if type_ not in PLAIN + ('ptr', 'str') and not type_.endswith('[]') and not self.fn.__dict__.get('generics'):
                    self.fail('E011', f"'{s.name}' needs a value", s, f"let {s.name} = new {type_}, or = null")
                value = Node('num', s, value=0.0 if type_ == 'f64' else 0, type=type_)
            elif type_:
                value = self.need(self.expr(value, type_), type_, f"'{s.name}'")
            elif open_ == '?':
                value = self.expr(value)
                type_ = value.type
            else:
                value = self.typed(self.expr(value), s)
                type_ = value.type
        except AilError as e:
            error, value = e, None
        s.sym = self.declare(s.name, type_ or 'any', s)
        s.sym.narrow = narrow
        if not open_ and self.style and self.again and s.type is None and s.sym.type in ('i32', 'i32[]') and value is not None and not is_byte(value):
            open_ = '?n' if s.sym.type == 'i32' else '?n[]' if value.kind == 'array' else None
        s.sym.vague, s.sym.owner, s.sym.key = open_, self, key
        s.value = value
        if value:
            self.leak(value)
            s.sym.letter = is_byte(value)
        if error:
            raise error

    def typed(self, value, at):
        if value.type == 'void':
            self.fail('E011', "This call returns nothing", at)
        if value.type == 'null':
            self.fail('E011', "null needs a type here", at, "let p Point = null")
        return value

    def array_size(self, node):
        size = self.expr(node)
        if size.kind != 'num' or size.type != 'i32' or not 0 < size.value <= 0x7FFFFFF:
            self.fail('E004', "Array size must be a positive constant", node, "for a size known only at run time: new i32[n]")
        return size.value

    def stmt_assign(self, s):
        t = s.target
        if t.kind == 'field' and t.name == 'length' and s.value.kind == 'num' and not s.value.value and self.style == 'js':            # xs.length = 0
            node = Node('expr', s, expr=Node('call', s, name=self.of_std('clear'), args=[t.base]))
            return self.stmt_expr(node) or node
        if t.kind == 'var' and not any(t.name in scope for scope in self.scopes):
            d = self.lookup(t.name, t)
            if not d or d.kind not in ('const', 'global') or t.name in self.mine and t.name not in self.fn.__dict__.get('takes', ()):
                if s.value.kind == 'bin' and s.value.augmented:
                    self.expr(t)  # x += 1 on an unknown name fails here
                # First assignment declares.
                node = Node('let', s, name=t.name, type=None, value=s.value)
                if self.stmt_let(node) == []:           # it holds a function
                    return []
                node.sym.guessed, node.sym.does = t, s.value.kind in ('call', 'ready')
                return node
        v = s.value
        if v.kind == 'call' and v.name == 'append' and len(v.args) > 1 and same_place(t, v.args[0]) and not self.trusted and 'target' not in v.__dict__:      # xs = append(xs, x) of Go
            return [x for a in v.args[1:] for x in self.lower_push(Node('call', s, name='push', args=[clone(t), a]))]
        if t.kind == 'field' and not self.trusted and self.is_map(t.base) and t.name not in self.fields(self.expr(clone(t.base)).type):      # m.x = 1 of JavaScript
            t = Node('index', t, base=t.base, index=Node('str', t, value=t.name))
            s.target = t
        if t.kind == 'index' and t.base.kind == 'index' and not self.trusted and self.is_map(t.base.base) and self.is_map(t.base):       # m[a][b] = c, where m has no a yet
            inner = self.inner_map(t.base)
            t = s.target = Node('index', t, base=inner, index=t.index)
            if v.kind == 'bin' and v.augmented:
                let, m = self.hidden(self.expr(inner), s)
                t = s.target = Node('index', t, base=ready(m), index=t.index)
                s.value = Node('bin', v, op=v.op, left=t, right=v.right, augmented=False)
                return [let, *self.assigned_one(Node('assign', s, target=t, value=clone(s.value)))]
        if t.kind != 'var' and s.value.kind == 'bin' and s.value.augmented and has_call(t):
            self.fail('E014', "The target would be evaluated twice", s, "store the call's result in a variable first")
        if t.kind == 'index' and self.is_map(t.base):                                  # m[key] = value
            node = Node('expr', s, expr=Node('call', s, name='map_set', args=[t.base, t.index, s.value]))
            return self.stmt_expr(node) or node
        target = self.expr(t, reading=False)
        if target.kind not in ('var', 'index', 'field'):
            self.fail('E010', f"'{t.name}' is a constant", s, "use global or let for values that change")
        if target.kind == 'var' and target.sym.array:
            self.fail('E011', f"Cannot replace the whole array '{target.name}'", s, f"assign elements: {target.name}[i] = ...")
        if self.safe and target.kind == 'field':
            self.own(target.base.type, target, target.name)
        s.target = target
        value = self.expr(s.value, target.type)
        self.adapt(target, value)
        s.value = self.keep(self.need(value, target.type, f"'{target.name}'"))

    def assigned_one(self, s):
        result = self.stmt_assign(s)
        return result if isinstance(result, list) else [result or s]

    def inner_map(self, e):
        """The map in m[key]; an empty one is put there if there is none."""
        return Node('call', e, name='map_setdefault', args=[e.base, e.index, Node('map', e, keys=[], values=[])])

    def is_map(self, e):
        if e.kind == 'var':
            sym = self.known_symbol(e.name)
            d = None if sym else self.lookup(e.name)
            type_ = sym.type if sym else d.sym.type if d and d.kind == 'global' and hasattr(d, 'sym') else ''
        else:
            type_ = self.expr(clone(e)).type
        return bool(type_) and 'keys' in self.fields(type_)

    def common(self, items):
        """The type of a list with these items; 'a' beside "bc" is a text."""
        return widest([i.type for i in items if not type_is_letter(i)] or ['i32']) if any(i.type == 'str' for i in items) else widest([i.type for i in items])

    def keep(self, value):
        """Reject a stack array where it would outlive its block."""
        if value.kind == 'var' and value.sym.array and not value.sym.place and not value.__dict__.get('explicit'):
            self.fail('E018', f"Array '{value.name}' disappears when its block ends", value,
                      f"create it on the heap: let {value.name} {value.type if value.type != 'ptr' else ''} = "
                      f"{'new bytes[n]' if value.type == 'ptr' else '[...] or new ' + value.type[:-1] + 'n]'}".replace('  ', ' '))
        return value

    def stmt_if(self, s):
        cond = self.guard(self.condition, s.cond)
        if cond and cond.__dict__.get('nothing'):                            # decided by a parameter that is null here: the other part has no types
            s.nothing = True
            return self.block(s.then if cond.value else s.other)
        s.then, s.other = self.block(s.then), self.block(s.other)
        s.cond = cond or Node('num', s, value=0, type='i32')

    def stmt_while(self, s):
        cond = self.guard(self.condition, s.cond)
        self.loops += 1
        s.body = self.block(s.body)
        self.loops -= 1
        s.cond = cond or Node('num', s, value=1, type='i32')

    def stmt_for(self, s):
        """Every loop counts; what the names of the others stand for is found at the start of each turn."""
        before, index = [], Node('var', s, name='', sym=Symbol('', 'i32'), type='i32')
        step = first = None
        names = [s.name, s.second, *s.__dict__.get('more', ())]
        if s.start.kind == 'places':                                         # for (const i in xs)
            type_ = self.expr(clone(s.start.value)).type
            s.start = Node('call', s, name='range', args=[Node('call', s, name='len', args=[s.start.value])]) if type_[-2:] == '[]' or type_ == 'str' else s.start.value
        if s.start.kind == 'tuple':                                          # for d in (-1, 0, 1)
            s.start = Node('array', s, items=s.start.items)
        if s.start.kind == 'call' and s.start.name == 'entries' and 'target' in s.start.__dict__ and len(s.start.args) < 2 and s.start.target.kind == 'field':
            s.start = s.start.args[0] if s.start.args else s.start.target.base          # Object.entries(m), m.entries()
        if s.stop is None and s.start.kind == 'call' and not self.lookup(s.start.name):
            args = s.start.args
            if 'target' in s.start.__dict__:
                if s.start.name == 'items' and not args and s.start.target.kind == 'field':        # for k, v in m.items()
                    s.start = s.start.target.base
            elif s.start.name == 'enumerate' and 1 <= len(args) <= 2:
                s.start = args[0]
                if len(args) == 2:                                            # enumerate(xs, 1)
                    first = args[1].value if args[1].kind == 'named' else args[1]
                if s.start.kind == 'call' and s.start.name == 'zip' and len(names) > 2:
                    return self.loop_together(s, s.start.args, names[1:], names[0], first)
            elif s.start.name == 'range' and 1 <= len(args) <= 3:
                s.start, s.stop, step = (args[0], None, None) if len(args) == 1 else (args + [None])[:3]
            elif s.start.name == 'reversed' and len(args) == 1 and args[0].kind == 'call' and args[0].name == 'range' and len(args[0].args) < 3:
                low, high = args[0].args if len(args[0].args) == 2 else (Node('num', s, value=0), args[0].args[0])
                one = lambda x: Node('bin', s, op='-', left=x, right=Node('num', s, value=1), augmented=False)
                s.start, s.stop, step = one(high), one(low), Node('num', s, value=-1)
        if s.stop is None and s.start.kind == 'call' and s.start.name == 'zip' and 'target' not in s.start.__dict__ and len(s.start.args) == len([n for n in names if n]) \
                and s.start.args[0].kind != 'spread':
            return self.loop_together(s, s.start.args, names, None, None)
        start = self.guard(self.expr, s.start)
        if start and s.stop is None and (start.type == 'str' and self.style or ASIDE.match(start.type) and len({t for _, t, _ in self.fields(start.type).values()}) == 1):
            start = self.guard(self.expr, self.listed(Node('ready', s, node=start) if start.type != 'str' else s.start) if start.type != 'str' else
                               Node('call', s, name='letters', args=[ready(start)]))
        values = [(s.name, index)]  # each name of the loop, and its value
        if step:
            step = self.guard(self.expr, step)
            if step and is_number(step) and step.value == 0:
                self.errors.append(AilError('E011', "The step of a range cannot be 0", step.line, step.col))
            elif step and start and (not is_number(step) or step.type != 'i32'):       # known only when it runs
                let, by = self.hidden(self.need(step, 'i32', "range step"), s)
                let2, first_ = self.hidden(self.need(start, 'i32', "range start"), s)
                before = [let, let2]
                last = self.guard(lambda: self.need(self.expr(s.stop), 'i32', "range end"))
                stop = last and self.make_call('__steps', [first_, last, by], s)
                times = Node('bin', s, op='*', left=ready(index), right=ready(by), augmented=False)
                values = [(s.name, self.expr(Node('bin', s, op='+', left=ready(first_), right=times, augmented=False)))]
            elif step and start:
                let, first = self.hidden(self.need(start, 'i32', "range start"), s)
                before, first, n = [let], ready(first), step.value
                number = lambda value: Node('num', s, value=value)
                binary = lambda op, a, b: Node('bin', s, op=op, left=a, right=b, augmented=False, whole=True)
                way = binary('-', s.stop, first) if n > 0 else binary('-', first, s.stop)
                stop = self.guard(self.expr, binary('/', binary('+', way, number(abs(n) - 1)), number(abs(n))))
                values = [(s.name, self.expr(binary('+', first, binary('*', ready(index), number(n)))))]
            start = Node('num', s, value=0, type='i32')
        elif s.stop is not None:
            start = start and self.guard(self.need, start, 'i32', "range start")
            stop = self.guard(lambda: self.need(self.expr(s.stop), 'i32', "range end"))
        elif start and (start.type.endswith('[]') or start.type in ('str', 'ptr')):
            if self.safe and start.type == 'ptr':
                self.unsafe("Reading from an address", s)
            let, items = self.hidden(self.fresh(start), s)
            before = [let]
            known = start.kind == 'str' or start.kind == 'var' and start.sym.array
            stop = self.call_len(Node('call', s, name='len', args=[start if known else items]), checked=True)
            element = Node('index', s, base=items, index=index, type=start.type[:-2] if start.type.endswith('[]') else 'i32',
                           size=size_of(start.type[:-2]) if start.type.endswith('[]') else 1, checked=False)
            values = [(s.name, self.widen(element))]
            if s.second and ASIDE.match(element.type) and not self.trusted and s.name[0] != '%':                 # for a, b in pairs; for i, a, b in enumerate(pairs)
                parts, given = [ready(Node('field', s, base=ready(element), name=n)).node for n in self.fields(element.type)], [n for n in names if n]
                counted = len(given) == len(parts) + 1
                if len(given) - counted != len(parts):
                    self.fail('E003', f"Each element has {len(parts)} values, and the loop {len(given)} names", s)
                values = [(given[0], index)] * counted + [(n, self.expr(p)) for n, p in zip(given[counted:], parts)]
            elif s.second:
                values = [(s.name, index), (s.second, values[0][1])]
                if first:
                    values[0] = s.name, self.expr(Node('bin', s, op='+', left=ready(index), right=first, augmented=False))
            start = Node('num', s, value=0, type='i32')
        elif start and self.fields(start.type).keys() >= {'keys', 'values'}:  # a map
            let, items = self.hidden(start, s)
            before, parts = [let], [Node('field', s, name=name, base=ready(items)) for name in ('keys', 'values')]
            stop = self.expr(Node('call', s, name='len', args=[parts[0]]))
            values = [(name, self.expr(Node('index', s, base=part, index=ready(index)))) for name, part in zip((s.name, s.second), parts) if name]
            start = Node('num', s, value=0, type='i32')
        elif start and start.type == 'any':                       # only to find out a type: what the loop goes through is not known yet
            values = [(n, Node('num', s, value=0, type='any')) for n in names if n]
            start, stop = Node('num', s, value=0, type='i32'), Node('num', s, value=0, type='i32')
        else:
            stop = start and self.guard(self.need, start, 'i32', "loop range")
            start = Node('num', s, value=0, type='i32')
        if s.second and len(values) < 2 and start and stop:
            self.errors.append(AilError('E003', "This loop gives only one value", s.line, s.col, "for i, x in xs works on arrays, texts and maps"))
        self.scopes.append({})
        first = []
        for name, value in values:
            known = next((scope[name] for scope in reversed(self.scopes) if name in scope), None)
            if known and (name == '_' or known in self.counting or self.style and known.type != value.type and 'any' not in (known.type, value.type)):  # a loop in a loop with the same name: each one counts for itself
                sym = self.scopes[-1][name] = Symbol(name, value.type)
                if value is index:
                    index.sym = sym
                else:
                    first.append(Node('let', s, sym=sym, value=value, items=None))
                continue
            if known and known.type == value.type and not known.array:  # it is given each value in turn, and keeps the last one
                known.guessed = None
                first.append(Node('assign', s, target=Node('var', s, name=name, sym=known, type=known.type), value=value))
                continue
            if known:
                self.errors.append(AilError('E009', f"'{name}' is already a variable of type {show(known.type)}, not {show(value.type)}", s.line, s.col,
                                            "use another name in this loop"))
            sym = not known and self.guard(self.declare, name, value.type, s) or Symbol(name, value.type)
            if value is index:
                index.sym = sym
            else:
                sym.letter = is_byte(value)
                first.append(Node('let', s, sym=sym, value=value, items=None))
        self.loops += 1
        self.counting.append(index.sym)
        s.body = first + self.block(s.body)
        self.counting.pop()
        self.loops -= 1
        self.gone.update({n: v for n, v in self.scopes.pop().items() if not self.trusted and n[0] != '%'})        # it may be read after the loop
        s.start, s.stop, s.sym = start, stop, index.sym
        return before + [s]

    def loop_together(self, s, lists, names, counter, first):
        """for a, b in zip(xs, ys)"""
        out, parts, count = [], [], None
        for x in lists:
            x = self.expr(x)
            if x.type[-2:] != '[]' and x.type != 'str':
                self.fail('E011', f"zip needs arrays, got {show(x.type)}", x)
            let, x = self.hidden(self.fresh(x), s)
            out.append(let)
            size = Node('call', s, name='len', args=[ready(x)])
            count = Node('call', s, name='min', args=[count, size]) if count else size
            parts.append(x)
        at = Node('var', s, name='%i')
        give = [Node('let', s, name=n, type=None, value=Node('index', s, base=ready(x), index=at)) for n, x in zip(names, parts)]
        if counter:
            give.insert(0, Node('let', s, name=counter, type=None, value=Node('bin', s, op='+', left=at, right=first, augmented=False) if first else at))
        return out + self.stmt_for(Node('for', s, name='%i', second=None, more=[], start=Node('num', s, value=0), stop=count, body=give + s.body))

    def fields(self, type_):
        """The fields of a struct type by name, else nothing."""
        d = self.lookup(type_) if is_ref(type_) and type_[-1:] not in '];' and type_ not in ('ptr', 'str', 'null') else None
        return {f[0]: f for f in d.layout} if d and d.kind == 'struct' else {}

    def stmt_break(self, s):
        if not self.loops:
            self.fail('E014', f"'{s.kind}' outside a loop", s)

    stmt_continue = stmt_break

    def only_done(self, value):
        """x => print(x), return console.log(x): something that is done, not a value"""
        try:
            return self.expr(value).type == 'void'
        except AilError as e:
            if e.error_id == 'E011' and 'returns nothing' in str(e):
                return True
            raise

    def stmt_ret(self, s):
        want = self.fn.ret
        if want in ('?', 'void') and s.value is not None and s.value.kind in ('call', 'pick', 'bin') and not self.trusted:
            if self.only_done(clone(s.value)):
                return self.stmt_group(Node('group', s, body=[Node('expr', s, expr=s.value), Node('ret', s, value=None)]))
        if want == '?':                              # only to find out what the function gives
            if s.value is not None:
                open_ = vague(s.value)
                s.value = self.expr(s.value)
                if s.value.kind == 'var' and s.value.sym.vague:                      # what was pushed to it may have had no type yet
                    open_ = s.value.sym.vague
                self.results.append((s.value.type, open_))
            return
        if want == 'void':
            if s.value is not None:
                value = self.expr(s.value)
                self.fail('E013', f"Function '{self.fn.name}' returns nothing", s,
                          f"declare its type: fn {self.fn.name}(...) {value.type}")
        elif s.value is None:
            if self.fn.name != 'main':
                self.fail('E013', f"'ret' needs a {want} value", s)
            s.value = Node('num', s, value=0, type='i32')
        else:
            s.value = self.keep(self.need(self.expr(s.value, want), want, "return value"))

    def stmt_assert(self, s):
        """In a test, a false condition ends the test and reports both sides of a comparison; elsewhere it ends the program."""
        c = s.cond
        if 'is_test' not in self.fn.__dict__:
            s.cond = self.condition(c)
            return None
        text = lambda value: Node('str', s, value=value, raw=False)
        head, args, body = f'{s.line - self.fn.line}', [], []
        if c.kind == 'bin' and c.op in COMPARE:
            types = [self.expr(copy.deepcopy(x)).type for x in (c.left, c.right)]
            if all(t in SHOWN for t in types):
                sides = [Node('var', x, name=n) for x, n in ((c.left, '%left'), (c.right, '%right'))]
                body = [Node('let', x, name=v.name, type=None, value=x) for x, v in zip((c.left, c.right), sides)]
                head += f":{c.op}:{'s' if types[0] == 'str' else ''}"
                args = [sides[0], text('\3'), sides[1]]
                c = Node('bin', c, op=c.op, left=sides[0], right=sides[1], augmented=False)
        report = Node('report', s, args=[text(f'\5{head}\2'), *args, text('\4')])
        body.append(Node('if', s, cond=Node('un', c, op='not', operand=c), then=[report, Node('expr', s, expr=Node('call', s, name='test_fail', args=[])), Node('ret', s, value=None)], other=[]))
        return self.block(body)

    def stmt_report(self, s):
        return self.lower_print(Node('call', s, name='write', args=s.args))

    def stmt_group(self, s):
        out = []
        for part in s.body:
            result = self.guard(getattr(self, 'stmt_' + part.kind), part)
            out += result if isinstance(result, list) else [result or part]
        return out

    def stmt_delete(self, s):
        """del m[key], del xs[2], del xs[1:3]"""
        t = s.target
        base = t.args[0] if t.kind == 'part' else t.base
        x = self.expr(clone(base))
        if t.kind == 'part':
            start = t.args[1] or Node('num', s, value=0)
            size = Node('bin', s, op='-', left=t.args[2] or Node('call', s, name='len', args=[clone(base)]), right=clone(start), augmented=False)
            call = Node('call', s, name='splice', args=[base, start, size])
        else:
            last = t.index.kind == 'num' and t.index.value == -1
            call = Node('call', s, name='map_remove' if 'keys' in self.fields(x.type) else 'pop' if last else 'remove', args=[base] if last else [base, t.index])
        s = Node('expr', s, expr=call)
        return self.stmt_expr(s) or [s]

    def stmt_expr(self, s):
        loop = self.for_each(s.expr)
        if loop:
            return self.stmt_for(loop)
        e = s.expr = self.alias(self.method(self.alias(s.expr)))
        if e.kind == 'pick':                                     # a() if x else b()
            node = Node('if', s, cond=e.cond, then=[Node('expr', s, expr=e.left)], other=[Node('expr', s, expr=e.right)])
            return self.stmt_if(node) or node
        if e.kind == 'bin' and e.op in ('and', 'or') and not self.trusted:                                   # ready && go()
            node = Node('if', s, cond=e.left if e.op == 'and' else Node('un', e, op='not', operand=e.left), then=[Node('expr', s, expr=e.right)], other=[])
            return self.stmt_if(node) or node
        if e.kind == 'has' and e.item.kind == 'str':
            self.fail('E014', "This expression's value is not used", s, "assign it, print it, or remove it")
        if e.kind == 'call' and e.name == 'assert' and 'target' not in e.__dict__ and not self.lookup('assert') \
                and (len(e.args) == 1 or len(e.args) == 2 and e.args[1].kind == 'str'):
            node = Node('assert', e, cond=e.args[0])
            return self.stmt_assert(node) or node
        if e.kind == 'call' and 'target' not in e.__dict__ and self.is_builtin(e.name):
            if e.name in ('print', 'write'):
                return self.lower_print(e)
            if e.name == 'push':
                return self.lower_push(e)
            if e.name == 'free' and len(e.args) == 1 and not self.trusted:
                x = self.expr(e.args[0])
                if x.type != 'ptr' and is_ref(x.type) and x.kind in ('var', 'field', 'index') and not (x.kind == 'var' and x.sym.array):
                    # Another name may still use it, so only this one lets go; the collector does the rest.
                    return Node('assign', s, target=x, value=Node('num', e, value=0, type=x.type))
        s.expr = self.expr(e)
        if s.expr.kind == 'widen':
            s.expr = s.expr.operand
        if s.expr.kind not in ('call', 'store', 'put') and not (e.kind == 'call' and e.name == 'pop'):
            self.fail('E014', "This expression's value is not used", s, "assign it, print it, or remove it")

    def lower_print(self, e):
        """print(a, "b", 3) -> one call per piece; neighbouring literals merge."""
        pieces = []

        def literal(text):
            if pieces and isinstance(pieces[-1], str):
                pieces[-1] += text
            else:
                pieces.append(text)

        between, last = ' ', '\n'
        short = self.style == 'js'                               # there 5.0 is shown as 5
        if any(a.kind == 'named' for a in e.args):               # print(x, end="", sep=", ")
            for a in e.args:
                if a.kind != 'named':
                    continue
                if a.name not in ('end', 'sep', 'flush', 'file') or a.value.kind not in ('str', 'num', 'bool', 'var'):
                    self.fail('E003', f"'{a.name}' is not for {e.name}", a, "print(a, b, end=\"\", sep=\", \")")
                text = chr(a.value.value) if type_is_letter(a.value) else a.value.__dict__.get('value')
                if a.name == 'end' and isinstance(text, str):
                    last = text
                elif a.name == 'sep' and isinstance(text, str):
                    between = text
            e.args = [a for a in e.args if a.kind != 'named']

        def add(arg):
            if arg.kind == 'spread':                             # print(*xs)
                xs = self.listed(arg.value)
                if self.expr(clone(xs)).type != 'str[]':
                    xs = Node('call', arg, name='transform', args=[xs, Node('var', arg, name='str')])
                arg = Node('call', arg, name='join', args=[xs, Node('str', arg, value=between)])
            if arg.kind == 'text':
                for part in arg.parts:
                    literal(part) if isinstance(part, str) else add(part)
                return
            arg = self.expr(arg)
            if is_byte(arg) and self.style:                        # a letter there; s[0] + 1 is a number
                pieces.append(Node('expr', e, expr=self.make_call('putc', [arg], e)))
                return
            if arg.kind == 'str':
                literal(arg.value)
            elif type_is_letter(arg):
                literal(letter(arg.value))
            elif is_number(arg) and arg.type in PLAIN:
                literal(str(arg.value).lower())
            elif arg.type in PLAIN + ('ptr', 'str'):
                pieces.append(self.make_call('__short_float', [arg], e) if short and arg.type == 'f64' else arg)
            elif arg.type.endswith('[]'):  # [1, 2, 3]
                self.shown = getattr(self, 'shown', 0) + 1
                at, item = f'%at{self.shown}', f'%item{self.shown}'
                write = lambda x: Node('expr', e, expr=Node('call', e, name='write', args=[x]))
                comma = Node('if', e, cond=Node('var', e, name=at), then=[write(Node('str', e, value=', '))], other=[])
                literal('[')
                pieces.extend(self.stmt_for(Node('for', e, name=at, second=item, start=ready(arg), stop=None,
                                                 body=[comma, write(Node('var', e, name=item))])))
                literal(']')
            elif arg.type == 'null':
                literal('null')
            elif arg.type not in ('any', 'void') and arg.type[-1:] != ';':
                pieces.append(self.text_of(arg, e))
            elif arg.type != 'any':
                self.fail('E011', "This call returns nothing" if arg.type == 'void' else f"Cannot print a value of type {show(arg.type)}", arg, "print its fields")

        for i, arg in enumerate(e.args):
            if i and e.name == 'print':
                literal(between)
            add(arg)
        if e.name == 'print':
            literal(last)
        out = []
        for p in pieces:
            if isinstance(p, str):
                if p:
                    size = len(utf8(p))
                    args = [Node('str', e, value=p, type='str', raw=True), Node('num', e, value=size, type='i32')]
                    out.append(Node('expr', e, expr=self.make_call('__write', args, e)))
            elif p.kind in ('let', 'for', 'expr'):  # of an array
                out.append(p)
            else:
                name = {'i32': '__print_int', 'i64': '__print_long', 'bool': '__print_bool', 'f64': '__print_float',
                        'str': '__print_text'}.get(p.type, '__print_str')
                out.append(Node('expr', e, expr=self.make_call(name, [p], e)))
        return out

    def lower_push(self, e):
        """push(xs, v) -> xs = grow(xs); xs[last] = v"""
        if len(e.args) > 2 and not self.trusted:                                    # xs.push(1, 2)
            return [x for a in e.args[1:] for x in self.lower_push(Node('call', e, name='push', args=[clone(e.args[0]), a]))]
        self.arity(e, 2, "push(xs, value)")
        if e.args[0].kind == 'index' and self.is_map(e.args[0].base):               # m[key].append(x): the list goes back into the map
            let, m = self.hidden(self.expr(e.args[0].base), e)
            m.sym.vague, m.sym.owner, m.sym.key = let.value.sym.vague if let.value.kind == 'var' else None, self, let.value.kind == 'var' and let.value.sym.key
            if let.value.kind == 'var':
                m = let.value
            let2, key = self.hidden(self.typed(self.expr(e.args[0].index), e), e)
            whole = self.expr(Node('index', e, base=ready(m), index=ready(key)))
            value = self.expr(e.args[1], whole.type[:-2] if whole.type[-2:] == '[]' else None)
            if whole.type != value.type + '[]' and not (whole.type[-2:] == '[]' and self.becomes(value.type, whole.type[:-2])):
                self.improve(whole, value.type + '[]')
            let3, xs = self.hidden(whole, e)
            push = self.lower_push(Node('call', e, name='push', args=[ready(xs), ready(value)]))
            back = Node('expr', e, expr=self.expr(Node('call', e, name='map_set', args=[ready(m), ready(key), ready(xs)])))
            return [let, let2, let3] + push + [back]
        t = e.args[0]
        if t.kind == 'index' and has_call(t.index) and not has_call(t.base):                       # xs[f(i)].append(x)
            let, place = self.hidden(self.expr(t.index), e)
            return [let, *self.lower_push(Node('call', e, name='push', args=[Node('index', t, base=t.base, index=ready(place)), e.args[1]]))]
        if t.kind == 'field' and has_call(t.base):                                                 # f(x).items.append(y)
            let, base = self.hidden(self.expr(t.base), e)
            return [let, *self.lower_push(Node('call', e, name='push', args=[Node('field', t, base=ready(base), name=t.name), e.args[1]]))]
        if has_call(t):
            self.fail('E014', "The array would be evaluated twice", e, "store it in a variable first")
        xs = self.expr(t)
        if xs.type == 'any':
            return []
        if xs.type == 'null':                                     # xs = null, then push(xs, "a")
            self.improve(xs, self.expr(clone(e.args[1])).type + '[]')
        if not xs.type.endswith('[]') or xs.kind not in ('var', 'index', 'field'):
            self.fail('E011', "push needs an array variable or field", e, "xs = new i32[0], then push(xs, 5)")
        if xs.kind == 'var' and xs.sym.array:
            self.fail('E011', f"Array '{xs.name}' has a fixed size", e, f"make it growable: let {xs.name} {xs.type} = [...]" if xs.name in
                      [n for scope in self.scopes for n in scope] else f"declare global {xs.name} {xs.type} and give it {xs.name} = [...] in a function")
        item = xs.type[:-2]
        value = self.expr(e.args[1], item)
        if xs.kind == 'var':
            xs.sym.letter = is_byte(value)
        if value.type not in ('any', 'void') and not self.becomes(value.type, item) and not (item == 'str' and (type_is_letter(value) or is_byte(value))):
            self.improve(xs, value.type + '[]')
        value = self.keep(self.need(value, item, "pushed value"))
        out = []
        if value.kind not in ('num', 'bool', 'str'):  # evaluate before the array grows
            let, value = self.hidden(self.widen(value), e)
            value = self.need(value, item, "pushed value")
            out.append(let)
        size = Node('num', e, value=memory_size(item), type='i32')
        grown = self.make_call('__grow', [xs, size], e, xs.type)
        last = Node('bin', e, op='-', left=self.make_call('__array_len', [xs], e), right=Node('num', e, value=1, type='i32'), type='i32')
        element = Node('index', e, base=xs, index=last, type=item, size=size_of(item), checked=False)
        return out + [Node('assign', e, target=xs, value=grown), Node('assign', e, target=element, value=value)]

    # --- expressions ---
    def expr(self, e, want=None, reading=True):
        """Check `e`. `want` is the expected type, used by literals that can adapt."""
        if e.kind == 'var':
            return self.expr_var(e, reading, want)
        if e.kind in ADAPTING:
            e = getattr(self, 'expr_' + e.kind)(e, want)
            return self.widen(e) if reading else e
        if e.kind == 'bin' and e.op == '??':
            return self.expr(self.or_nothing(e), want, reading)
        if e.kind == 'bin' and e.op in ('or', 'and') and want != 'bool' and not self.trusted:        # name or "nobody", counts[w] || 0
            a = self.expr(e.left)
            same = a.type if e.right.kind in ('array', 'map', 'set') and is_ref(a.type) and a.type not in ('null', 'str') else None       # goods or {}
            b = self.expr(clone(e.right), same)
            want = want or same
            if a.type == 'null':                                                       # goods or {}, where no goods are ever given
                return a if e.op == 'and' else self.expr(e.right, want, reading)
            plain = [t in NUMBERS and t != 'bool' for t in (a.type, b.type)]
            if a.type == 'str' and plain[1] and not is_byte(b) and not type_is_letter(b):                    # word || n
                b = self.expr(Node('call', e, name='str', args=[ready(b)]))
                e.right = ready(b)
            if is_ref(a.type) and is_ref(b.type) and b.type != 'null' or all(plain):
                pair = lambda a, b: (a, b) if e.op == 'or' else (b, a)
                if a.kind not in ('var', 'str', 'num'):
                    type_ = widest([a.type, b.type]) if all(plain) else b.type
                    first, second = pair(Node('var', e, name='%a'), Node('var', e, name='%b'))
                    return self.call_made([('%a', a.type), ('%b', b.type)], type_, [Node('ret', e, value=Node('pick', e, cond=Node('var', e, name='%a'),
                                          left=first, right=second))], [a, b], e)
                first, second = pair(ready(a), ready(b))
                return self.expr(Node('pick', e, cond=ready(a), left=first, right=second), want)
            e.left = ready(a)
        e = getattr(self, 'expr_' + e.kind)(e)
        return self.widen(e) if reading else e

    def widen(self, e):
        """An f32 exists only in memory and in calls; every calculation uses f64."""
        return Node('widen', e, operand=e, type='f64') if e.type == 'f32' else e

    def need(self, e, type_, what):
        """Return `e` usable as `type_`, converting i32 to f64 where needed."""
        t = e.type
        if t == type_ or 'any' in (t, type_) or (t == 'bool' and type_ == 'i32'):
            return e
        if t == 'view' and is_ref(type_) and type_ != 'str':
            return Node('cast', e, operand=e.operand, type=type_)
        if type_ == 'str' and type_is_letter(e):
            return self.expr_str(Node('str', e, value=letter(e.value)))
        if type_ == 'str' and t == 'i32' and not self.trusted and is_byte(e):               # s[i] where a text is wanted
            return self.make_call('chr', [e], e)
        if type_ == 'i32' and t == 'f64' and self.style == 'js' and what in ('index', 'array size', 'place'):
            return Node('truncate', e, operand=e, type='i32')
        if type_ == 'f32':
            if e.kind == 'widen':
                return e.operand
            e = self.need(e, 'f64', what)
            return Node('num', e, value=single(e.value), type='f32') if e.kind == 'num' else Node('narrow', e, operand=e, type='f32')
        if type_ in ('f64', 'i64') and t in INTEGERS:
            if e.kind in ('num', 'bool'):
                value = int(e.value) + (1 << 32 if type(e.value) is Bits else 0)
                return Node('num', e, value=float(value) if type_ == 'f64' else value, type=type_)
            return Node('convert', e, operand=e, type=type_)
        if is_ref(type_):
            if t == 'null' or (e.kind == 'num' and t == 'i32' and e.value == 0 and type_ == 'ptr'):
                return Node('num', e, value=0, type=type_)
            if type_ == 'ptr' and self.safe:
                self.unsafe("Using a value as a bare address", e)
            if type_ == 'ptr' and is_ref(t) or self.raw and t == 'ptr':
                return self.fresh(e)
            if type_ == 'str' and t == 'ptr' and self.safe:
                self.unsafe("Reading a text from an address", e)
            if type_ == 'str' and t == 'ptr':  # C text has no length in front: copy it
                return e if self.raw else self.make_call('__text', [e], e)
            if type_[-1:] == ';' and e.kind == 'fnref' and e.__dict__.get('loose'):         # another choice of its types
                d = self.lookup(f"{e.loose}<{','.join(fn_parts(type_)[0])}>")
                if d and f"fn({','.join(d.types)}){d.ret};" == type_:
                    return Node('fnref', e, id=d.id, type=type_)
        if type_ == 'i32' and t == 'f64' and e.kind == 'call' and e.name in ('floor', 'ceil'):
            return Node('truncate', e, operand=e, type='i32')
        self.improve(e, type_)
        hint = {('i32', 'bool'): "compare it, e.g. x != 0", ('str', 'i32'): "int(s) converts, s[0] reads a byte",
                ('ptr', 'i32'): "read an element with p[0]", ('i32', 'str'): "convert with str(x)",
                ('f64', 'str'): "convert with str(x)", ('f64', 'i32'): "int(x) drops the fraction",
                ('i64', 'i32'): "int(x) keeps the low 32 bits", ('i64', 'str'): "convert with str(x)"}.get((t, type_), '')
        self.fail('E011', f"{what} must be {show(type_)}, got {show(t)}", e, hint)

    def fresh(self, e):
        """An array that grew through another variable has moved: find it before using its address."""
        if self.raw or not e.type.endswith('[]') or e.kind == 'new' or e.kind == 'var' and e.sym.array:
            return e
        return self.make_call('__fresh', [e], e, e.type)

    def condition(self, e):
        e = self.expr(e, 'bool') if e.kind == 'bin' else self.expr(e)
        if e.type == 'void':
            self.fail('E012', f"Condition has type {e.type}", e, "compare it, e.g. x != 0")
        if e.type == 'null' and e.kind == 'var':
            return Node('bool', e, value=False, type='bool', nothing=True)
        if e.type == 'f64':
            return self.expr(Node('bin', e, op='!=', left=ready(e), right=Node('num', e, value=0.0), augmented=False))
        if not self.trusted and (e.type == 'str' or e.type[-2:] == '[]' or 'keys' in self.fields(e.type)):       # an empty text or list is false
            full = Node('bin', e, op='>', left=Node('call', e, name='len', args=[ready(e)]), right=Node('num', e, value=0), augmented=False)
            if e.type[-1:] == '>' and e.kind in ('var', 'field'):                      # a map that was never given is null
                full = Node('bin', e, op='and', left=Node('bin', e, op='!=', left=ready(e), right=Node('var', e, name='null'), augmented=False), right=full, augmented=False)
            return self.expr(full)
        return e

    def expr_num(self, e):
        if isinstance(e.value, float):
            e.type = 'f64'
        else:
            e.type = 'i32' if -0x80000000 <= e.value < 0x80000000 else 'i64'
            if type(e.value) not in (Bits, Char):
                e.value = wrap(e.value, 'i64')
        return e

    def expr_bool(self, e):
        e.type = 'bool'
        return e

    def expr_str(self, e):
        e.type, e.raw = 'str', False
        self.non_ascii |= not e.value.isascii()
        return e

    def expr_array(self, e, want=None, least=None):
        """A [..] literal outside `let`: a new heap array. Its items have at least the type `least`."""
        typed = want and want.endswith('[]')
        if any(i.kind == 'spread' for i in e.items):
            return self.expr(self.spread_out(e), want)
        if not typed and len(e.items) > 1 and e.items[0].kind in ('map', 'array') and not self.trusted:
            shape = self.one_shape(e.items, e)
            if shape:
                return self.expr_array(e, shape + '[]')
        items = [self.expr(i, want[:-2] if typed else None) for i in e.items]
        item = want[:-2] if typed else widest([self.common(items)] + ([least] if least else [])) if items else least or 'i32'
        if typed and not all(self.becomes(i.type, item) or item == 'str' and type_is_letter(i) for i in items):
            other = self.common(items)
            if other != 'null' and all(self.becomes(i.type, other) for i in items):       # need() says what is wrong, or a guess gets better
                item = other
        if item == 'null':
            self.fail('E011', "A list of null needs a type", e, "let xs Node[] = [null]")
        if not typed:
            item, items = self.same_lists(item, items)
        return self.list_of(e, items, item)

    def spread_out(self, e):
        """[...a, 1, ...b] is a + [1] + b"""
        whole, row = None, []
        for i in [*e.items, None]:
            if i is not None and i.kind != 'spread':
                row.append(i)
                continue
            for part in ([Node('array', e, items=row)] if row else []) + ([self.listed(i.value)] if i is not None else []):
                whole = Node('bin', e, op='+', left=whole, right=part, augmented=False) if whole else part
            row = []
        return Node('call', e, name='clone', args=[whole]) if whole.kind != 'bin' else whole

    def same_lists(self, item, items):
        """[[0.5, 1], [2, 3]]: the inner lists get the widest type of them all."""
        if item[-2:] != '[]' or not all(i.type[-2:] == '[]' and i.type[:-2] in PLAIN for i in items):
            return item, items
        wide = widest([i.type[:-2] for i in items])
        return wide + '[]', [self.list_of(i, [v for _, v in i.parts], wide) if i.type != wide + '[]' and i.kind == 'new' and i.parts else i
                             for i in items]

    def list_of(self, e, items, item):
        items = [self.keep(self.need(i, item, "array item")) for i in items]
        count, size = Node('num', e, value=len(items), type='i32'), Node('num', e, value=memory_size(item), type='i32')
        return Node('new', e, memory=self.make_call('__new_array', [count, size], e), type=item + '[]',
                    parts=[(i * size_of(item), v) for i, v in enumerate(items)])

    def expr_ready(self, e):
        return e.node

    def expr_pick(self, e, want=None):
        """a if condition else b"""
        cond = self.condition(e.cond)
        if cond.__dict__.get('nothing'):
            return self.expr(e.left if cond.value else e.right, want)
        a, b = self.expr(e.left, want), self.expr(e.right, want)
        if 'void' in (a.type, b.type):
            self.fail('E011', "This call returns nothing", a if a.type == 'void' else b)
        if want in INTEGERS and 'f64' in (a.type, b.type) and not self.trusted:                    # n = n / 2 if even else 3 * n + 1
            want = 'f64'
        if {a.type, b.type} in ({'str', t} for t in NUMBERS) and not self.trusted and not (is_byte(a) or is_byte(b) or type_is_letter(a) or type_is_letter(b)):          # n % 2 ? "e" : n
            a, b = (x if x.type == 'str' else self.expr(Node('call', x, name='str', args=[ready(x)])) for x in (a, b))
        type_ = want if want in NUMBERS and want != 'f32' and a.type in PLAIN and b.type in PLAIN else 'str' if 'str' in (a.type, b.type) else widest([a.type, b.type])
        a, b = self.need(a, type_, "the value before 'if'"), self.need(b, type_, "the value after 'else'")
        if is_number(cond):
            return a if cond.value else b
        self.leak(a), self.leak(b)
        return Node('pick', e, cond=cond, left=a, right=b, type=type_)

    def expr_text(self, e):
        """f"a {x}": the pieces joined."""
        whole = None
        for part in e.parts or ['']:
            part = Node('str', e, value=part) if isinstance(part, str) else Node('call', part, name='str', args=[part])
            whole = Node('bin', e, op='+', left=whole, right=part, augmented=False) if whole else part
        return self.expr(whole)

    def expr_has(self, e):
        """x in xs"""
        item, within = self.expr(e.item), e.within
        if within.kind == 'call' and within.name in ('keys', 'values') and 'target' in within.__dict__ and not within.args and within.name == 'keys' \
                and within.target.kind == 'field':
            within = within.target.base             # k in m.keys()
        if within.kind == 'tuple':                  # x in ("a", "b")
            within = Node('array', within, items=within.items)
        if within.kind == 'call' and within.name == 'range' and len(within.args) in (1, 2) and not self.lookup('range'):
            low, high = within.args if len(within.args) == 2 else (Node('num', e, value=0), within.args[0])
            return self.expr(Node('chain', e, items=[low, ready(item), high], signs=['<=', '<']))
        if within.kind == 'array' and within.items and item.kind in ('num', 'bool', 'str', 'var'):
            whole = None
            for x in within.items:
                same = Node('bin', x, op='==', left=ready(item), right=x, augmented=False)
                whole = Node('bin', x, op='or', left=whole, right=same, augmented=False) if whole else same
            return self.expr(whole)
        within = self.expr(within)
        if within.type == 'str':
            if item.type == 'i32':
                return self.make_call('__has_byte', [within, item], e)
            place = self.make_call('find', [within, self.need(item, 'str', "left side of 'in'")], e)
            return Node('bin', e, op='>=', left=place, right=Node('num', e, value=0, type='i32'), type='bool')
        if within.type.endswith('[]'):
            type_ = within.type[:-2]
            if item.type not in ('any', 'void') and not self.becomes(item.type, type_) and not type_is_letter(item):
                self.improve(within, item.type + '[]')
            if type_ == 'bool' or ASIDE.match(type_) or self.deep(type_):
                return self.search('in', within, item, e)
            name = {'i32': 'i32', 'i64': 'i64', 'f64': 'f64', 'str': 'str'}.get(type_) or is_ref(type_) and 'ptr'
            if name:
                item = self.need(item, type_, "left side of 'in'")
                return self.make_call('__has_' + name, [self.fresh(within), item], e)
        if 'keys' in self.fields(within.type):
            return self.expr(Node('call', e, name='map_has', args=[ready(within), ready(item)]))
        if 'any' in (item.type, within.type):
            return Node('bool', e, value=False, type='bool')
        self.fail('E011', f"'in' does not work on {show(within.type)}", e, "it finds an element of an array, a part of a text or a key of a map")

    def expr_part(self, e):
        """s[1:3], also of an array; negative places count from the end."""
        base = self.expr(e.args[0])
        if len(e.args) > 3 and (base.type == 'str' or base.type[-2:] == '[]'):            # xs[::2], s[::-1]
            absent = Node('num', e, value=0x7fffffff, type='i32')
            start, stop, step = (absent if x is None else self.need(self.expr(x), 'i32', "place") for x in e.args[1:])
            if base.type == 'str':
                return self.make_call('__step_str', [base, start, stop, step], e)
            size = Node('num', e, value=memory_size(base.type[:-2]), type='i32')
            return self.make_call('__step_array', [self.fresh(base), start, stop, step, size], e, base.type)
        start, stop = (default if x is None else self.need(self.expr(x), 'i32', "place") for x, default in
                       zip(e.args[1:], (Node('num', e, value=0, type='i32'), Node('num', e, value=0x7fffffff, type='i32'))))
        if base.type == 'str':
            return self.make_call('__part_str', [base, start, stop], e)
        if base.type.endswith('[]'):
            size = Node('num', e, value=memory_size(base.type[:-2]), type='i32')
            return self.make_call('__part_array', [self.fresh(base), start, stop, size], e, base.type)
        if base.type == 'any':
            return base
        self.fail('E011', f"Cannot take a part of {show(base.type)}", e, "s[1:3] works on texts and arrays")

    def method(self, e, value=False):
        """x.f(a) means f(x, a), or type_f(x, a) if there is one, unless x has a field f that holds a function."""
        if e.kind != 'call' or 'target' not in e.__dict__ or e.target.kind != 'field':
            return e
        base, name, args = e.target.base, e.name, e.args
        if name == 'keys' and not args and base.kind == 'call' and base.name == 'Array' and len(base.args) == 1 and not self.trusted:                     # [...Array(5).keys()]
            return Node('call', e, name='range', args=base.args)
        if name == 'fill' and len(args) == 1 and base.kind == 'call' and base.name == 'Array' and len(base.args) == 1 and not self.trusted:              # Array(3).fill(0)
            return Node('bin', e, op='*', left=Node('array', e, items=[args[0]]), right=base.args[0], augmented=False)
        if base.kind == 'var' and not self.known_symbol(base.name) and (base.name in MODULES or base.name in habits.OBJECTS) and (
                base.name == 'random' or not self.lookup(base.name)):
            return self.of_module(e, base.name, name, args)
        if base.kind == 'var' and not self.trusted and not self.known_symbol(base.name):
            d = self.lookup(base.name)
            found = d and d.kind == 'struct' and self.of_struct(e, base.name, name, args)
            if found:
                return found
        if name == 'join' and len(args) == 1 and not self.trusted and (base.kind in ('str', 'num', 'text') or base.kind == 'var' and self.expr(clone(base)).type == 'str'):
            args = [self.listed(args[0])]                                 # ", ".join(sorted(m))
        x = self.expr(base)
        fields = self.fields(x.type)
        if 'keys' in fields and base.kind == 'index' and not self.trusted and self.is_map(base.base) and name in ('add', 'set', 'update', 'setdefault', 'insert', 'put'):
            base = self.inner_map(base)
            return self.map_method(e, base, name, args)
        if x.type[:5] == 'Obj__' and name == 'get' and args and args[0].kind == 'str' and args[0].value in fields:
            return Node('field', e, base=ready(x), name=args[0].value)
        if name in fields and fields[name][1][-1:] != ';' and not args:            # m.keys()
            return Node('field', e, base=ready(x), name=name)
        if x.type == 'any' or name in fields:
            return e
        if fields.keys() >= {'keys', 'values', 'slots'}:
            return self.map_method(e, ready(x) if has_call(base) else base, name, args)
        if has_call(base) and not (base.kind in ('index', 'field') and habits.METHODS.get(name, name) in ('push', 'add')):          # that puts the array back
            base = ready(x)
        found = self.familiar_method(e, x, base, name, args, value)
        if found:
            return found
        own = f"{x.type.split('<')[0].lower()}_{name}"
        plain, known = x.type == 'str' or x.type.endswith('[]'), self.lookup(name)
        if x.type.endswith('[]') and name in ('sort', 'sorted', 'pop', 'remove', 'count', 'find', 'index', 'indexOf', 'reduce') and args and (
                not known or getattr(known.__dict__.get('file'), 'trusted', name in ('pop', 'find'))):
            found = self.list_method(e, x, base, name, args)
            if found:
                return found
        if not plain and self.lookup(own):
            name = own
        elif plain and (name == 'append' or not known or known.kind == 'fn' and known.types and known.types[0].endswith('[]') != x.type.endswith('[]')):
            if name in ('contains', 'includes', 'has') and len(args) == 1:
                return Node('has', e, item=args[0], within=base)
            name = habits.METHODS.get(name, name)
            if name == 'len' and x.kind == 'str':
                base = ready(x)
        elif not plain:
            name = {'toString': 'str', 'to_string': 'str', 'toFixed': 'fixed'}.get(name, name)
        if not self.lookup(name) and name not in BUILTINS and not any(name in scope for scope in self.scopes):
            self.wanted(name)
            self.fail('E010', f"Unknown function '{name}'", e, habits.owner(name) or self.suggest(name, self.global_names() + list(BUILTINS))
                      or f"x.{name}(...) means {name}(x, ...): define fn {name}(x {show(x.type)}, ...)")
        if self.style and (x.type == 'str' or x.type[-2:] == '[]' or 'keys' in fields):              # s.reverse() is not the program's own reverse(s)
            name = self.of_std(name)
        if name[-4:] == 'join' and x.type == 'str' and len(args) == 1:  # ", ".join(xs)
            kind = '' if self.trusted else self.expr(clone(args[0])).type
            if kind[-2:] == '[]' and kind[:-2] in ('i32', 'i64', 'f64', 'bool'):                   # numbers too
                args = [Node('call', e, name='transform', args=[args[0], Node('var', e, name='str')])]
            return Node('call', e, name=name, args=[args[0], base])
        return Node('call', e, name=name, args=[base, *args])

    def of_std(self, name):
        """The function of std with that name, also if the program has one of its own with the same name."""
        d = self.lookup(name)
        if d and not d.file.trusted and habits.common(name) or not self.trusted and any(name in scope for scope in self.scopes):     # or a variable
            self.lookup('$' + name) or self.wanted('$' + name)
            return '$' + name if self.lookup('$' + name) else name
        return name

    def of_module(self, e, module, name, args):
        """math.sqrt(x), random.randint(1, 6), time.sleep(0.5), console.log(x)"""
        number = lambda value: Node('num', e, value=value)
        if module == 'time' and name == 'sleep' and len(args) == 1:                # seconds there, milliseconds here
            args = [Node('call', e, name='int', args=[Node('bin', e, op='*', left=args[0], right=number(1000.0), augmented=False)])]
        elif module == 'time' and name in ('time', 'perf_counter', 'monotonic'):
            return Node('bin', e, op='/', left=Node('call', e, name='time_ms', args=[]), right=number(1000.0), augmented=False)
        elif module in ('performance', 'Date') and name == 'now':
            name = 'time_ms'
        elif module in habits.OBJECTS and name in habits.OBJECTS[module]:
            name = 'print'
        elif module == 'Object' and name in ('keys', 'values') and len(args) == 1:
            return Node('field', e, base=args[0], name=name)
        elif module == 'strings' and name == 'Contains' and len(args) == 2:
            return Node('has', e, item=args[1], within=args[0])
        elif module == 'copy' and len(args) == 1:
            x = self.expr(args[0])
            return Node('call', e, name='map_copy' if 'keys' in self.fields(x.type) else 'clone', args=[ready(x)])
        elif (module, name) in (('json', 'dumps'), ('JSON', 'stringify')) and len(args) == 1:
            return Node('call', e, name='%json', args=args, tight=module == 'JSON')
        elif module == 'Array' and name == 'isArray' and len(args) == 1:
            return Node('bool', e, value=self.expr(args[0]).type[-2:] == '[]')
        elif module == 'Object' and name == 'assign' and len(args) > 1:
            whole = args[0]
            for more in args[1:]:
                whole = Node('call', e, name='map_union' if args[0].kind == 'map' else 'map_update', args=[whole, more])
            return whole
        elif module == 'Array' and name == 'from' and args:
            if args[0].kind != 'map' or len(args) != 2 or args[1].kind != 'lambda':                # Array.from(set)
                return Node('call', e, name='list', args=args[:1])
            params = [Node('num', e, value=0), Node('var', e, name='%k')][:len(args[1].tree.params)]                       # Array.from({length: n}, (_, i) => i)
            made = Node('call', e, name='this', target=args[1], args=params)
            return Node('comp', e, value=made, key=None, bare=False, clauses=[
                Node('for', e, name='%k', second=None, more=[], start=args[0].values[0], stop=None, body=[])])
        elif module == 'random' and name == 'seed':
            return ready(self.make_call('__set_seed', [self.need(self.expr(args[0]), 'i32', "seed")] if args else [Node('num', e, value=1, type='i32')], e))
        elif name in habits.OF_OBJECTS.get(module, ()):
            name = habits.OF_OBJECTS[module][name]
        elif module == 'math' and name in ('floor', 'ceil') and len(args) == 1 or module == 'Math' and name in ('floor', 'ceil', 'trunc') and len(args) == 1:
            args = args if name == 'trunc' else [Node('call', e, name=name, args=args)]
            name = 'int'
        return Node('call', e, name=habits.CALL_NAMES.get(name, name) if not self.lookup(name) else name, args=args)

    def map_method(self, e, base, name, args):
        """What maps and sets are asked elsewhere."""
        call = lambda name, *more: Node('call', e, name=name, args=[base, *more])
        if name in ('isEmpty', 'is_empty') and not args:
            return Node('bin', e, op='==', left=call('len'), right=Node('num', e, value=0), augmented=False)
        if name == 'most_common':
            return call('map_most', args[0] if args else call('len'))
        if name in ('has', 'contains', 'includes', 'containsKey', 'has_key', 'contains_key', 'contain') and len(args) == 1:
            return call('map_has', args[0])
        if name == 'get' and len(args) == 1:
            return Node('index', e, base=base, index=args[0])
        if name in ('add', 'insert') and len(args) == 1:                          # of a set
            return call('map_set', args[0], Node('bool', e, value=True))
        if name in ('len', 'size', 'length', 'count') and not args:
            return call('len')
        name = {'getOrDefault': 'get', 'get_or_default': 'get', 'delete': 'remove', 'discard': 'remove', 'erase': 'remove', 'put': 'set', 'insert': 'set', 'entries': 'items'}.get(name, name)
        if name == 'text':
            return call('str')
        if not self.lookup('map_' + name):
            plain = self.lookup(name)
            if plain and plain.kind == 'fn':
                return call(name, *args)
            self.fail('E010', f"A map has no '{name}'", e, "m[key], m.get(key, 0), key in m, m.remove(key), for k, v in m, len(m), m.keys, m.values")
        return call('map_' + name, *args)

    def list_method(self, e, x, base, name, args):
        """Python and JavaScript mean something else with some names of std/list. None if it is as usual."""
        base = ready(x) if has_call(base) else base
        if name in ('sort', 'sorted'):
            return Node('call', e, name=name, args=[base, *args])
        if name == 'pop' and len(args) == 1:
            return Node('call', e, name='pop' if args[0].kind == 'num' and args[0].value == -1 else 'remove', args=[base, args[0]][:1 if args[0].kind == 'num' and args[0].value == -1 else 2])
        item = x.type[:-2]
        value = None if args[0].kind in ('lambda', 'named') or self.is_nameless(args[0]) else self.expr(args[0], item)
        if value is None or value.type[-1:] == ';':
            return Node('call', e, name='find_by', args=[base, args[0]]) if name == 'find' else None
        if name == 'remove' and item != 'i32' and value.type != 'i32':            # the value, not its place
            if self.deep(x.type[:-2]):
                return Node('ready', e, node=self.search('remove_value', x, self.expr(args[0]), e))
            return Node('call', e, name='remove_value', args=[base, args[0]])
        if name == 'count':
            if self.deep(item):
                return Node('ready', e, node=self.search('count_of', x, self.expr(args[0]), e))
            return Node('call', e, name='count_of', args=[base, args[0]])
        if name in ('find', 'index', 'indexOf'):
            if x.type[-2:] == '[]' and self.deep(x.type[:-2]):
                return Node('ready', e, node=self.search('index_of', x, self.expr(args[0]), e))
            return Node('call', e, name='index_of', args=[base, args[0]])

    def alias(self, e):
        """println(x), parseInt(s): the same function under the name it has here."""
        if e.kind == 'call' and 'target' not in e.__dict__ and e.name in habits.CALL_NAMES and not self.known_symbol(e.name) and not self.lookup(e.name):
            return Node('call', e, name=habits.CALL_NAMES[e.name], args=e.args)
        return e

    def expr_new_array(self, e):
        count = self.need(self.expr(e.count), 'i32', "array size")
        if e.item == 'bytes':
            if self.safe:
                self.unsafe("bytes", e)
            return self.make_call('__alloc', [count], e)
        e.item = self.plain(e.item)
        self.check_type(e.item, e)
        return self.make_call('__new_array', [count, Node('num', e, value=memory_size(e.item), type='i32')], e, e.item + '[]')

    def suggest(self, name, options):
        close = difflib.get_close_matches(name, [o for o in options if o and not o.startswith('_')], 1)
        return f"did you mean '{close[0]}'?" if close else ''

    def global_names(self):
        return getattr(self.find, 'names', list)()

    def expr_var(self, e, reading=True, want=None):
        for scope in reversed(self.scopes):
            if e.name in scope:
                sym = scope[e.name]
                if sym.local:
                    return self.as_value(sym.local, e, want)
                if reading:
                    sym.guessed = None
                sym.escapes += 1
                return Node('var', e, name=e.name, sym=sym, type=sym.type)
        d = self.lookup(e.name, e)
        if d and d.kind == 'fn' and not self.trusted and d.file.trusted:                   # a variable of the program comes before a function of the library
            self.share(e.name)
        if d and (d.kind == 'const' and not hasattr(d, 'value') or d.kind == 'global' and not hasattr(d, 'sym')):
            self.fail('E010', f"'{e.name}' has no value yet", e, f"move its line above this one (it is line {d.at.line})")
        if d and d.kind == 'const':
            self.non_ascii |= d.value.kind == 'str' and not d.value.value.isascii()
            e.of = d
            return Node(d.value.kind, e, value=d.value.value, type=d.value.type, raw=False)
        if d and d.kind == 'global':
            return Node('var', e, name=e.name, sym=d.sym, type=d.sym.type)
        if e.name == 'null':
            return Node('num', e, value=0, type='null')
        if want and want[-1:] == ';' and d and d.kind == 'fn' and d.loose:
            types, names = fn_parts(want)[0], d.head()[0]
            if len(types) == len(names):                 # the one for the types that are wanted
                own = [t for t, n in zip(types, names) if n in d.loose]
                d = self.lookup(f"{e.name}<{'' if all(t == 'i32' for t in own) else ','.join(own)}>")
                return Node('fnref', e, id=d.id, type=f"fn({','.join(d.types)}){self.settled(d)};", loose=e.name)
        if want and want[-1:] == ';' and '%' not in want and (not d and e.name in BUILTINS or d and (d.kind == 'extern' or d.kind == 'fn' and (d.generics or d.loose))):
            params = [(f'%{i}', None, e) for i in range(len(fn_parts(want)[0]))]           # key = len: x => len(x)
            body = [Node('ret', e, value=Node('call', e, name=e.name, args=[Node('var', e, name=p[0]) for p in params]))]
            tree = Node('fn', e, name=e.name, params=params, ret='?', body=body, loose=tuple(p[0] for p in params), first={}, generics=())
            return self.as_value(Local(tree, []), e, want)
        if d and d.kind == 'fn':
            if d.loose:
                d = self.lookup(e.name + '<>')
            if d.generics:
                self.fail('E010', f"'{e.name}' works on several types, so it can only be called", e, "put the call in a small function and pass that")
            self.no_address(d, e)
            return Node('fnref', e, id=d.id, type=f"fn({','.join(d.types)}){self.settled(d)};", loose=e.name if d.generic else '')
        if d:
            self.fail('E010', f"'{e.name}' is a{' struct' if d.kind == 'struct' else 'n extern function; only AIL functions can be values'}", e)
        if e.name in ('True', 'False', 'TRUE', 'FALSE'):
            return Node('bool', e, value=e.name[0] == 'T', type='bool')
        if e.name in ('None', 'nil', 'NULL', 'nullptr', 'undefined'):
            return Node('num', e, value=0, type='null')
        if e.name == '__name__':
            return self.expr_str(Node('str', e, value='__main__'))
        if e.name in habits.CALL_NAMES and want and want[-1:] == ';':              # xs.map(parseInt)
            return self.expr_var(Node('var', e, name=habits.CALL_NAMES[e.name]), reading, want)
        self.share(e.name)
        self.wanted(e.name)
        old = self.gone.get(e.name)
        if old and self.again and not old.array and not old.local and old.type not in ('any', 'void', 'null') and ('hoist', e.name) not in self.known:
            raise Better(self, ('hoist', e.name), old.type, old.vague)              # first assigned in a block that has ended
        names = [n for scope in self.scopes for n in scope if n[0] != '%'] + self.global_names()
        self.fail('E010', f"Unknown variable '{e.name}'", e, habits.owner(e.name) or habits.WORDS.get(e.name) or self.suggest(e.name, names) or
                  "a variable exists only in the block that first assigns it; functions share values through parameters or 'global'")

    def expr_index(self, e):
        base = self.expr(e.base)
        if 'keys' in self.fields(base.type):                          # m[key]: nothing if it is not there
            type_ = type_args(base.type)[1][1]
            nothing = Node('bool' if type_ == 'bool' else 'num', e, value=False if type_ == 'bool' else 0.0 if type_ in ('f64', 'f32') else 0, type='f64' if type_ == 'f32' else type_)
            return self.expr(Node('call', e, name='map_get', args=[ready(base), e.index, ready(nothing)]))
        if ASIDE.match(base.type):                                    # t[0]
            names, place = list(self.fields(base.type)), self.expr(e.index)
            if place.kind != 'num' or not -len(names) <= place.value < len(names):
                self.fail('E016', f"This has {len(names)} values", e, f"t[0] to t[{len(names) - 1}]")
            return self.expr(Node('field', e, base=ready(base), name=names[place.value]))
        if e.index.kind == 'str' and base.type[-1:] not in '];' and not self.trusted and e.index.value in self.fields(base.type):       # p["name"]
            return self.expr(Node('field', e, base=ready(base), name=e.index.value))
        if base.type == 'str' and self.style and not e.__dict__.get('byte'):          # a letter, as in the language that this is written in
            return self.expr(Node('call', e, name='letter_at', args=[ready(base), e.index]))
        index = self.need(self.expr(e.index), 'i32', "index")
        if base.type == 'ptr' and self.safe:
            self.unsafe("Reading or writing at an address", e)
        if base.type != 'any' and base.type not in ('ptr', 'str') and not base.type.endswith('[]'):
            self.fail('E011', f"Cannot index a value of type {base.type}", e)
        array = base.sym.array if base.kind == 'var' else None
        if array:
            base.sym.escapes -= 1
        if array and is_number(index) and not -array[1] <= index.value < array[1]:
            self.fail('E016', f"Index {index.value} is outside '{base.name}' (size {array[1]})", e, f"valid: 0..{array[1] - 1}")
        if is_number(index) and index.value < 0 and (base.type.endswith('[]') or base.type == 'str') and not has_call(e.base):  # xs[-1]
            length = Node('call', e, name='len', args=[e.base])
            index = self.expr(Node('bin', e, op='+', left=length, right=Node('num', e, value=index.value), augmented=False))
        if is_number(index) and index.value < 0 and (base.type.endswith('[]') or base.type == 'str'):
            self.fail('E016', f"Index {index.value} is negative", e, "last element: xs[len(xs) - 1]")
        typed = base.type.endswith('[]')
        type_ = base.type[:-2] if typed else 'i32'
        return Node('index', e, name='element', base=base, index=index, type=type_, size=size_of(type_) if typed else 1,
                    checked=typed or bool(array) or base.type == 'str')

    def expr_field(self, e):
        if e.base.kind == 'var' and not self.known_symbol(e.base.name):
            d = self.lookup(e.base.name)
            if d and d.kind == 'enum':                                 # Color.RED
                if not self.lookup(f'{e.base.name}.{e.name}'):
                    names = [n.split('.')[1] for n in self.global_names() if n.startswith(e.base.name + '.')]
                    self.fail('E010', f"{e.base.name} has no '{e.name}'", e, self.suggest(e.name, names) or ', '.join(names))
                return self.expr_var(Node('var', e, name=f'{e.base.name}.{e.name}'))
            if d and d.kind == 'struct' and self.lookup(f'{e.base.name}.{e.name}'):
                return self.expr_var(Node('var', e, name=f'{e.base.name}.{e.name}'))
            if e.name in OF_MODULE.get(e.base.name, ()) and not d:
                return self.expr_num(Node('num', e, value=OF_MODULE[e.base.name][e.name]))
            if e.base.name == 'string' and not d and e.name in ('ascii_lowercase', 'ascii_uppercase', 'digits', 'ascii_letters', 'punctuation'):
                import string
                return self.expr_str(Node('str', e, value=getattr(string, e.name)))
            if e.base.name == 'sys' and e.name == 'argv' and not d:
                return self.expr(Node('call', e, name='args', args=[]))
        base = self.expr(e.base)
        if base.type == 'any':
            return Node('num', e, value=0, type='any')
        d = self.lookup(base.type) if is_ref(base.type) and not base.type.endswith('[]') and base.type not in ('ptr', 'str', 'null') else None
        if not d or d.kind != 'struct':
            if e.name in ('length', 'len', 'size') and (base.type == 'str' or base.type.endswith('[]')):
                return self.call_len(Node('call', e, name='len', args=[base]), checked=True)
            self.fail('E010', f"A value of type {show(base.type)} has no fields", e, f"to call a function write x.{e.name}(...) or {e.name}(x, ...)")
        for name, type_, offset in d.layout:
            if name == e.name:
                if type_ == 'ptr' and self.safe and d.file.trusted:
                    self.unsafe(f"The address inside {d.name}", e)
                return Node('field', e, name=name, base=base, offset=offset, type=type_, size=size_of(type_))
        names = [f[0] for f in d.layout]
        if not self.trusted:
            if 'keys' in names and 'slots' in names:
                if e.name in ('size', 'length'):
                    return self.call_len(Node('call', e, name='len', args=[ready(base)]))
                if type_args(base.type)[1][0] == 'str':                                    # m.x of JavaScript is m["x"]
                    return self.expr(Node('index', e, base=ready(base), index=Node('str', e, value=e.name)))
            own = f"{d.name.split('<')[0].lower()}_{e.name}"
            method = self.lookup(own)
            if method and method.kind == 'fn' and len(method.types) == 1:                                       # a @property
                return self.expr(Node('call', e, name=own, args=[ready(base)]))
        self.fail('E010', f"{d.name} has no field '{e.name}'", e, self.suggest(e.name, names) or f"fields: {', '.join(names)}")

    def expr_un(self, e):
        if e.op == 'not':
            x = self.condition(e.operand)
            if is_number(x):
                return Node('bool', e, value=not x.value, type='bool', nothing=x.__dict__.get('nothing', False))
            return Node('un', e, op='not', operand=x, type='bool')
        x = self.expr(e.operand)
        if x.type == 'f64' and e.op == '-':
            if x.kind == 'num':
                return Node('num', e, value=-x.value, type='f64')
            return Node('bin', e, op='*', left=x, right=Node('num', e, value=-1.0, type='f64'), type='f64')
        type_ = 'i64' if x.type == 'i64' else 'i32'
        x = self.need(x, type_, f"operand of {e.op}")
        if x.kind in ('num', 'bool'):
            value = wrap(-x.value if e.op == '-' else -x.value - 1, type_)
            if value == -0x80000000 and e.op == '-' and e.operand.kind == 'num':
                type_ = 'i32'  # the literal -2147483648
            return Node('num', e, value=value, type=type_)
        return Node('un', e, op=e.op, operand=x, type=type_)

    def expr_bin(self, e):
        op = e.op
        if op in ('and', 'or'):
            a = self.condition(e.left)
            if a.__dict__.get('nothing'):
                return a if a.value == (op == 'or') else self.condition(e.right)
            b = self.condition(e.right)
            if is_number(a) and is_number(b):
                value = bool(a.value) and bool(b.value) if op == 'and' else bool(a.value) or bool(b.value)
                return Node('bool', e, value=value, type='bool')
            return Node('bin', e, op=op, left=a, right=b, type='bool')
        if op == '//' and e.right.kind == 'var' and not self.known_symbol(e.right.name) and not self.lookup(e.right.name) and e.right.name not in getattr(
                self.find, 'main_names', ()):
            return self.expr(e.left)                                  # x = 5 // five: that was a remark
        if self.style and op in ('==', '!='):                                  # s[i] == "a" needs no text for the letter
            for x, y in ((e.left, e.right), (e.right, e.left)):
                if x.kind == 'index' and y.kind == 'str' and len(utf8(y.value)) == 1:
                    x.byte = True
        if op == '>>>':                                                       # the bits without a sign
            long = Node('bin', e, op='&', left=Node('call', e, name='i64', args=[e.left]), right=Node('num', e, value=0xFFFFFFFF), augmented=False)
            return self.expr(Node('bin', e, op='>>', left=long, right=e.right, augmented=False))
        if op in ('==', '!=') and e.left.kind == 'call' and e.left.name == 'type' and len(e.left.args) == 1 and 'target' not in e.left.__dict__ and not self.trusted and not self.lookup('type'):
            same = self.is_kind(self.expr(e.left.args[0]), e.right, e)
            same.value ^= op == '!='
            return self.expr(same)
        if op in ('==', '!=') and e.left.kind == 'bin' and e.left.op == '%' and e.right.kind == 'num' and not e.right.value:
            e.left.whole = True                                                # n % 3 == 0 is the same for every sign
        a, b = self.expr(e.left), self.expr(e.right)
        if 'void' in (a.type, b.type):
            self.fail('E011', "This call returns nothing", a if a.type == 'void' else b)
        if self.style == 'py' and op == '%' and a.type in NUMBERS and b.type in NUMBERS and not e.__dict__.get('whole'):       # there -7 % 3 is 2
            return self.floored(e, a, b)
        if self.style and op == '/' and not e.__dict__.get('whole') and a.type in INTEGERS and b.type in INTEGERS or op == '/' and a.type == b.type == 'i32' and e.left.kind == 'call' \
                and e.left.name == 'round' and not self.trusted:                    # 7 / 2 is 3.5 there; round(x * 100) / 100 everywhere
            a, b = self.need(a, 'f64', "left side"), self.need(b, 'f64', "right side")
        if self.style == 'js' and op in ('|', '&', '^', '>>', '<<'):
            a, b = (self.shorten(Node('call', x, name='int'), x, 'i32') if x.type == 'f64' else x for x in (a, b))
        if 'any' in (a.type, b.type):
            known = a if b.type == 'any' else b
            if op == '+' and (known.type == 'str' or known.type[-2:] == '[]'):           # only to find a type: the other one has it, too
                return self.hidden(known, e)[1]
            return Node('num', e, value=0, type='any')
        if op == '+' and a.type != b.type and 'str' in (a.type, b.type) and 'null' not in (a.type, b.type):
            self.improve(b if a.type == 'str' else a, 'str')
        if a.type != b.type and 'str' in (a.type, b.type) or type_is_letter(a) and type_is_letter(b) and op == '+':
            a, b = self.alike(a, b, op), self.alike(b, a, op)
        special = self.special_op(e, op, a, b) if op in ('**', '//', '*', '+', *COMPARE) or is_ref(a.type) else None
        if special:
            return special
        if is_ref(a.type) or is_ref(b.type):
            return self.reference_op(e, op, a, b)
        type_ = 'f64' if 'f64' in (a.type, b.type) else 'i64' if 'i64' in (a.type, b.type) else 'i32'
        if type_ == 'f64' and op == '%' and not (a.kind == b.kind == 'num' and b.value):
            return self.make_call('fmod', [self.need(a, 'f64', "left side of %"), self.need(b, 'f64', "right side of %")], e)
        if type_ == 'f64' and op != '%' and op not in ARITHMETIC and op not in COMPARE:
            self.fail('E011', f"'{op}' needs i32 values", e, "convert with int(x)")
        a, b = self.need(a, type_, f"left side of {op}"), self.need(b, type_, f"right side of {op}")
        if op in ('/', '%') and type_ != 'f64' and is_number(b) and b.value == 0:
            self.fail('E016', "Division by zero", e)
        if op in ('<<', '>>') and is_number(b) and not 0 <= b.value < (64 if type_ == 'i64' else 32):
            self.fail('E004', f"Shift by {b.value} does not fit {type_}", e, "write i64(a) << b for up to 63" if type_ == 'i32' and 0 < b.value < 64
                      else f"0 to {63 if type_ == 'i64' else 31}")
        result = 'bool' if op in COMPARE else type_
        if a.kind in ('num', 'bool') and b.kind in ('num', 'bool'):
            if type_ != 'f64':
                right = int(b.value) & (63 if type_ == 'i64' else 31) if op in ('<<', '>>') else int(b.value)
                value = FOLD[op](int(a.value), right)
                return Node('bool', e, value=value, type='bool') if result == 'bool' else Node('num', e, value=wrap(value, type_), type=type_)
            if op == '%':
                return Node('num', e, value=math.fmod(a.value, b.value), type='f64')
            if op != '/':
                return Node('bool' if result == 'bool' else 'num', e, value=FOLD[op](a.value, b.value), type=result)
            if b.value:
                return Node('num', e, value=a.value / b.value, type='f64')
        return Node('bin', e, op=op, left=a, right=b, type=result)

    def floored(self, e, a, b):
        """The rest of a division as Python has it: with the sign of b."""
        type_ = 'f64' if 'f64' in (a.type, b.type) else 'i64' if 'i64' in (a.type, b.type) else 'i32'
        if is_number(b) and not b.value:
            self.fail('E016', "Division by zero", e)
        if is_number(a) and is_number(b):
            return Node('num', e, value=a.value % b.value if type_ == 'f64' else int(a.value) % int(b.value), type=type_)
        return self.make_call('__mod_' + type_, [self.need(a, type_, "left side of %"), self.need(b, type_, "right side of %")], e)

    def longer(self, e, name):
        """Is it the function of the library, so that split(s, ",", 1) means split_some?"""
        d = self.lookup(name)
        return self.is_builtin(name) or not d or d is self.library.get(name) or d.file.trusted and habits.is_common(d.file.path)

    def alike(self, a, b, op):
        """'a' beside a text is a text, and "a" beside a byte is a byte."""
        if type_is_letter(a) and (b.type == 'str' or type_is_letter(b)):
            return self.expr_str(Node('str', a, value=letter(a.value)))
        if a.kind == 'str' and b.type == 'i32' and op in COMPARE and len(utf8(a.value)) == 1:
            return Node('num', a, value=utf8(a.value)[0], type='i32')
        return a

    def reference_op(self, e, op, a, b):
        text = 'str' in (a.type, b.type) and {a.type, b.type} <= {'str', 'ptr'}
        if op in COMPARE and text:  # strings compare by content
            a, b = self.need(a, 'str', "left side"), self.need(b, 'str', "right side")
            if op in ('==', '!='):
                same = self.make_call('__same', [a, b], e)
                return same if op == '==' else Node('un', e, op='not', operand=same, type='bool')
            order = self.make_call('__strcmp', [a, b], e)
            return Node('bin', e, op=op, left=order, right=Node('num', e, value=0, type='i32'), type='bool')
        if op in ('==', '!='):
            if a.type == b.type == 'null':
                return Node('bool', e, value=op == '==', type='bool', nothing=True)
            if a.type == 'null' or b.type == a.type or is_ref(a.type) and b.type == 'null' or 'ptr' in (a.type, b.type):
                other = b.type if a.type == 'null' else a.type
                if a.type == b.type:
                    a, b = self.fresh(a), self.fresh(b)
                return Node('bin', e, op=op, left=self.need(a, 'ptr' if 'ptr' in (a.type, b.type) else other, "left side"),
                            right=self.need(b, 'ptr' if 'ptr' in (a.type, b.type) else other, "right side"), type='bool')
            self.fail('E011', f"Cannot compare {show(a.type)} with {show(b.type)}", e, 'a number is never null: begin with the first value, or keep a flag beside it' if 'null' in (a.type, b.type)
                      else 'int(s) and str(x) convert; a text has double quotes: "a"'
                      if {'str', 'i32'} == {a.type, b.type} else '')
        if op == '+':
            if text:
                if a.kind == b.kind == 'str':
                    return Node('str', e, value=a.value + b.value, type='str', raw=False)
                return self.make_call('__concat', [self.need(a, 'str', "left side"), self.need(b, 'str', "right side")], e)
            if a.type in ('ptr', 'null') and b.type == 'i32':
                if self.safe:
                    self.unsafe("Calculating an address", e)
                return Node('bin', e, op=op, left=self.need(a, 'ptr', "pointer"), right=b, type='ptr')
            if 'str' in (a.type, b.type) and not self.trusted and 'null' not in (a.type, b.type):             # "n: " + 5
                text = lambda x: x if x.type == 'str' else self.make_call('chr', [x], e) if is_byte(x) else self.expr(Node('call', e, name='str', args=[ready(x)]))
                return self.expr(Node('bin', e, op='+', left=ready(text(a)), right=ready(text(b)), augmented=False))
            if 'str' in (a.type, b.type):
                self.fail('E011', f"Cannot add {show(a.type)} and {show(b.type)}", e, "convert with str(x), or write f\"text {x}\"")
        self.fail('E011', f"'{op}' does not work on {show(a.type)} and {show(b.type)}", e,
                  'write f"text {x}" to put values into a text' if op == '%' and a.type == 'str' else
                  "new i32[n] makes an array of n zeros" if op == '*' and '[]' in a.type + b.type else '')

    # --- calls ---
    def make_call(self, name, args, at, type_=None):
        """Call a library function."""
        if self.safe and any(a.type == 'ptr' for a in args):
            self.unsafe("Using what is at an address", at)
        fn = self.library[name]
        return self.call_node(fn, args, at, type_ or fn.ret)

    def call_node(self, fn, args, at, type_):
        self.fn.out_args = max(self.fn.out_args, len(args))
        if fn.__dict__.get('id', '')[:4] != 'lib:' and fn.__dict__.get('kind') != 'extern':
            for a in args:
                self.leak(a)
        return Node('call', at, name=fn.name, fn=fn, args=args, type=type_)

    def expr_call(self, e, want=None):
        e = self.alias(self.method(e, True))
        if e.kind != 'call':
            return self.expr(e, want)
        name = e.name
        if name in ('min', 'max') and len(e.args) == 1 and e.args[0].kind == 'spread':        # Math.max(...xs)
            e.args = [e.args[0].value]
        if 'target' in e.__dict__:
            if e.target.kind == 'lambda':                      # (x => x + 1)(2)
                sym = Symbol('', 'fn')
                sym.local = Local(e.target.tree, self.used_from(e.target.tree))
                return self.call_local(e, sym)
            return self.call_value(e, self.expr(e.target))
        sym = self.known_symbol(name)
        if sym and sym.local:
            return self.call_local(e, sym)
        for scope in reversed(self.scopes):
            if name in scope and scope[name].type == 'any':  # its definition already gave an error
                self.expr_var(e)
                return Node('num', e, value=0, type='any')
            if name in scope and scope[name].type[-1:] == ';':
                return self.call_value(e, self.expr_var(e))
        if self.safe and name.lstrip('@') in ADDRESSES and (name[0] == '@' or self.is_builtin(name)):
            self.unsafe(name.lstrip('@'), e)
        if name in ('min', 'max') and self.is_builtin(name) and not self.trusted and (len(e.args) != 2 or e.args[1].kind == 'named' or self.expr(clone(e.args[0])).type == 'str'):
            found = self.call_familiar(e, name, want)
            if found:
                return found
        if (name, len(e.args)) in habits.LONGER and not self.trusted and not sym and self.longer(e, name):
            return self.expr(Node('call', e, name=self.of_std(habits.LONGER[name, len(e.args)]), args=e.args), want)
        if name[:10] == 'from_json<' and len(e.args) == 1 and not self.lookup('from_json'):
            return self.from_json(e, name[10:-1])
        if name == '%from':
            return self.of_json(e, e.of)
        if name == '%json':
            return self.json_of(self.expr(e.args[0]), e, e.tight)
        if name == 'plus' and len(e.args) == 1 and not self.trusted and not self.lookup(name):                       # +"5"
            x = self.expr(e.args[0])
            return self.call_float(Node('call', e, name='float', args=[ready(x)])) if x.type == 'str' else x
        if name == 'typeof' and len(e.args) == 1 and not self.trusted and not self.lookup(name):
            return self.expr(self.kind_of(self.expr(e.args[0]), e))
        if name.startswith('@') or self.is_builtin(name):
            return getattr(self, 'call_' + name.lstrip('@'))(e)
        if not sym and name in habits.HERE:
            found = self.call_familiar(e, name, want)
            if found:
                return found
        fn = self.lookup(name, e) if name[-1:] != '>' else self.generic(name, e)
        if fn and fn.kind == 'global' and fn.sym.type[-1:] == ';':
            return self.call_value(e, self.expr_var(e))
        if name == 'input' and len(e.args) == 1 and fn is self.library.get(name):
            return self.make_call('__ask', [self.need(self.expr(e.args[0]), 'str', "question")], e)
        if name == 'exit' and not e.args and fn is self.library.get(name):
            e.args = [Node('num', e, value=0)]
        if fn and fn.kind == 'struct':
            return self.construct(e, fn, want)
        if not fn or fn.kind not in ('fn', 'extern'):
            if any(name in scope for scope in self.scopes) or fn:
                self.fail('E010', f"'{name}' is not a function", e)
            self.wanted(name)
            self.fail('E010', f"Unknown function '{name}'", e, habits.owner(name) or habits.CALLS.get(name)
                      or self.suggest(name, self.global_names() + list(BUILTINS)) or f"define it: fn {name}(...)")
        self.no_address(fn, e)
        if fn.kind == 'fn' and (len(e.args) != len(fn.types) or any(a.kind == 'named' for a in e.args) or 'rest()' in fn.__dict__.get('kept_head', ((), (), ''))[2]):
            names, first = fn.head()
            if first or any(a.kind == 'named' for a in e.args):
                self.place(e, names, first, f"{name}({', '.join(names)})")
        if name in ('map_get', 'map_set', 'map_has', 'map_remove', 'map_setdefault', 'map_pop') and len(e.args) > 1:
            self.fit_map(e)
        if fn.generics:
            self.count(e, fn.types, fn)
            fn, args = self.infer(e, fn, fn.types, fn.ret, want)
            args = self.convert(e, args, fn.types)
        elif fn.kind == 'fn' and fn.loose:
            self.count(e, fn.types, fn)
            fn, args = self.choose(e, fn)
        else:
            args = self.arguments(e, fn.types, fn)
        if any('takes' in a.__dict__ for a in args):
            self.refuse_kept(e, fn, args)
        node = self.call_node(fn, [self.fresh(a) for a in args] if fn.kind == 'extern' else args, e, self.settled(fn))
        if name in ('map_get', 'map_setdefault'):
            node.of_map = args[0]
        return node

    def settled(self, fn):
        """The type of its result; while that is being found out it is unknown."""
        return 'any' if fn.ret == '?' else fn.ret

    def choose(self, e, fn):
        """A function with parameters without types: they are i32, unless it is given something else."""
        types, args, own = list(fn.types), [], []
        names = fn.head()[0]
        for i, a in enumerate(e.args):
            if names[i] in fn.loose:
                a = self.expr(a)
                types[i] = a.type if a.type not in ('any', 'void') else 'i32'
                own.append(types[i])
            else:
                a = self.expr(a, types[i])
            args.append(a)
        d = self.lookup(f"{e.name}<{'' if all(t == 'i32' for t in own) else ','.join(own)}>")
        for name, a in zip(names, args):
            if a.kind == 'var' and a.sym.vague and '?' in a.sym.vague and a.type[-1:] in ']>' and name in fn.loose and d.__class__ is not Local:      # an empty list to be filled there
                key = a.sym.key
                if a.sym.owner is self and self.item and not self.root:
                    source = 'local', self.item, a.sym.vague, key
                elif a.sym.owner is None and key and key[1:] != (d, name) if key.__class__ is tuple else a.sym.owner is None and key:
                    source = 'other', key, a.sym.vague, None
                else:
                    continue
                d.__dict__.setdefault('sources', {}).setdefault(name, source)
        return d, self.convert(e, args, d.types)

    def fit_map(self, e):
        """The types of a map that began as {} follow from what is put into it."""
        m = self.expr(e.args[0])
        if m.type[:4] != 'Map<':
            return
        key, value = type_args(m.type)[1]
        k = self.expr(e.args[1], key)
        if k.type not in ('any', 'void', 'null') and not self.becomes(k.type, key) and not (type_is_letter(k) and key == 'str'):
            self.improve(m, f'Map<{k.type},{value}>')
        e.args[:2] = ready(m), ready(k)
        if len(e.args) > 2:
            v = self.expr(e.args[2], value)
            if v.type not in ('any', 'void') and not self.becomes(v.type, value) and not (type_is_letter(v) and value == 'str'):
                self.improve(m, f'Map<{key},{v.type}>')
            e.args[2] = ready(v)

    def call_familiar(self, e, name, want):
        """Functions that other languages have and that need a word here: round(x, 2), sorted(xs, key = f), list(range(5))."""
        args, known = e.args, self.lookup(name)
        if self.trusted or known and not (known is self.library.get(name) or known.file.trusted and habits.is_common(known.file.path)):
            return None                                       # the program has its own
        again = lambda name, *args: self.expr(Node('call', e, name=self.of_std(name), args=list(args)), want)
        plain = [a for a in args if a.kind != 'named']
        named = {a.name: a.value for a in args if a.kind == 'named'}
        if name == 'zip' and len(args) == 1 and args[0].kind == 'spread':                    # zip(*rows)
            return again('columns', args[0].value)
        if name in LISTED and plain and (len(plain) == 1 or name not in ('min', 'max')):
            first = self.listed(plain[0])
            args = e.args = [first if a is plain[0] else a for a in args]
            plain[0] = first
        elif name in ('map', 'filter', 'zip'):
            args = e.args = [self.listed(a) if a.kind not in ('lambda', 'named') and not self.gives_function(a) else a for a in args]
        if name == 'reduce' and len(args) in (2, 3):
            if self.gives_function(args[0]) and not self.gives_function(args[1]):                       # reduce(f, xs, start) of Python
                args = [args[1], args[0], *args[2:]]
                if len(args) == 2:
                    number = Node('num', e, value=1)
                    args = [Node('part', e, args=[args[0], number, None]), args[1], Node('index', e, base=args[0], index=Node('num', e, value=0))]
                return again(name, *args)
            if len(args) == 3 and args[2].kind == 'num' and args[2].value.__class__ is int and args[1].kind == 'lambda':        # from 0 on, but the sum has a fraction
                xs = self.expr(clone(args[0]))
                if xs.type[-2:] == '[]' and self.expr(clone(args[1]), f'fn(f64,{xs.type[:-2]})?;').type[-4:] == 'f64;' and self.expr(
                        clone(args[1]), f'fn(i32,{xs.type[:-2]})?;').type[-4:] == 'f64;':
                    return again(name, *args[:2], Node('num', e, value=float(args[2].value)))
            return None
        if name == 'sum' and len(args) == 1 and args[0].kind != 'comp' and args[0] is not e.__dict__.get('seen') or name == 'sum' and len(args) == 1 and args[0].kind == 'comp':
            x = self.expr(args[0])
            if x.type == 'bool[]':                                 # how many are true
                return again('count_of', ready(x), Node('bool', e, value=True))
            e.args = [ready(x)]
            return None
        if name in ('Counter', 'dict', 'defaultdict', 'Map', 'HashMap', 'OrderedDict'):
            return self.new_dictionary(e, name, args, named, want)
        if name == 'deque':
            return self.expr(Node('call', e, name='list', args=plain[:1]) if plain else Node('array', e, items=[]), want)
        if name == 'tuple' and len(args) == 1:
            return again('list', *args)
        if name == 'round' and len(args) in (1, 2):
            x = self.expr(args[0])
            if len(args) == 1:
                return self.make_call('__round_even' if self.style == 'py' else '__round_up', [self.need(x, 'f64', "number")], e) if x.type == 'f64' else x
            return self.make_call('__round_to', [self.need(x, 'f64', "number"), self.need(self.expr(args[1]), 'i32', "decimals")], e)
        if name == 'random' and not args:
            return self.make_call('__random_float', [], e)
        if name == 'list' and len(args) <= 1:
            if not args:
                return self.expr(Node('array', e, items=[]), want)
            if args[0].kind in ('call', 'comp', 'var', 'index', 'field', 'array'):
                if args[0].kind == 'call' and args[0].name in ('range', 'map', 'filter', 'zip', 'reversed', 'sorted') or args[0].kind == 'comp':
                    return self.expr(args[0], want)
                x = self.expr(args[0])
                return again('clone', ready(x)) if x.type[-2:] == '[]' else self.expr(Node('comp', e, value=Node('var', e, name='%k'), key=None, clauses=[
                    Node('for', e, name='%k', second=None, more=[], start=ready(x) if not self.known_symbol(getattr(args[0], 'name', '')) else args[0], stop=None, body=[])], bare=False), want)
        if name == 'range' and len(args) <= 3:
            one = Node('for', e, name='%k', second=None, more=[], start=Node('call', e, name='range', args=args), stop=None, body=[])
            return self.expr(Node('comp', e, value=Node('var', e, name='%k'), key=None, clauses=[one], bare=False), want)
        if name in SETS and not args:
            return self.expr(Node('map', e, keys=[], values=[]), want or 'Map<i32,bool>')
        if name in SETS and len(args) == 1:
            return again('set_of', args[0])
        if name == 'bool' and len(args) == 1:
            x = self.condition(args[0])
            return x if x.type == 'bool' else self.expr(Node('bin', e, op='!=', left=ready(x), right=Node('var', e, name='null') if is_ref(x.type) else Node('num', e, value=0), augmented=False))
        if name == 'ord' and len(args) == 1:
            x = self.expr(args[0])
            return x if x.type == 'i32' else self.expr(Node('bin', e, op='+', left=Node('index', e, base=ready(x), index=Node('num', e, value=0), byte=True),
                                                            right=Node('num', e, value=0), augmented=False))
        if name == 'zip' and len(args) == 2 and all(self.expr(clone(a)).type[-2:] == '[]' for a in args):
            return again('pairs', *args)
        if name in ('map', 'filter', 'transform') and len(args) == 2 and self.gives_function(args[0]) and not self.gives_function(args[1]):
            args = [args[1], args[0]]                          # the function first, as in Python
            return again('filter' if name == 'filter' else 'transform', *args)
        if name == 'map' and len(args) == 2:
            return again('transform', *args)
        if name in ('min', 'max') and named:
            if len(plain) != 1:
                plain = [Node('array', e, items=plain)]
            if 'default' in named:
                xs, other = self.expr(plain[0]), self.expr(named['default'])
                rest = [Node('named', e, name=n, value=v) for n, v in named.items() if n != 'default']
                pick = Node('pick', e, cond=Node('bin', e, op='>', left=Node('call', e, name='len', args=[Node('var', e, name='%x')]), right=Node('num', e, value=0), augmented=False),
                            left=Node('call', e, name=name, args=[Node('var', e, name='%x'), *rest]), right=Node('var', e, name='%d'))
                return self.call_made([('%x', xs.type), ('%d', other.type)], xs.type[:-2], [Node('ret', e, value=pick)], [xs, other], e)
            return again('smallest_by' if name == 'min' else 'largest_by', plain[0], self.as_key(named.get('key') or self.small_lambda(e, lambda k: k)))
        if name in ('min', 'max') and len(args) == 2 and self.expr(args[0]).type == 'str':
            return again('smallest' if name == 'min' else 'largest', Node('array', e, items=args))
        if name == 'next' and args and args[0].kind == 'comp':                  # next(x for x in xs if x > 2), next((x for ...), 0)
            xs = self.expr(args[0])
            first = Node('index', e, base=Node('var', e, name='%x'), index=Node('num', e, value=0))
            if len(args) == 1:
                return self.call_made([('%x', xs.type)], xs.type[:-2], [Node('ret', e, value=first)], [xs], e)
            other = self.need(self.expr(args[1], xs.type[:-2]), xs.type[:-2], "the other value")
            some = Node('bin', e, op='>', left=Node('call', e, name='len', args=[Node('var', e, name='%x')]), right=Node('num', e, value=0), augmented=False)
            return self.call_made([('%x', xs.type), ('%d', xs.type[:-2])], xs.type[:-2], [Node('ret', e, value=Node('pick', e, cond=some, left=first, right=Node('var', e, name='%d')))], [xs, other], e)
        if name == 'isinstance' and len(args) == 2:
            return self.expr(self.is_kind(self.expr(args[0]), args[1], e))
        if name == 'enumerate' and 1 <= len(args) <= 2:                       # list(enumerate(xs, 1))
            first = args[1].value if len(args) == 2 and args[1].kind == 'named' else args[1] if len(args) == 2 else None
            place = Node('var', e, name='%k')
            place = Node('bin', e, op='+', left=place, right=first, augmented=False) if first else place
            return self.expr(Node('comp', e, value=Node('tuple', e, items=[place, Node('var', e, name='%v')]), key=None, clauses=[
                Node('for', e, name='%k', second='%v', more=[], start=self.listed(args[0]), stop=None, body=[])], bare=False), want)
        if name == 'repr' and len(args) == 1:
            x = self.expr(args[0])
            quote = Node('str', e, value="'")
            return self.expr(Node('text', e, parts=["'", ready(x), "'"])) if x.type == 'str' else self.expr(Node('call', e, name='str', args=[ready(x)]))
        if name in ('min', 'max') and len(args) != 2:
            if len(args) == 1:
                return again('smallest' if name == 'min' else 'largest', args[0])
            return again(name, again(name, *args[:-1]) if len(args) == 3 else ready(self.call_familiar(Node('call', e, name=name, args=args[:-1]), name, None)), args[-1]) \
                if len(args) > 3 else again(name, Node('call', e, name=name, args=args[:2]), args[2])
        if name in ('sort', 'sorted') and plain and 'key' not in named and len(plain) == 1:                    # of a class with __lt__
            item = self.expr(clone(plain[0])).type[:-2]
            own = f"{item.split('<')[0].lower()}_"
            if item not in PLAIN and item[-1:] not in '];' and any(self.lookup(own + n) for n in ('__lt__', '__gt__')):
                a, b, down = Node('var', e, name='%a'), Node('var', e, name='%b'), named.get('reverse')
                before = Node('bin', e, op='<', left=a, right=b, augmented=False)
                before = Node('pick', e, cond=down, left=Node('bin', e, op='<', left=clone(b), right=clone(a), augmented=False), right=before) if down else before
                tree = Node('fn', e, name='lambda', params=[('%a', None, e), ('%b', None, e)], ret='?', body=[Node('ret', e, value=before)], loose=('%a', '%b'), first={}, generics=())
                return again(name + '_by', plain[0], Node('lambda', e, tree=tree))
        if name in ('sort', 'sorted', 'sort_by', 'sorted_by') and len(args) > 1:
            by = named.get('key') or (plain[1] if len(plain) > 1 else None)
            by = by and self.as_key(by)
            down = named.get('reverse') or named.get('down') or Node('bool', e, value=False)
            if by is None or name in ('sort_by', 'sorted_by') and by.kind != 'lambda':
                return None if name[-3:] == '_by' else again(name + '_down', plain[0], down)
            tree = by.tree if by.kind == 'lambda' else None
            if tree and len(tree.params) == 2:                 # (a, b) => a.age - b.age: less than 0 says that a comes first
                before = tree.__dict__.get('compared')
                if not before:
                    tree.compared = True
                    self.first_of(tree.body)
                    return again('sorted_by' if name[:6] == 'sorted' else 'sort_by', plain[0], by)
                return None
            if tree and tree.body[-1].kind == 'ret' and tree.body[-1].value.kind == 'un' and tree.body[-1].value.op == '-' and len(tree.body) == 1:
                pass                                            # key = x => -x.age works as it is
            return again('sort_key' if name != 'sorted' else 'sorted_key', plain[0], by, down)
        return None

    def new_dictionary(self, e, name, args, named, want):
        """dict(a=1), dict(zip(a, b)), Counter(words), defaultdict(int), new Map([["a", 1]])"""
        empty = lambda types: self.expr(Node('map', e, keys=[], values=[]), want or types)
        again = lambda name, *args: self.expr(Node('call', e, name=name, args=list(args)), want)
        if name == 'defaultdict':
            first = args[0] if args else None
            value = OPEN_VALUES.get(first.name if first is not None and first.kind == 'var' else '')
            if first is not None and first.kind == 'lambda':
                value = self.as_value(Local(first.tree, self.used_from(first.tree)), first, None).type.rsplit(')', 1)[1][:-1],
            return empty(f"Map<str,{value[0] if value else 'i32'}>")
        if named:
            return self.expr(Node('map', e, keys=[Node('str', e, value=n) for n in named], values=list(named.values())), want)
        if not args:
            return empty(None)
        if name == 'Counter':
            return again('counted', args[0])
        x = args[0]
        if x.kind == 'call' and x.name == 'zip' and len(x.args) == 2 and 'target' not in x.__dict__:
            return again('map_of', *map(self.listed, x.args))
        if x.kind == 'array' and x.items and all(i.kind == 'array' and len(i.items) == 2 for i in x.items):
            return self.expr(Node('map', e, keys=[i.items[0] for i in x.items], values=[i.items[1] for i in x.items]), want)
        x = self.expr(x)
        if 'keys' in self.fields(x.type):
            return again('map_copy', ready(x))
        return again('map_from', ready(x))

    def gives_function(self, e):
        if e.kind != 'var':
            return e.kind == 'lambda'
        sym = self.known_symbol(e.name)
        if sym:
            return sym.local is not None or sym.type[-1:] == ';'
        d = self.lookup(e.name)
        return d.kind in ('fn', 'extern') if d else e.name in BUILTINS

    def count(self, e, types, fn=None):
        if len(types) != len(e.args):
            names = [n + ' ' for n in fn.head()[0]] if fn and fn.kind == 'fn' else [''] * len(types)
            usage = ', '.join(n + show(t) for n, t in zip(names, types))
            other = habits.namesake(e.name, len(e.args)) if fn and getattr(fn.__dict__.get('file'), 'trusted', False) else None
            self.fail('E008', f"'{e.name}' takes {len(types)} argument{'s' * (len(types) != 1)}, got {len(e.args)}", e,
                      f'{other[1]} is in another module, add this line at the top: use "std/{other[0]}"' if other else f"{e.name}({usage})")

    def convert(self, e, args, types):
        return [self.need(a, t, f"argument {i + 1} of '{e.name}'") for i, (a, t) in enumerate(zip(args, types))]

    def arguments(self, e, types, fn=None):
        self.count(e, types, fn)
        args = [self.expr(a, t) for a, t in zip(e.args, types)]
        if fn and fn.__dict__.get('unsure'):
            for name, t, a in zip(fn.names, types, args):
                self.improve_part(fn, name, t, a, 'param')
        return self.convert(e, args, types)

    def call_value(self, e, target):
        """Call through a variable or field holding a function."""
        if target.type[-1:] != ';':
            self.fail('E010', f"'{e.name}' is not a function", e)
        params, ret = fn_parts(target.type)
        call = self.call_node(Node('value', e, name=e.name), self.arguments(e, params), e, ret)
        call.target = target
        return call

    def construct(self, e, d, want):
        """Point(1, 2) or new Point: zeroed heap memory, then the given fields."""
        tree = d.at if d.kind == 'struct' else None
        first = getattr(tree, 'first', None) or {}
        if getattr(tree, 'starts', False) and not e.__dict__.get('bare'):             # its function init(self, ...) makes it
            types = e.name[e.name.index('<'):] if '<' in e.name else ''
            made = Node('call', e, name=e.name, args=[], bare=True)
            return self.expr(Node('call', e, name=f"{e.name.split('<')[0].lower()}_init{types}", args=[made, *e.args]), want)
        names = [n for n, _, _ in d.layout]
        if first and (len(e.args) < len(names)) and not e.__dict__.get('plain') or any(a.kind == 'named' for a in e.args):
            nothing = {n: Node('num', e, value=0, none=True) for n in names} if not e.args or e.__dict__.get('bare') else {}
            self.place(e, names, {**nothing, **first}, f"{d.name}({', '.join(names)})")
            if nothing:                                       # Hero(): fields without a first value are empty
                keep = [(n, a) for n, a in zip(names, e.args) if not (a.kind == 'default' and a.value.__dict__.get('none'))]
                return self.construct_some(e, d, keep, want)
        if e.args and len(e.args) != len(d.layout):
            self.fail('E008', f"{d.name} has {len(d.layout)} fields, got {len(e.args)} values", e,
                      f"{d.name}({', '.join(f'{n} {show(t)}' for n, t, _ in d.layout)}) or new {d.name}")
        if d.generics:
            result = f"{d.name}<{','.join(g for g, _ in d.generics)}>"
            d, args = self.infer(e, d, [t for _, t, _ in d.layout], result, want)
        else:
            args = [self.expr(a, t) for a, (_, t, _) in zip(e.args, d.layout)]
            if tree and not d.generic and tree.__dict__.get('open'):
                for a, (n, t, _) in zip(args, d.layout):
                    self.improve_part(d, n, t, a, 'field')
        if self.safe and args:
            self.own(d.name, e)
        parts = [(offset, self.keep(self.need(a, t, f"field '{n}'"))) for a, (n, t, offset) in zip(args, d.layout)]
        memory = self.make_call('__alloc', [Node('num', e, value=d.size, type='i32')], e)
        return Node('new', e, memory=memory, parts=parts, type=d.name)

    def construct_some(self, e, d, given, want):
        """A struct of which only some fields are given."""
        if d.generics:
            d = self.generic(want if want and want.split('<')[0] == d.name else f"{d.name}<{','.join(t for _, t in d.generics)}>", e)
        places = {n: (t, offset) for n, t, offset in d.layout}
        parts = [(places[n][1], self.keep(self.need(self.expr(a, places[n][0]), places[n][0], f"field '{n}'"))) for n, a in given]
        return Node('new', e, memory=self.make_call('__alloc', [Node('num', e, value=d.size, type='i32')], e), parts=parts, type=d.name)

    def plain(self, type_):
        """The type of an enum is that of its values."""
        return self.find.plain(type_) if hasattr(self.find, 'plain') else type_

    def no_address(self, fn, at):
        """Safe programs do not call built-in functions that take or give addresses."""
        if self.safe and 'ptr' in [*fn.types, fn.ret] and fn.__dict__.get('id', '')[:4] == 'lib:':
            self.unsafe(fn.name, at)

    def own(self, type_, at, field=''):
        """Safe programs must not change what a module keeps beside an address: its own code relies on it."""
        d = self.lookup(type_.split('<')[0])
        if d and d.file.trusted and (field[:1] == '_' or any(t == 'ptr' and n[0] != '_' for n, t, _ in d.layout)):
            self.unsafe(f"Changing the inside of {type_}", at)

    def arity(self, e, count, usage):
        if len(e.args) != count:
            self.fail('E008', f"'{e.name.lstrip('@')}' takes {count} arguments, got {len(e.args)}", e, usage)

    def call_print(self, e):
        self.fail('E011', f"'{e.name}' returns nothing", e, "put it on its own line")

    call_write = call_push = call_print

    def call_null(self, e):
        self.arity(e, 0, "(null)")
        return Node('num', e, value=0, type='ptr')

    def call_addr(self, e):
        self.arity(e, 1, "addr(x)")
        x = self.expr(e.args[0])
        if x.kind != 'var':
            self.fail('E011', "addr needs a variable", e, "addr(x)")
        if x.sym.narrow:
            self.fail('E011', f"'{x.name}' is kept as f64, so its address is not that of an f32", e, f"let {x.name} f32[1], then addr({x.name})")
        return self.call_buf_addr(e) if x.sym.array else Node('addr', e, sym=x.sym, type='ptr')

    def call_buf_addr(self, e):
        self.arity(e, 1, "(buf_addr b)")
        x = self.need(self.expr(e.args[0]), 'ptr', "buf_addr argument")
        x.explicit = True
        return x

    def call_address(self, e):
        self.arity(e, 1, "address(p)")
        x = self.need(self.expr(e.args[0]), 'ptr', "address argument")
        return Node('cast', e, operand=x, type='i64')

    def call_pointer(self, e):
        self.arity(e, 1, "pointer(address)")
        x = self.need(self.expr(e.args[0]), 'i64', "pointer argument")
        return Node('cast', e, operand=x, type='ptr')

    def call_view(self, e):
        self.arity(e, 1, "let x Item = view(p)")
        x = self.need(self.expr(e.args[0]), 'ptr', "view argument")
        return Node('cast', e, operand=x, type='view')      # `need` gives it the type of the place where it goes

    def call_load(self, e):
        self.arity(e, 1, "load(p)")
        return Node('load', e, ptr=self.need(self.expr(e.args[0]), 'ptr', "load argument"), type='i32')

    def call_store(self, e):
        self.arity(e, 2, "store(p, value)")
        return Node('store', e, ptr=self.need(self.expr(e.args[0]), 'ptr', "store target"),
                    value=self.need(self.expr(e.args[1]), 'i32', "stored value"), type='void')

    def call_byte_load(self, e):
        self.arity(e, 2, "b[i]")
        return self.expr(Node('index', e, base=e.args[0], index=e.args[1]))

    def call_byte_store(self, e):
        self.arity(e, 3, "b[i] = value")
        target = self.expr(Node('index', e, base=e.args[0], index=e.args[1]))
        return Node('put', e, target=target, value=self.need(self.expr(e.args[2]), 'i32', "stored value"), type='void')

    def call_len(self, e, checked=False):
        self.arity(e, 1, "len(a)")
        x = e.args[0] if checked else self.expr(e.args[0])
        if 'keys' in self.fields(x.type):
            return self.call_len(Node('call', e, name='len', args=[Node('field', e, base=ready(x), name='keys')]))
        if not self.trusted and x.type[-1:] not in '];' and x.type not in ('str', 'ptr'):
            own = f"{x.type.split('<')[0].lower()}_len"
            if self.lookup(own):
                return self.expr(Node('call', e, name=own, args=[ready(x)]))
        if x.kind == 'str':
            return Node('num', e, value=len(utf8(x.value)), type='i32')
        if x.kind == 'var' and x.sym.array:
            return Node('num', e, value=x.sym.array[1], type='i32')
        if ASIDE.match(x.type):                                                    # len((1, 2, 3))
            return Node('num', e, value=len(self.fields(x.type)), type='i32')
        if x.type.endswith('[]') or x.type == 'str':
            return self.make_call('__array_len', [x], e)
        return self.make_call('__strlen', [self.need(x, 'ptr', "len argument")], e)

    def call_pop(self, e):
        self.arity(e, 1, "pop(xs)")
        xs = self.expr(e.args[0])
        if not xs.type.endswith('[]') or (xs.kind == 'var' and xs.sym.array):
            self.fail('E011', "pop needs a growable array", e, "let xs i32[] = [...]")
        item = xs.type[:-2]
        size = Node('num', e, value=size_of(item), type='i32')
        return Node('index', e, base=self.make_call('__pop', [xs, size], e), index=Node('num', e, value=0, type='i32'),
                    type=item, size=size.value, checked=False)

    def call_free(self, e):
        self.arity(e, 1, "free(p)")
        x = self.expr(e.args[0])
        if not is_ref(x.type) or x.kind != 'var' and x.kind not in ('field', 'index') or (x.kind == 'var' and x.sym.array):
            self.fail('E011', "free needs a variable holding heap memory", e)
        if x.type.endswith('[]') or x.type == 'str':
            return self.make_call('__free_array', [x], e)
        return self.make_call('__free', [x], e)

    def call_int(self, e):
        self.arity(e, 1, "int(x)")
        x = self.expr(e.args[0])
        if x.type == 'bool' and not self.trusted:                                 # int(True) is shown as 1
            return self.expr(Node('bin', e, op='+', left=ready(x), right=Node('num', e, value=0), augmented=False))
        if type_is_letter(x):                                                      # int('7') is 7, and int('a') the number of that byte
            return Node('num', e, value=int(x.value) - 48 if 48 <= x.value < 58 and not self.trusted else int(x.value), type='i32')
        if x.type in ('str', 'ptr'):
            return self.make_call('__parse_int', [x], e)
        return self.shorten(e, x, 'i32')

    def shorten(self, e, x, type_):
        """Convert a number to i32 or i64, dropping what does not fit."""
        if x.type not in ('f64', 'i64') or x.type == type_:
            return self.need(x, type_, f"{e.name} argument")
        if x.kind == 'num' and (x.type == 'i64' or abs(x.value) < 2**31):
            return Node('num', e, value=wrap(int(x.value), type_), type=type_)
        return Node('truncate', e, operand=x, type=type_)

    def call_i64(self, e):
        self.arity(e, 1, "i64(x)")
        x = self.expr(e.args[0])
        return self.make_call('__atoi64', [x], e) if x.type in ('str', 'ptr') else self.shorten(e, x, 'i64')

    def call_float(self, e):
        self.arity(e, 1, "float(x)")
        x = self.expr(e.args[0])
        if x.kind == 'str' and x.value.lower().strip('+-') in ('inf', 'infinity', 'nan'):
            return Node('num', e, value=float(x.value), type='f64')
        return self.make_call('__atof', [x], e) if x.type in ('str', 'ptr') else self.need(x, 'f64', "float argument")

    def call_fixed(self, e):
        """{x:.2f}"""
        return self.make_call('fixed', [self.need(self.expr(e.args[0]), 'f64', "number"), self.expr(e.args[1])], e)

    def call_str(self, e):
        self.arity(e, 1, "str(x)")
        x = self.expr(e.args[0])
        if x.type == 'str':
            return x
        if type_is_letter(x):
            return self.expr_str(Node('str', e, value=letter(x.value)))
        if is_byte(x) and self.style:
            return self.make_call('chr', [x], e)
        if x.type[-2:] == '[]' or self.fields(x.type):
            return self.text_of(x, e)
        name = {'i32': '__str_int', 'i64': '__str_long', 'bool': '__str_bool', 'f64': '__short_float' if self.style == 'js' else '__str_float', 'ptr': '__text'}.get(x.type)
        if not name:
            self.fail('E011', f"Cannot turn {x.type} into str", e)
        return self.make_call(name, [x], e)

    def call_hash(self, e):
        self.arity(e, 1, "hash(x)")
        x = self.expr(e.args[0])
        if x.type == 'str':
            return self.make_call('__hash_text', [x], e)
        if ASIDE.match(x.type):                                                             # (x, y) as the key of a map
            whole = Node('num', e, value=7)
            for name in self.fields(x.type):
                part = Node('call', e, name='hash', args=[Node('field', e, base=Node('var', e, name='%t'), name=name)])
                whole = Node('bin', e, op='+', left=Node('bin', e, op='*', left=whole, right=Node('num', e, value=31), augmented=False), right=part, augmented=False)
            return self.call_made([('%t', x.type)], 'i32', [Node('ret', e, value=whole)], [x], e)
        if x.type not in INTEGERS + ('any',):
            self.fail('E011', f"hash needs text or a whole number, got {show(x.type)}", e, "use one of its fields")
        return self.make_call('__hash_long', [self.need(x, 'i64', "hash argument")], e)

    def numeric(self, e, count):
        self.arity(e, count, f"{e.name}({', '.join('ab'[:count])})")
        args = [self.expr(a) for a in e.args]
        types = [a.type for a in args]
        type_ = 'f64' if 'f64' in types else 'i64' if 'i64' in types else 'i32'
        return self.make_call(f'__{e.name}_{type_}', [self.need(a, type_, f"{e.name} argument") for a in args], e)

    def call_abs(self, e):
        return self.numeric(e, 1)

    def call_min(self, e):
        return self.numeric(e, 2)

    call_max = call_min

    def call_read_line(self, e):
        if len(e.args) == 1:
            x = self.expr(e.args[0])
            if x.kind != 'var' or not x.sym.array or x.sym.array[0] != 1:
                self.fail('E008', "read_line needs a bytes[N] variable, or a pointer and a size", e, "input() returns a line as str")
            return self.make_call('__read_line', [x, Node('num', e, value=x.sym.array[1], type='i32')], e)
        self.arity(e, 2, "read_line(buf) or read_line(p, size)")
        return self.make_call('__read_line', [self.need(self.expr(e.args[0]), 'ptr', "buffer"),
                                              self.need(self.expr(e.args[1]), 'i32', "size")], e)
