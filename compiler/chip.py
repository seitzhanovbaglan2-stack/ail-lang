"""Programs for RISC-V chips: their library, the linker, and trying them in QEMU.

A program is one piece that lies in the chip's memory: code, texts, global variables, then the heap up to the stack.
"""
import hashlib
import os
import re
import struct
import subprocess

import cache
from function_parser import AilError
from riscv import GP, HELPERS, LIMIT, RA, SP, Assembler, csr, lower, upper

RUNTIME = os.path.join(cache.ROOT, 'runtime')
STACK = 24 << 10            # bytes for the stack
FRAME = 8 << 10             # what one function may use of it
VECTOR = 256
MARGIN = 512                # small functions do not look whether there is room; an interrupt needs some too


class Board:
    def __init__(self, name, about, start, size, kind):
        self.name, self.about, self.start, self.size, self.kind = name, about, start, size, kind


BOARDS = {b.name: b for b in (
    Board('virt', "the chip that QEMU imitates", 0x80000000, 0x7C600, 'raw'),
    Board('c6', "the ESP32-C6", 0x40800000, 0x7C600, 'esp'),              # what lies above belongs to its loader
)}


def read(name):
    with open(os.path.join(RUNTIME, name), encoding='utf-8') as f:
        return f.read()


def library(board):
    """The text of the library for a board."""
    from ailc02 import own_machine
    usual = own_machine(read('prelude.ail'))
    a, b = usual.index('# --- memory ---'), usual.index('# --- hashing ---')
    usual = re.sub(r'^global __in bytes\[4096\]', 'global __in bytes[256]', usual[:a] + usual[b:], flags=re.M)
    usual = usual.replace('__in, 4096,', '__in, 256,').replace('__seed = __GetTickCount() | 1', '__seed = __board_random() | 1')
    numbers = read('uefi.ail')
    numbers = numbers[numbers.index('# --- numbers ---'):numbers.index('# --- with the floating point unit')]
    return usual + read('chip.ail') + read(f'chip_{board.name}.ail') + numbers + read('chip_series.ail')


def startup(begin, main):
    """The first code: registers, zeroed variables, then the program."""
    a = Assembler()
    for register, name in ((SP, 'stack top'), (GP, 'variables'), (LIMIT, 'stack limit'), (10, 'zero from'), (11, 'zero size')):
        a.la(register, 'place', name)
    a.la(5, 'place', 'vector')
    a.put(csr(0x305, 5, True))                              # MTVEC
    for name in ('lib:__zero', 'lib:__board_start', begin, main, 'lib:__os_ExitProcess'):
        if name:
            a.call(name)
    code, fixups, _ = a.finish()
    return ('', (), '', (), False, code, b'', fixups)


def helpers():
    made = {}
    for name, build in HELPERS.items():
        a = Assembler()
        build(a)
        code, fixups, _ = a.finish()
        made[name] = ('', (), '', (), False, code, b'', tuple(fixups))
    return made


def begin_code(names):
    """Calls these functions one after another."""
    a = Assembler()
    a.addi(SP, SP, -16)
    a.sw(RA, SP, 12)
    for name in names:
        a.call(name)
    a.lw(RA, SP, 12)
    a.addi(SP, SP, 16)
    a.ret()
    code, fixups, _ = a.finish()
    return ('', (), '', (), False, code, b'', fixups)


def align(n, a):
    return (n + a - 1) // a * a


def link(entries, storage, main, board, begin=None, files=(), sizes=None):
    """Return (the bytes that lie at the board's start, free bytes for the heap)."""
    entries[''] = startup(begin, main)
    storage = dict(storage)
    storage['lib:__files'] = 0, b'', b''.join(f.encode() + b'\0' for f in files)
    storage['lib:__files'] = (len(storage['lib:__files'][2]), *storage['lib:__files'][1:])

    def function(kind, target):
        if kind == 'import':
            dll, symbol = target
            if dll == 'code':
                entries.setdefault('code:' + symbol, ('', (), '', (), False, bytes.fromhex(symbol), b'', ()))
                return 'code:' + symbol
            return ('lib:__' if dll == 'chip' else 'lib:__os_') + symbol
        return target if kind == 'fn' else None

    order, seen = ['', 'lib:__vector'], {'', 'lib:__vector'}
    all_ = order
    for name in order:                                      # grows while iterating
        for _, kind, target, _ in entries[name][7]:
            target = function(kind, target)
            if target is not None and target not in seen:
                seen.add(target)
                order.append(target)
    image, starts, fixups, texts, positions = bytearray(), {}, [], bytearray(), {}
    order, room = [''], VECTOR - len(entries[''][5])        # the vector lies at VECTOR, and functions that fit before it
    for name in all_[2:]:
        if len(entries[name][5]) <= room:
            order.append(name)
            room -= len(entries[name][5])
    order += [n for n in all_[1:] if n not in order]
    for name in order:
        if name == 'lib:__vector':
            image = image.ljust(VECTOR, b'\0')
        begin_ = starts[name] = len(image)
        image += entries[name][5]
        if sizes is not None:
            sizes.append((begin_, len(image), name))
        for at, kind, target, how in entries[name][7]:
            if kind == 'data' and target not in positions:
                found = texts.find(target) if len(texts) < 65536 else -1      # share text inside longer text
                if found < 0 or found % 4:                                    # their lengths must lie at multiples of 4
                    found = len(texts)
                    texts += target + bytes(-len(target) % 4)
                positions[target] = found
            fixups.append((begin_ + at, kind, target, how))
    image += bytes(-len(image) % 4)
    texts_at = len(image)
    image += texts

    # Global variables: big ones with values, single ones around the place that GP points to, then the zeroed big ones.
    used = dict.fromkeys(target for _, kind, target, _ in fixups if kind == 'global')
    used.update(dict.fromkeys(n for n in FILLED if n in used))
    single = lambda n: not storage[n][1] and storage[n][0] <= 8 and n != 'lib:__files'
    filled = lambda n: n in FILLED or any(storage[n][1] + storage[n][2])
    group = lambda n: (3 if not filled(n) else 0) if not single(n) else 1 if filled(n) else 2
    near = lambda n: n[:4] == 'lib:'                       # those of the library lie nearest to GP
    variables, at = {}, align(len(image), 8)
    data_from = at
    first = zero_from = None
    for name in sorted(used, key=lambda n: (group(n), near(n) if group(n) == 1 else not near(n))):
        size, header, initial = storage[name]
        at = align(at, 8 if size == 8 or header else 4)
        if group(name) and first is None:
            first = at
        if group(name) > 1 and zero_from is None:
            zero_from = at
        if filled(name):
            image = image.ljust(at, b'\0') + header + initial
        variables[name] = at + len(header)
        at += len(header) + size
    image += bytes(-len(image) % 4)
    data_to = align(at, 4)
    zero_from = min(zero_from if zero_from is not None else at, len(image))
    gp = (first or 0) + 2048
    top = board.size
    free = top - STACK - align(data_to, 8)
    if free < 1024:
        raise AilError('E022', f"The program needs {(data_to + STACK >> 10) + 1} KB of memory, but {board.about} has {board.size >> 10} KB for it", 1, 1,
                       "use smaller global arrays, or fewer modules")
    places = {'stack top': top, 'stack limit': top - STACK + MARGIN, 'variables': gp, 'zero from': zero_from, 'zero size': align(at, 4) - zero_from,
              'vector': VECTOR}
    values = {'lib:__free_from': align(data_to, 8), 'lib:__free_to': top - STACK, 'lib:__stack_top': top,
              'lib:__code_from': 0, 'lib:__data_from': data_from, 'lib:__data_to': data_to}
    for name, value in values.items():
        if name in variables:
            struct.pack_into('<I', image, variables[name], board.start + value)

    for at, kind, target, (how, offset) in fixups:
        name = function(kind, target)
        if name is not None:
            to = starts[name]
        elif kind == 'data':
            to = texts_at + positions[target]
        else:
            to = (places if kind == 'place' else variables)[target]
        word, = struct.unpack_from('<I', image, at)
        if how == 'jump':
            far = to - at
            word |= (far >> 20 & 1) << 31 | (far >> 1 & 1023) << 21 | (far >> 11 & 1) << 20 | (far >> 12 & 255) << 12
        elif how[:2] == 'gp':
            to += offset - gp
            if not -2048 <= to < 2048:
                raise AilError('E022', "Too many single global variables for the chip", 1, 1, "put them into a struct or an array")
        else:
            to += offset + (0 if target == 'zero size' else board.start)
            if how == 'high':
                word |= upper(to) << 12
            to = lower(to)
        if how in ('low', 'gp'):
            word |= (to & 0xFFF) << 20
        elif how in ('low store', 'gp store'):
            word |= (to >> 5 & 127) << 25 | (to & 31) << 7
        struct.pack_into('<I', image, at, word & 0xFFFFFFFF)
    return esp_image(image, board.start) if board.kind == 'esp' else bytes(image), free


FILLED = {'lib:__free_from', 'lib:__free_to', 'lib:__stack_top', 'lib:__code_from', 'lib:__data_from', 'lib:__data_to'}


def esp_image(data, start):
    """The file that the loader of an ESP32-C6 finds at the beginning of the flash memory: header, one segment, sums."""
    out = bytearray(struct.pack('<BBBBI', 0xE9, 1, 2, 0x20, start))          # one segment; flash: DIO, 4 MB
    out += struct.pack('<B3xHBHH4xB', 0xEE, 13, 0, 0, 0xFFFF, 1)              # no write protection pin, chip 13, any revision, SHA-256 behind
    out += struct.pack('<II', start, len(data)) + data
    out += bytes(-(len(out) + 1) % 16)
    total = 0xEF
    for b in data:
        total ^= b
    out.append(total)
    return bytes(out) + hashlib.sha256(out).digest()


# --- trying programs ---
def find_qemu():
    """qemu-system-riscv32: in the folder QEMU says, in \\qemu on the project's drive, or in Program Files."""
    for folder in (os.environ.get('QEMU'), os.path.join(os.path.splitdrive(cache.ROOT)[0] + os.sep, 'qemu'),
                   os.path.join(os.environ.get('ProgramFiles', ''), 'qemu')):
        path = folder and os.path.join(folder, 'qemu-system-riscv32' + ('.exe' if os.name == 'nt' else ''))
        if path and os.path.isfile(path):
            return path


CORE = 'rv32,i=true,m=true,a=true,c=true,f=false,d=false,zfa=false,zfh=false,zfhmin=false'     # like the one in an ESP32-C6


def command(image, serial='stdio', *more):
    return [find_qemu(), '-M', 'virt', '-cpu', CORE, '-smp', '1', '-m', '8M', '-bios', image, '-display', 'none', '-serial', serial, *more,
            '-monitor', 'none', '-nic', 'none', '-no-reboot']


def run(data, given=b'', timeout=60):
    """(exit code, output) of a program made for the board 'virt'. `given` is what somebody types; Ctrl+D ends it."""
    path = cache.executable(data, '.bin')
    if not given:
        done = subprocess.run(command(path), stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
        if done.stderr:
            raise OSError(done.stderr.decode('utf-8', 'replace'))
        return done.returncode, done.stdout
    import socket
    import tempfile
    with tempfile.TemporaryDirectory(prefix='ail_chip_', ignore_cleanup_errors=True) as folder, socket.socket() as door:
        door.bind(('127.0.0.1', 0))
        door.listen(1)
        door.settimeout(timeout)
        log = os.path.join(folder, 'out')
        program = subprocess.Popen(command(path, 'chardev:line', '-chardev', f'socket,id=line,host=127.0.0.1,port={door.getsockname()[1]},logfile={log}'),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            line, _ = door.accept()
            with line:
                line.sendall(given)
                code = program.wait(timeout)
        finally:
            if program.poll() is None:
                program.kill()
                program.wait()
            program.stderr.close()
        with open(log, 'rb') as f:
            return code, f.read().replace(b'\r\n', b'\n')      # QEMU writes it as text
