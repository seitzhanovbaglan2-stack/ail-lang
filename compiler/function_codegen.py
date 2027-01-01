"""AIL code generator: one checked function -> x86-64 machine code.

Every expression leaves its value in EAX, RAX (addresses) or XMM0 (f64, f32). The most
used variables live in registers, which calls preserve; a function without calls
prefers registers it need not save. Frame layout from RSP up: 32-byte shadow space
and stack arguments (only if the function makes calls), other scalars and
temporaries, arrays, saved XMM registers; pushed registers lie above the frame. Jumps get their
shortest form. The result refers to other functions, constants and globals only
by name, so it can be cached and linked later.
"""
import struct

from function_parser import AilError, Node, utf8
from checker import MAX_FRAME, Symbol, has_call, is_number, size_of, terminates

ARG_REGS = [1, 2, 8, 9]  # RCX, RDX, R8, R9
CC = {'<': 0xC, '>=': 0xD, '<=': 0xE, '>': 0xF, '==': 0x4, '!=': 0x5}
FLOAT_CC = {'>': 0x7, '>=': 0x3, '==': 0x4, '!=': 0x5}
SWAPPED = {'<': '>', '>': '<', '<=': '>=', '>=': '<=', '==': '==', '!=': '!='}
# op: (opcode of EAX <- EAX op [mem], ModR/M digit of the immediate form)
ALU = {'+': (0x03, 0), '-': (0x2B, 5), '&': (0x23, 4), '|': (0x0B, 1), '^': (0x33, 6), 'cmp': (0x3B, 7)}
FLOAT_OPS = {'+': b'\xF2\x0F\x58', '-': b'\xF2\x0F\x5C', '*': b'\xF2\x0F\x59', '/': b'\xF2\x0F\x5E', 'cmp': b'\x66\x0F\x2F'}
LOAD_F64, STORE_F64 = b'\xF2\x0F\x10', b'\xF2\x0F\x11'
LOAD = {'f64': LOAD_F64, 'f32': b'\xF3\x0F\x10'}      # by type; 0x8B and 0x89 for the others
STORE = {'f64': STORE_F64, 'f32': b'\xF3\x0F\x11'}
WIDEN, NARROW = b'\xF3\x0F\x5A', b'\xF2\x0F\x5A'   # CVTSS2SD, CVTSD2SS
RAX, RCX, RDX = 0, 1, 2
RSP = 4
SAVED, FREE = [3, 6, 7, 5, 12, 13, 14, 15], [10, 11, 9, 8]     # preserved by calls; free to use without calls
SAVED_XMM, FREE_XMM = [6, 7, 8, 9, 10, 11, 12, 13], [4, 5, 3, 2]

# Called when an index is out of range, with the array in RCX. If the array moved to grow (see __fresh in prelude.ail), return
# its new place in RCX and note it for next time; else stop the program. Keeps every other register.
MOVED = ('__moved', [], 'void', (), False, bytes.fromhex(
    '50 52 48 89CA'                     # PUSH RAX; PUSH RDX; MOV RDX, RCX
    '8379F800 751A 8B41FC 0FBAF01F 7311'       # next: CMP [RCX-8], 0; JNE done; MOV EAX, [RCX-4]; BTR EAX, 31; JNC done
    '48C1E004 480305 00000000 488D4808 EBE0'   # SHL RAX, 4; ADD RAX, [heap]; LEA RCX, [RAX+8]; JMP next
    '4839D1 7418 4889C8 482B05 00000000'       # done: CMP RCX, RDX; JE trap; MOV RAX, RCX; SUB RAX, [heap]
    '48C1E804 0FBAE81F 8942FC 5A 58 C3'        # SHR RAX, 4; BTS EAX, 31; MOV [RDX-4], EAX; POP RDX; POP RAX; RET
    '5A 58 0F0B'), b'', ((27, 'global', 'lib:__heap', 0), (48, 'global', 'lib:__heap', 0)))   # trap: ...; UD2


def imm8(value):
    return -128 <= value <= 127


def is_wide(type_):
    """Kept in a 64-bit general register."""
    return size_of(type_) == 8 and type_ != 'f64'


def float_bytes(e):
    return struct.pack('<f' if e.type == 'f32' else '<d', e.value)


def dword(value):
    return (value & 0xFFFFFFFF).to_bytes(4, 'little')


class FunctionCodeGenerator:
    def __init__(self, with_lines=False, careful=False):
        self.careful = careful        # without Windows nobody watches address 0 and the end of the stack, so the code does
        self.with_lines = with_lines  # note which code belongs to which line, for crash.py
        self.lines = []
        self.code = bytearray()
        self.marks = []     # (position, 'jump', condition, label) | (position, 'label', label)
        self.fixups = []    # (position of a disp32, kind, target, bytes between the disp32 and the next instruction)

    def generate(self, fn):
        """Return (code, unwind data, fixups)."""
        self.code, self.marks, self.fixups = bytearray(), [], []
        self.stubs = []     # (label, where to try again, register with the array, line) for each checked index
        self.line = fn.line
        self.fn, self.labels, self.loops, self.cached, self.traps = fn, 0, [], None, {}
        self.cursor = self.peak = 0 if fn.out_args < 0 else 32 + 8 * max(0, fn.out_args - 4)
        self.array_cursor = self.array_peak = 0
        pushed, xmms = self.assign_registers(fn)
        for sym in fn.symbols:
            if sym.register is None:
                sym.offset = self.alloc(sym.type)
        self.epilogue = self.label()
        self.block(fn.body)
        if fn.name == 'main' and not terminates(fn.body):
            self.load_imm(RAX, 0)
        self.place(self.epilogue)

        array_base = (self.peak + 7) & ~7
        frame = array_base + self.array_peak
        if xmms:
            frame = xmm_base = (frame + 15) & ~15
            frame += 16 * len(xmms)
        if (fn.out_args >= 0 or xmms) and (frame + 8 * len(pushed)) % 16 != 8:
            frame += 8  # keeps RSP 16-byte aligned at calls
        if frame > MAX_FRAME:
            raise AilError('E004', f"Function '{fn.name}' uses {frame} bytes of stack, the limit is {MAX_FRAME}",
                           fn.line, fn.col, "use heap arrays: new i32[n]")
        for i, xmm in enumerate(xmms):
            self.at(RSP, xmm_base + 16 * i)(b'\x0F\x28', xmm)     # MOVAPS xmm, [saved]
        if frame:
            self.adjust_rsp(0, frame)
        for register in reversed(pushed):
            self.emit(b'\x41' if register >= 8 else b'', 0x58 | register & 7)
        self.emit(0xC3)
        for label, again, r, line in self.stubs:
            self.place(label)
            self.at_line(line)
            if r != RCX:
                self.registers(0x87, r, RCX, True)         # XCHG RCX, r
            self.emit(0xE8)
            self.fixup('fn', 'lib:__moved')
            if r != RCX:
                self.registers(0x87, r, RCX, True)
            self.jump(again)
        for (line, code), label in self.traps.items():
            self.place(label)
            self.at_line(line)
            self.emit(code)
        body, fixups = self.assemble(array_base)

        # The prologue comes last because the frame size is known only now.
        self.code, self.marks = bytearray(), []
        steps = []  # unwind codes, in the order of the prologue
        for register in pushed:
            self.emit(b'\x41' if register >= 8 else b'', 0x50 | register & 7)
            steps.append(bytes([len(self.code), register << 4]))
        if frame >= 4096:  # touch each page in order so the stack can grow
            self.emit(0x41, 0xBA, dword(frame // 4096), 0x49, 0x89, 0xE3)  # MOV R10D, pages; MOV R11, RSP
            self.emit(0x49, 0x81, 0xEB, dword(4096), 0x45, 0x85, 0x1B)     # back: SUB R11, 4096; TEST [R11], R11D
            self.emit(0x41, 0xFF, 0xCA, 0x75, 0xF1)                        # DEC R10D; JNZ back
        if frame:
            self.adjust_rsp(5, frame)
            steps.append(bytes([len(self.code), (frame // 8 - 1) << 4 | 2]) if frame <= 128
                         else struct.pack('<BBH', len(self.code), 1, frame // 8))
        for i, xmm in enumerate(xmms):
            self.at(RSP, xmm_base + 16 * i)(b'\x0F\x29', xmm)     # MOVAPS [saved], xmm
            steps.append(struct.pack('<BBH', len(self.code), xmm << 4 | 8, xmm_base // 16 + i))
        codes = b''.join(reversed(steps))
        unwind = struct.pack('<BBBB', 1, len(self.code), len(codes) // 2, 0) + codes + b'\0' * (len(codes) % 4) if codes else b''
        watch = []
        if self.careful and fn.out_args >= 0:
            self.emit(0x48, 0x3B, 0x25)                    # CMP RSP, [__stack_end]; JA +3; UD1: stack overflow
            watch = [(len(self.code), 'global', 'lib:__stack_end', 0)]
            self.emit(dword(0), 0x77, 0x03, 0x0F, 0xB9, 0xC1)
        for i, sym in enumerate(fn.symbols):
            r, float_ = sym.register, sym.type == 'f64'
            if not self.uses.get(sym):
                continue
            if sym.narrow and i < 4:
                self.registers(WIDEN, i, i)
            if i >= 4:
                at = frame + 8 * len(pushed) + 8 + 8 * i
                if sym.narrow:
                    self._emit_rsp32(WIDEN, r or 0, at)
                    if r is None:
                        self._emit_rsp32(STORE_F64, 0, sym.offset)
                elif r is not None:
                    self._emit_rsp32(LOAD_F64 if float_ else 0x8B, r, at, is_wide(sym.type))
                else:
                    self._emit_rsp32(0x8B, RAX, at, True)
                    self._emit_rsp32(0x89, RAX, sym.offset, size_of(sym.type) == 8)
            elif r is not None and float_:
                if r != i:
                    self.registers(b'\x0F\x28', r, i)
            elif r is not None:                            # also clears the unused top half of an i32
                if r != ARG_REGS[i] or not is_wide(sym.type):
                    self.registers(0x89, ARG_REGS[i], r, is_wide(sym.type))
            elif sym.type == 'f64':
                self._emit_rsp32(STORE_F64, i, sym.offset)
            else:
                self._emit_rsp32(0x89, ARG_REGS[i], sym.offset, is_wide(sym.type))
        shift = len(self.code)
        if self.with_lines:
            self.lines = [(0, fn.line)] + [(shift + f[0], f[2]) for f in fixups if f[1] == 'line']
            fixups = [f for f in fixups if f[1] != 'line']
        return bytes(self.code) + body, unwind, watch + [(shift + at, *rest) for at, *rest in fixups]

    # --- registers ---
    def assign_registers(self, fn):
        """Give the most used variables registers. Return the general and XMM registers to save."""
        self.uses, self.spans, self.time = dict.fromkeys(fn.symbols, 0), {}, 0
        self.survey_block(fn.body, 1)
        homes = {}  # registers that hold a parameter on entry
        for i, sym in enumerate(fn.symbols):
            self.spans[sym] = 0, self.time
            if i < 4:
                homes[(sym.type == 'f64', i if sym.type == 'f64' else ARG_REGS[i])] = sym
        busy, saved = {}, {True: [], False: []}
        for sym in sorted(self.spans, key=lambda s: -self.uses[s]):
            uses, float_ = self.uses[sym], sym.type == 'f64'
            if uses <= 0 or sym.array or sym.place is not None:
                continue
            start, stop = self.spans[sym]
            pool = SAVED_XMM if float_ else SAVED
            if fn.out_args < 0:
                pool = (FREE_XMM if float_ else FREE) + pool
            for r in pool:
                key = float_, r
                if key in homes and homes[key] is not sym and sym in fn.symbols:
                    continue
                if any(start < b and a < stop for a, b in busy.get(key, ())):
                    continue
                if r in (SAVED_XMM if float_ else SAVED) and r not in saved[float_]:
                    if uses < (8 if float_ else 3):  # saving would cost more
                        break
                    saved[float_].append(r)
                sym.register = r
                busy.setdefault(key, []).append((start, stop))
                break
        # The collector looks for addresses on the stack, so it puts every register there.
        return SAVED if fn.name == '__collect' else saved[False], saved[True]

    def survey_block(self, body, weight):
        """Count uses of each variable, 8 times as much per loop, and note where it exists."""
        declared = []
        for s in body:
            self.time += 1
            kind = s.kind
            if kind == 'let':
                declared.append((s.sym, self.time))
                self.uses[s.sym] = self.uses.get(s.sym, 0) + weight
                self.survey(s.value, weight)
                self.survey(s.items or [], weight)
            elif kind == 'if':
                self.survey(s.cond, weight)
                self.survey_block(s.then, weight)
                self.survey_block(s.other, weight)
            elif kind == 'while':
                inner = min(weight * 8, 1 << 20)
                self.survey(s.cond, inner)
                self.survey_block(s.body, inner)
            elif kind == 'for':
                inner = min(weight * 8, 1 << 20)
                self.survey(s.start, weight)
                self.survey(s.stop, weight)
                s.limit = Node('var', s, sym=Symbol('', 'i32'), type='i32')
                start = self.time
                self.uses[s.sym] = self.uses.get(s.sym, 0) + 2 * inner
                self.uses[s.limit.sym] = 0 if is_number(s.stop) else inner
                self.survey_block(s.body, inner)
                self.spans[s.sym] = self.spans[s.limit.sym] = start, self.time
            else:
                self.survey(s, weight)
        self.time += 1
        for sym, start in declared:
            self.spans[sym] = start, self.time

    def survey(self, n, weight):
        kind = n.__class__
        if kind is Node:
            if n.kind == 'var':
                self.uses[n.sym] = self.uses.get(n.sym, 0) + weight
            elif n.kind == 'addr':
                self.uses[n.sym] = -1 << 40  # must have an address
            elif n.kind not in ('num', 'bool', 'str', 'fnref'):
                for key, value in n.__dict__.items():
                    if key != 'fn' and value.__class__ in (Node, list):
                        self.survey(value, weight)
        elif kind is list or kind is tuple:
            for x in n:
                self.survey(x, weight)

    def reg(self, e):
        """The general register that holds variable `e`, or None."""
        return e.sym.register if e.kind == 'var' and e.type != 'f64' else None

    def assemble(self, array_base):
        """Choose jump sizes, insert the jumps and patch array offsets."""
        jumps = [(i, m[0], m[2], m[3]) for i, m in enumerate(self.marks) if m[1] == 'jump']
        order = {m[2]: i for i, m in enumerate(self.marks) if m[1] == 'label'}
        # 0 bytes = a jump to the very next instruction, possible only forwards.
        sizes = [0 if order[label] > i else 2 for i, _, _, label in jumps]
        while True:
            labels, starts, shift = {}, [], 0
            for m in self.marks:
                if m[1] == 'label':
                    labels[m[2]] = m[0] + shift
                else:
                    starts.append(m[0] + shift)
                    shift += sizes[len(starts) - 1]
            distances = [labels[jump[3]] - start - size for jump, start, size in zip(jumps, starts, sizes)]
            wanted = [size if distance == 0 else max(size, 2 if imm8(distance) else 5 if jump[2] is None else 6)
                      for jump, size, distance in zip(jumps, sizes, distances)]
            if wanted == sizes:
                break
            sizes = wanted
        out, last = bytearray(), 0
        for (_, at, cc, _), size, distance in zip(jumps, sizes, distances):
            out += self.code[last:at]
            last = at
            if size == 2:
                out += bytes([0xEB if cc is None else 0x70 | cc, distance & 0xFF])
            elif size:
                out += (b'\xE9' if cc is None else bytes([0x0F, 0x80 | cc])) + dword(distance)
        out += self.code[last:]
        fixups, passed, shift = [], 0, 0
        for at, kind, target, tail in self.fixups:
            while passed < len(jumps) and jumps[passed][1] <= at:
                shift += sizes[passed]
                passed += 1
            if kind == 'array':
                out[at + shift:at + shift + 4] = dword(array_base + target)
            else:
                fixups.append((at + shift, kind, target, tail))
        return bytes(out), fixups

    # --- emit helpers ---
    def emit(self, *parts):
        code = self.code
        for p in parts:
            if p.__class__ is int:
                code.append(p & 0xFF)
            else:
                code += p

    def at_line(self, line):
        """The code that follows belongs to this source line."""
        self.line = line
        if self.with_lines:
            self.fixups.append((len(self.code), 'line', line, 0))

    def on_line(self, e):
        """The next instructions may fail; an expression can stand on several lines."""
        if e.line != self.line:
            self.at_line(e.line)

    def label(self):
        self.labels += 1
        return self.labels

    def place(self, label):
        self.marks.append((len(self.code), 'label', label))

    def jump(self, label, cc=None):
        self.marks.append((len(self.code), 'jump', cc, label))

    def fixup(self, kind, target, tail=0):
        self.fixups.append((len(self.code), kind, target, tail))
        self.code += b'\0\0\0\0'

    def op(self, opcode, rex):
        """An opcode with its REX prefix, which belongs after an F2, F3 or 66 prefix."""
        if not rex:
            self.emit(opcode)
        elif opcode.__class__ is bytes and opcode[0] in (0xF2, 0xF3, 0x66):
            self.emit(opcode[:1], 0x40 | rex, opcode[1:])
        else:
            self.emit(0x40 | rex, opcode)

    def registers(self, opcode, reg, rm, wide=False):
        """opcode with two registers; `rm` is the one that could also be memory."""
        self.op(opcode, wide << 3 | reg >> 3 << 2 | rm >> 3)
        self.emit(0xC0 | (reg & 7) << 3 | rm & 7)

    def at(self, base, offset=0, index=None, size=1, array=False):
        """The operand [base + index*size + offset], as a function emitting `opcode reg, operand`.
        With `array`, offset is that of a stack array and base is RSP."""
        def operand(opcode, reg, wide=False):
            rex = wide << 3 | reg >> 3 << 2 | base >> 3
            if index is not None:
                rex |= index >> 3 << 1
            if opcode == 0x88 and reg >= 4:
                rex |= 0x40  # SIL, not DH
            self.op(opcode, rex)
            mod = 0x80 if array or not imm8(offset) else 0 if offset == 0 and base & 7 != 5 else 0x40
            if index is None and base & 7 != 4:
                self.emit(mod | (reg & 7) << 3 | base & 7)
            else:
                scale = {1: 0, 4: 0x80, 8: 0xC0}[size]
                self.emit(mod | (reg & 7) << 3 | 4, (scale | (index & 7) << 3 if index is not None else 0x20) | base & 7)
            if array:
                self.fixup('array', offset)
            elif mod:
                self.emit(offset if mod == 0x40 else dword(offset))
        return operand

    def adjust_rsp(self, digit, amount):
        """ADD (digit 0) or SUB (digit 5) RSP, amount."""
        self.emit(0x48, 0x83 if imm8(amount) else 0x81, 0xC4 | digit << 3,
                  amount if imm8(amount) else dword(amount))

    def _emit_rsp32(self, opcode, reg, offset, wide=False):
        """opcode reg, [RSP+offset]; `opcode` is an int or bytes."""
        if not 0 <= reg <= 15:
            raise ValueError(f"Invalid register: {reg}")
        if not -0x80000000 <= offset <= 0x7FFFFFFF:
            raise ValueError(f"Displacement outside signed 32-bit range: {offset}")
        self.op(opcode, wide << 3 | reg >> 3 << 2)
        if imm8(offset):
            self.emit(0x44 | (reg & 7) << 3, 0x24, offset)
        else:
            self.emit(0x84 | (reg & 7) << 3, 0x24, dword(offset))

    def emit_store_rsp32(self, offset, reg):
        self._emit_rsp32(0x89, reg, offset)

    def emit_load_rsp32(self, reg, offset):
        self._emit_rsp32(0x8B, reg, offset)

    def memory(self, opcode, reg, sym, wide=False, tail=0):
        """opcode reg, variable; `tail` counts immediate bytes that follow."""
        r = sym.register
        if r is not None:
            if sym.type != 'f64':
                self.registers(opcode, reg, r, wide)
            elif opcode == 0x8B:                           # MOVQ r64, xmm
                self.registers(b'\x66\x0F\x7E', r, reg, True)
            elif opcode == STORE_F64:
                self.registers(b'\x0F\x28', r, reg)
            else:
                self.registers(b'\x0F\x28' if opcode == LOAD_F64 else opcode, reg, r)
        elif sym.place is None and not sym.array:
            self._emit_rsp32(opcode, reg, sym.offset, wide)
        elif sym.place is None:
            self.at(RSP, sym.offset, array=True)(opcode, reg, wide)
        else:
            self.op(opcode, wide << 3 | reg >> 3 << 2)
            self.emit(0x05 | (reg & 7) << 3)
            self.fixup('global', sym.place, tail)

    def constant(self, opcode, reg, data, wide=False, skip=0):
        """opcode reg, [constant bytes]"""
        self.op(opcode, wide << 3 | reg >> 3 << 2)
        self.emit(0x05 | (reg & 7) << 3)
        self.fixup('data', data, -skip)

    def load_imm(self, reg, value, wide=False):
        high = reg >= 8
        if not -0x80000000 <= value < 0x80000000:                                 # MOV r, imm64
            self.emit(0x49 if high else 0x48, 0xB8 | reg & 7, (value & (1 << 64) - 1).to_bytes(8, 'little'))
        elif wide and value < 0 and (value < -128 or self.loops):                                               # MOV r, imm32 (sign-extended)
            self.emit(0x49 if high else 0x48, 0xC7, 0xC0 | reg & 7, dword(value))
        elif value == 0:
            self.emit(b'\x45' if high else b'', 0x31, 0xC0 | (reg & 7) * 9)       # XOR r, r
        elif imm8(value) and not self.loops:                                      # shorter but slower
            self.emit(0x6A, value, b'\x41' if high else b'', 0x58 | reg & 7)      # PUSH imm8; POP r
        else:
            self.emit(b'\x41' if high else b'', 0xB8 | reg & 7, dword(value))     # MOV r, imm32

    def alloc(self, type_):
        size = size_of(type_)
        offset = (self.cursor + size - 1) & -size
        self.cursor = offset + size
        self.peak = max(self.peak, self.cursor)
        return offset

    def temp(self, type_):
        """Save the current value in a new slot and return its offset."""
        offset = self.alloc(type_)
        self._emit_rsp32(STORE.get(type_, 0x89), 0, offset, is_wide(type_))
        return offset

    def store_variable(self, sym):
        self.memory(STORE_F64 if sym.type == 'f64' else 0x89, 0, sym, is_wide(sym.type))
        self.cached = (len(self.code), len(self.marks), sym)  # the register still equals the variable

    def set_variable(self, sym, value):
        """variable = value"""
        r = sym.register
        if r is not None and sym.type != 'f64' and self.is_simple(value):
            self.load_simple(r, value)
        elif r is not None and sym.type != 'f64' and value.kind in ('index', 'field'):
            self.load_place(value, r)
        else:
            self.value(value)
            self.store_variable(sym)

    def update(self, sym, op, b):
        """variable = variable op b, for a variable in a register. False if there is no short way."""
        r, wide = sym.register, is_wide(sym.type)
        if sym.type == 'f64':
            if self.is_scalar(b) and b.kind == 'var':
                self.memory(FLOAT_OPS[op], r, b.sym)
            else:
                self.value(b)
                self.registers(FLOAT_OPS[op], r, 0)
            return True
        if op not in ALU and op != '*':
            return False
        number = is_number(b)
        if sym.type == 'ptr' and not number:
            self.value(b)
            self.emit(0x48, 0x98)                          # CDQE
            self.registers(0x03, r, RAX, True)
        elif number:
            v = int(b.value)
            if op == '*':
                self.registers(0x6B if imm8(v) else 0x69, r, r, wide)
            else:
                self.registers(0x83 if imm8(v) else 0x81, ALU[op][1], r, wide)
            self.emit(v if imm8(v) else dword(v))
        else:
            opcode = b'\x0F\xAF' if op == '*' else ALU[op][0]
            if b.kind == 'var' and not b.sym.array:
                self.memory(opcode, r, b.sym, wide)
            else:
                self.value(b)
                self.registers(opcode, r, RAX, wide)
        return True

    # --- statements ---
    def block(self, body):
        saved = self.cursor, self.array_cursor
        for s in body:
            self.at_line(s.line)
            getattr(self, 'stmt_' + s.kind)(s)
            if terminates([s]):
                break  # the rest is unreachable
        self.cursor, self.array_cursor = saved

    def stmt_let(self, s):
        sym = s.sym
        if not sym.array:
            if sym.register is not None:
                return self.set_variable(sym, s.value)
            self.value(s.value)
            sym.offset = self.alloc(sym.type)
            self.store_variable(sym)
            return
        item, count = sym.array
        size = item * count
        header = 8 if sym.escapes and sym.type != 'ptr' else 0
        sym.offset = self.array_cursor + header
        self.array_cursor += header + ((size + 7) & ~7)
        self.array_peak = max(self.array_peak, self.array_cursor)
        if self.array_peak > MAX_FRAME:
            raise AilError('E004', f"Array '{sym.name}' does not fit the {MAX_FRAME}-byte stack limit of a function",
                           s.line, s.col, "use the heap: new i32[n], or a global")
        if header:  # length, and capacity 0
            self.emit(0x48, 0xC7, 0x84, 0x24)
            self.fixup('array', sym.offset - 8)
            self.emit(dword(count))
        if s.items is None or not s.full:
            if size <= 16:
                self.emit(0x31, 0xC0)
                for at in range(0, size, 8):
                    self.emit(0x48, 0x89, 0x84, 0x24)  # MOV [array+at], RAX
                    self.fixup('array', sym.offset + at)
            else:
                self.emit(0x48, 0x89, 0xFA)            # MOV RDX, RDI (it may hold a variable)
                self.memory(0x8D, 7, sym, True)        # LEA RDI, [array]
                self.load_imm(RCX, size)
                self.emit(0x31, 0xC0, 0xF3, 0xAA)      # XOR EAX, EAX; REP STOSB
                self.emit(0x48, 0x89, 0xD7)            # MOV RDI, RDX
        for i, value in enumerate(s.items or []):
            self.value(value)
            self.emit(b'\x48' if is_wide(value.type) else b'', STORE.get(value.type, 0x89), 0x84, 0x24)
            self.fixup('array', sym.offset + item * i)

    def stmt_assign(self, s):
        target, value = s.target, s.value
        if target.kind != 'var':
            return self.store_place(target, value)
        sym = target.sym
        if sym.register is not None and value.kind == 'bin' and value.type == sym.type and value.op in '+-*/%&|^<<>>':
            a, b = value.left, value.right
            if value.op in '+*&|^' and b.kind == 'var' and b.sym is sym and not (a.kind == 'var' and a.sym is sym):
                a, b = b, a
            if a.kind == 'var' and a.sym is sym and self.update(sym, value.op, b):
                return
        # x = x + 1 works directly on memory.
        if value.kind == 'bin' and value.op in ('+', '-') and sym.type in ('i32', 'i64') and value.left.kind == 'var' \
                and value.left.sym is sym and value.right.kind == 'num' and imm8(value.right.value):
            self.memory(0x83, 0 if value.op == '+' else 5, sym, is_wide(sym.type), tail=1)
            self.emit(value.right.value)
            return
        self.set_variable(sym, value)

    def stmt_expr(self, s):
        self.value(s.expr)

    def stmt_assert(self, s):
        self.branch(s.cond, self.trap(b'\x0F\xB9\xC0' if self.careful else b'\xCD\x2C'), False)  # UD1 or INT 2C: assertion failed

    def stmt_ret(self, s):
        if s.value is not None:
            self.value(s.value)
        self.jump(self.epilogue)

    def stmt_if(self, s):
        if is_number(s.cond):
            return self.block(s.then if s.cond.value else s.other)
        other, done = self.label(), self.label()
        self.branch(s.cond, other, False)
        self.block(s.then)
        if s.other and not terminates(s.then):
            self.jump(done)
        self.place(other)
        self.block(s.other)
        self.place(done)

    def loop(self, body, step, test, skip_first_test):
        """body; step; test at the bottom, so each pass takes one jump."""
        top, next_, check, done = (self.label() for _ in range(4))
        if not skip_first_test:
            self.jump(check)
        self.place(top)
        self.loops.append((next_, done))
        self.block(body)
        self.loops.pop()
        self.place(next_)
        step()
        self.place(check)
        test(top)
        self.place(done)

    def stmt_while(self, s):
        if not is_number(s.cond):
            def test(top):
                self.at_line(s.line)
                self.branch(s.cond, top, True)
            self.loop(s.body, lambda: None, test, False)
        elif s.cond.value:
            self.loop(s.body, lambda: None, self.jump, True)

    def stmt_for(self, s):
        saved = self.cursor
        sym, limit = s.sym, None
        if sym.register is None:
            sym.offset = self.alloc('i32')
        self.set_variable(sym, s.start)
        if not is_number(s.stop):  # evaluate the end once
            limit = s.limit.sym
            if limit.register is None:
                limit.offset = self.alloc('i32')
            self.set_variable(limit, s.stop)

        def step():
            self.at_line(s.line)
            self.memory(0x83, 0, sym)                      # ADD i, 1
            self.emit(1)

        def test(top):
            if limit is None:
                stop = int(s.stop.value)
                self.memory(0x83 if imm8(stop) else 0x81, 7, sym)  # CMP i, imm
                self.emit(stop if imm8(stop) else dword(stop))
            else:
                r = sym.register
                if r is None:
                    r = RAX
                    self.memory(0x8B, RAX, sym)
                self.memory(0x3B, r, limit)
            self.jump(top, CC['<'])

        self.loop(s.body, step, test, is_number(s.start) and limit is None and s.start.value < s.stop.value)
        self.cursor = saved

    def stmt_break(self, s):
        self.jump(self.loops[-1][1])

    def stmt_continue(self, s):
        self.jump(self.loops[-1][0])

    # --- conditions ---
    def branch(self, e, label, when):
        """Jump to `label` if the truth of `e` equals `when`, else fall through."""
        if is_number(e):
            if bool(e.value) == when:
                self.jump(label)
        elif e.kind == 'un' and e.op == 'not':
            self.branch(e.operand, label, not when)
        elif e.kind == 'bin' and e.op in ('and', 'or'):
            if (e.op == 'or') == when:  # either side alone decides
                self.branch(e.left, label, when)
                self.branch(e.right, label, when)
            else:
                skip = self.label()
                self.branch(e.left, skip, not when)
                self.branch(e.right, label, when)
                self.place(skip)
        elif e.kind == 'bin' and e.op in CC:
            if e.left.type == 'f64':
                return self.branch_float(e, label, when)
            cc = CC[self.compare(e)]
            self.jump(label, cc if when else cc ^ 1)
        else:
            self.test(e, is_wide(e.type))
            self.jump(label, 5 if when else 4)

    def branch_float(self, e, label, when):
        """COMISD sets the parity flag when a side is not a number; every test but != is then false."""
        a, b, op = e.left, e.right, e.op
        if op in ('<', '<='):  # the flags for "above" are also right for not-a-number
            self.value(a)
            slot = self.temp('f64')
            self.value(b)
            self._emit_rsp32(FLOAT_OPS['cmp'], 0, slot)
            op = SWAPPED[op]
        else:
            self.float_op('cmp', a, b)
        if op in ('>', '>='):
            return self.jump(label, FLOAT_CC[op] if when else FLOAT_CC[op] ^ 1)
        if (op == '!=') == when:
            self.jump(label, 0xA)      # JP
            self.jump(label, 0x5)      # JNE
        else:
            skip = self.label()
            self.jump(skip, 0xA)
            self.jump(label, 0x4)
            self.place(skip)

    def test(self, e, wide):
        """Compare with 0."""
        r = self.reg(e)
        if r is None:
            r = RAX
            self.value(e)
        self.registers(0x85, r, r, wide)

    def compare(self, e):
        """Set the CPU flags; return the operator to test them with."""
        a, b, op, wide = e.left, e.right, e.op, is_wide(e.left.type)
        if is_number(a):
            a, b, op = b, a, SWAPPED[op]
        if is_number(b) and b.value == 0:
            self.test(a, wide)
        else:
            self.alu('cmp', a, b, wide)
        return op

    # --- expressions ---
    def is_scalar(self, e):
        return e.kind in ('num', 'bool') or (e.kind == 'var' and not e.sym.array)

    def is_simple(self, e):
        """Loadable into any register without touching the others."""
        return e.kind in ('num', 'bool', 'str', 'var', 'addr', 'fnref')

    def load_simple(self, reg, e):
        """Load into a general register, or into XMM`reg` for f64 and f32."""
        if e.type in LOAD:
            if e.kind == 'num':
                if e.value == 0 and str(e.value)[0] != '-':
                    self.emit(0x0F, 0x57, 0xC0 | reg * 9)                          # XORPS x, x
                else:
                    self.constant(LOAD[e.type], reg, float_bytes(e))
            elif reg or self.cached != (len(self.code), len(self.marks), e.sym):
                self.memory(LOAD_F64, reg, e.sym)
        elif e.kind in ('num', 'bool'):
            self.load_imm(reg, int(e.value), is_wide(e.type))
        elif e.kind == 'str':
            text = utf8(e.value)
            if e.raw:
                self.constant(0x8D, reg, text, True)
            else:                                          # length in front, like an array, and a final 0 for C
                self.constant(0x8D, reg, struct.pack('<ii', len(text), len(text)) + text + b'\0', True, 8)
        elif e.kind == 'fnref':
            self.emit(0x4C if reg >= 8 else 0x48, 0x8D, 0x05 | (reg & 7) << 3)     # LEA reg, [function]
            self.fixup('fn', e.id)
        elif e.kind == 'addr' or e.sym.array:
            self.memory(0x8D, reg, e.sym, True)
        elif reg or self.cached != (len(self.code), len(self.marks), e.sym):
            self.memory(0x8B, reg, e.sym, is_wide(e.type))

    def value(self, e):
        """Evaluate into EAX, RAX or XMM0."""
        if self.is_simple(e):
            self.load_simple(0, e)
        else:
            getattr(self, 'value_' + e.kind)(e)

    def value_un(self, e):
        if e.op == 'not':
            return self.truth(e)
        self.value(e.operand)
        self.emit(b'\x48' if e.type == 'i64' else b'', 0xF7, 0xD8 if e.op == '-' else 0xD0)

    def value_convert(self, e):
        self.value(e.operand)
        if e.type == 'i64':
            self.emit(0x48, 0x63, 0xC0)      # MOVSXD RAX, EAX
        elif e.operand.type == 'i64':
            self.emit(b'\xF2\x48\x0F\x2A\xC0')  # CVTSI2SD XMM0, RAX
        else:
            self.emit(b'\xF2\x0F\x2A\xC0')  # CVTSI2SD XMM0, EAX

    def value_widen(self, e):
        self.value(e.operand)
        self.registers(WIDEN, 0, 0)

    def value_narrow(self, e):
        self.value(e.operand)
        self.registers(NARROW, 0, 0)

    def value_cast(self, e):
        self.value(e.operand)                # an address and an i64 are the same 64 bits

    def value_truncate(self, e):
        self.value(e.operand)
        if e.operand.type == 'f64':          # else i64 to i32: just ignore the top half
            self.emit(b'\xF2\x48\x0F\x2C\xC0' if e.type == 'i64' else b'\xF2\x0F\x2C\xC0')  # CVTTSD2SI
        else:
            self.emit(0x89, 0xC0)            # MOV EAX, EAX

    def truth(self, e):
        """Turn a condition into 0 or 1."""
        no, done = self.label(), self.label()
        self.branch(e, no, False)
        self.load_imm(RAX, 1)
        self.jump(done)
        self.place(no)
        self.load_imm(RAX, 0)
        self.place(done)

    def value_pick(self, e):
        """a if condition else b"""
        other, done = self.label(), self.label()
        self.branch(e.cond, other, False)
        self.value(e.left)
        self.jump(done)
        self.place(other)
        self.value(e.right)
        self.place(done)

    def immediate(self, digit, reg, v, wide):
        """ADD, SUB, AND, OR, XOR or CMP reg, v"""
        if reg == RAX and not imm8(v):
            self.emit(b'\x48' if wide else b'', digit << 3 | 5, dword(v))
        else:
            self.registers(0x83 if imm8(v) else 0x81, digit, reg, wide)
            self.emit(v if imm8(v) else dword(v))

    def alu(self, op, a, b, wide=False):
        """EAX = a op b, or compare them for op 'cmp'."""
        opcode, digit = ALU[op]
        commutes = op in ('+', '&', '|', '^')
        if commutes and is_number(a):
            a, b = b, a
        fixed = self.reg(a)  # a variable that evaluating b cannot change
        if is_number(b) or b.kind == 'var' and not b.sym.array:
            into = RAX
            if op == 'cmp' and fixed is not None:
                into = fixed
            else:
                self.value(a)
            if is_number(b):
                self.immediate(digit, into, int(b.value), wide)
            else:
                self.memory(opcode, into, b.sym, wide)
        elif fixed is not None:
            self.value(b)
            if commutes:
                self.memory(opcode, RAX, a.sym, wide)
            elif op == 'cmp':
                self.memory(0x39, RAX, a.sym, wide)        # CMP a, EAX
            else:
                self.registers(0x89, RAX, RCX, wide)       # b to ECX
                self.memory(0x8B, RAX, a.sym, wide)
                self.registers(0x2B, RAX, RCX, wide)
        else:
            saved = self.cursor
            self.value(a)
            slot = self.temp('i64' if wide else 'i32')
            self.value(b)
            if commutes:
                self._emit_rsp32(opcode, RAX, slot, wide)
            elif op == 'cmp':
                self._emit_rsp32(0x39, RAX, slot, wide)    # CMP [slot], EAX
            else:
                self._emit_rsp32(0x29, RAX, slot, wide)    # SUB [slot], EAX
                self._emit_rsp32(0x8B, RAX, slot, wide)
            self.cursor = saved

    def float_op(self, op, a, b):
        """XMM0 = a op b, or compare them for op 'cmp'."""
        opcode = FLOAT_OPS[op]
        if b.kind == 'num':
            self.value(a)
            self.constant(opcode, 0, struct.pack('<d', b.value))
        elif self.is_scalar(b):
            self.value(a)
            self.memory(opcode, 0, b.sym)
        else:
            saved = self.cursor
            if self.is_scalar(a) and not has_call(b):
                self.value(b)
                self.emit(0x0F, 0x28, 0xC8)                # MOVAPS XMM1, XMM0
                self.load_simple(0, a)
            else:
                self.value(a)
                slot = self.temp('f64')
                self.value(b)
                self.emit(0x0F, 0x28, 0xC8)
                self._emit_rsp32(LOAD_F64, 0, slot)
            self.emit(opcode, 0xC1)                        # op XMM0, XMM1
            self.cursor = saved

    def value_bin(self, e):
        op, a, b = e.op, e.left, e.right
        if op in ('and', 'or') or (op in CC and a.type == 'f64'):
            return self.truth(e)
        if e.type == 'f64':
            return self.float_op(op, a, b)
        if op in CC:
            op = self.compare(e)
            self.emit(0x0F, 0x90 | CC[op], 0xC0, 0x0F, 0xB6, 0xC0)  # SETcc AL; MOVZX EAX, AL
            return
        if e.type == 'ptr':
            return self.pointer_add(a, b)
        if op in ALU:
            return self.alu(op, a, b, e.type == 'i64')
        wide = e.type == 'i64'
        rex = b'\x48' if wide else b''
        if op == '*' and is_number(a):
            a, b = b, a
        if is_number(b):
            self.value(a)
            v = int(b.value)
            if op == '*':
                self.emit(rex, 0x6B if imm8(v) else 0x69, 0xC0, v if imm8(v) else dword(v))
            elif op in ('<<', '>>'):
                self.emit(rex, 0xC1, 0xE0 if op == '<<' else 0xF8, v & (63 if wide else 31))
            elif v > 1 and v & v - 1 == 0:                 # round towards 0: add divisor - 1 to a negative number
                bits = v.bit_length() - 1
                self.emit(rex, 0x99, rex, 0xC1, 0xEA, (64 if wide else 32) - bits, rex, 0x01, 0xD0)  # CDQ; SHR EDX; ADD EAX, EDX
                if op == '/':
                    self.emit(rex, 0xC1, 0xF8, bits)
                else:
                    self.immediate(4, RAX, v - 1, wide)
                    self.emit(rex, 0x29, 0xD0)
            elif v > 1 and not wide and self.loops:        # multiply by 1/v; longer than IDIV but much faster
                shift = 31 + v.bit_length()
                if op == '%':
                    self.emit(0x89, 0xC2)                  # MOV EDX, EAX
                self.emit(0x48, 0x98, 0xB9, dword((1 << shift) // v + 1), 0x48, 0x0F, 0xAF, 0xC8)  # CDQE; MOV ECX, m; IMUL RCX, RAX
                self.emit(0x48, 0xC1, 0xF9, shift, 0x48, 0xC1, 0xE8, 63, 0x01, 0xC8)  # SAR RCX, shift; SHR RAX, 63; ADD EAX, ECX
                if op == '%':
                    self.registers(0x6B if imm8(v) else 0x69, RAX, RAX)
                    self.emit(v if imm8(v) else dword(v))
                    self.emit(0x29, 0xC2, 0x89, 0xD0)      # SUB EDX, EAX; MOV EAX, EDX
            else:
                self.load_imm(RCX, v, wide)
                self.on_line(e)
                self.op_ecx(op, rex)
        elif b.kind == 'var' and not b.sym.array:
            self.value(a)
            if op == '*':
                self.memory(b'\x0F\xAF', RAX, b.sym, wide)
            else:
                self.memory(0x8B, RCX, b.sym, wide)
                self.on_line(e)
                self.op_ecx(op, rex)
        elif self.is_scalar(a) and (self.reg(a) is not None or not has_call(b)):  # nothing in b can change a
            self.value(b)
            if op == '*' and a.kind == 'var':
                return self.memory(b'\x0F\xAF', RAX, a.sym, wide)
            self.emit(rex, 0x89, 0xC1)                     # MOV ECX, EAX
            self.load_simple(RAX, a)
            self.on_line(e)
            self.op_ecx(op, rex)
        else:
            saved = self.cursor
            self.value(a)
            slot = self.temp(e.type)
            self.value(b)
            self.emit(rex, 0x89, 0xC1)
            self._emit_rsp32(0x8B, RAX, slot, wide)
            self.on_line(e)
            self.op_ecx(op, rex)
            self.cursor = saved

    def op_ecx(self, op, rex):
        """EAX = EAX op ECX, or with 64-bit registers if `rex` is set."""
        if op == '*':
            self.emit(rex, 0x0F, 0xAF, 0xC1)
        elif op in ('<<', '>>'):
            self.emit(rex, 0xD3, 0xE0 if op == '<<' else 0xF8)
        else:
            self.emit(rex, 0x99, rex, 0xF7, 0xF9)          # CDQ; IDIV ECX
            if op == '%':
                self.emit(rex, 0x92)                       # XCHG EAX, EDX

    def pointer_add(self, p, n):
        """RAX = p + n bytes"""
        r = self.reg(p)
        if is_number(n):
            v = int(n.value)
            if r is not None:
                return self.at(r, v)(0x8D, RAX, True)      # LEA RAX, [p+v]
            self.value(p)
            return self.immediate(0, RAX, v, True)
        if r is not None:
            self.value(n)
            self.emit(0x48, 0x98)                          # CDQE
            return self.registers(0x03, RAX, r, True)
        saved = self.cursor
        if self.is_simple(p) and not has_call(n):
            self.value(n)
            self.emit(0x48, 0x63, 0xC8)                    # MOVSXD RCX, EAX
            self.load_simple(RAX, p)
        else:
            self.value(p)
            slot = self.temp('ptr')
            self.value(n)
            self.emit(0x48, 0x63, 0xC8)
            self._emit_rsp32(0x8B, RAX, slot, True)
        self.emit(0x48, 0x01, 0xC8)                        # ADD RAX, RCX
        self.cursor = saved

    def value_load(self, e):
        self.value(e.ptr)
        self.emit(0x8B, 0x00)

    def value_store(self, e):
        saved = self.cursor
        self.value(e.ptr)
        if self.is_simple(e.value):
            self.load_simple(RCX, e.value)
            self.emit(0x89, 0x08)                          # MOV [RAX], ECX
        else:
            slot = self.temp('ptr')
            self.value(e.value)
            self._emit_rsp32(0x8B, RCX, slot, True)
            self.emit(0x89, 0x01)                          # MOV [RCX], EAX
        self.cursor = saved

    def value_put(self, e):
        self.store_place(e.target, e.value)

    def value_new(self, e):
        """Allocate, then store each part at its offset."""
        saved = self.cursor
        self.value(e.memory)
        parts = [(at, v) for at, v in e.parts if not (v.kind in ('num', 'bool') and not v.value and str(v.value)[0] != '-')]
        if parts:
            slot = self.temp('ptr')
            for at, v in parts:
                self.value(v)
                self._emit_rsp32(0x8B, RCX, slot, True)
                self.at(RCX, at)(STORE.get(v.type, 0x89), 0, is_wide(v.type))
            self._emit_rsp32(0x8B, RAX, slot, True)
        self.cursor = saved

    # --- elements and fields ---
    def trap_if(self, cc):
        self.jump(self.trap(b'\x0F\x0B'), cc)                # UD2: array index out of range

    def trap(self, code):
        """A label where the program ends with this instruction, one for each line."""
        key = self.line, code
        if key not in self.traps:
            self.traps[key] = self.label()
        return self.traps[key]

    def check(self, r, text, cc, compare):
        """Compare an index with the length in front of the array or text in r; `cc` means out of range."""
        if text:
            compare()
            return self.trap_if(cc)
        again, label = self.label(), self.label()
        self.place(again)
        compare()
        self.jump(label, cc)
        self.stubs.append((label, again, r, self.line))

    def refuse_null(self, r):
        if self.careful:
            self.registers(0x85, r, r, True)                # TEST r, r; JZ trap
            self.jump(self.trap(b'\x0F\xFF\xC0'), 0x4)      # UD0: null value used

    def find_place(self, e):
        """Compute where an element or field lives, using only RAX and RCX. Return its memory operand."""
        if e.kind == 'field':
            r = self.reg(e.base)
            if r is None and self.is_simple(e.base):
                self.load_simple(RCX, e.base)
                r = RCX
            elif r is None:
                self.value(e.base)
                r = RAX
            self.on_line(e)
            self.refuse_null(r)
            return self.at(r, e.offset)
        base, i, size = e.base, e.index, e.size
        array = base.sym.array if base.kind == 'var' else None
        if array and base.sym.place is None:  # directly on the stack
            offset = base.sym.offset
            if is_number(i):
                return self.at(RSP, offset + int(i.value) * size, array=True)
            index = self.index_register(i)
            self.on_line(e)
            self.immediate(7, index, array[1], False)
            self.trap_if(0x3)
            return self.at(RSP, offset, index, size, array=True)

        header = e.checked and not array
        r = self.reg(base)
        if is_number(i):
            if r is None:
                r = RCX if self.is_simple(base) else RAX
                self.load_simple(RCX, base) if r else self.value(base)
            self.on_line(e)
            if header:                                     # CMP dword [base-8], i; JBE trap
                v, text = int(i.value), base.type == 'str'
                self.check(r, text, 0x2 if text else 0x6,  # s[len(s)] is the final 0
                           lambda: (self.at(r, -8)(0x83 if imm8(v) else 0x81, 7), self.emit(v if imm8(v) else dword(v))))
            return self.at(r, int(i.value) * size)
        saved = self.cursor
        if r is not None:
            index = self.index_register(i, not e.checked)
        elif self.is_simple(base) and not has_call(i):
            index = self.index_register(i, not e.checked)
            self.load_simple(RCX, base)
        else:
            self.value(base)
            slot = self.temp('ptr')
            index = self.index_register(i, not e.checked)
            self._emit_rsp32(0x8B, RCX, slot, True)
        self.cursor = saved
        self.on_line(e)
        if r is None:
            r = RCX
        if array:
            self.immediate(7, index, array[1], False)
            self.trap_if(0x3)
        elif header:
            text = base.type == 'str'                      # CMP index, [base-8]; JA or JAE
            self.check(r, text, 0x7 if text else 0x3, lambda: self.at(r, -8)(0x3B, index))
        return self.at(r, 0, index, size)

    def index_register(self, i, signed=False):
        """The register holding i as a 64-bit number: that of a variable, or RAX."""
        r = self.reg(i)
        if r is None or signed:
            self.index_value(i, signed)
            r = RAX
        return r

    def index_value(self, i, signed=False):
        """RAX = i as a 64-bit number."""
        self.value(i)
        if signed:
            self.emit(0x48, 0x98)                          # CDQE
        elif i.kind == 'call':
            self.emit(0x89, 0xC0)                          # MOV EAX, EAX: a DLL may leave junk in the top half

    def value_index(self, e):
        self.load_place(e, 0)

    def load_place(self, e, reg):
        operand = self.find_place(e)
        if e.size == 1:
            operand(b'\x0F\xB6', reg)                      # MOVZX reg, byte
        else:
            operand(LOAD.get(e.type, 0x8B), reg, is_wide(e.type))

    value_field = value_index

    def store_place(self, target, value):
        """element or field = value"""
        float_ = value.type in STORE
        opcode = STORE[value.type] if float_ else 0x88 if target.size == 1 else 0x89
        wide = is_wide(target.type)
        saved = self.cursor
        source = 0 if float_ else RDX
        # Does finding the place need no scratch register, and can the value not move it?
        steady = self.reg(target.base) is not None and (target.kind == 'field' or is_number(target.index)
                                                        or target.checked and self.reg(target.index) is not None)
        if value.kind == 'var' and value.sym.register is not None:
            operand = self.find_place(target)
            source = value.sym.register
        elif self.is_simple(value):
            operand = self.find_place(target)
            self.load_simple(source, value)
        elif steady:
            self.value(value)
            operand = self.find_place(target)
            source = 0
        elif self.is_simple(target.base) and (target.kind == 'field' or self.is_scalar(target.index)) and not has_call(value):
            self.value(value)
            if not float_:
                self.emit(b'\x48' if wide else b'', 0x89, 0xC2)  # MOV EDX, EAX
            operand = self.find_place(target)
        else:
            self.find_place(target)(0x8D, RAX, True)       # LEA RAX, [place]
            slot = self.temp('ptr')
            self.value(value)
            self._emit_rsp32(0x8B, RCX, slot, True)
            self.at(RCX, 0)(opcode, 0, wide)
            self.cursor = saved
            return
        operand(opcode, source, wide)
        self.cursor = saved

    # --- calls ---
    def value_call(self, e):
        saved, args = self.cursor, e.args
        # Simple arguments load straight into their registers at the end. A variable is
        # read early if a later argument makes a call that could change it.
        early = [i for i, a in enumerate(args)
                 if not self.is_simple(a) or (a.kind == 'var' and not a.sym.array and has_call(args[i + 1:]))]
        function = None
        if e.fn.kind == 'value':
            self.value(e.target)
            self.on_line(e)
            self.refuse_null(RAX)
            function = self.temp('ptr')
        slots = {}
        for i in early:
            self.value(args[i])
            if i == early[-1]:
                self.pass_value(i, args[i].type)
            else:
                slots[i] = self.temp(args[i].type)
        # Stack arguments pass through RAX and register arguments do not, so order is free.
        for i, a in enumerate(args):
            if i in early and i not in slots:
                continue
            float_ = a.type in LOAD
            if i in slots:
                if float_:
                    self._emit_rsp32(LOAD[a.type], i, slots[i]) if i < 4 else self._emit_rsp32(0x8B, RAX, slots[i], a.type == 'f64')
                else:
                    self._emit_rsp32(0x8B, ARG_REGS[i] if i < 4 else RAX, slots[i], is_wide(a.type))
            elif i < 4:
                self.load_simple(i if float_ else ARG_REGS[i], a)
            elif float_ and a.kind == 'num':
                self.constant(0x8B, RAX, float_bytes(a), a.type == 'f64')
            elif float_:
                self.memory(0x8B, RAX, a.sym, True)
            else:
                self.load_simple(RAX, a)
            if i >= 4:
                self._emit_rsp32(0x89, RAX, 32 + 8 * (i - 4), True)
        self.on_line(e)
        if function is not None:
            self._emit_rsp32(0xFF, 2, function)            # CALL [slot]
        elif e.fn.kind == 'extern':
            self.emit(0xFF, 0x15)                          # CALL [RIP+disp32] through the import table
            types = '/' + ''.join('d' if a.type in LOAD else 'i' for a in args) if '.so' in e.fn.dll else ''        # elf64.py wants to know
            self.fixup('import', (e.fn.dll, e.fn.symbol + types))
        else:
            self.emit(0xE8)
            self.fixup('fn', e.fn.id)
        self.cursor = saved

    def pass_value(self, i, type_):
        """Move the current value to where argument i belongs."""
        if type_ in STORE:
            if i >= 4:
                self._emit_rsp32(STORE[type_], 0, 32 + 8 * (i - 4))
            elif i:
                self.emit(0x0F, 0x28, 0xC0 | i << 3)       # MOVAPS XMMi, XMM0
        elif i < 4:
            self.emit(0x49 if ARG_REGS[i] >= 8 else 0x48, 0x89, 0xC0 | ARG_REGS[i] & 7)
        else:
            self._emit_rsp32(0x89, RAX, 32 + 8 * (i - 4), True)
