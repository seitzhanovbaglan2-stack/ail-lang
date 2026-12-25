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
from function_parser import AilError, Bits, Node, utf8

MAX_FRAME = 500_000
BUILTINS = {'print', 'write', 'read_line', 'len', 'addr', 'load', 'store', 'push', 'pop', 'free', 'address', 'pointer',
            'int', 'i64', 'float', 'str', 'abs', 'min', 'max', 'hash'}
ADDRESSES = {'addr', 'buf_addr', 'address', 'pointer', 'load', 'store', 'byte_load', 'byte_store'}
COMPARE = ('==', '!=', '<', '<=', '>', '>=')
PLAIN = ('i32', 'i64', 'bool', 'f64', 'f32')
INTEGERS = ('i32', 'i64', 'bool')
ARITHMETIC = ('+', '-', '*', '/')
COMPARE = ('==', '!=', '<', '<=', '>', '>=')
SHOWN = ('i32', 'i64', 'f64', 'bool', 'str')     # what a failed test can print
NUMBERS = ('bool', 'i32', 'i64', 'f32', 'f64')  # each can become the next
WORD = re.compile(r'[^\W\d]\w*')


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
    return node.kind in ('call', 'new', 'new_array') or any(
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


class Checker:
    """`find(name)` returns the top-level declaration a file sees under `name`, or None."""
    def __init__(self, find, library, raw=False, trusted=False, safe=False):
        self.find, self.library = find, library
        self.trusted = raw or trusted    # part of std: its functions keep no array that they are given
        self.safe = safe and not self.trusted
        self.raw = raw  # in the library a ptr given as str already has a length in front
        self.errors, self.deps, self.scopes, self.non_ascii = [], {}, [{}], False
        self.fn = Node('fn', AilError('', ''), name='', ret='void', out_args=-1)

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
        for i in sorted(range(len(args)), key=lambda i: e.args[i].kind == 'array'):  # a [..] adapts to the others
            known = {**hint, **weak, **strong}
            if e.args[i].kind == 'array' and types[i][:-2] in names and types[i][:-2] not in strong:
                args[i] = self.expr_array(e.args[i], None, known.get(types[i][:-2]))
                match(types[i], args[i].type, names, strong, weak)
                continue
            wish = substitute(types[i], known) if all(w in known for w in WORD.findall(types[i]) if w in names) else None
            args[i] = self.expr(e.args[i], wish)
            match(types[i], args[i].type, names, strong, weak)
        chosen = {**dict(d.generics), **hint, **weak, **strong}
        return self.generic(f"{d.name}<{','.join(chosen[g] for g in names)}>", e), args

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
            late = not all(constant(i) for i in value.items)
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

    def check_function(self, f):
        self.fn, self.loops, self.counting = f, 0, []
        if f.name == 'main' and f.ret == 'void':
            f.ret = 'i32'  # the exit code; 0 unless returned
        f.out_args = -1  # most arguments passed by any call here; -1 = calls nothing
        self.scopes, f.symbols, self.shared, self.fixed = [{}], [], set(), []
        shared_names(f.body, self.shared, set())
        self.guard(self.check_type, f.ret, f)
        for name, type_, at in f.params:
            self.guard(self.check_type, type_, at)
            if name in self.scopes[0]:
                self.errors.append(AilError('E009', f"Parameter '{name}' is repeated", at.line, at.col))
            sym = self.scopes[0][name] = Symbol(name, 'f64' if type_ == 'f32' else type_)
            sym.narrow = type_ == 'f32'
            f.symbols.append(sym)
        f.body = self.block(f.body, new_scope=False)
        if f.ret != 'void' and f.name != 'main' and not terminates(f.body):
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
            else:
                out.append(result or s)
        scope = self.scopes[-1]
        for sym in scope.values():
            if sym.guessed and not self.errors:
                others = [n for level in self.scopes for n, v in level.items() if v is not sym]
                if sym.does and not difflib.get_close_matches(sym.name, others, 1, 0.76):
                    continue                           # b = bird("gull"): the call did its work already, and it is no slip of the pen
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
            self.fn.__dict__.setdefault('own', {}).setdefault(name, type_)      # for the hint that shares them
        return sym

    def hidden(self, value, at):
        """A `let` of a nameless variable, and an expression reading it."""
        sym = Symbol('', value.type)
        return Node('let', at, sym=sym, value=value, items=None), Node('var', at, name='', sym=sym, type=value.type)

    def stmt_let(self, s):
        type_, s.items, value = s.type, None, s.value
        if isinstance(type_, tuple) or (type_ is None and value is not None and value.kind == 'array' and s.name not in self.shared):
            # A fixed array on the stack.
            if value is not None and value.kind != 'array':
                self.fail('E011', "A sized array starts zeroed and takes only a [..] value", s, f"let {s.name} {type_[0]}[N]")
            items = [self.expr(i) for i in value.items] if value is not None else []
            item, items = (type_[0], items) if type_ else self.same_lists(widest([i.type for i in items]), items)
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
            self.fixed.append(s)
            return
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
            else:
                value = self.typed(self.expr(value), s)
                type_ = value.type
        except AilError as e:
            error, value = e, None
        s.sym = self.declare(s.name, type_ or 'any', s)
        s.sym.narrow = narrow
        s.value = value
        if value:
            self.leak(value)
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
        if t.kind == 'var' and not any(t.name in scope for scope in self.scopes):
            d = self.lookup(t.name, t)
            if not d or d.kind not in ('const', 'global'):
                if s.value.kind == 'bin' and s.value.augmented:
                    self.expr(t)  # x += 1 on an unknown name fails here
                # First assignment declares.
                node = Node('let', s, name=t.name, type=None, value=s.value)
                self.stmt_let(node)
                node.sym.guessed, node.sym.does = t, s.value.kind == 'call'
                return node
        if t.kind != 'var' and s.value.kind == 'bin' and s.value.augmented and has_call(t):
            self.fail('E014', "The target would be evaluated twice", s, "store the call's result in a variable first")
        target = self.expr(t, reading=False)
        if target.kind not in ('var', 'index', 'field'):
            self.fail('E010', f"'{t.name}' is a constant", s, "use global or let for values that change")
        if target.kind == 'var' and target.sym.array:
            self.fail('E011', f"Cannot replace the whole array '{target.name}'", s, f"assign elements: {target.name}[i] = ...")
        if self.safe and target.kind == 'field':
            self.own(target.base.type, target, target.name)
        s.target = target
        s.value = self.keep(self.need(self.expr(s.value, target.type), target.type, f"'{target.name}'"))

    def keep(self, value):
        """Reject a stack array where it would outlive its block."""
        if value.kind == 'var' and value.sym.array and not value.sym.place and not value.__dict__.get('explicit'):
            self.fail('E018', f"Array '{value.name}' disappears when its block ends", value,
                      f"create it on the heap: let {value.name} {value.type if value.type != 'ptr' else ''} = "
                      f"{'new bytes[n]' if value.type == 'ptr' else '[...] or new ' + value.type[:-1] + 'n]'}".replace('  ', ' '))
        return value

    def stmt_if(self, s):
        cond = self.guard(self.condition, s.cond)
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
        step = None
        if s.stop is None and s.start.kind == 'call' and 'target' not in s.start.__dict__ and not self.lookup(s.start.name):
            args = s.start.args
            if s.start.name == 'enumerate' and len(args) == 1:
                s.start = args[0]
            elif s.start.name == 'range' and 1 <= len(args) <= 3:
                s.start, s.stop, step = (args[0], None, None) if len(args) == 1 else (args + [None])[:3]
        start = self.guard(self.expr, s.start)
        values = [(s.name, index)]  # each name of the loop, and its value
        if step:
            step = self.guard(self.expr, step)
            if step and (not is_number(step) or step.type != 'i32' or step.value == 0):
                self.errors.append(AilError('E011', "The step of a range must be a constant such as 2 or -1", step.line, step.col, "use while"))
            elif step and start:
                let, first = self.hidden(self.need(start, 'i32', "range start"), s)
                before, first, n = [let], ready(first), step.value
                number = lambda value: Node('num', s, value=value)
                binary = lambda op, a, b: Node('bin', s, op=op, left=a, right=b, augmented=False)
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
            if s.second:
                values = [(s.name, index), (s.second, values[0][1])]
            start = Node('num', s, value=0, type='i32')
        elif start and self.fields(start.type).keys() >= {'keys', 'values'}:  # a map
            let, items = self.hidden(start, s)
            before, parts = [let], [Node('field', s, name=name, base=ready(items)) for name in ('keys', 'values')]
            stop = self.expr(Node('call', s, name='len', args=[parts[0]]))
            values = [(name, self.expr(Node('index', s, base=part, index=ready(index)))) for name, part in zip((s.name, s.second), parts) if name]
            start = Node('num', s, value=0, type='i32')
        else:
            stop = start and self.guard(self.need, start, 'i32', "loop range")
            start = Node('num', s, value=0, type='i32')
        if s.second and len(values) < 2 and start and stop:
            self.errors.append(AilError('E003', "This loop gives only one value", s.line, s.col, "for i, x in xs works on arrays, texts and maps"))
        self.scopes.append({})
        first = []
        for name, value in values:
            known = next((scope[name] for scope in reversed(self.scopes) if name in scope), None)
            if known and (name == '_' or known in self.counting):  # a loop in a loop with the same name: each one counts for itself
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
                first.append(Node('let', s, sym=sym, value=value, items=None))
        self.loops += 1
        self.counting.append(index.sym)
        s.body = first + self.block(s.body)
        self.counting.pop()
        self.loops -= 1
        self.scopes.pop()
        s.start, s.stop, s.sym = start, stop, index.sym
        return before + [s]

    def fields(self, type_):
        """The fields of a struct type by name, else nothing."""
        d = self.lookup(type_) if is_ref(type_) and type_[-1:] not in '];' and type_ not in ('ptr', 'str', 'null') else None
        return {f[0]: f for f in d.layout} if d and d.kind == 'struct' else {}

    def stmt_break(self, s):
        if not self.loops:
            self.fail('E014', f"'{s.kind}' outside a loop", s)

    stmt_continue = stmt_break

    def stmt_ret(self, s):
        want = self.fn.ret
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
        body.append(Node('if', s, cond=Node('un', c, op='not', operand=c), then=[report, Node('ret', s, value=None)], other=[]))
        return self.block(body)

    def stmt_report(self, s):
        return self.lower_print(Node('call', s, name='write', args=s.args))

    def stmt_expr(self, s):
        e = s.expr = self.method(s.expr)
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

        def add(arg):
            if arg.kind == 'text':
                for part in arg.parts:
                    literal(part) if isinstance(part, str) else add(part)
                return
            arg = self.expr(arg)
            if arg.kind == 'str':
                literal(arg.value)
            elif is_number(arg) and arg.type in PLAIN:
                literal(str(arg.value).lower())
            elif arg.type in PLAIN + ('ptr', 'str'):
                pieces.append(arg)
            elif arg.type.endswith('[]'):  # [1, 2, 3]
                self.shown = getattr(self, 'shown', 0) + 1
                at, item = f'%at{self.shown}', f'%item{self.shown}'
                write = lambda x: Node('expr', e, expr=Node('call', e, name='write', args=[x]))
                comma = Node('if', e, cond=Node('var', e, name=at), then=[write(Node('str', e, value=', '))], other=[])
                literal('[')
                pieces.extend(self.stmt_for(Node('for', e, name=at, second=item, start=ready(arg), stop=None,
                                                 body=[comma, write(Node('var', e, name=item))])))
                literal(']')
            elif arg.type != 'any':
                self.fail('E011', f"Cannot print a value of type {show(arg.type)}", arg, "print its fields")

        for i, arg in enumerate(e.args):
            if i and e.name == 'print':
                literal(' ')
            add(arg)
        if e.name == 'print':
            literal('\n')
        out = []
        for p in pieces:
            if isinstance(p, str):
                if p:
                    size = len(utf8(p))
                    args = [Node('str', e, value=p, type='str', raw=True), Node('num', e, value=size, type='i32')]
                    out.append(Node('expr', e, expr=self.make_call('__write', args, e)))
            elif p.kind in ('let', 'for'):  # of an array
                out.append(p)
            else:
                name = {'i32': '__print_int', 'i64': '__print_long', 'bool': '__print_bool', 'f64': '__print_float',
                        'str': '__print_text'}.get(p.type, '__print_str')
                out.append(Node('expr', e, expr=self.make_call(name, [p], e)))
        return out

    def lower_push(self, e):
        """push(xs, v) -> xs = grow(xs); xs[last] = v"""
        self.arity(e, 2, "push(xs, value)")
        if has_call(e.args[0]):
            self.fail('E014', "The array would be evaluated twice", e, "store it in a variable first")
        xs = self.expr(e.args[0])
        if xs.type == 'any':
            return []
        if not xs.type.endswith('[]') or xs.kind not in ('var', 'index', 'field'):
            self.fail('E011', "push needs an array variable or field", e, "xs = new i32[0], then push(xs, 5)")
        if xs.kind == 'var' and xs.sym.array:
            self.fail('E011', f"Array '{xs.name}' has a fixed size", e, f"make it growable: let {xs.name} {xs.type} = [...]" if xs.name in
                      [n for scope in self.scopes for n in scope] else f"declare global {xs.name} {xs.type} and give it {xs.name} = [...] in a function")
        item = xs.type[:-2]
        value = self.keep(self.need(self.expr(e.args[1], item), item, "pushed value"))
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
            return self.expr_var(e, reading)
        if e.kind in ('array', 'pick'):
            return getattr(self, 'expr_' + e.kind)(e, want)
        if e.kind == 'call':
            e = self.expr_call(e, want)
            return self.widen(e) if reading else e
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
        e = self.expr(e)
        if e.type in ('void', 'f64'):
            self.fail('E012', f"Condition has type {e.type}", e, "compare it, e.g. x != 0")
        return e

    def expr_num(self, e):
        if isinstance(e.value, float):
            e.type = 'f64'
        else:
            e.type = 'i32' if -0x80000000 <= e.value < 0x80000000 else 'i64'
            if type(e.value) is not Bits:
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
        items = [self.expr(i, want[:-2] if typed else None) for i in e.items]
        item = want[:-2] if typed else widest([i.type for i in items] + ([least] if least else []))
        if item == 'null':
            self.fail('E011', "A list of null needs a type", e, "let xs Node[] = [null]")
        if not typed:
            item, items = self.same_lists(item, items)
        return self.list_of(e, items, item)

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
        cond, a, b = self.condition(e.cond), self.expr(e.left, want), self.expr(e.right, want)
        if 'void' in (a.type, b.type):
            self.fail('E011', "This call returns nothing", a if a.type == 'void' else b)
        type_ = want if want in NUMBERS and want != 'f32' else widest([a.type, b.type])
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

    def method(self, e):
        """x.f(a) means f(x, a), or type_f(x, a) if there is one, unless x has a field f that holds a function."""
        if e.kind != 'call' or 'target' not in e.__dict__ or e.target.kind != 'field':
            return e
        base, name, args = e.target.base, e.name, e.args
        if base.kind == 'var' and base.name in ('math', 'Math') and not any(base.name in scope for scope in self.scopes) and not self.lookup(base.name):
            return Node('call', e, name=name, args=args)
        x = self.expr(base)
        if x.type == 'any' or name in self.fields(x.type):
            return e
        if has_call(base):
            base = ready(x)
        own = f"{x.type.split('<')[0].lower()}_{name}"
        plain, known = x.type == 'str' or x.type.endswith('[]'), self.lookup(name)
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
            self.fail('E010', f"Unknown function '{name}'", e, habits.owner(name) or self.suggest(name, self.global_names() + list(BUILTINS))
                      or f"x.{name}(...) means {name}(x, ...): define fn {name}(x {show(x.type)}, ...)")
        if name == 'join' and x.type == 'str' and len(args) == 1:  # ", ".join(xs)
            return Node('call', e, name=name, args=[args[0], base])
        return Node('call', e, name=name, args=[base, *args])

    def expr_new_array(self, e):
        count = self.need(self.expr(e.count), 'i32', "array size")
        if e.item == 'bytes':
            if self.safe:
                self.unsafe("bytes", e)
            return self.make_call('__alloc', [count], e)
        self.check_type(e.item, e)
        return self.make_call('__new_array', [count, Node('num', e, value=memory_size(e.item), type='i32')], e, e.item + '[]')

    def suggest(self, name, options):
        close = difflib.get_close_matches(name, [o for o in options if o and not o.startswith('_')], 1)
        return f"did you mean '{close[0]}'?" if close else ''

    def global_names(self):
        return getattr(self.find, 'names', list)()

    def expr_var(self, e, reading=True):
        for scope in reversed(self.scopes):
            if e.name in scope:
                sym = scope[e.name]
                if reading:
                    sym.guessed = None
                sym.escapes += 1
                return Node('var', e, name=e.name, sym=sym, type=sym.type)
        d = self.lookup(e.name, e)
        if d and (d.kind == 'const' and not hasattr(d, 'value') or d.kind == 'global' and not hasattr(d, 'sym')):
            self.fail('E010', f"'{e.name}' has no value yet", e, f"move its line above this one (it is line {d.at.line})")
        if d and d.kind == 'const':
            self.non_ascii |= d.value.kind == 'str' and not d.value.value.isascii()
            return Node(d.value.kind, e, value=d.value.value, type=d.value.type, raw=False)
        if d and d.kind == 'global':
            return Node('var', e, name=e.name, sym=d.sym, type=d.sym.type)
        if e.name == 'null':
            return Node('num', e, value=0, type='null')
        if d and d.kind == 'fn':
            if d.generics:
                self.fail('E010', f"'{e.name}' works on several types, so it can only be called", e, "put the call in a small function and pass that")
            self.no_address(d, e)
            return Node('fnref', e, id=d.id, type=f"fn({','.join(d.types)}){d.ret};")
        if d:
            self.fail('E010', f"'{e.name}' is a{' struct' if d.kind == 'struct' else 'n extern function; only AIL functions can be values'}", e)
        if e.name in ('True', 'False', 'TRUE', 'FALSE'):
            return Node('bool', e, value=e.name[0] == 'T', type='bool')
        if e.name in ('None', 'nil', 'NULL', 'nullptr', 'undefined'):
            return Node('num', e, value=0, type='null')
        names = [n for scope in self.scopes for n in scope if n[0] != '%'] + self.global_names()
        self.fail('E010', f"Unknown variable '{e.name}'", e, habits.owner(e.name) or habits.WORDS.get(e.name) or self.suggest(e.name, names) or
                  "a variable exists only in the block that first assigns it; functions share values through parameters or 'global'")

    def expr_index(self, e):
        base = self.expr(e.base)
        if 'keys' in self.fields(base.type):
            self.fail('E011', "A map has no [ ]", e, "m.get(key, 0) gives a value, 0 if it is absent; m.set(key, value) keeps one")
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
        self.fail('E010', f"{d.name} has no field '{e.name}'", e, self.suggest(e.name, names) or f"fields: {', '.join(names)}")

    def expr_un(self, e):
        if e.op == 'not':
            x = self.condition(e.operand)
            if is_number(x):
                return Node('bool', e, value=not x.value, type='bool')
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
            a, b = self.condition(e.left), self.condition(e.right)
            if is_number(a) and is_number(b):
                value = bool(a.value) and bool(b.value) if op == 'and' else bool(a.value) or bool(b.value)
                return Node('bool', e, value=value, type='bool')
            return Node('bin', e, op=op, left=a, right=b, type='bool')
        a, b = self.expr(e.left), self.expr(e.right)
        if 'void' in (a.type, b.type):
            self.fail('E011', "This call returns nothing", a if a.type == 'void' else b)
        if 'any' in (a.type, b.type):
            return Node('num', e, value=0, type='any')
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
            if a.type == 'null' or b.type == a.type or is_ref(a.type) and b.type == 'null' or 'ptr' in (a.type, b.type):
                other = b.type if a.type == 'null' else a.type
                if a.type == b.type:
                    a, b = self.fresh(a), self.fresh(b)
                return Node('bin', e, op=op, left=self.need(a, 'ptr' if 'ptr' in (a.type, b.type) else other, "left side"),
                            right=self.need(b, 'ptr' if 'ptr' in (a.type, b.type) else other, "right side"), type='bool')
            self.fail('E011', f"Cannot compare {show(a.type)} with {show(b.type)}", e, 'int(s) and str(x) convert; a text has double quotes: "a"'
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
        e = self.method(e)
        if e.kind != 'call':
            return self.expr(e)
        name = e.name
        if 'target' in e.__dict__:
            return self.call_value(e, self.expr(e.target))
        for scope in reversed(self.scopes):
            if name in scope and scope[name].type == 'any':  # its definition already gave an error
                self.expr_var(e)
                return Node('num', e, value=0, type='any')
            if name in scope and scope[name].type[-1:] == ';':
                return self.call_value(e, self.expr_var(e))
        if self.safe and name.lstrip('@') in ADDRESSES and (name[0] == '@' or self.is_builtin(name)):
            self.unsafe(name.lstrip('@'), e)
        if name.startswith('@') or self.is_builtin(name):
            return getattr(self, 'call_' + name.lstrip('@'))(e)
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
            self.fail('E010', f"Unknown function '{name}'", e, habits.owner(name) or habits.CALLS.get(name)
                      or self.suggest(name, self.global_names() + list(BUILTINS)) or f"define it: fn {name}(...)")
        self.no_address(fn, e)
        if fn.generics:
            self.count(e, fn.types, fn)
            fn, args = self.infer(e, fn, fn.types, fn.ret, want)
            args = self.convert(e, args, fn.types)
        else:
            args = self.arguments(e, fn.types, fn)
        return self.call_node(fn, [self.fresh(a) for a in args] if fn.kind == 'extern' else args, e, fn.ret)

    def count(self, e, types, fn=None):
        if len(types) != len(e.args):
            names = [p[0] + ' ' for p in fn.tree.params] if fn and fn.__dict__.get('tree') else []
            if fn and not names and fn.__dict__.get('text'):
                header = re.match(r'\s*fn\s+[^(\n]*\(([^)\n]*)\)', fn.text)
                names = [part.split()[0].rstrip(':') + ' ' for part in header.group(1).split(',') if part.split()] if header else []
            names = names if len(names) == len(types) else [''] * len(types)
            usage = ', '.join(n + show(t) for n, t in zip(names, types))
            other = habits.namesake(e.name, len(e.args)) if fn and getattr(fn.__dict__.get('file'), 'trusted', False) else None
            self.fail('E008', f"'{e.name}' takes {len(types)} argument{'s' * (len(types) != 1)}, got {len(e.args)}", e,
                      f'{other[1]} is in another module, add this line at the top: use "std/{other[0]}"' if other else f"{e.name}({usage})")

    def convert(self, e, args, types):
        return [self.need(a, t, f"argument {i + 1} of '{e.name}'") for i, (a, t) in enumerate(zip(args, types))]

    def arguments(self, e, types, fn=None):
        self.count(e, types, fn)
        return [self.need(self.expr(a, t), t, f"argument {i + 1} of '{e.name}'") for i, (a, t) in enumerate(zip(e.args, types))]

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
        if e.args and len(e.args) != len(d.layout):
            self.fail('E008', f"{d.name} has {len(d.layout)} fields, got {len(e.args)} values", e,
                      f"{d.name}({', '.join(f'{n} {show(t)}' for n, t, _ in d.layout)}) or new {d.name}")
        if d.generics:
            result = f"{d.name}<{','.join(g for g, _ in d.generics)}>"
            d, args = self.infer(e, d, [t for _, t, _ in d.layout], result, want)
        else:
            args = [self.expr(a, t) for a, (_, t, _) in zip(e.args, d.layout)]
        if self.safe and args:
            self.own(d.name, e)
        parts = [(offset, self.keep(self.need(a, t, f"field '{n}'"))) for a, (n, t, offset) in zip(args, d.layout)]
        memory = self.make_call('__alloc', [Node('num', e, value=d.size, type='i32')], e)
        return Node('new', e, memory=memory, parts=parts, type=d.name)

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
        if x.kind == 'str':
            return Node('num', e, value=len(utf8(x.value)), type='i32')
        if x.kind == 'var' and x.sym.array:
            return Node('num', e, value=x.sym.array[1], type='i32')
        if x.type.endswith('[]') or x.type == 'str':
            return self.make_call('__array_len', [x], e)
        return self.make_call('__strlen', [self.need(x, 'ptr', "len argument")], e)

    def call_pop(self, e):
        self.arity(e, 1, "pop(xs)")
        if has_call(e.args[0]):
            self.fail('E014', "The array would be evaluated twice", e, "store it in a variable first")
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
        return self.make_call('__atof', [x], e) if x.type in ('str', 'ptr') else self.need(x, 'f64', "float argument")

    def call_fixed(self, e):
        """{x:.2f}"""
        return self.make_call('fixed', [self.need(self.expr(e.args[0]), 'f64', "number"), self.expr(e.args[1])], e)

    def call_str(self, e):
        self.arity(e, 1, "str(x)")
        x = self.expr(e.args[0])
        if x.type == 'str':
            return x
        name = {'i32': '__str_int', 'i64': '__str_long', 'bool': '__str_bool', 'f64': '__str_float', 'ptr': '__text'}.get(x.type)
        if not name:
            self.fail('E011', f"Cannot turn {x.type} into str", e)
        return self.make_call(name, [x], e)

    def call_hash(self, e):
        self.arity(e, 1, "hash(x)")
        x = self.expr(e.args[0])
        if x.type == 'str':
            return self.make_call('__hash_text', [x], e)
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
