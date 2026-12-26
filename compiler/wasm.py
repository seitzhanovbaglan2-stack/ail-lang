"""Programs for browsers: AIL functions -> WebAssembly, their linker, and the page around them.

Addresses are 4 bytes, as on a chip. Single variables are locals of WebAssembly; arrays of a fixed size and variables whose
address is taken lie on a stack of our own at the bottom of the memory, then come texts, global variables and the heap
(runtime/web.ail). Everything else that a program can ask of a browser is in runtime/web.js.

The code of a function has holes where the linker puts numbers: a fixup is (offset, kind, target, how), and how is
's' for a constant, 'u' for the place of a load or store and for a call, with what it takes and gives if it is one of JavaScript.
What goes wrong in a program (an index out of range, null, ...) ends in an instruction of WebAssembly that stops it;
the browser says at which byte, and `ail where prog.ail BYTE` finds the line for it.
"""
import base64
import gzip
import json
import os
import re
import struct

import cache
from checker import fn_parts, has_call, is_number, terminates
from function_parser import AilError, Node, utf8

RUNTIME = os.path.join(cache.ROOT, 'runtime')
STACK = 1 << 20
MAX_FRAME = 512 << 10
I32, I64, F32, F64 = 0x7F, 0x7E, 0x7D, 0x7C
KINDS = {'i64': I64, 'f64': F64, 'f32': F32}
EXPORTS = {'lib:__web_frame': 'frame', 'lib:__web_event': 'event'}

COMPARE = {I32: {'==': 0x46, '!=': 0x47, '<': 0x48, '>': 0x4A, '<=': 0x4C, '>=': 0x4E},
           I64: {'==': 0x51, '!=': 0x52, '<': 0x53, '>': 0x55, '<=': 0x57, '>=': 0x59},
           F64: {'==': 0x61, '!=': 0x62, '<': 0x63, '>': 0x64, '<=': 0x65, '>=': 0x66}}
OPS = {I32: {'+': 0x6A, '-': 0x6B, '*': 0x6C, '/': 0x6D, '%': 0x6F, '&': 0x71, '|': 0x72, '^': 0x73, '<<': 0x74, '>>': 0x75},
       I64: {'+': 0x7C, '-': 0x7D, '*': 0x7E, '/': 0x7F, '%': 0x81, '&': 0x83, '|': 0x84, '^': 0x85, '<<': 0x86, '>>': 0x87},
       F64: {'+': 0xA0, '-': 0xA1, '*': 0xA2, '/': 0xA3}}
LOAD = {I32: 0x28, I64: 0x29, F32: 0x2A, F64: 0x2B}
STORE = {I32: 0x36, I64: 0x37, F32: 0x38, F64: 0x39}
GET, SET, TEE = 0x20, 0x21, 0x22
WRONG = b'\x04\x40\x00\x0B'                                  # if ... stop


def unsigned(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def signed(n):
    out = bytearray()
    while not -64 <= n < 64:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n & 127)
    return bytes(out)


def low(v, bits=32):
    half = 1 << bits - 1
    return (int(v) + half) % (2 * half) - half


def ends(body):
    """Does control never run past the end of it? What a constant condition leaves out is not looked at."""
    for s in body:
        if s.kind == 'if' and is_number(s.cond):
            if ends(s.then if s.cond.value else s.other):
                return True
        elif s.kind == 'if' and s.other and ends(s.then) and ends(s.other) or terminates([s]):
            return True
    return False


def kind_of(type_):
    return KINDS.get(type_, I32)


class WebCodeGenerator:
    def __init__(self, begins=False, own_main=None):
        self.lines = []
        self.begins = begins                                # does the program begin in this function?
        self.own_main, self.safe_calls = own_main, 0        # the main that the program wrote itself; its calls from here with nothing else at hand

    def generate(self, fn):
        self.fn, self.out, self.fixups, self.lines = fn, bytearray(), [], []
        self.locals, self.free = [], {}
        self.depth, self.loops = 0, []
        self.cursor = self.peak = 0
        self.known = set()                                  # variables that are not null here
        self.homes = set()                                  # variables whose address is taken: they live in memory
        self.find_homes(fn.body)
        self.main = self.begins                             # between its lines memory is collected: its addresses lie where they are found
        self.framed = self.main or bool(self.homes) or self.has_array(fn.body)
        count, start = len(fn.symbols), []
        self.count = count
        if self.framed:
            self.old, self.frame = self.new_local(I32), self.new_local(I32)
        for i, sym in enumerate(fn.symbols):
            sym.cell = i
            if sym.narrow or sym in self.homes:
                start.append((i, sym))
                if sym.narrow and sym not in self.homes:
                    sym.cell = self.new_local(F64)
                elif sym in self.homes:
                    sym.offset = self.room(8)
        for i, sym in start:
            if sym in self.homes:
                self.get_local(self.frame)
                self.get_local(i)
                if sym.narrow:
                    self.put(0xBB)
                self.memory(STORE, kind_of(sym.type), sym.offset)
            else:
                self.get_local(i)
                self.put(0xBB)                              # f64.promote_f32
                self.set_local(sym.cell)
        self.body(fn)
        self.put(0x0B)
        head = bytearray()
        if self.framed:
            frame = (self.peak + 15) & ~15
            if frame > MAX_FRAME:
                raise AilError('E004', f"Function '{fn.name}' uses {frame} bytes of stack, the limit here is {MAX_FRAME}", fn.line, fn.col,
                               "use heap arrays: new i32[n], or a global")
            head += bytes((0x23, 0, TEE)) + unsigned(self.old) + b'\x41' + signed(frame) + bytes((0x6B, TEE)) + unsigned(self.frame) + b'\x24\0'
        groups = []
        for kind in self.locals:
            if groups and groups[-1][1] == kind:
                groups[-1][0] += 1
            else:
                groups.append([1, kind])
        head = unsigned(len(groups)) + b''.join(unsigned(n) + bytes((k,)) for n, k in groups) + bytes(head)
        shift = len(head)
        self.lines = [(at + shift, line) for at, line in self.lines]
        return head + bytes(self.out), b'', [(at + shift, *rest) for at, *rest in self.fixups]

    def body(self, fn):
        void = fn.ret == 'void'
        self.block(fn.body, True)
        if fn.name == 'main' and not void and not ends(fn.body):
            self.leave()
            self.number(0)
        elif not void:
            last = next((s for s in fn.body if ends([s])), None)      # what stands behind it was left out
            if not last or last is not fn.body[-1] or last.kind != 'ret':
                self.put(0x00)
        elif not (fn.body and ends(fn.body)):
            self.leave()
        elif fn.body[-1].kind != 'ret':
            self.put(0x00)

    def find_homes(self, n):
        if n.__class__ in (list, tuple):
            for x in n:
                self.find_homes(x)
        elif n.__class__ is Node:
            if n.kind == 'addr' and n.sym.place is None:
                self.homes.add(n.sym)
            for key, value in n.__dict__.items():
                if key not in ('fn', 'sym') and value.__class__ in (Node, list, tuple):
                    self.find_homes(value)

    def has_array(self, n):
        if n.__class__ in (list, tuple):
            return any(map(self.has_array, n))
        if n.__class__ is not Node:
            return False
        return n.kind == 'let' and bool(n.sym.array) or any(
            self.has_array(v) for k, v in n.__dict__.items() if k not in ('fn', 'sym') and v.__class__ in (Node, list, tuple))

    # --- output ---
    def put(self, *parts):
        for p in parts:
            if p.__class__ is int:
                self.out.append(p)
            else:
                self.out += p

    def fix(self, kind, target, how):
        self.fixups.append((len(self.out), kind, target, how))

    def number(self, v):
        self.put(0x41, signed(low(v)))

    def new_local(self, kind):
        self.locals.append(kind)
        return self.count + len(self.locals) - 1

    def temp(self, kind):
        free = self.free.setdefault(kind, [])
        return free.pop() if free else self.new_local(kind)

    def give(self, kind, *names):
        self.free[kind] += names

    def get_local(self, i):
        if self.out[-1:] and self.last_set == (len(self.out), i):   # set and then read: keep it on the stack
            at = len(self.out) - 1 - len(unsigned(i))
            self.out[at] = TEE
            self.last_set = None
            return
        self.put(GET, unsigned(i))

    last_set = None

    def set_local(self, i):
        self.put(SET, unsigned(i))
        self.last_set = len(self.out), i

    def memory(self, table, kind, offset):
        self.put(table[kind], 2, unsigned(offset))

    def room(self, size):
        at = self.cursor
        self.cursor += (size + 7) & ~7
        self.peak = max(self.peak, self.cursor)
        return at

    def at_line(self, line):
        if not self.lines or self.lines[-1][1] != line:
            self.lines.append((len(self.out), line))

    def label(self):
        """A place to jump to is known by how many blocks are open there."""
        self.depth += 1
        return self.depth

    def close(self):
        self.put(0x0B)
        self.last_set = None
        self.depth -= 1

    def jump(self, label, if_=False):
        self.put(0x0D if if_ else 0x0C, unsigned(self.depth - label))

    # --- statements ---
    def block(self, body, last=False):
        saved = self.cursor
        for i, s in enumerate(body):
            self.at_line(s.line)
            if self.main and s.kind in ('let', 'assign', 'expr') and self.makes(s):
                self.put(0x10)
                self.fix('fn', 'lib:__between', 'u')
            if s.kind == 'expr' and s.expr.kind == 'call' and s.expr.fn is self.own_main and not self.loops:
                self.safe_calls += 1
            if last and s.kind == 'ret' and i == len(body) - 1:
                self.stmt_ret(s, True)
            else:
                getattr(self, 'stmt_' + s.kind)(s)
            if ends([s]):
                break
        self.cursor = saved

    def makes(self, n):
        """Can memory be used up in it?"""
        if n.__class__ in (list, tuple):
            return any(map(self.makes, n))
        return n.__class__ is Node and (n.kind == 'new' or n.kind == 'call' and n.fn.kind != 'extern' or any(
            self.makes(v) for k, v in n.__dict__.items() if k not in ('fn', 'sym') and v.__class__ in (Node, list, tuple)))

    def stmt_let(self, s):
        sym = s.sym
        if not sym.array:
            if self.main and sym.type not in ('i32', 'bool', 'i64', 'f64', 'f32'):
                self.homes.add(sym)
            if sym in self.homes:
                sym.offset = self.room(8)
                self.get_local(self.frame)
                self.value(s.value)
                return self.memory(STORE, kind_of(sym.type), sym.offset)
            self.value(s.value)
            if 'cell' not in sym.__dict__:
                sym.cell = self.new_local(kind_of(sym.type))
            self.set_local(sym.cell)
            return self.learn(sym, s.value)
        item, count = sym.array
        size = item * count
        header = 8 if sym.escapes and sym.type != 'ptr' else 0
        sym.offset = self.room(header + size) + header
        if self.peak > MAX_FRAME:
            raise AilError('E004', f"Array '{sym.name}' does not fit the {MAX_FRAME}-byte stack limit of a function here", s.line, s.col,
                           "use the heap: new i32[n], or a global")
        if header:                                          # length, and capacity 0
            self.get_local(self.frame)
            self.put(0x42, signed(count))
            self.memory(STORE, I64, sym.offset - 8)
        if s.items is None or not s.full:
            if size <= 16:
                for at in range(0, size, 8 if size > 4 else 4):
                    self.get_local(self.frame)
                    wide = size - at >= 8
                    self.put(0x42 if wide else 0x41, 0)
                    self.memory(STORE, I64 if wide else I32, sym.offset + at)
            else:
                self.address(sym)
                self.number(0)
                self.number(size)
                self.put(b'\xFC\x0B\0')                      # memory.fill
        for i, value in enumerate(s.items or []):
            self.get_local(self.frame)
            self.value(value)
            self.store(value.type, item, sym.offset + item * i)

    def store(self, type_, size, offset):
        if size == 1:
            self.put(0x3A, 0, unsigned(offset))
        else:
            self.memory(STORE, kind_of(type_), offset)

    def learn(self, sym, value):
        """Is it known not to be null after this?"""
        while value.kind == 'cast':
            value = value.operand
        if value.kind in ('new', 'str') or value.kind == 'var' and value.sym in self.known:
            self.known.add(sym)
        else:
            self.known.discard(sym)

    def stmt_assign(self, s):
        if s.target.kind != 'var':
            return self.store_place(s.target, s.value)
        sym = s.target.sym
        if sym.place is not None:
            self.number(0)
            self.value(s.value)
            self.put(STORE[kind_of(sym.type)], 2)
            self.fix('global', sym.place, 'u')
        elif sym in self.homes:
            self.get_local(self.frame)
            self.value(s.value)
            self.memory(STORE, kind_of(sym.type), sym.offset)
        else:
            self.value(s.value)
            self.set_local(sym.cell)
            self.learn(sym, s.value)

    def stmt_expr(self, s):
        self.value(s.expr)
        if s.expr.type != 'void':
            self.put(0x1A)

    def stmt_assert(self, s):
        self.value(s.cond)
        self.put(0x45, WRONG)

    def leave(self):
        if self.framed:
            self.get_local(self.old)
            self.put(0x24, 0)

    def stmt_ret(self, s, last=False):
        if s.value is not None and self.fn.ret != 'void':  # the checker gives every main a result
            self.value(s.value)
        self.leave()
        if not last:
            self.put(0x0F)

    def stmt_if(self, s):
        if is_number(s.cond):
            return self.block(s.then if s.cond.value else s.other)
        self.value(s.cond)
        self.put(0x04, 0x40)
        self.label()
        before = self.known
        self.known = before | self.facts(s.cond, True)
        self.block(s.then)
        after = self.known if not ends(s.then) else None
        self.known = before | self.facts(s.cond, False)
        if s.other:
            self.put(0x05)
            self.last_set = None
            self.block(s.other)
        if ends(s.other):
            self.known = after if after is not None else before
        elif after is not None:
            self.known = self.known & after
        self.close()

    def facts(self, e, truth):
        """The variables that are not null if the condition is so."""
        if e.kind == 'un' and e.op == 'not':
            return self.facts(e.operand, not truth)
        if e.kind == 'bin' and e.op in ('and', 'or'):
            return self.facts(e.left, truth) | self.facts(e.right, truth) if truth == (e.op == 'and') else set()
        if e.kind == 'bin' and e.op == ('!=' if truth else '=='):
            for a, b in ((e.left, e.right), (e.right, e.left)):
                if a.kind == 'var' and self.is_local(a.sym) and is_number(b) and b.value == 0:
                    return {a.sym}
        return set()

    def is_local(self, sym):
        return sym.place is None and not sym.array and sym not in self.homes

    def forget(self, n):
        """Before a loop: what is assigned in it is not known any more."""
        if n.__class__ is list:
            for x in n:
                self.forget(x)
        elif n.__class__ is Node:
            if n.kind == 'assign' and n.target.kind == 'var':
                self.known.discard(n.target.sym)
            elif n.kind in ('if', 'while', 'for'):
                for part in ('then', 'other', 'body'):
                    self.forget(n.__dict__.get(part))

    @staticmethod
    def goes_on(body):
        """Is there a `continue` that belongs to this loop?"""
        return any(s.kind == 'continue' or s.kind == 'if' and (WebCodeGenerator.goes_on(s.then) or WebCodeGenerator.goes_on(s.other)) for s in body)

    def stmt_while(self, s):
        endless = is_number(s.cond)
        if endless and not s.cond.value:
            return
        self.known = set(self.known)
        self.forget(s.body)
        self.put(0x02, 0x40)
        done = self.label()
        self.put(0x03, 0x40)
        top = self.label()
        self.last_set = None
        before = self.known
        if not endless:
            self.refuse(s.cond)
            self.jump(done, True)
            self.known = before | self.facts(s.cond, True)
        self.loops.append((top, done))
        self.block(s.body)
        self.loops.pop()
        if not ends(s.body):
            self.jump(top)
        self.known = before
        self.close()
        self.close()
        if ends([s]):
            self.put(0x00)

    def refuse(self, e):
        """1 if the condition is false"""
        if e.kind == 'un' and e.op == 'not':
            return self.value(e.operand)
        self.value(e)
        self.put(0x45)

    def stmt_for(self, s):
        sym, limit = s.sym, None
        home = sym in self.homes
        if home:
            sym.offset = self.room(8)
            self.get_local(self.frame)
            self.value(s.start)
            self.memory(STORE, I32, sym.offset)
        else:
            if 'cell' not in sym.__dict__:
                sym.cell = self.new_local(I32)
            self.value(s.start)
            self.set_local(sym.cell)
        if not is_number(s.stop):
            limit = self.temp(I32)
            self.value(s.stop)
            self.set_local(limit)
        i = Node('var', s, sym=sym, type='i32')

        def test():
            self.value(i)
            self.get_local(limit) if limit is not None else self.number(s.stop.value)
            self.put(0x48)

        self.known = set(self.known)
        self.forget(s.body)
        before = self.known
        self.put(0x02, 0x40)
        done = self.label()
        if not (is_number(s.start) and limit is None and s.start.value < s.stop.value):
            test()
            self.put(0x45)
            self.jump(done, True)
        self.put(0x03, 0x40)
        top = self.label()
        self.last_set = None
        next_ = top
        if self.goes_on(s.body):
            self.put(0x02, 0x40)
            next_ = self.label()
        self.loops.append((next_, done))
        self.block(s.body)
        self.loops.pop()
        if next_ != top:
            self.close()
        self.at_line(s.line)
        if home:
            self.get_local(self.frame)
        self.value(i)
        self.number(1)
        self.put(0x6A)
        if home:
            self.memory(STORE, I32, sym.offset)
        else:
            self.set_local(sym.cell)
        test()
        self.jump(top, True)
        self.known = before
        self.close()
        self.close()
        if limit is not None:
            self.give(I32, limit)

    def stmt_break(self, s):
        self.jump(self.loops[-1][1])

    def stmt_continue(self, s):
        self.jump(self.loops[-1][0])

    # --- expressions ---
    def value(self, e):
        getattr(self, 'value_' + e.kind)(e)

    def value_num(self, e):
        if e.type == 'f64':
            self.put(0x44, struct.pack('<d', e.value))
        elif e.type == 'f32':
            self.put(0x43, struct.pack('<f', e.value))
        elif e.type == 'i64':
            self.put(0x42, signed(low(e.value, 64)))
        else:
            self.number(int(e.value))

    value_bool = value_num

    def value_str(self, e):
        text = utf8(e.value)
        self.put(0x41)
        if e.raw:
            self.fix('data', (text, 0), 's')
        else:                                               # length in front, like an array, and a final 0
            self.fix('data', (struct.pack('<ii', len(text), len(text)) + text + b'\0', 8), 's')

    def value_fnref(self, e):
        self.put(0x41)
        self.fix('fn', e.id, 'table')

    def address(self, sym, offset=0):
        if sym.place is not None:
            self.put(0x41)
            self.fix('global', sym.place, ('s', offset))
        else:
            self.get_local(self.frame)
            if sym.offset + offset:
                self.number(sym.offset + offset)
                self.put(0x6A)

    def value_addr(self, e):
        self.address(e.sym)

    def value_var(self, e):
        sym = e.sym
        if sym.array:
            self.address(sym)
        elif sym.place is not None:
            self.number(0)
            self.put(LOAD[kind_of(sym.type)], 2)
            self.fix('global', sym.place, 'u')
        elif sym in self.homes:
            self.get_local(self.frame)
            self.memory(LOAD, kind_of(sym.type), sym.offset)
        else:
            self.get_local(sym.cell)

    def value_un(self, e):
        kind = kind_of(e.operand.type)
        if e.op == 'not':
            self.value(e.operand)
            self.put(0x50 if kind == I64 else 0x45)
        elif kind == F64:
            self.value(e.operand)
            self.put(0x9A)
        elif e.op == '-':
            self.put(0x42 if kind == I64 else 0x41, 0)
            self.value(e.operand)
            self.put(OPS[kind]['-'])
        else:
            self.value(e.operand)
            self.put(0x42 if kind == I64 else 0x41, 0x7F, OPS[kind]['^'])

    def value_convert(self, e):
        self.value(e.operand)
        wide = e.operand.type == 'i64'
        if e.type == 'f64':
            self.put(0xB9 if wide else 0xB7)
        elif e.type == 'i64' and not wide:
            self.put(0xAC)

    def value_widen(self, e):
        self.value(e.operand)
        self.put(0xBB)

    def value_narrow(self, e):
        self.value(e.operand)
        self.put(0xB6)

    def value_cast(self, e):
        self.value(e.operand)
        a, b = kind_of(e.operand.type), kind_of(e.type)
        if a != b:
            self.put(0xA7 if a == I64 else 0xAD)

    def value_truncate(self, e):
        self.value(e.operand)
        if e.operand.type == 'f64':
            self.put(0xFC, 6 if e.type == 'i64' else 2)      # what does not fit becomes the largest number, no error
        elif e.type != 'i64':
            self.put(0xA7)

    def value_pick(self, e):
        self.value(e.cond)
        self.put(0x04, kind_of(e.type))
        self.label()
        before = self.known
        self.known = before | self.facts(e.cond, True)
        self.value(e.left)
        self.put(0x05)
        self.last_set = None
        self.known = before | self.facts(e.cond, False)
        self.value(e.right)
        self.known = before
        self.close()

    def truth(self, e):
        self.value(e)
        if kind_of(e.type) == I64:
            self.put(0x42, 0, 0x52)
        elif e.type != 'bool':
            self.put(0x45, 0x45)

    def value_bin(self, e):
        op, a, b = e.op, e.left, e.right
        if op in ('and', 'or'):
            self.truth(a)
            self.put(0x04, I32)
            self.label()
            before = self.known
            if op == 'or':
                self.number(1)
                self.put(0x05)
            self.last_set = None
            self.known = before | self.facts(a, op == 'and')
            self.truth(b)
            if op == 'and':
                self.put(0x05)
                self.number(0)
            self.known = before
            self.close()
            return
        kind = kind_of(a.type)
        if op in COMPARE[I32]:
            if is_number(b) and b.value == 0 and op == '==' and kind != F64:
                self.value(a)
                self.put(0x50 if kind == I64 else 0x45)
                return
            self.value(a)
            self.value(b)
            self.put(COMPARE[kind][op])
            return
        self.on_line(e)
        if kind == F64:
            if op == '*' and b.kind == 'num' and b.value == -1:
                self.value(a)
                self.put(0x9A)
                return
            self.value(a)
            self.value(b)
            if op == '%':
                self.put(0x10)
                self.fix('import', ('msvcrt.dll', 'fmod'), ('call', ('f64', 'f64'), 'f64'))
            else:
                self.put(OPS[F64][op])
            return
        self.value(a)
        self.value(b)
        if kind == I64 and kind_of(b.type) != I64:
            self.put(0xAC)
        elif kind != I64 and kind_of(b.type) == I64:
            self.put(0xA7)
        self.put(OPS[kind][op])

    def on_line(self, e):
        if e.line:
            self.at_line(e.line)

    # --- memory ---
    def value_load(self, e):
        offset = self.spot(e.ptr)
        self.memory(LOAD, I32, offset)

    def value_store(self, e):
        offset = self.spot(e.ptr)
        self.value(e.value)
        self.memory(STORE, I32, offset)

    def spot(self, p):
        """Put an address on the stack; return what is to be added to it."""
        if p.kind == 'bin' and p.op == '+' and is_number(p.right) and p.right.value >= 0 and p.left.kind != 'num':
            self.value(p.left)
            return int(p.right.value)
        self.value(p)
        return 0

    def value_put(self, e):
        self.store_place(e.target, e.value)

    def value_new(self, e):
        """Allocate, then store each part at its offset."""
        self.value(e.memory)
        parts = [(at, v) for at, v in e.parts if not (v.kind in ('num', 'bool') and not v.value and str(v.value)[0] != '-')]
        if not parts:
            return
        t = self.temp(I32)
        self.set_local(t)
        for at, value in parts:
            self.get_local(t)
            self.value(value)
            self.store(value.type, 1 if e.type == 'ptr' else 4, at)
        self.get_local(t)
        self.give(I32, t)

    # --- elements and fields ---
    def quiet(self, e):
        """Nothing that happens in between can change it."""
        return e.kind in ('num', 'bool', 'str', 'fnref') or e.kind == 'var' and (bool(e.sym.array) or self.is_local(e.sym))

    def hold(self, e, taken):
        """The local that holds the value: its own if it is a variable."""
        if e.kind == 'var' and self.is_local(e.sym):
            return e.sym.cell
        self.value(e)
        t = self.temp(I32)
        taken.append(t)
        self.set_local(t)
        return t

    def locate(self, e, base=None, index=None):
        """Put the address of an element or field on the stack and return the offset to add, or ('global', name, offset).
        `base` and `index` are locals if they have been calculated already."""
        self.on_line(e)
        if e.kind == 'field':
            sym = e.base.sym if e.base.kind == 'var' and self.is_local(e.base.sym) else None
            self.get_local(base) if base is not None else self.value(e.base)
            if sym in self.known or e.base.kind == 'new':
                return e.offset
            if sym is not None:
                self.known = self.known | {sym}
            self.number(1)                                  # null - 1 + ... lies beyond all memory: the browser stops there
            self.put(0x6B)
            return e.offset + 1
        size, sym = e.size, e.base.sym if e.base.kind == 'var' and e.base.sym.array else None
        taken = []
        fixed = is_number(e.index)
        if sym is not None:
            if fixed:
                at = int(e.index.value) * size
                if sym.place is not None:
                    self.number(0)
                    return 'global', sym.place, at
                self.get_local(self.frame)
                return sym.offset + at
            i = index if index is not None else self.hold(e.index, taken)
            self.get_local(i)
            self.number(sym.array[1])
            self.put(0x4F, WRONG)                           # unsigned >=
            self.scaled(i, size)
            self.give(I32, *taken) if taken else None
            if sym.place is not None:
                return 'global', sym.place, 0
            self.get_local(self.frame)
            self.put(0x6A)
            return sym.offset
        if not e.checked:
            if base is not None:
                self.get_local(base)
            else:
                self.value(e.base)
            if fixed and e.index.value >= 0:
                return int(e.index.value) * size
            if index is not None:
                self.scaled(index, size)
            else:
                self.value(e.index)
                if size > 1:
                    self.number(size.bit_length() - 1)
                    self.put(0x74)
            self.put(0x6A)
            return 0
        b = base if base is not None else self.hold(e.base, taken)
        i = None
        if not fixed:
            i = index if index is not None else self.hold(e.index, taken)
        text = e.base.type == 'str'                         # s[len(s)] is the final 0
        self.get_local(i) if i is not None else self.number(e.index.value)
        self.get_local(b)
        self.number(8)
        self.put(0x6B)
        self.memory(LOAD, I32, 0)                           # its length lies in front; of null it lies beyond all memory
        self.put(0x4B if text else 0x4F)
        if text:
            self.put(WRONG)
        else:                                               # out of range, or it has moved to grow
            self.put(0x04, 0x40)
            self.label()
            self.last_set = None
            self.get_local(b)
            self.get_local(i) if i is not None else self.number(e.index.value)
            self.put(0x10)
            self.fix('fn', 'lib:__at', 'u')
            self.set_local(b)
            self.close()
        self.get_local(b)
        offset = 0
        if i is None:
            offset = int(e.index.value) * size
        else:
            self.scaled(i, size)
            self.put(0x6A)
        if taken:
            self.give(I32, *taken)
        return offset

    def scaled(self, i, size):
        self.get_local(i)
        if size > 1:
            self.number(size.bit_length() - 1)
            self.put(0x74)

    def access(self, load, type_, size, offset):
        kind = kind_of(type_)
        if size == 1:
            self.put(0x2D if load else 0x3A, 0)
        else:
            self.put((LOAD if load else STORE)[kind], 2)
        if offset.__class__ is tuple:
            self.fix('global', offset[1], ('u', offset[2]))
        else:
            self.put(unsigned(offset))

    def value_index(self, e):
        self.access(True, e.type, e.size, self.locate(e))

    value_field = value_index

    def store_place(self, target, value):
        nodes = [target.base] + ([target.index] if target.kind == 'index' else [])
        if target.kind == 'field' or not has_call(value):
            offset = self.locate(target)
            self.value(value)
        else:                                               # the call may make the array longer: look afterwards
            taken, base, index = [], None, None
            if not all(map(self.quiet, nodes)):
                if not (target.base.kind == 'var' and target.base.sym.array):
                    base = self.hold(target.base, taken)
                if not is_number(target.index):
                    index = self.hold(target.index, taken)
            kind = kind_of(value.type)
            self.value(value)
            t = self.temp(kind)
            self.set_local(t)
            offset = self.locate(target, base, index)
            self.get_local(t)
            self.give(kind, t)
            if taken:
                self.give(I32, *taken)
        self.access(False, value.type, target.size, offset)

    # --- calls ---
    def value_call(self, e):
        fn = e.fn
        if fn.kind == 'value':
            params, ret = fn_parts(e.target.type)
            t = None
            if not self.quiet(e.target):
                self.value(e.target)
                t = self.temp(I32)
                self.set_local(t)
            for a in e.args:
                self.value(a)
            self.get_local(t) if t is not None else self.value(e.target)
            self.on_line(e)
            self.put(0x11)
            self.fix('type', (tuple(params), ret), 'u')
            self.put(0)
            if t is not None:
                self.give(I32, t)
            return
        if fn.kind != 'extern':
            for a in e.args:
                self.value(a)
            self.on_line(e)
            self.put(0x10)
            self.fix('fn', fn.id, 'u')
            return
        if fn.dll == 'wasm':                                # instructions given in hexadecimal digits
            for a in e.args:
                self.value(a)
            self.put(bytes.fromhex(fn.symbol))
            return
        if fn.symbol == 'wglGetProcAddress':                # a function of the graphics card: known while compiling
            name = e.args[0]
            if name.kind != 'str':
                raise AilError('E020', "for the browser the name of a graphics function has to be a constant", e.line, e.col)
            if name.value[:3] == 'wgl':
                self.number(0)
            elif fn.ret[-1:] != ';':
                self.number(1)
            else:
                params, ret = fn_parts(fn.ret)
                self.put(0x41)
                self.fix('import', ('opengl32.dll', name.value), ('table', tuple(params), ret))
            return
        for a in e.args:
            self.value(a)
        self.on_line(e)
        self.put(0x10)
        self.fix('import', (fn.dll, fn.symbol), ('call', tuple(fn.types), fn.ret))


# --- library ---
def read(name):
    with open(os.path.join(RUNTIME, name), encoding='utf-8') as f:
        return f.read()


def without(source, names):
    """The text without these functions."""
    for name in names:
        source, n = re.subn(rf'^fn {re.escape(name)}\(.*\n(?:(?:[ \t#][^\n]*)?\n)*end\n|^fn {re.escape(name)}\([^\n]*\n', '\n', source, count=1, flags=re.M)
        if not n:
            raise ValueError(name)
    return source


def library():
    from ailc02 import own_machine
    usual = own_machine(read('prelude.ail'))
    a, b = usual.index('# --- memory ---'), usual.index('# --- hashing ---')
    usual = usual[:a] + usual[b:usual.index('# --- a browser')]
    usual = without(usual, ['wide', 'from_wide', '__open', 'read_file', 'write_file', 'args', 'time_ms', 'sleep'])
    for name, code in (('sqrt', '9F'), ('floor', '9C'), ('ceil', '9B')):
        usual = re.sub(rf'^extern {name} "msvcrt.dll"', f'extern {name} "wasm" "{code}"', usual, flags=re.M)
    usual = usual.replace('__seed = __GetTickCount() | 1', '__seed = __web_seed() | 1')
    chip = read('chip.ail')
    memory = chip[chip.index('# --- memory ---'):chip.index('# --- console and time ---')]
    memory = without(memory, ['__get', '__collect', '__no_memory', '__grow'])
    memory = memory.replace('count > 0xFFFFFF / each', 'count > 0x3FFFFFFF / each')
    numbers = read('uefi.ail')
    numbers = numbers[numbers.index('fn __os__i64toa'):numbers.index('# A number in two parts')]
    return usual + memory + read('web.ail') + numbers


# --- linker ---
def begin_code(names):
    code, fixups = bytearray(b'\0'), []
    for name in names:
        code.append(0x10)
        fixups.append((len(code), 'fn', name, 'u'))
    code.append(0x0B)
    return ('', (), 'void', (), False, bytes(code), b'', fixups)


def start_code(main, ret):
    """Runs a main that the program wrote itself."""
    return '', (), 'i32', (), False, b'\0\x10' + (b'\x41\0' if ret == 'void' else b'') + b'\x0B', b'', ((2, 'fn', main, 'u'),)


def given(target, entries):
    """What answers a call of a Windows function here: a function of web.ail if there is one, else JavaScript."""
    name = 'lib:__os_' + target[1]
    return name if name in entries else None


def section(number, data):
    return bytes((number,)) + unsigned(len(data)) + data


def vector(items):
    return unsigned(len(items)) + b''.join(items)


def link(entries, storage, main, begin=None, functions=None):
    """A module of WebAssembly. `functions` receives (start, end, name, [(offset, line)]) of each function."""
    roots = ([begin] if begin else []) + [main] + [n for n in EXPORTS if n in entries]
    order, seen, imports, table, types = list(roots), set(roots), {}, [], {}

    def type_of(params, ret):
        return types.setdefault((tuple(map(kind_of, params)), None if ret == 'void' else kind_of(ret)), len(types))

    for name in order:                                      # grows while iterating
        for _, kind, target, how in entries[name][7]:
            if kind == 'import':
                own = given(target, entries)
                if own:
                    target, kind = own, 'fn'
                elif target[1] not in imports:
                    imports[target[1]] = tuple('i32' if t == 'i64' else t for t in how[1]), how[2]
            if kind == 'fn' and target not in seen:
                seen.add(target)
                order.append(target)
    bridges = {}                                            # JavaScript has no plain numbers of 64 bits: these make them shorter
    for name in order:
        for _, kind, target, how in entries[name][7]:
            if kind == 'import' and 'i64' in how[1] and not given(target, entries):
                bridges[target[1]] = how[1], how[2]
    numbers = {('js', n): i for i, n in enumerate(imports)}
    numbers.update({n: len(imports) + i for i, n in enumerate([*order, *(('bridge', n) for n in bridges)])})

    # Where texts and variables lie.
    texts, positions, used = bytearray(), {}, {}
    for name in order:
        for _, kind, target, how in entries[name][7]:
            if kind == 'data' and target[0] not in positions:
                found = texts.find(target[0]) if len(texts) < 65536 else -1
                if found < 0 or found % 4:
                    texts += bytes(-len(texts) % 4)
                    found = len(texts)
                    texts += target[0]
                positions[target[0]] = found
            elif kind == 'global':
                used[target] = True
    texts += bytes(-len(texts) % 8)
    filled = [n for n in used if any(storage[n][1] + storage[n][2]) or n in FILLED]
    data, places, at = bytearray(texts), {}, STACK + len(texts)
    variables = at
    for name in filled + [n for n in used if n not in set(filled)]:
        size, header, initial = storage[name]
        at = (at + 7) & ~7
        if name in filled or header:
            data = data.ljust(at - STACK, b'\0') + header + initial
        places[name] = at + len(header)
        at += len(header) + size
    free = (at + 15) & ~15
    for name, value in (('lib:__free_from', free), ('lib:__data_from', variables), ('lib:__data_to', free)):
        if name in places:
            data[places[name] - STACK:places[name] - STACK + 4] = struct.pack('<I', value)

    def slot(n):
        if n not in table:
            table.append(n)
        return table.index(n) + 1                           # 0 is null

    bodies, spans = [], []
    for name in order:
        code, fixups = entries[name][5], entries[name][7]
        out, last, moved = bytearray(), 0, []
        for spot, kind, target, how in fixups:
            out += code[last:spot]
            last = spot
            own = given(target, entries) if kind == 'import' else target if kind == 'fn' else None
            if own is not None:
                table_too = how == 'table' or how[0] == 'table'
                out += signed(slot(numbers[own])) if table_too else unsigned(numbers[own])
            elif kind == 'import':
                number = numbers['bridge' if 'i64' in how[1] else 'js', target[1]]
                out += signed(slot(number)) if how[0] == 'table' else unsigned(number)
            elif kind == 'type':
                out += unsigned(type_of(*target))
            elif kind == 'data':
                out += signed(STACK + positions[target[0]] + target[1])
            else:
                how, offset = how if how.__class__ is tuple else (how, 0)
                out += (signed if how == 's' else unsigned)(places[target] + offset)
            moved.append((spot, len(out)))
        out += code[last:]
        bodies.append(unsigned(len(out)) + out)
        spans.append((name, len(out), moved))
    for name, (params, ret) in bridges.items():
        code = b'\0' + b''.join(bytes((GET, i)) + (b'\xA7' if t == 'i64' else b'') for i, t in enumerate(params))
        code += b'\x10' + unsigned(numbers[('js', name)]) + b'\x0B'
        bodies.append(unsigned(len(code)) + code)

    signatures = [type_of(entries[n][1], 'i32' if n == main else entries[n][2]) for n in order] + [type_of(*bridges[n]) for n in bridges]
    brought = [b'\3ail' + unsigned(len(n)) + n.encode() + b'\0' + unsigned(type_of(*imports[n])) for n in imports]
    exports = [(EXPORTS[n], 0, numbers[n]) for n in order if n in EXPORTS] + [('main', 0, numbers[main]), ('memory', 2, 0)]
    if begin:
        exports.append(('begin', 0, numbers[begin]))
    if table:
        exports.append(('table', 1, 0))
    pages = (free >> 16) + 2
    while data and not data[-1]:
        data.pop()
    parts = [
        section(1, vector([b'\x60' + vector([bytes((k,)) for k in a]) + (b'\0' if r is None else bytes((1, r))) for a, r in types])),
        section(2, vector(brought)),
        section(3, vector([unsigned(t) for t in signatures])),
        section(4, b'\1\x70\0' + unsigned(len(table) + 1)),
        section(5, b'\1\0' + unsigned(pages)),
        section(6, b'\1\x7F\1\x41' + signed(STACK) + b'\x0B'),
        section(7, vector([unsigned(len(n)) + n.encode() + bytes((k,)) + unsigned(i) for n, k, i in exports])),
        section(9, b'\1\0\x41\1\x0B' + vector([unsigned(n) for n in table])) if table else b'',
    ]
    before = b'\0asm\1\0\0\0' + b''.join(parts)
    code = vector(bodies)
    if functions is not None:
        at = len(before) + 1 + len(unsigned(len(code))) + len(unsigned(len(bodies)))
        for (name, size, moved), body in zip(spans, bodies):
            at += len(body)
            functions.append((at - size, at, name, moved))
    return before + section(10, code) + section(11, b'\1\0\x41' + signed(STACK) + b'\x0B' + unsigned(len(data)) + data)


FILLED = {'lib:__free_from', 'lib:__data_from', 'lib:__data_to'}


def moved_lines(lines, moved):
    """The lines of a function in its linked code: the numbers that the linker put in have moved them."""
    out, shift, i = [], 0, 0
    for spot, line in lines:
        while i < len(moved) and moved[i][0] < spot:
            shift = moved[i][1] - moved[i][0]
            i += 1
        out.append((spot + shift, line))
    return out


# --- the page ---
def known():
    """The functions that web.js has."""
    source = read('web.js')
    return set(re.findall(r'^    (\w+)(?:\(|:)', source[source.index('// --- functions ---'):source.index('// --- end of functions ---')], re.M))


def squeezed(source):
    """JavaScript without comments and indentation."""
    lines = (re.sub(r'(^|\s)//.*$', '', line).strip() for line in source.split('\n'))
    return '\n'.join(line for line in lines if line)


def page(module, title, files=None):
    """One .html file with everything in it, which also works without a server."""
    data = base64.b64encode(gzip.compress(module, 9, mtime=0)).decode()
    named = json.dumps({n: base64.b64encode(d).decode() for n, d in (files or {}).items()})
    title = title.replace('&', '&amp;').replace('<', '&lt;')
    return (f'''<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>html,body{{margin:0;height:100%;background:#000;overflow:hidden}}canvas{{display:block;width:100%;height:100%;touch-action:none}}</style></head>
<body><canvas id="ail"></canvas><script>
{squeezed(read('web.js'))}
const unpack=t=>Uint8Array.from(atob(t),c=>c.charCodeAt(0)),files={named};
for(const n in files)files[n]=unpack(files[n]);
new Response(new Blob([unpack('{data}')]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
.then(b=>ailStart(document.getElementById('ail'),b,{{files}})).then(p=>window.ail=p);
</script></body></html>
''').encode()
