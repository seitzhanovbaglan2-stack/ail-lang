"""Runs a program as its debugger, so that a crash or an endless loop can be traced to source lines.

The EXE holds no line numbers. When something goes wrong, the stack is read from the stopped
process and the program is compiled once more, this time noting which code belongs to which line.
"""
import _winapi
import os
import struct
import time
from bisect import bisect_right
from _ctypes import FUNCFLAG_USE_LASTERROR, CFuncPtr, LoadLibrary, _SimpleCData, addressof, byref, get_last_error  # faster to load than ctypes
from _thread import allocate_lock, start_new_thread

NULL = "null value used (null has no fields, elements or functions)"
CRASHES = {0xC0000094: "division by zero", 0xC0000095: "division overflow (-2147483648 / -1)",
           0xC000001D: "array index out of range", 0xC00000FD: "stack overflow (endless recursion?)",
           0xC0000005: "invalid memory access (null value, freed memory, bad pointer, or writing to a string constant)"}
CRASHES[0xC0000374] = CRASHES[0xC0000409] = "damaged memory (a write outside alloc() or let b bytes[..]?)"
CRASHES[0xC0000420] = "assertion failed"
GAVE_UP = {'__no_memory': "out of memory", '__grow': "push to an array of a fixed size"}

FAULTS = (0xC0000005, 0xC000001D, 0xC0000094, 0xC0000095, 0xC00000FD, 0xC0000420)
IN_CALLBACK = 0xC000041D              # an earlier fault in a function that Windows had called
CONTINUE, NOT_HANDLED = 0x00010002, 0x80010001
STACK_LIMIT = 8 << 20
REGISTERS = 0x78                      # offset of RAX in CONTEXT; the other registers and RIP follow


class Word(_SimpleCData):
    _type_ = 'L'


class Address(_SimpleCData):
    _type_ = 'P'


class Byte(_SimpleCData):
    _type_ = 'B'


class Kernel:
    _handle = LoadLibrary('kernel32.dll', 0)


def function(name, *types, result=Word):
    """A function of kernel32.dll."""
    kind = type(name, (CFuncPtr,), {'_flags_': FUNCFLAG_USE_LASTERROR, '_restype_': result, '_argtypes_': types})
    return kind((name, Kernel))


WaitForDebugEvent = function('WaitForDebugEvent', Address, Word)
ContinueDebugEvent = function('ContinueDebugEvent', Word, Word, Word)
ReadProcessMemory = function('ReadProcessMemory', Address, Address, Address, Address, Address)
GetThreadContext = function('GetThreadContext', Address, Address)
SuspendThread = function('SuspendThread', Address)
OpenThread = function('OpenThread', Word, Word, Word, result=Address)


class Module:
    """The EXE or a DLL in the memory of the program, with its table of stack use by function."""
    def __init__(self, read, base):
        self.base, self.size, self.starts, self.table, self.known = base, 0, [], b'', {}
        header = read(base, 4096)
        pe = header and header[:2] == b'MZ' and struct.unpack_from('<I', header, 0x3C)[0]
        if pe and pe < 3900:
            self.size, = struct.unpack_from('<I', header, pe + 80)
            at, size = struct.unpack_from('<II', header, pe + 160)
            self.table = size and read(base + at, size) or b''
            self.starts = [x[0] for x in struct.iter_unpack('<III', self.table[:len(self.table) // 12 * 12])]

    def entry(self, at):
        """(first byte, address of the unwind data) of the function at this offset, or None if it leaves the stack alone."""
        i = bisect_right(self.starts, at) - 1
        if i >= 0:
            begin, end, info = struct.unpack_from('<III', self.table, i * 12)
            if at < end:
                return begin, info
        return None


class Stop:
    """Where a thread was when the program crashed, ended or was stopped.
    `frames` holds (offset in the EXE, is it the innermost call) from the inside out."""
    def __init__(self, process, thread, bases):
        self.code, self.address, self.frames = 0, 0, []
        room = (Byte * 65552)()
        at = -addressof(room) % 16
        got = Address()

        def read(address, size):
            parts = []
            while size > 0:
                n = min(size, 65536)
                if not ReadProcessMemory(process, address, addressof(room), n, byref(got)):
                    return None
                parts.append(bytes(memoryview(room)[:n]))
                address, size = address + n, size - n
            return b''.join(parts)

        struct.pack_into('<I', room, at + 0x30, 0x100003)           # control and integer registers
        if GetThreadContext(thread, addressof(room) + at):
            registers = list(struct.unpack_from('<16Q', room, at + REGISTERS))
            rip, = struct.unpack_from('<Q', room, at + REGISTERS + 128)
            low, parts, total = registers[4], [], 0                 # the stack, up to its end
            size = 4096 - low % 4096
            while total < STACK_LIMIT:
                part = read(low + total, size)
                if part is None:
                    if size <= 4096:
                        break
                    size = 4096
                    continue
                parts.append(part)
                total += size
                size = 65536
            self.walk(read, [Module(read, b) for b in bases], registers, rip, low, b''.join(parts))

    def walk(self, read, modules, registers, rip, low, stack):
        """Follow the stack outwards, through Windows functions too."""
        exe, inner = modules[0], True
        word = struct.Struct('<Q').unpack_from
        try:
            while rip or inner:                                     # 0 at first: a call of a null function
                module = exe if 0 <= rip - exe.base < exe.size else next((m for m in modules if 0 <= rip - m.base < m.size), None)
                if module is None and not inner:
                    return
                if module is exe:
                    self.frames.append((rip - exe.base, inner))
                steps = None
                if inner:
                    steps = module and self.epilogue(read(rip, 32) or b'')
                elif rip in module.known:
                    steps = module.known[rip]
                if steps is None:
                    steps = self.steps(read, module, rip - module.base, inner) if module else []
                    if not inner:
                        module.known[rip] = steps
                rsp, rip = registers[4], None
                for step, r, value in steps:
                    if step == 'pop':
                        registers[r], = word(stack, rsp - low)
                        rsp += 8
                    elif step == 'add':
                        rsp += value
                    elif step == 'load':                            # saved beside the stack pointer
                        registers[r], = word(stack, rsp + value - low)
                    elif step == 'base':
                        rsp = registers[r] - value
                    else:                                           # Windows called back from its kernel
                        rsp += value
                        rip, rsp = word(stack, rsp - low)[0], word(stack, rsp + 24 - low)[0]
                if rip is None:
                    rip, = word(stack, rsp - low)
                    rsp += 8
                if rsp < registers[4]:
                    return
                registers[4], inner = rsp, False
        except struct.error:                                        # the end of the stack
            pass

    @staticmethod
    def epilogue(code):
        """The steps still to do if the function is just returning, else None."""
        steps, i = [], 0
        if code[:3] == b'\x48\x83\xC4':
            steps, i = [('add', 0, code[3])], 4
        elif code[:3] == b'\x48\x81\xC4':
            steps, i = [('add', 0, struct.unpack_from('<I', code, 3)[0])], 7
        while i < len(code):
            high = code[i] == 0x41
            r = code[i + high:i + high + 1] or b'\0'
            if not 0x58 <= r[0] <= 0x5F:
                break
            steps.append(('pop', r[0] - 0x58 + 8 * high, 0))
            i += 1 + high
        return steps if code[i:i + 1] == b'\xC3' else None

    @staticmethod
    def steps(read, module, at, inner):
        """How to undo what the function did to the stack before `at`."""
        found = module.entry(at if inner else at - 1)
        if found is None:
            return []
        begin, info = found
        at -= begin
        steps, saved = [], []
        while True:
            head = read(module.base + info, 4)
            if not head:
                return steps
            flags, count, frame = head[0] >> 3, head[2], head[3]
            codes = read(module.base + info + 4, (count + 1 & -2) * 2 + 12) or b''
            i = 0
            while i < count:
                place, op = codes[2 * i], codes[2 * i + 1]
                r, op = op >> 4, op & 15
                extra = {1: 1 + (r == 1), 4: 1, 5: 2, 8: 1, 9: 2}.get(op, 0)
                value = int.from_bytes(codes[2 * i + 2:2 * i + 2 + 2 * extra], 'little')
                i += 1 + extra
                if place > at:                                      # not reached yet
                    continue
                if op == 0:
                    steps.append(('pop', r, 0))
                elif op == 1:
                    steps.append(('add', 0, value if r else value * 8))
                elif op == 2:
                    steps.append(('add', 0, r * 8 + 8))
                elif op == 3:
                    steps.append(('base', frame & 15, (frame >> 4) * 16))
                elif op in (4, 5):
                    saved.append(('load', r, value * 8 if op == 4 else value))
                elif op == 10:
                    steps.append(('kernel', 0, r * 8))
            if not flags & 4:
                break
            info, at = struct.unpack_from('<I', codes, (count + 1 & -2) * 2 + 8)[0], 256   # the rest is in a parent
        # Registers saved with MOV are relative to the frame after all allocations.
        first = 1 if steps and steps[0][0] == 'base' else 0
        return steps[:first] + saved + steps[first:]


def quote(word):
    """One word of a command line, as Windows programs split it."""
    if word and not any(c in word for c in ' \t"'):
        return word
    out, slashes = '"', 0
    for c in word:
        if c == '\\':
            slashes += 1
            continue
        out += '\\' * (slashes * 2 + 1 if c == '"' else slashes) + c
        slashes = 0
    return out + '\\' * (slashes * 2) + '"'


class Start:
    dwFlags = wShowWindow = 0
    hStdInput = hStdOutput = hStdError = lpAttributeList = None


def run(exe, arguments, capture, timeout, sign=None):
    """Return (exit code or None after a timeout, output, Stop or None).
    If the program writes the byte `sign`, the time starts again."""
    os.environ['_NO_DEBUG_HEAP'] = '1'
    start, output, done, begun = Start(), [], allocate_lock(), [0]
    if capture:
        me = _winapi.GetCurrentProcess()
        source, sink = _winapi.CreatePipe(None, 0)
        start.dwFlags = 0x100                                       # STARTF_USESTDHANDLES
        start.hStdInput, start.hStdError = _winapi.GetStdHandle(-10 & 0xFFFFFFFF), _winapi.GetStdHandle(-12 & 0xFFFFFFFF)
        start.hStdOutput = _winapi.DuplicateHandle(me, sink, me, 0, True, 2)
        _winapi.CloseHandle(sink)
        given = [start.hStdOutput]
    else:                                                           # programs with a window get these only if told so
        me, given = _winapi.GetCurrentProcess(), []
        try:
            for n in (10, 11, 12):
                given.append(_winapi.DuplicateHandle(me, _winapi.GetStdHandle(-n & 0xFFFFFFFF), me, 0, True, 2))
            start.dwFlags = 0x100
            start.hStdInput, start.hStdOutput, start.hStdError = given
        except (OSError, TypeError):                                # there is no input or output at all
            pass
    process, thread, _, _ = _winapi.CreateProcess(exe, ' '.join(map(quote, [exe, *arguments])), None, None, capture or bool(start.dwFlags), 2,
                                                  None, None, start)  # 2: debug it alone
    for handle in given:
        _winapi.CloseHandle(handle)
    if capture:

        def read():
            try:
                while True:
                    output.append(_winapi.ReadFile(source, 65536)[0])
                    if sign and sign in output[-1]:
                        begun[0] = time.monotonic()
            except OSError:                                         # the program has closed its end
                done.release()
        done.acquire()
        start_new_thread(read, ())
    try:
        code, stop = watch(process, thread, timeout, begun)
    except BaseException:
        end(process)
        raise
    if capture:
        done.acquire(timeout=5)
    return code, b''.join(output), stop


def end(process):
    """Stop it. False: it is ending by itself already, and Windows refuses."""
    try:
        _winapi.TerminateProcess(process, 1)
        return True
    except OSError:
        return False


def watch(process, main_thread, timeout, begun):
    start = time.monotonic()
    event, bases, stop, fault, ended = (Byte * 176)(), [], None, None, False         # bases: where the EXE and DLLs are
    while True:
        left = 200                                                  # look up now and then, for Ctrl+C
        deadline = timeout and max(start, begun[0]) + timeout
        if deadline and not ended and stop is None:                 # after a crash it ends without our help
            left = max(0, min(left, int((deadline - time.monotonic()) * 1000)))
        if not WaitForDebugEvent(addressof(event), left):
            if get_last_error() != 121:
                raise OSError("cannot watch the program")
            if deadline and not ended and stop is None and time.monotonic() >= max(start, begun[0]) + timeout - 0.001:
                SuspendThread(main_thread)
                place = Stop(process, main_thread, bases)
                if end(process):
                    stop, ended = place, True
                else:                                               # it ended just now: its own result counts
                    timeout = None
            continue
        kind, pid, tid = struct.unpack_from('<III', event)
        answer = CONTINUE
        if kind == 3:                      # process created
            file, _, _, base = struct.unpack_from('<QQQQ', event, 16)
            main = tid
            bases.append(base)
            _winapi.CloseHandle(file)
        elif kind == 6:                    # DLL loaded
            file, base = struct.unpack_from('<QQ', event, 16)
            bases.append(base)
            _winapi.CloseHandle(file)
        elif kind == 7:                    # DLL unloaded
            base, = struct.unpack_from('<Q', event, 16)
            if base in bases:
                bases.remove(base)
        elif kind == 1:                    # exception
            code, = struct.unpack_from('<I', event, 16)
            first, = struct.unpack_from('<I', event, 168)
            if code != 0x80000003:         # the breakpoint at the start
                answer = NOT_HANDLED
                if code in FAULTS or not first:
                    thread = OpenThread(0x8, 0, tid)
                    now = Stop(process, thread, bases)
                    now.code, now.address = code, struct.unpack_from('<Q', event, 56)[0]
                    _winapi.CloseHandle(thread)
                    if first:              # Windows may still handle it
                        fault = now
                    else:
                        stop = fault if code == IN_CALLBACK and fault else now
        elif kind in (4, 5):               # a thread or the process ended; the main thread need not be the last one
            code, = struct.unpack_from('<I', event, 16)
            if tid == main and stop is None and code == 3:  # perhaps the library gave up; its caller is still on the stack
                stop = Stop(process, main_thread, bases)
            if kind == 5:
                ContinueDebugEvent(pid, tid, CONTINUE)
                return None if ended else stop.code if stop and stop.code else code, stop
        ContinueDebugEvent(pid, tid, answer)


def describe(code, stop, timeout, path, functions):
    """Return (why the program did not end well or None, lines like 'a.ail:3 in f: x = y[i]')."""
    crash, calls = CRASHES.get(code), []
    if code == 0xC0000005 and stop and (stop.address + 65536) % 2**64 < 131072:  # near 0, or just before it for a length
        crash = NULL
    elif stop and stop.code and not crash:
        crash = f"stopped by Windows, code {code:#x}"
    if stop:
        top, calls = explain(stop, path, functions())
        if code is None:
            why = "waiting for input" if 'getc' in top else "a window is open" if any(' in run_window:' in c for c in calls) else "endless loop?"
            crash = f"still running after {timeout:g} s ({why})"
        elif code == 3:
            crash = next((GAVE_UP[name] for name in top if name in GAVE_UP), None)
    return crash, calls


def explain(stop, path, functions):
    """Return (names of the library functions on top, the lines of the calls that led there)."""
    starts = [f[0] for f in functions]
    top, calls = [], []
    for at, inner in stop.frames:
        at -= not inner                                             # a return address follows its call
        i = bisect_right(starts, at) - 1
        if i < 0 or at >= functions[i][1]:                          # the start of the program
            continue
        start, _, name, file, lines = functions[i]
        if file:
            calls.append((file, lines[bisect_right(lines, (at - start, 1 << 40)) - 1][1], name))
        elif file is None and not calls:
            top.append(name)
    sources, shown = {}, []
    middle = len(calls) - 6 if len(calls) > 10 else 0
    for i, (file, line, name) in enumerate(calls):
        if middle and 3 <= i < 3 + middle:
            if i == 3:
                shown.append(f'... {middle} more calls')
            continue
        if file not in sources:
            try:
                with open(file, encoding='utf-8-sig', errors='replace') as f:
                    sources[file] = f.read().split('\n')
            except OSError:
                sources[file] = []
        text = sources[file][line - 1].strip() if 0 < line <= len(sources[file]) else ''
        shown.append(f'{short(file, path)}:{line} in {name}: {text}')
    return top, shown


def short(file, path):
    """The name of a source file as seen from the main file, or from the compiler's folder."""
    file = os.path.abspath(file)
    for folder in (os.path.dirname(os.path.abspath(path)), os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):
        if os.path.normcase(file).startswith(os.path.normcase(os.path.join(folder, ''))):
            return file[len(os.path.join(folder, '')):].replace('\\', '/')
    return os.path.basename(file)
