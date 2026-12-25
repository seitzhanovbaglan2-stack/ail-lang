"""AIL code generator for small RISC-V chips (RV32IMAC, such as the ESP32-C6): one checked function -> machine code.

Addresses are 4 bytes. An i64 or f64 lives in two registers, low half first. These chips calculate no f64 themselves,
so that is done by functions of runtime/chip.ail. The most used variables have registers: s0 to s11, which calls
preserve, or, in a function that calls nothing, also some that need no saving. `get(e)` returns the registers that hold
a value; `into(e, dst)` puts it into given ones, and if those belong to a variable, only its last instruction writes them.
Whatever has to survive a call lies on the stack, so no other register is in use when one is made.

Frame, from SP up: arguments beyond the eighth register, single variables and temporaries, arrays, saved registers.
"""
import struct

from checker import MAX_FRAME, has_call, is_number, terminates
from function_codegen import FunctionCodeGenerator
from function_parser import AilError, Node, utf8

ZERO, RA, SP, GP, LIMIT, LINK, SCRATCH = 0, 1, 2, 3, 4, 5, 31     # LIMIT (tp): where the stack ends; LINK (t0): for helpers
ARGS = list(range(10, 18))                                          # a0 to a7
TEMPS = [15, 14, 13, 12, 11, 10, 16, 17, 6, 7, 28, 29, 30]          # the first six have the shortest instructions
SAVED = [8, 9, *range(18, 28)]
EQ, NE, LT, GE, LTU, GEU = 0, 1, 4, 5, 6, 7
BRANCH = {'==': EQ, '!=': NE, '<': LT, '>=': GE}
OPPOSITE = {'==': '!=', '!=': '==', '<': '>=', '>=': '<', '>': '<=', '<=': '>'}
SWAPPED = {'<': '>', '>': '<', '<=': '>=', '>=': '<=', '==': '==', '!=': '!='}
OPS = {'+': (0, 0), '-': (0x20, 0), '<<': (0, 1), '>>': (0x20, 5), '^': (0, 4), '|': (0, 6), '&': (0, 7),
       '*': (1, 0), '/': (1, 4), '%': (1, 6)}                       # funct7, funct3
SOFT = {'+': 'add', '-': 'sub', '*': 'mul', '/': 'div', '%': 'rem'}
INDEX, ASSERT, NULL, DIVISION, STACK = range(1, 6)                  # why a program stops; see __stopped in chip.ail
SAME = '8280'                                                       # the machine code of a function that gives back what it gets


def words(type_):
    return 2 if type_ in ('i64', 'f64') else 1


def signed(v):
    return (v + 0x80000000 & 0xFFFFFFFF) - 0x80000000


def short(v):
    return -2048 <= v < 2048


def upper(v):
    """What LUI has to load, so that a signed 12-bit number can add the rest."""
    return (v + 0x800 & 0xFFFFFFFF) >> 12


def lower(v):
    return (v + 0x800 & 0xFFF) - 0x800


# --- instructions ---
def R(f7, f3, rd, a, b):
    return f7 << 25 | b << 20 | a << 15 | f3 << 12 | rd << 7 | 0x33


def I(f3, rd, a, v, op=0x13):
    return (v & 0xFFF) << 20 | a << 15 | f3 << 12 | rd << 7 | op


def S(f3, b, a, v):
    return (v >> 5 & 127) << 25 | b << 20 | a << 15 | f3 << 12 | (v & 31) << 7 | 0x23


def U(rd, v):
    return (v & 0xFFFFF) << 12 | rd << 7 | 0x37


def B(f3, a, b, v):
    return (v >> 12 & 1) << 31 | (v >> 5 & 63) << 25 | b << 20 | a << 15 | f3 << 12 | (v >> 1 & 15) << 8 | (v >> 11 & 1) << 7 | 0x63


def J(rd, v):
    return (v >> 20 & 1) << 31 | (v >> 1 & 1023) << 21 | (v >> 11 & 1) << 20 | (v >> 12 & 255) << 12 | rd << 7 | 0x6F


def low8(*registers):
    return all(8 <= r < 16 for r in registers)


def squeeze(w):
    """The 2-byte form of an instruction, or None."""
    op, rd, f3, a, b, f7 = w & 127, w >> 7 & 31, w >> 12 & 7, w >> 15 & 31, w >> 20 & 31, w >> 25
    v = (w >> 20) - (w >> 31 << 12)
    if op == 0x13:
        if f3 == 0 and rd:
            if a == 0 and -32 <= v < 32:
                return 0x4001 | (v >> 5 & 1) << 12 | rd << 7 | (v & 31) << 2
            if v == 0 and a:
                return 0x8002 | rd << 7 | a << 2
            if a == rd and -32 <= v < 32:
                return 0x0001 | (v >> 5 & 1) << 12 | rd << 7 | (v & 31) << 2
            if a == rd == SP and v % 16 == 0 and -512 <= v < 512:
                return 0x6101 | (v >> 9 & 1) << 12 | (v >> 4 & 1) << 6 | (v >> 6 & 1) << 5 | (v >> 7 & 3) << 3 | (v >> 5 & 1) << 2
            if a == SP and low8(rd) and v % 4 == 0 and 0 < v < 1024:
                return (v >> 4 & 3) << 11 | (v >> 6 & 15) << 7 | (v >> 2 & 1) << 6 | (v >> 3 & 1) << 5 | (rd - 8) << 2
        elif f3 == 1 and rd == a and rd and b:
            return 0x0002 | rd << 7 | b << 2
        elif f3 == 5 and rd == a and low8(rd) and b:
            return 0x8001 | (f7 >> 5) << 10 | (rd - 8) << 7 | b << 2
        elif f3 == 7 and rd == a and low8(rd) and -32 <= v < 32:
            return 0x8801 | (v >> 5 & 1) << 12 | (rd - 8) << 7 | (v & 31) << 2
    elif op == 0x33:
        if f7 == f3 == 0 and rd:
            if a == 0 and b:
                return 0x8002 | rd << 7 | b << 2
            if b == 0 and a:
                return 0x8002 | rd << 7 | a << 2
            if rd == b:
                a, b = b, a
            if rd == a and b:
                return 0x9002 | rd << 7 | b << 2
        kind = {(0x20, 0): 0, (0, 4): 1, (0, 6): 2, (0, 7): 3}.get((f7, f3))
        if kind is not None:
            if kind and rd == b:
                a, b = b, a
            if rd == a and low8(rd, b):
                return 0x8C01 | (rd - 8) << 7 | kind << 5 | (b - 8) << 2
    elif op == 0x37:
        v = (w >> 12) - (w >> 31 << 20)
        if rd not in (0, 2) and v and -32 <= v < 32:
            return 0x6001 | (v >> 5 & 1) << 12 | rd << 7 | (v & 31) << 2
    elif op == 0x03 and f3 == 2 and v >= 0 and v % 4 == 0:
        if a == SP and rd and v < 256:
            return 0x4002 | (v >> 5 & 1) << 12 | rd << 7 | (v >> 2 & 7) << 4 | (v >> 6 & 3) << 2
        if low8(rd, a) and v < 128:
            return 0x4000 | (v >> 3 & 7) << 10 | (a - 8) << 7 | (v >> 2 & 1) << 6 | (v >> 6 & 1) << 5 | (rd - 8) << 2
    elif op == 0x23 and f3 == 2:
        v = f7 << 5 | rd
        if a == SP and v % 4 == 0 and v < 256:
            return 0xC002 | (v >> 2 & 15) << 9 | (v >> 6 & 3) << 7 | b << 2
        if low8(a, b) and v % 4 == 0 and v < 128:
            return 0xC000 | (v >> 3 & 7) << 10 | (a - 8) << 7 | (v >> 2 & 1) << 6 | (v >> 6 & 1) << 5 | (b - 8) << 2
    elif op == 0x67 and v == 0 and a and rd in (0, 1):
        return 0x8002 | rd << 12 | a << 7
    return None


class Assembler:
    """Collects instructions; `finish` chooses the sizes of jumps. An address that the linker has to fill in is
    ('fix', instruction, kind, target, (how, offset))."""
    def __init__(self):
        self.items, self.labels = [], 0

    def put(self, word):
        c = squeeze(word)
        self.items.append(word.to_bytes(4, 'little') if c is None else c.to_bytes(2, 'little'))

    def fix(self, word, kind, target, how, offset=0):
        self.items.append(('fix', word, kind, target, (how, offset)))

    def label(self):
        self.labels += 1
        return self.labels

    def place(self, label):
        self.items.append(('label', label))

    def jump(self, label):
        self.items.append(('jump', label))

    def when(self, f3, a, b, label):
        """Branch to `label` if a and b compare so."""
        self.items.append(('branch', f3, a, b, label))

    def li(self, rd, v):
        v = signed(v)
        if short(v):
            return self.put(I(0, rd, ZERO, v))
        self.put(U(rd, upper(v)))
        if lower(v):
            self.put(I(0, rd, rd, lower(v)))

    def mv(self, rd, a):
        if rd != a:
            self.put(I(0, rd, a, 0))

    def addi(self, rd, a, v):
        v = signed(v)
        if short(v):
            if v or rd != a:
                self.put(I(0, rd, a, v))
        elif -4096 <= v < 4095 and rd != a:
            self.put(I(0, rd, a, v // 2))
            self.put(I(0, rd, rd, v - v // 2))
        else:
            self.li(SCRATCH, v)
            self.put(R(0, 0, rd, a, SCRATCH))

    def op(self, op, rd, a, b):
        self.put(R(*OPS[op], rd, a, b))

    def near(self, base, v):
        """A base and an offset that an instruction can hold."""
        if short(v):
            return base, v
        self.put(U(SCRATCH, upper(v)))
        self.put(R(0, 0, SCRATCH, SCRATCH, base))
        return SCRATCH, lower(v)

    def lw(self, rd, base, v=0):
        base, v = self.near(base, v)
        self.put(I(2, rd, base, v, 0x03))

    def sw(self, r, base, v=0):
        base, v = self.near(base, v)
        self.put(S(2, r, base, v))

    def la(self, rd, kind, target, offset=0):
        self.fix(U(rd, 0), kind, target, 'high', offset)
        self.fix(I(0, rd, rd, 0), kind, target, 'low', offset)

    def call(self, name, link=RA):
        self.fix(J(link, 0), 'fn', name, 'jump')

    def ret(self):
        self.put(I(0, ZERO, RA, 0, 0x67))

    def finish(self, last=None, tail=b''):
        """(code, fixups, [(offset, line)]). Jumps to the label `last` become `tail` if it is one short instruction."""
        items = [tail if tail and i.__class__ is tuple and i[0] == 'jump' and i[1] == last else i for i in self.items]
        sizes = [len(i) if i.__class__ is bytes else 4 if i[0] == 'fix' else 0 for i in items]
        moves = [n for n, i in enumerate(items) if i.__class__ is tuple and i[0] in ('jump', 'branch')]
        numbers = {i[1]: n for n, i in enumerate(items) if i.__class__ is tuple and i[0] == 'label'}
        while True:
            at, starts, labels = 0, [], {}
            for i, size in zip(items, sizes):
                starts.append(at)
                if i.__class__ is tuple and i[0] == 'label':
                    labels[i[1]] = at
                at += size
            grown = False
            for n in moves:
                i, size = items[n], sizes[n]
                far = labels[i[-1]] - starts[n]
                if size == 0 and far == 0 and numbers[i[-1]] > n:      # to the next instruction
                    continue
                if i[0] == 'jump':
                    need = 2 if -2048 <= far <= 2046 else 4
                elif i[1] in (EQ, NE) and i[3] == ZERO and low8(i[2]) and -256 <= far <= 254:
                    need = 2
                else:
                    need = 4 if -4096 <= far <= 4094 else 8
                if need > size:
                    sizes[n], grown = need, True
            if not grown:
                break
        out, fixups, lines = bytearray(), [], []
        for n, (i, size) in enumerate(zip(items, sizes)):
            if i.__class__ is bytes:
                out += i
            elif i[0] == 'fix':
                fixups.append((len(out), i[2], i[3], i[4]))
                out += i[1].to_bytes(4, 'little')
            elif i[0] == 'line':
                lines.append((len(out), i[1]))
            elif i[0] != 'label' and size:
                far = labels[i[-1]] - starts[n]
                if i[0] == 'jump' and size == 2:
                    out += (0xA001 | (far >> 11 & 1) << 12 | (far >> 4 & 1) << 11 | (far >> 8 & 3) << 9 | (far >> 10 & 1) << 8 | (far >> 6 & 1) << 7
                            | (far >> 7 & 1) << 6 | (far >> 1 & 7) << 3 | (far >> 5 & 1) << 2).to_bytes(2, 'little')
                elif i[0] == 'jump':
                    out += J(ZERO, far).to_bytes(4, 'little')
                elif size == 2:
                    out += ((0xC001 if i[1] == EQ else 0xE001) | (far >> 8 & 1) << 12 | (far >> 3 & 3) << 10 | (i[2] - 8) << 7
                            | (far >> 6 & 3) << 5 | (far >> 1 & 3) << 3 | (far >> 5 & 1) << 2).to_bytes(2, 'little')
                elif size == 4:
                    out += B(i[1], i[2], i[3], far).to_bytes(4, 'little')
                else:
                    out += B(i[1] ^ 1, i[2], i[3], 8).to_bytes(4, 'little') + J(ZERO, far - 4).to_bytes(4, 'little')
        return bytes(out), fixups, lines


class TooLong(AilError):
    pass


class ChipCodeGenerator(Assembler, FunctionCodeGenerator):
    def __init__(self, file=0, far=False, limit=MAX_FRAME):
        Assembler.__init__(self)
        self.file, self.far, self.limit = file, far, limit      # far: too many global variables to reach them all from GP

    def generate(self, fn):
        """(code, b'', fixups); self.lines says which code belongs to which line."""
        try:
            return self.attempt(fn, 6, 6)
        except TooLong:                                    # leave all registers that need no saving to calculations
            return self.attempt(fn, 0, 10)

    def attempt(self, fn, lent, spare):
        self.lent, self.spare = lent, spare
        self.items, self.labels, self.loops, self.traps, self.stubs = [], 0, [], {}, []
        self.fn, self.line, self.out = fn, fn.line, 0
        types = ['f32' if s.narrow else s.type for s in fn.symbols]
        self.leaf = not (self.walk(fn.body) | any(s.narrow for s in fn.symbols))
        self.cursor = self.peak = self.out
        self.array_cursor = self.array_peak = 0
        places, _ = self.layout(types)
        saved = self.assign_registers(fn, places)
        for sym in fn.symbols:
            if sym.register is None:
                sym.offset = self.alloc(words(sym.type))
        self.epilogue = self.label()
        self.at_line(fn.line)
        self.block(fn.body)
        if fn.name == 'main' and not terminates(fn.body):
            self.li(10, 0)
        self.place(self.epilogue)
        body, self.items = self.items, []

        array_base = (self.peak + 7) & ~7
        kept = ([] if self.leaf else [RA]) + saved
        frame = (array_base + self.array_peak + 4 * len(kept) + 15) & ~15
        if frame > self.limit:
            raise AilError('E004', f"Function '{fn.name}' uses {frame} bytes of stack, the limit here is {self.limit}",
                           fn.line, fn.col, "use heap arrays: new i32[n], or a global")
        first = frame if frame <= 256 or not kept else (4 * len(kept) + 15) & ~15
        # prologue
        if frame:
            self.addi(SP, SP, -first)
            for i, r in enumerate(kept):
                self.sw(r, SP, first - 4 - 4 * i)
            if first != frame:
                self.addi(SP, SP, first - frame)
            if frame > 128 or not self.leaf:
                self.when(LTU, SP, LIMIT, self.trap(STACK))
        for sym, (inside, at) in zip(fn.symbols, places):
            if self.uses.get(sym):
                home = sym.register
                for i in range(1 if sym.narrow else words(sym.type)):
                    if inside and home:
                        self.mv(home[i], at[i])
                    elif inside:
                        self.sw(at[i], SP, sym.offset + 4 * i)
                    else:
                        self.lw(home[i] if home else SCRATCH, SP, frame + at + 4 * i)
                        if not home:
                            self.sw(SCRATCH, SP, sym.offset + 4 * i)
        for sym in fn.symbols:
            if sym.narrow and self.uses.get(sym):
                if sym.register:
                    self.mv(10, sym.register[0])
                else:
                    self.lw(10, SP, sym.offset)
                self.call('lib:__f_widen')
                self.write(sym, (10, 11))
        for i in body:
            if i.__class__ is tuple and i[0] == 'late':
                i[1](array_base)
            else:
                self.items.append(i)
        tail = b'' if frame else b'\x82\x80'
        # epilogue
        if frame:
            if first != frame:
                self.addi(SP, SP, frame - first)
            for i, r in enumerate(kept):
                self.lw(r, SP, first - 4 - 4 * i)
            self.addi(SP, SP, first)
        self.ret()
        for label, again, r, line in self.stubs:
            self.place(label)
            self.line = line
            self.mv(SCRATCH, r)
            self.call('lib:__moved', LINK)
            self.when(EQ, SCRATCH, ZERO, self.trap(INDEX))
            self.mv(r, SCRATCH)
            self.jump(again)
        for (line, why), label in self.traps.items():
            self.place(label)
            self.call('lib:__stop', LINK)
            self.items.append(struct.pack('<I', (line & 0xFFFFF) << 12 | self.file << 4 | why))
        code, fixups, self.lines = self.finish(self.epilogue, tail)
        return code, b'', fixups

    # --- registers ---
    def walk(self, n):
        """Note in n.hits what makes a call: that changes every register but the saved ones."""
        if n.__class__ in (list, tuple):
            found = False
            for x in n:
                found |= self.walk(x)
            return found
        if n.__class__ is not Node:
            return False
        if 'hits' in n.__dict__:
            return n.hits
        found, kind = False, n.kind
        for key, value in list(n.__dict__.items()):
            if key not in ('fn', 'sym') and value.__class__ in (Node, list, tuple):
                found |= self.walk(value)
        if kind == 'call':
            if not self.nothing(n):
                found = True
                self.out = max(self.out, self.layout([a.type for a in n.args])[1])
        elif kind in ('widen', 'narrow') or kind == 'convert' and n.type == 'f64' or kind == 'truncate' and n.operand.type == 'f64':
            found = True
        elif kind == 'bin':
            found |= n.left.type == 'f64' and not self.negates(n) or n.type == 'i64' and n.op in '/%'
        elif kind == 'let' and n.sym.array and (n.items is None or not n.full):
            found |= n.sym.array[0] * n.sym.array[1] > 32
        n.hits = found
        return found

    @staticmethod
    def nothing(e):
        """A call whose result is just its argument: __bits and __number."""
        return e.fn.kind == 'extern' and e.fn.dll == 'code' and e.fn.symbol == SAME and len(e.args) == 1

    @staticmethod
    def negates(e):
        return e.op == '*' and e.type == 'f64' and e.right.kind == 'num' and e.right.value == -1

    @staticmethod
    def hits(e):
        return e.__dict__.get('hits', False)

    @staticmethod
    def layout(types):
        """Where arguments go: (True, registers) or (False, offset on the stack), and the bytes used there."""
        places, used, below = [], 0, 0
        for t in types:
            n = words(t)
            if used + n <= 8:
                places.append((True, tuple(ARGS[used:used + n])))
                used += n
            else:
                places.append((False, below))
                below += 4 * n
        return places, below

    def assign_registers(self, fn, places):
        """Give the most used variables registers. Return those that have to be saved."""
        self.uses, self.spans, self.time = dict.fromkeys(fn.symbols, 0), {}, 0
        self.survey_block(fn.body, 1)
        arrive = {}
        for sym, (inside, at) in zip(fn.symbols, places):
            self.spans[sym] = 0, self.time
            if inside and self.uses[sym]:
                arrive[sym] = at
        reserved = {r: sym for sym, at in arrive.items() for r in at}
        busy, saved, borrowed = {}, [], set()
        for sym in sorted(self.spans, key=lambda s: -self.uses[s]):
            uses = self.uses[sym]
            sym.register = None
            if uses <= 0 or sym.array or sym.place is not None:
                continue
            start, stop = self.spans[sym]
            pool = SAVED
            if self.leaf:
                pool = [*arrive.get(sym, ()), 17, 16, 15, 14, 13, 12, *SAVED]
            taken = []
            for r in pool:
                if len(taken) == words(sym.type):
                    break
                if r in taken or reserved.get(r, sym) is not sym or any(start < b and a < stop for a, b in busy.get(r, ())):
                    continue
                if r in SAVED:
                    if r not in saved and uses < 3:          # saving would cost more
                        break
                elif r not in borrowed and len(borrowed) >= self.lent:   # leave enough to calculate with
                    continue
                taken.append(r)
            if len(taken) < words(sym.type):
                continue
            sym.register = tuple(taken)
            for r in taken:
                busy.setdefault(r, []).append((start, stop))
                if r not in SAVED:
                    borrowed.add(r)
                elif r not in saved:
                    saved.append(r)
        self.homes = set(busy)
        self.temps = [r for r in TEMPS if r not in borrowed]
        self.free = list(self.temps)
        # The collector looks for addresses on the stack, so it puts every register there.
        return SAVED if fn.name == '__collect' else saved

    def take(self, n=1):
        """Registers for a value that lives for a moment."""
        if len(self.free) < n:
            raise TooLong('E014', "This expression is too long for the chip", self.line, 1, "split it into several statements")
        taken = tuple(self.free[:n])
        del self.free[:n]
        return taken

    def give(self, registers, keep=None):
        """These are no longer needed. Those of variables, and `keep`, are left alone."""
        changed = False
        for r in registers:
            if r in self.temps and r not in self.free and not (keep and r in keep):
                self.free.append(r)
                changed = True
        if changed:
            self.free.sort(key=TEMPS.index)

    def scratch(self, dst):
        """Can these registers hold something in between?"""
        return dst is not None and not any(r in self.homes for r in dst)

    def alloc(self, n):
        offset = self.cursor
        self.cursor += 4 * n
        self.peak = max(self.peak, self.cursor)
        return offset

    def save(self, registers):
        slot = self.alloc(len(registers))
        for i, r in enumerate(registers):
            self.sw(r, SP, slot + 4 * i)
        return slot

    def back(self, slot, registers):
        for i, r in enumerate(registers):
            self.lw(r, SP, slot + 4 * i)
        return registers

    def move(self, dst, src):
        """Two registers may trade places."""
        if len(dst) == 2 and dst[0] == src[1]:
            if dst[1] == src[0]:
                self.mv(SCRATCH, src[0])
                src = (SCRATCH, src[1])
            self.mv(dst[1], src[1])
            return self.mv(dst[0], src[0])
        for d, s in zip(dst, src):
            self.mv(d, s)

    def apart(self, dst, *sources):
        """Where to put a result of two halves whose lower one is written before the upper halves of `sources` are read."""
        return self.take(2) if any(dst[0] == s[1] != ZERO for s in sources) else dst

    def arrive(self, dst, out):
        if out is not dst:
            self.move(dst, out)
            self.give(out)

    # --- variables ---
    def late(self, act):
        """For what depends on the place of the arrays, known only at the end."""
        self.items.append(('late', act))

    def address(self, sym, rd, offset=0):
        """rd = address of a variable"""
        if sym.place is not None:
            self.la(rd, 'global', sym.place, offset)
        elif sym.array:
            self.late(lambda base: self.addi(rd, SP, base + sym.offset + offset))
        else:
            self.addi(rd, SP, sym.offset + offset)

    def read(self, sym, dst):
        for i, r in enumerate(dst):
            if sym.place is None:
                self.lw(r, SP, sym.offset + 4 * i)
            elif self.far:
                self.fix(U(SCRATCH, 0), 'global', sym.place, 'high', 4 * i)
                self.fix(I(2, r, SCRATCH, 0, 0x03), 'global', sym.place, 'low', 4 * i)
            else:
                self.fix(I(2, r, GP, 0, 0x03), 'global', sym.place, 'gp', 4 * i)

    def write(self, sym, src):
        """variable = registers"""
        if sym.register:
            return self.move(sym.register, src)
        for i, r in enumerate(src):
            if sym.place is None:
                self.sw(r, SP, sym.offset + 4 * i)
            elif self.far:
                self.fix(U(SCRATCH, 0), 'global', sym.place, 'high', 4 * i)
                self.fix(S(2, r, SCRATCH, 0), 'global', sym.place, 'low store', 4 * i)
            else:
                self.fix(S(2, r, GP, 0), 'global', sym.place, 'gp store', 4 * i)

    def set_variable(self, sym, value):
        if sym.register:
            return self.into(value, sym.register)
        r = self.get(value)
        self.write(sym, r)
        self.give(r)

    # --- statements ---
    def at_line(self, line):
        self.line = line
        self.items.append(('line', line))

    def on_line(self, e):
        if e.line != self.line:
            self.at_line(e.line)

    def stmt_let(self, s):
        sym = s.sym
        if not sym.array:
            if not sym.register:
                r = self.get(s.value)
                sym.offset = self.alloc(words(sym.type))
                self.write(sym, r)
                return self.give(r)
            return self.set_variable(sym, s.value)
        item, count = sym.array
        size = item * count
        header = 8 if sym.escapes and sym.type != 'ptr' else 0
        sym.offset = self.array_cursor + header
        self.array_cursor += header + ((size + 7) & ~7)
        self.array_peak = max(self.array_peak, self.array_cursor)
        if self.array_peak > self.limit:
            raise AilError('E004', f"Array '{sym.name}' does not fit the {self.limit}-byte stack limit of a function here",
                           s.line, s.col, "use the heap: new i32[n], or a global")
        if header:                                         # length, and capacity 0
            r = self.take()
            self.li(r[0], count)
            self.late(lambda base: (self.sw(r[0], SP, base + sym.offset - 8), self.sw(ZERO, SP, base + sym.offset - 4)))
            self.give(r)
        if s.items is None or not s.full:
            if size > 32:
                self.address(sym, 10)
                self.li(11, size)
                self.call('lib:__zero')
            else:
                for at in range(0, size, 4):
                    self.late(lambda base, at=at: self.sw(ZERO, SP, base + sym.offset + at))
        for i, value in enumerate(s.items or []):
            r = self.get(value)
            if item == 1:
                self.late(lambda base, i=i, r=r: self.put(S(0, r[0], *self.near(SP, base + sym.offset + i))))
            else:
                self.late(lambda base, i=i, r=r: [self.sw(x, SP, base + sym.offset + item * i + 4 * k) for k, x in enumerate(r)])
            self.give(r)

    def stmt_assign(self, s):
        if s.target.kind != 'var':
            return self.store_place(s.target, s.value)
        self.set_variable(s.target.sym, s.value)

    def stmt_expr(self, s):
        e = s.expr
        if e.kind in ('call', 'store', 'put'):
            getattr(self, 'into_' + e.kind)(e, None)
        elif e.type != 'void':
            self.give(self.get(e))

    def stmt_assert(self, s):
        self.branch(s.cond, self.trap(ASSERT), False)

    def stmt_ret(self, s):
        if s.value is not None:
            result = tuple(ARGS[:words(s.value.type)])
            self.free = [r for r in self.free if r not in result]
            self.into(s.value, result)
            self.free = list(self.temps)
        self.jump(self.epilogue)

    def stmt_for(self, s):
        saved = self.cursor
        sym, limit = s.sym, None
        if not sym.register:
            sym.offset = self.alloc(1)
        self.set_variable(sym, s.start)
        if not is_number(s.stop):                          # evaluate the end once
            limit = s.limit.sym
            if not limit.register:
                limit.offset = self.alloc(1)
            self.set_variable(limit, s.stop)
        i = Node('var', s, sym=sym, type='i32')
        end = s.stop if limit is None else s.limit

        def step():
            self.at_line(s.line)
            r = self.get(i)
            if sym.register:
                self.addi(r[0], r[0], 1)
            else:
                self.addi(r[0], r[0], 1)
                self.write(sym, r)
            self.give(r)

        def test(top):
            x, y = self.both(i, end)
            self.when(LT, x[0], y[0], top)
            self.give(x + y)

        self.loop(s.body, step, test, is_number(s.start) and limit is None and s.start.value < s.stop.value)
        self.cursor = saved

    # --- conditions ---
    def branch(self, e, label, when):
        """Jump to `label` if the truth of `e` equals `when`, else fall through."""
        if is_number(e):
            if bool(e.value) == when:
                self.jump(label)
        elif e.kind == 'un' and e.op == 'not':
            self.branch(e.operand, label, not when)
        elif e.kind == 'bin' and e.op in ('and', 'or'):
            if (e.op == 'or') == when:                     # either side alone decides
                self.branch(e.left, label, when)
                self.branch(e.right, label, when)
            else:
                skip = self.label()
                self.branch(e.left, skip, not when)
                self.branch(e.right, label, when)
                self.place(skip)
        elif e.kind == 'bin' and e.op in OPPOSITE:
            if e.left.type == 'f64':
                return self.branch_float(e, label, when)
            a, b, op = e.left, e.right, e.op if when else OPPOSITE[e.op]
            if is_number(a) and not is_number(b):
                a, b, op = b, a, SWAPPED[op]
            x, y = self.both(a, b)
            self.branch_registers(op, x, y, label)
            self.give(x + y)
        else:
            r = self.get(e)
            if len(r) == 2:
                self.put(R(0, 6, SCRATCH, *r))
                r = (SCRATCH,)
            self.when(NE if when else EQ, r[0], ZERO, label)
            self.give(r)

    def branch_registers(self, op, x, y, label):
        if op in ('>', '<='):
            x, y, op = y, x, SWAPPED[op]
        if len(x) == 1:
            self.when(BRANCH[op], x[0], y[0], label)
        elif op in ('==', '!='):
            t = self.take()[0]
            self.put(R(0, 4, SCRATCH, x[0], y[0]))
            self.put(R(0, 4, t, x[1], y[1]))
            self.put(R(0, 6, t, t, SCRATCH))
            self.when(BRANCH[op], t, ZERO, label)
            self.give((t,))
        elif y == (ZERO, ZERO):
            self.when(BRANCH[op], x[1], ZERO, label)
        else:
            skip = self.label()
            self.when(LT, *((x[1], y[1]) if op == '<' else (y[1], x[1])), label)
            self.when(NE, x[1], y[1], skip)
            self.when(LTU if op == '<' else GEU, x[0], y[0], label)
            self.place(skip)

    def branch_float(self, e, label, when):
        """__f_cmp gives -1, 0 or 1, and 2 if a side is not a number; every test but != is then false."""
        r = self.take()
        self.soft('cmp', [e.left, e.right], r)
        r, op = r[0], e.op
        if op == '<':
            self.when(LT if when else GE, r, ZERO, label)
        elif op == '<=':
            self.when(GE if when else LT, ZERO, r, label)
        elif op == '>=':
            self.li(SCRATCH, 2)
            self.when(LTU if when else GEU, r, SCRATCH, label)
        else:
            if op == '>':
                self.addi(r, r, -1)
            self.when(EQ if (op != '!=') == when else NE, r, ZERO, label)
        self.give((r,))

    def decide(self, e, label, dst):
        """Jump to `label` if `e` is false. The registers of the result may be used for that."""
        if self.scratch(dst):
            self.give(dst)
        self.branch(e, label, False)
        self.free = [r for r in self.free if r not in dst]

    def truth(self, e, dst):
        """dst = 0 or 1"""
        rd = dst[0]
        if e.kind == 'un' and e.operand.kind not in ('bin', 'un') and words(e.operand.type) == 1:
            x = self.get(e.operand, dst)
            self.put(I(3, rd, x[0], 1))                    # SEQZ
            return self.give(x, dst)
        if e.kind == 'bin' and e.op in OPPOSITE and words(e.left.type) == 1:
            a, b, op = e.left, e.right, e.op
            if is_number(a):
                a, b, op = b, a, SWAPPED[op]
            if is_number(b) and short(int(b.value) + 1) and short(-int(b.value)):
                v = int(b.value)
                x = self.get(a, dst)
                if op in ('==', '!='):
                    self.addi(SCRATCH, x[0], -v) if v else None
                    r = SCRATCH if v else x[0]
                    self.put(I(3, rd, r, 1) if op == '==' else R(0, 3, rd, ZERO, r))
                else:
                    self.put(I(2, rd, x[0], v + (op in ('>', '<='))))
                    if op in ('>', '>='):
                        self.put(I(4, rd, rd, 1))
                return self.give(x, dst)
            x, y = self.both(a, b, dst)
            if op in ('==', '!='):
                self.put(R(0, 4, SCRATCH, x[0], y[0]))
                self.put(I(3, rd, SCRATCH, 1) if op == '==' else R(0, 3, rd, ZERO, SCRATCH))
            else:
                p, q = (x, y) if op in ('<', '>=') else (y, x)
                self.put(R(0, 2, rd, p[0], q[0]))
                if op in ('>=', '<='):
                    self.put(I(4, rd, rd, 1))
            return self.give(x + y, dst)
        no, done = self.label(), self.label()
        self.decide(e, no, dst)
        self.li(rd, 1)
        self.jump(done)
        self.place(no)
        self.li(rd, 0)
        self.place(done)

    # --- expressions ---
    def steady(self, e):
        """Nothing else that is evaluated can change it, so it can wait."""
        return e.kind in ('num', 'bool', 'str', 'addr', 'fnref') or e.kind == 'var' and bool(e.sym.array or e.sym.register)

    def is_simple(self, e):
        return e.kind in ('num', 'bool', 'str', 'var', 'addr', 'fnref')

    def get(self, e, dst=None, half=False):
        """Registers that hold the value: those of a variable, `dst` if it is free to use, or new ones.
        With `half`, only the low 32 bits of an i64."""
        n = 1 if half else words(e.type)
        if e.kind == 'var' and e.sym.register:
            return e.sym.register[:n]
        if e.kind in ('num', 'bool') and e.type != 'f64' and e.value == 0:
            return (ZERO,) * n
        if half and words(e.type) == 2:
            return self.low(e, dst)
        if n == 1 and e.kind == 'cast' or e.kind == 'truncate' and e.type == 'i32' and e.operand.type == 'i64':
            return self.get(e.operand, dst, True)
        if not self.scratch(dst) or len(dst) != n:
            dst = self.take(n)
        self.into(e, dst)
        return dst

    def low(self, e, dst):
        kind = e.kind
        if kind == 'convert' or kind == 'cast':            # i32 or address to i64
            return self.get(e.operand, dst)
        if not self.scratch(dst):
            dst = None
        else:
            dst = dst[:1]
        if kind == 'num':
            dst = dst or self.take()
            self.li(dst[0], e.value)
            return dst
        if kind == 'var':
            dst = dst or self.take()
            self.read(e.sym, dst)
            return dst
        if kind == 'bin' and e.op == '>>' and e.right.kind == 'num' and 32 <= e.right.value < 64:       # part of the upper half
            x = self.get(e.left)
            dst = dst or self.take()
            self.by_number('>>', dst[0], x[1], e.right.value - 32)
            self.give(x)
            return dst
        if kind == 'bin' and e.op in '+-*&|^' and not self.hits(e):
            dst = dst or self.take()
            self.small(e.op, e.left, e.right, dst, True)
            return dst
        r = self.get(e)
        self.give(r[1:])
        return r[:1]

    def both(self, a, b, dst=None, half=False):
        """The registers of a and of b. a may use dst."""
        if not self.hits(b) and (len(self.free) >= self.spare or self.is_simple(b)):
            x = self.get(a, dst, half)
            return x, self.get(b, None, half)
        if self.steady(a):
            y = self.get(b, None, half)
            return self.get(a, dst, half), y
        saved = self.cursor
        x = self.get(a, dst, half)
        slot = self.save(x)
        self.give(x)                                       # b may use dst too, even for its value
        y = self.get(b, None, half)
        if self.scratch(dst) and len(dst) == len(x):
            self.free = [r for r in self.free if r not in dst]
            x = self.take(len(x)) if any(r in y for r in dst) else dst
        else:
            x = self.take(len(x))
        self.back(slot, x)
        self.cursor = saved
        return x, y

    def into(self, e, dst):
        if self.is_simple(e):
            self.load_simple(e, dst)
        else:
            getattr(self, 'into_' + e.kind)(e, dst)

    def load_simple(self, e, dst):
        kind = e.kind
        if kind in ('num', 'bool'):
            if e.type == 'f64':
                a, b = struct.unpack('<ii', struct.pack('<d', e.value))
            elif e.type == 'f32':
                a, b = struct.unpack('<i', struct.pack('<f', e.value))[0], 0
            else:
                a, b = signed(int(e.value)), signed(int(e.value) >> 32)
            for r, v in zip(dst, (a, b)):
                self.li(r, v)
        elif kind == 'str':
            text = utf8(e.value)
            if e.raw:
                self.la(dst[0], 'data', text)
            else:                                          # length in front, like an array, and a final 0
                self.la(dst[0], 'data', struct.pack('<ii', len(text), len(text)) + text + b'\0', 8)
        elif kind == 'fnref':
            self.la(dst[0], 'fn', e.id)
        elif kind == 'addr' or e.sym.array:
            self.address(e.sym, dst[0])
        elif e.sym.register:
            self.move(dst, e.sym.register)
        else:
            self.read(e.sym, dst)

    def into_un(self, e, dst):
        if e.op == 'not':
            return self.truth(e, dst)
        x = self.get(e.operand, dst)
        if len(x) == 1:
            self.put(R(0x20, 0, dst[0], ZERO, x[0]) if e.op == '-' else I(4, dst[0], x[0], -1))
        else:
            out = self.apart(dst, x)
            if e.op == '-':
                self.put(R(0, 3, SCRATCH, ZERO, x[0]))     # is there something to borrow
                self.put(R(0x20, 0, out[0], ZERO, x[0]))
                self.put(R(0x20, 0, out[1], ZERO, x[1]))
                self.put(R(0x20, 0, out[1], out[1], SCRATCH))
            else:
                for d, s in zip(out, x):
                    self.put(I(4, d, s, -1))
            self.arrive(dst, out)
        self.give(x, dst)

    def into_convert(self, e, dst):
        if e.type == 'f64':
            return self.soft('of_long' if e.operand.type == 'i64' else 'of_int', [e.operand], dst)
        x = self.get(e.operand, dst[:1] if self.scratch(dst) else None)
        self.mv(dst[0], x[0])
        self.put(I(5, dst[1], dst[0], 0x400 | 31))         # SRAI
        self.give(x, dst)

    def into_widen(self, e, dst):
        self.soft('widen', [e.operand], dst)

    def into_narrow(self, e, dst):
        self.soft('narrow', [e.operand], dst)

    def into_cast(self, e, dst):
        x = self.get(e.operand, dst if len(dst) == 1 or not self.scratch(dst) else dst[:1], True)
        self.mv(dst[0], x[0])
        if len(dst) == 2:
            self.li(dst[1], 0)                             # an address as i64
        self.give(x, dst)

    def into_truncate(self, e, dst):
        if e.operand.type == 'f64':
            return self.soft('to_long' if e.type == 'i64' else 'to_int', [e.operand], dst)
        x = self.get(e.operand, dst, True)
        self.mv(dst[0], x[0])
        self.give(x, dst)

    def into_pick(self, e, dst):
        """a if condition else b"""
        other, done = self.label(), self.label()
        self.decide(e.cond, other, dst)
        self.into(e.left, dst)
        self.jump(done)
        self.place(other)
        self.into(e.right, dst)
        self.place(done)

    def into_bin(self, e, dst):
        op, a, b = e.op, e.left, e.right
        if op in ('and', 'or') or op in OPPOSITE:
            return self.truth(e, dst)
        if e.type == 'f64':
            if self.negates(e):
                x = self.get(a, dst)
                self.move(dst, x)
                self.put(U(SCRATCH, 0x80000))
                self.put(R(0, 4, dst[1], dst[1], SCRATCH))
                return self.give(x, dst)
            return self.soft(SOFT[op], [a, b], dst)
        if e.type == 'i64':
            return self.long(e, op, a, b, dst)
        self.on_line(e)
        self.small(op, a, b, dst)

    def small(self, op, a, b, dst, half=False):
        """32 bits: dst = a op b"""
        if op in '+*&|^' and is_number(a):
            a, b = b, a
        rd = dst[0]
        if is_number(b):
            x = self.get(a, dst, half)
            self.by_number(op, rd, x[0], int(b.value))
            return self.give(x, dst)
        x, y = self.both(a, b, dst, half)
        if op in '/%':
            self.when(EQ, y[0], ZERO, self.trap(DIVISION))
        self.op(op, rd, x[0], y[0])
        self.give(x + y, dst)

    def by_number(self, op, rd, x, v):
        bits = v.bit_length() - 1
        power = v > 0 and v & v - 1 == 0
        if op in '+-':
            self.addi(rd, x, v if op == '+' else -v)
        elif op in ('<<', '>>'):
            v &= 31
            self.put(I(1, rd, x, v) if op == '<<' else I(5, rd, x, 0x400 | v)) if v else self.mv(rd, x)
        elif op in '&|^' and short(v):
            self.put(I(OPS[op][1], rd, x, v))
        elif op == '&' and v > 0 and v & v + 1 == 0:       # the lowest bits
            self.put(I(1, rd, x, 31 - bits))
            self.put(I(5, rd, rd, 31 - bits))
        elif op == '*' and v in (0, 1) or op == '/' and v == 1:
            self.mv(rd, x if v else ZERO)
        elif op == '*' and power:
            self.put(I(1, rd, x, bits))
        elif op == '%' and v == 1:
            self.li(rd, 0)
        elif op in '/%' and power:                         # round towards 0: add divisor - 1 to a negative number
            if bits > 1:
                self.put(I(5, SCRATCH, x, 0x400 | 31))
            self.put(I(5, SCRATCH, SCRATCH if bits > 1 else x, 32 - bits))
            if op == '/':
                self.put(R(0, 0, SCRATCH, SCRATCH, x))
                self.put(I(5, rd, SCRATCH, 0x400 | bits))
            else:
                t = self.take()
                self.put(R(0, 0, t[0], x, SCRATCH))
                self.by_number('&', t[0], t[0], v - 1)
                self.put(R(0x20, 0, rd, t[0], SCRATCH))
                self.give(t)
        else:
            if op in '/%' and v == 0:
                self.jump(self.trap(DIVISION))
            self.li(SCRATCH, v)
            self.op(op, rd, x, SCRATCH)

    def long(self, e, op, a, b, dst):
        """64 bits: dst = a op b"""
        if op in '/%':
            self.on_line(e)
            if not (b.kind == 'num' and b.value):
                saved = self.cursor
                y = self.get(b)
                self.put(R(0, 6, SCRATCH, *y))
                self.when(EQ, SCRATCH, ZERO, self.trap(DIVISION))
                if self.hits(b) or not self.steady(b):     # look only once at what may change
                    sym = Symbol64(self.save(y))
                    b = Node('var', b, sym=sym, type='i64')
                self.give(y)
                self.soft_long(op, a, b, dst)
                self.cursor = saved
                return
            return self.soft_long(op, a, b, dst)
        if op in '+*&|^' and a.kind == 'num':
            a, b = b, a
        lo, hi = dst
        if op in ('<<', '>>'):
            if b.kind != 'num':
                return self.shift_long(op, a, b, dst)
            x, n = self.get(a, dst), b.value & 63
            left = op == '<<'
            if n == 0:
                self.move(dst, x)
            elif n < 32:
                near, other = (x[0], x[1]) if left else (x[1], x[0])   # bits move from `near` to `other`
                self.put(I(5 if left else 1, SCRATCH, near, 32 - n))
                t = self.take()
                self.put(I(1 if left else 5, t[0], other, n))
                self.put(R(0, 6, t[0], t[0], SCRATCH))
                if left:
                    self.put(I(1, lo, x[0], n))
                    self.mv(hi, t[0])
                else:
                    self.put(I(5, hi, x[1], 0x400 | n))
                    self.mv(lo, t[0])
                self.give(t)
            elif left:
                self.put(I(1, hi, x[0], n - 32)) if n > 32 else self.mv(hi, x[0])
                self.li(lo, 0)
            else:
                self.put(I(5, lo, x[1], 0x400 | n - 32)) if n > 32 else self.mv(lo, x[1])
                self.put(I(5, hi, x[1] if x[1] != lo else lo, 0x400 | 31))
            return self.give(x, dst)
        if op == '*':
            return self.multiply_long(a, b, dst)
        if op in '+-' and b.kind == 'num' and short(b.value if op == '+' else -b.value) and b.value:
            v = b.value if op == '+' else -b.value
            x = self.get(a, dst)
            out = self.apart(dst, x)
            old = x[0]
            if old == out[0]:
                self.mv(SCRATCH, old)
                old = SCRATCH
            self.put(I(0, out[0], x[0], v))
            self.put(R(0, 3, SCRATCH, out[0], old))
            self.put(R(0, 0, out[1], x[1], SCRATCH))
            if v < 0:
                self.addi(out[1], out[1], -1)
            self.arrive(dst, out)
            return self.give(x, dst)
        if op in '&|^' and b.kind == 'num':
            x = self.get(a, dst)
            out = self.apart(dst, x)
            for d, r, v in zip(out, x, (signed(b.value), signed(b.value >> 32))):
                if v == 0:
                    self.mv(d, ZERO if op == '&' else r)
                elif v == -1 and op != '^':
                    self.mv(d, r if op == '&' else ZERO)
                    if op == '|':
                        self.li(d, -1)
                else:
                    self.by_number(op, d, r, v)
            self.arrive(dst, out)
            return self.give(x, dst)
        x, y = self.both(a, b, dst)
        out = self.apart(dst, x, y)
        if op == '+':
            if out[0] == x[0] == y[0]:
                self.put(I(5, SCRATCH, x[0], 31))
                self.put(R(0, 0, out[0], x[0], y[0]))
            else:
                self.put(R(0, 0, out[0], x[0], y[0]))
                self.put(R(0, 3, SCRATCH, out[0], y[0] if out[0] == x[0] else x[0]))
            self.put(R(0, 0, out[1], x[1], y[1]))
            self.put(R(0, 0, out[1], out[1], SCRATCH))
        elif op == '-':
            self.put(R(0, 3, SCRATCH, x[0], y[0]))
            self.put(R(0x20, 0, out[0], x[0], y[0]))
            self.put(R(0x20, 0, out[1], x[1], y[1]))
            self.put(R(0x20, 0, out[1], out[1], SCRATCH))
        else:
            for d, p, q in zip(out, x, y):
                self.op(op, d, p, q)
        self.arrive(dst, out)
        self.give(x + y, dst)

    def multiply_long(self, a, b, dst):
        narrow = a.kind == b.kind == 'convert'             # two i32: MULH gives the high half
        if narrow:
            x, y = self.both(a.operand, b.operand)
        else:
            x, y = self.both(a, b, dst)
        t = self.take()[0]
        self.put(R(1, 1 if narrow else 3, t, x[0], y[0]))
        if not narrow:
            for p, q in ((x[0], y[1]), (x[1], y[0])):
                if ZERO not in (p, q):
                    self.put(R(1, 0, SCRATCH, p, q))
                    self.put(R(0, 0, t, t, SCRATCH))
        self.put(R(1, 0, dst[0], x[0], y[0]))
        self.mv(dst[1], t)
        self.give((t, *x, *y), dst)

    def shift_long(self, op, a, b, dst):
        if words(b.type) == 2:
            b = Node('truncate', b, operand=b, type='i32', hits=self.hits(b))
        x, y = self.both(a, b, dst)
        lo, hi = r = self.take(2)
        count, t = self.take(2)
        self.move(r, x)
        self.put(I(7, count, y[0], 63))
        self.put(I(0, t, count, -32))
        small, done = self.label(), self.label()
        self.when(LT, t, ZERO, small)
        if op == '<<':
            self.op('<<', hi, lo, t)
            self.li(lo, 0)
        else:
            self.op('>>', lo, hi, t)
            self.put(I(5, hi, hi, 0x400 | 31))
        self.jump(done)
        self.place(small)
        self.put(I(4, t, count, 31))
        if op == '<<':
            self.put(I(5, SCRATCH, lo, 1))
            self.put(R(0, 5, SCRATCH, SCRATCH, t))
            self.op('<<', hi, hi, count)
            self.put(R(0, 6, hi, hi, SCRATCH))
            self.op('<<', lo, lo, count)
        else:
            self.put(I(1, SCRATCH, hi, 1))
            self.op('<<', SCRATCH, SCRATCH, t)
            self.put(R(0, 5, lo, lo, count))
            self.put(R(0, 6, lo, lo, SCRATCH))
            self.op('>>', hi, hi, count)
        self.place(done)
        self.move(dst, r)
        self.give((lo, hi, count, t, *x, *y), dst)

    # --- memory ---
    def spot(self, p):
        """(register, offset, registers to give back) for an address"""
        if p.kind == 'cast' and p.operand.kind == 'num' or p.kind == 'num' and p.value:      # a register of the chip
            v = signed(p.operand.value if p.kind == 'cast' else int(p.value))
            r = self.take()
            self.put(U(r[0], upper(v)))
            return r[0], lower(v), r
        if p.kind == 'bin' and p.op == '+' and is_number(p.right) and short(int(p.right.value)):
            r = self.get(p.left)
            return r[0], int(p.right.value), r
        r = self.get(p)
        return r[0], 0, r

    def into_load(self, e, dst):
        base, offset, r = self.spot(e.ptr)
        self.lw(dst[0], base, offset)
        self.give(r, dst)

    def into_store(self, e, dst):
        saved = self.cursor
        if self.hits(e.value) and not (self.is_simple(e.ptr) and self.steady(e.ptr)):
            p = self.get(e.ptr)
            slot = self.save(p)
            self.give(p)
            v = self.get(e.value)
            r = self.back(slot, self.take())
            self.sw(v[0], r[0])
        else:
            v = self.get(e.value) if self.hits(e.value) else None
            base, offset, r = self.spot(e.ptr)
            v = v or self.get(e.value)
            self.sw(v[0], base, offset)
        self.give(v + r)
        self.cursor = saved

    def into_put(self, e, dst):
        self.store_place(e.target, e.value)

    def into_new(self, e, dst):
        """Allocate, then store each part at its offset."""
        saved = self.cursor
        x = self.get(e.memory, dst)
        parts = [(at, v) for at, v in e.parts if not (v.kind in ('num', 'bool') and not v.value and str(v.value)[0] != '-')]
        slot = None
        if any(self.hits(v) for _, v in parts):
            slot = self.save(x)
            self.give(x, dst)
        for at, value in parts:
            v = self.get(value)
            r = x if slot is None else self.back(slot, self.take())
            self.write_at(v, r[0], at, 1 if e.type == 'ptr' else 4)
            self.give(v)
            if slot is not None:
                self.give(r)
        if slot is not None:
            self.back(slot, dst)
        else:
            self.mv(dst[0], x[0])
            self.give(x, dst)
        self.cursor = saved

    def write_at(self, src, base, offset, size=4):
        if size == 1:
            return self.put(S(0, src[0], *self.near(base, offset)))
        for i, r in enumerate(src):
            self.sw(r, base, offset + 4 * i)

    def trap(self, why):
        """A label where the program ends with this message, one for each line."""
        key = self.line, why
        if key not in self.traps:
            self.traps[key] = self.label()
        return self.traps[key]

    # --- elements and fields ---
    def parts_of(self, e):
        """The registers of the base and of the index (None if it is a number or there is none)."""
        if e.kind == 'field':
            return self.get(e.base), None
        flat = e.base.kind == 'var' and e.base.sym.array
        if flat:
            return None, None if is_number(e.index) else self.get(e.index)
        if is_number(e.index):
            return self.get(e.base), None
        return self.both(e.base, e.index)

    def locate(self, e, base, index):
        """Check where an element or field lives. Return (register, offset, symbol or None, registers to give back)."""
        self.on_line(e)
        if e.kind == 'field':
            self.when(EQ, base[0], ZERO, self.trap(NULL))
            return base[0], e.offset, None, base
        size, number = e.size, int(e.index.value) if index is None else None
        if base is None:                                   # an array on the stack or a global one
            sym = e.base.sym
            if index is None:
                if sym.place is None:
                    return SP, number * size, sym, ()
                t = self.take()
                self.fix(U(t[0], 0), 'global', sym.place, 'high', number * size)
                return t[0], number * size, sym, t
            self.li(SCRATCH, sym.array[1])
            self.when(GEU, index[0], SCRATCH, self.trap(INDEX))
            t = self.take()
            i = index[0]
            if size > 1:
                self.put(I(1, t[0], i, size.bit_length() - 1))
                i = t[0]
            if sym.place is None:
                self.put(R(0, 0, t[0], i, SP))
            else:
                self.fix(U(SCRATCH, 0), 'global', sym.place, 'high')
                self.put(R(0, 0, t[0], i, SCRATCH))
            return t[0], 0, sym, t + index
        b = base[0]
        if e.checked:                                      # compare with the length in front
            text = e.base.type == 'str'                    # s[len(s)] is the final 0
            if text:
                self.when(EQ, b, ZERO, self.trap(NULL))
            else:
                self.when(EQ, b, ZERO, self.trap(NULL))
                again, wrong = self.label(), self.label()
                self.place(again)
                self.stubs.append((wrong, again, b, self.line))
            self.lw(SCRATCH, b, -8)
            if index is None:
                if number or text:
                    t = self.take()
                    self.li(t[0], number)
                    self.when(*((LTU, SCRATCH, t[0], self.trap(INDEX)) if text else (GEU, t[0], SCRATCH, wrong)))
                    self.give(t)
                else:
                    self.when(EQ, SCRATCH, ZERO, wrong)
            else:
                self.when(*((LTU, SCRATCH, index[0], self.trap(INDEX)) if text else (GEU, index[0], SCRATCH, wrong)))
        if index is None:
            return b, number * size, None, base
        t = self.take()
        i = index[0]
        if size > 1:
            self.put(I(1, t[0], i, size.bit_length() - 1))
            i = t[0]
        self.put(R(0, 0, t[0], b, i))
        return t[0], 0, None, t + base + index

    def access(self, load, r, size, base, offset, sym):
        """Load or store one register at what `locate` returned."""
        f3 = (4 if load else 0) if size == 1 else 2
        word = lambda b, v: I(f3, r, b, v, 0x03) if load else S(f3, r, b, v)
        if sym is None:
            self.put(word(*self.near(base, offset)))
        elif sym.place is None:
            self.late(lambda start: self.put(word(*self.near(base, start + sym.offset + offset))))
        else:
            self.fix(word(base, 0), 'global', sym.place, 'low' if load else 'low store', offset)

    def into_index(self, e, dst):
        base, offset, sym, r = self.locate(e, *self.parts_of(e))
        pairs = list(enumerate(dst))
        if dst[0] == base:
            pairs.reverse()
        for i, d in pairs:
            self.access(True, d, e.size, base, offset + 4 * i, sym)
        self.give(r, dst)

    into_field = into_index

    def store_place(self, target, value):
        """element or field = value"""
        saved = self.cursor
        nodes = [target.base] + ([target.index] if target.kind == 'index' else [])
        if self.hits(value):
            if all(map(self.steady, nodes)):
                v = self.get(value)
                base, index = self.parts_of(target)
            else:
                base, index = self.parts_of(target)
                slots = [r and self.save(r) for r in (base, index)]
                self.give((base or ()) + (index or ()))
                v = self.get(value)
                base, index = [r and self.back(slot, self.take()) for r, slot in zip((base, index), slots)]
            place = self.locate(target, base, index)
        elif any(map(self.hits, nodes)) or len(self.free) < 8:
            base, index = self.parts_of(target)
            if self.is_simple(value):
                place = self.locate(target, base, index)
                v = self.get(value)
            else:
                v = self.get(value)
                place = self.locate(target, base, index)
        else:
            v = self.get(value)
            place = self.locate(target, *self.parts_of(target))
        base, offset, sym, r = place
        for i, x in enumerate(v):
            self.access(False, x, target.size, base, offset + 4 * i, sym)
        self.give(v + r)
        self.cursor = saved

    # --- calls ---
    def soft(self, name, args, dst):
        self.invoke(args, lambda: self.call('lib:__f_' + name), dst)

    def soft_long(self, op, a, b, dst):
        self.invoke([a, b], lambda: self.call('lib:__divide_long' if op == '/' else 'lib:__rest_long'), dst)

    def into_call(self, e, dst):
        if self.nothing(e):
            return self.into(e.args[0], dst) if dst else self.give(self.get(e.args[0]))
        if e.fn.kind == 'value':
            saved = self.cursor
            r = self.get(e.target)
            self.on_line(e)
            self.when(EQ, r[0], ZERO, self.trap(NULL))
            slot = self.save(r)
            self.give(r)
            self.invoke(e.args, lambda: (self.lw(6, SP, slot), self.put(I(0, RA, 6, 0, 0x67))), dst)
            self.cursor = saved
        elif e.fn.kind == 'extern':
            self.invoke(e.args, lambda: self.fix(J(RA, 0), 'import', (e.fn.dll, e.fn.symbol), 'jump'), dst)
        else:
            self.invoke(e.args, lambda: self.call(e.fn.id), dst)

    def invoke(self, args, jump, dst):
        """Put the arguments where they belong, call, and move the result to dst. Nothing else is in a register now."""
        outer, self.free = self.free, list(self.temps)
        saved = self.cursor
        places, _ = self.layout([a.type for a in args])
        last = max((i for i, a in enumerate(args) if self.hits(a)), default=-1)
        hard = [i for i, a in enumerate(args) if not self.is_simple(a)]
        many = sum(words(a.type) for a in args) > 4
        slots, there = {}, set()
        for i, a in enumerate(args):
            if i > last and not (many and i in hard and i != hard[-1]) or i < last and self.steady(a):
                continue
            inside, at = places[i]
            if i == last and inside and not many:
                self.free = [r for r in self.free if r not in at]
                self.into(a, at)
                there.add(i)
            else:
                r = self.get(a)
                slots[i] = self.save(r)
                self.give(r)
        for i in sorted(set(range(len(args))) - there, key=lambda i: (places[i][0], self.is_simple(args[i]) or i in slots)):
            inside, at = places[i]
            if inside:
                self.free = [r for r in self.free if r not in at]
                self.back(slots[i], at) if i in slots else self.into(args[i], at)
            else:
                r = self.back(slots[i], self.take(words(args[i].type))) if i in slots else self.get(args[i])
                for k, x in enumerate(r):
                    self.sw(x, SP, at + 4 * k)
                self.give(r)
        jump()
        if dst:
            self.move(dst, ARGS[:len(dst)])
        self.free, self.cursor = outer, saved


class Symbol64:
    """A value already on the stack, seen as a variable."""
    array = place = register = None

    def __init__(self, offset):
        self.offset = offset


# --- helpers written by hand ---
def stop(a):
    """Called through LINK with a number behind the call that says why and where."""
    room = a.label()
    a.mv(10, LINK)
    a.mv(11, SP)
    a.when(GEU, SP, LIMIT, room)
    a.fix(I(2, SP, GP, 0, 0x03), 'global', 'lib:__stack_top', 'gp')
    a.place(room)
    a.li(LIMIT, 0)
    a.fix(J(ZERO, 0), 'fn', 'lib:__stopped', 'jump')


def csr(number, register, write=False):
    return number << 20 | (register << 15 | 1 << 12 if write else 2 << 12 | register << 7) | 0x73


def vector(a):
    """Where the processor goes when it meets something it cannot do. It must lie at a multiple of 256."""
    for register, number in ((10, 0x342), (11, 0x341), (12, 0x343)):          # why, where, and the address it was about
        a.put(csr(number, register))
    a.mv(13, SP)
    a.fix(I(2, SP, GP, 0, 0x03), 'global', 'lib:__stack_top', 'gp')
    a.li(LIMIT, 0)
    a.fix(J(ZERO, 0), 'fn', 'lib:__faulted', 'jump')


def moved(a):
    """The array in SCRATCH: its new place if it moved to grow (see __fresh), else 0. Keeps every other register."""
    a.addi(SP, SP, -16)
    for i, r in enumerate((6, 7, 28)):
        a.sw(r, SP, 4 * i)
    a.mv(6, SCRATCH)
    next_, done, out = a.label(), a.label(), a.label()
    a.place(next_)
    a.lw(7, SCRATCH, -8)
    a.when(NE, 7, ZERO, done)
    a.lw(7, SCRATCH, -4)
    a.when(GE, 7, ZERO, done)
    a.put(I(1, 7, 7, 3))
    a.addi(SCRATCH, 7, 4)
    a.jump(next_)
    a.place(done)
    a.put(I(5, 7, SCRATCH, 3))
    a.put(U(28, 0x80000))
    a.put(R(0, 6, 7, 7, 28))
    a.mv(28, SCRATCH)
    a.li(SCRATCH, 0)
    a.when(EQ, 28, 6, out)
    a.mv(SCRATCH, 28)
    a.sw(7, 6, -4)                                          # so that it is found at once next time
    a.place(out)
    for i, r in enumerate((6, 7, 28)):
        a.lw(r, SP, 4 * i)
    a.addi(SP, SP, 16)
    a.put(I(0, ZERO, LINK, 0, 0x67))


def product_top(a):
    """a0:a1 * a2:a3 without signs: the upper 64 of the 128 bits, the lowest of them set if anything below is lost."""
    a.put(R(1, 3, 14, 10, 12))                              # a4 = high of lo*lo
    a.put(R(1, 0, 15, 10, 12))                              # a5 = low of lo*lo
    a.put(R(1, 3, 16, 10, 13))                              # a6:a7 = lo*hi
    a.put(R(1, 0, 17, 10, 13))
    a.put(R(1, 3, 5, 11, 12))                               # t0:t1 = hi*lo
    a.put(R(1, 0, 6, 11, 12))
    a.put(R(1, 3, 7, 11, 13))                               # t2:t3 = hi*hi
    a.put(R(1, 0, 28, 11, 13))
    a.put(R(0, 0, 14, 14, 17))                              # second word: a4 + a7 + t1
    a.put(R(0, 3, 17, 14, 17))
    a.put(R(0, 0, 14, 14, 6))
    a.put(R(0, 3, 6, 14, 6))
    a.put(R(0, 0, 17, 17, 6))                               # its carry, 0 to 2
    a.put(R(0, 0, 10, 28, 16))                              # third word: t3 + a6 + t0 + carry
    a.put(R(0, 3, 16, 10, 16))
    a.put(R(0, 0, 10, 10, 5))
    a.put(R(0, 3, 5, 10, 5))
    a.put(R(0, 0, 10, 10, 17))
    a.put(R(0, 3, 17, 10, 17))
    a.put(R(0, 0, 11, 7, 16))                               # fourth
    a.put(R(0, 0, 11, 11, 5))
    a.put(R(0, 0, 11, 11, 17))
    a.put(R(0, 6, 14, 14, 15))
    a.put(R(0, 3, 14, ZERO, 14))
    a.put(R(0, 6, 10, 10, 14))
    a.ret()


def zero(a):
    """a1 bytes from a0 on become 0."""
    ends, words_, small, last, out = (a.label() for _ in range(5))
    a.put(R(0, 0, 11, 11, 10))                              # a1 = the end
    a.place(ends)
    a.put(I(7, 12, 10, 3))
    a.when(EQ, 12, ZERO, small)
    a.when(GEU, 10, 11, out)
    a.put(S(0, ZERO, 10, 0))
    a.addi(10, 10, 1)
    a.jump(ends)
    a.place(words_)
    a.sw(ZERO, 10, 0)
    a.addi(10, 10, 4)
    a.place(small)
    a.put(R(0x20, 0, 12, 11, 10))
    a.li(13, 4)
    a.when(GE, 12, 13, words_)
    a.place(last)
    a.when(GEU, 10, 11, out)
    a.put(S(0, ZERO, 10, 0))
    a.addi(10, 10, 1)
    a.jump(last)
    a.place(out)
    a.ret()


def copy(a):
    """a2 bytes from a1 to a0; the two may overlap."""
    down, words_, begin, last, up, out = (a.label() for _ in range(6))
    a.when(GE, ZERO, 12, out)
    a.put(R(0x20, 0, 13, 10, 11))
    a.when(LTU, 13, 12, up)
    a.put(R(0, 0, 12, 12, 11))                              # a2 = the end of the source
    a.put(R(0, 6, 13, 10, 11))
    a.put(I(7, 13, 13, 3))
    a.when(NE, 13, ZERO, last)
    a.jump(begin)
    a.place(words_)
    a.lw(14, 11, 0)
    a.sw(14, 10, 0)
    a.addi(11, 11, 4)
    a.addi(10, 10, 4)
    a.place(begin)
    a.put(R(0x20, 0, 13, 12, 11))
    a.li(14, 4)
    a.when(GE, 13, 14, words_)
    a.place(last)
    a.when(GEU, 11, 12, out)
    a.put(I(4, 14, 11, 0, 0x03))
    a.put(S(0, 14, 10, 0))
    a.addi(11, 11, 1)
    a.addi(10, 10, 1)
    a.jump(last)
    a.place(up)                                             # the target begins inside the source: from the end
    a.addi(12, 12, -1)
    a.put(R(0, 0, 13, 11, 12))
    a.put(I(4, 14, 13, 0, 0x03))
    a.put(R(0, 0, 13, 10, 12))
    a.put(S(0, 14, 13, 0))
    a.when(NE, 12, ZERO, up)
    a.place(out)
    a.ret()


def leading(a):
    """How many zero bits a0:a1 begins with."""
    high, one = a.label(), a.label()
    a.li(12, 0)
    a.when(NE, 11, ZERO, high)
    a.li(12, 32)
    a.mv(11, 10)
    a.place(high)
    for n in (16, 8, 4, 2, 1):
        skip = a.label()
        a.put(I(5, 13, 11, 32 - n))
        a.when(NE, 13, ZERO, skip)
        a.addi(12, 12, n)
        a.put(I(1, 11, 11, n))
        a.place(skip)
    a.when(NE, 11, ZERO, one)
    a.addi(12, 12, 1)
    a.place(one)
    a.mv(10, 12)
    a.ret()


def quotient(a):
    """56 bits of a0:a1 / a2:a3, where 1 <= the quotient < 2 and both are below 2 to the 54th. The last bit is also set if there is a rest."""
    for r, count in ((15, 28), (14, 28)):                   # its upper half, then the lower one
        again, skip = a.label(), a.label()
        a.li(r, 0)
        a.li(16, count)
        a.place(again)
        a.put(I(1, r, r, 1))
        a.put(R(0, 3, 17, 10, 12))                          # t = rest - divisor
        a.put(R(0x20, 0, 5, 10, 12))
        a.put(R(0x20, 0, 6, 11, 13))
        a.put(R(0x20, 0, 6, 6, 17))
        a.when(LT, 6, ZERO, skip)
        a.mv(10, 5)
        a.mv(11, 6)
        a.addi(r, r, 1)
        a.place(skip)
        a.put(I(5, 17, 10, 31))                             # rest * 2
        a.put(I(1, 10, 10, 1))
        a.put(I(1, 11, 11, 1))
        a.put(R(0, 6, 11, 11, 17))
        a.addi(16, 16, -1)
        a.when(NE, 16, ZERO, again)
    a.put(R(0, 6, 10, 10, 11))
    a.put(R(0, 3, 10, ZERO, 10))
    a.put(R(0, 6, 10, 10, 14))
    a.put(I(1, 14, 15, 28))
    a.put(R(0, 6, 10, 10, 14))
    a.put(I(5, 11, 15, 4))
    a.ret()


def divide_wide(a):
    """a1:a0 / a2 without signs, where a1 < a2: a0 = quotient, a1 = rest."""
    again, take, skip = a.label(), a.label(), a.label()
    a.li(13, 32)
    a.place(again)
    a.put(I(5, 14, 11, 31))
    a.put(I(1, 11, 11, 1))
    a.put(I(5, 15, 10, 31))
    a.put(R(0, 6, 11, 11, 15))
    a.put(I(1, 10, 10, 1))
    a.when(NE, 14, ZERO, take)
    a.when(LTU, 11, 12, skip)
    a.place(take)
    a.put(R(0x20, 0, 11, 11, 12))
    a.addi(10, 10, 1)
    a.place(skip)
    a.addi(13, 13, -1)
    a.when(NE, 13, ZERO, again)
    a.ret()


def one(word):
    def build(a):
        a.put(word)
        a.ret()
    return build


HELPERS = {'lib:__stop': stop, 'lib:__vector': vector, 'lib:__moved': moved, 'lib:__product_top': product_top, 'lib:__zero': zero, 'lib:__copy': copy,
           'lib:__leading': leading, 'lib:__quotient': quotient, 'lib:__divide_wide': divide_wide,
           'lib:__divide_unsigned': one(R(1, 5, 10, 10, 11)), 'lib:__rest_unsigned': one(R(1, 7, 10, 10, 11)),
           'lib:__below': one(R(0, 3, 10, 10, 11))}
