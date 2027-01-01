"""Linker: compiled functions -> a program for Linux on x86-64, one file that needs nothing else. One part holds code and constants,
another the global variables. It has no fixed address (static PIE): all code finds its data relative to itself.

If the program uses libraries (an `extern` that names libsomething.so.1, or std/sql, which needs SQLite), the loader of the system brings
them. Those follow the System V calling convention, AIL that of Windows, so a small function between them moves the arguments."""
import struct

from pe64_compact import align, lay_code, lay_globals, reached

HEADER = 400        # ELF header and the list of parts; at 376, 380 and 384 the size and place of the variables, and the end of the code
LOADER = b'/lib64/ld-linux-x86-64.so.2\0'
LIBRARIES = {'winsqlite3.dll': 'libsqlite3.so.0'}


def library_of(dll):
    """The library of Linux that this name stands for, or None."""
    return LIBRARIES.get(dll.lower()) or (dll if '.so' in dll else None)


def startup(main, begin=None):
    """The entry point: __os_start gives a bigger stack, then the program, then __os_ExitProcess."""
    code, calls = bytearray(), []

    def put(opcode, kind=None, target=None):
        code.extend(bytes.fromhex(opcode))
        if kind:
            calls.append((len(code), kind, target, 0))
            code.extend(bytes(4))

    put('4889E1 4883E4F0')                              # MOV RCX, RSP; AND RSP, -16
    put('488D15', 'fn', 'header')                       # LEA RDX, [the program]
    put('4C8D05', 'fn', 'signal')                       # LEA R8, [what to do at a fault]
    put('4883EC20 E8', 'fn', 'lib:__os_start')          # SUB RSP, 32; CALL
    put('4889C4 4883EC20')                              # MOV RSP, RAX; SUB RSP, 32
    for name in (begin, main) if begin else (main,):
        put('E8', 'fn', name)
    put('89C1 E8', 'fn', 'lib:__os_ExitProcess')        # MOV ECX, EAX; CALL
    put('CC')
    return 'start', bytes(code), b'', calls


def on_signal():
    """The kernel calls this at a fault: signal, what is known of it, registers."""
    code = bytes.fromhex('4889F9 4989D0 4889F2 4883EC28 E800000000 CC')     # MOV RCX, RDI; MOV R8, RDX; MOV RDX, RSI; SUB RSP, 40; CALL
    return 'signal', code, b'', [(len(code) - 5, 'fn', 'lib:__fault', 0)]


def bridge(types, slot):
    """A function that is called as on Windows and calls one of a library: its argument types are i (whole numbers, addresses) or d."""
    code = bytearray()

    def put(opcode, register, at):
        """An instruction with a register and [RSP + at]."""
        code.extend(opcode)
        code.extend(struct.pack('<BBi', 0x84 | (register & 7) << 3, 0x24, at))

    def whole(load, register, at):
        put(bytes([0x4C if register >= 8 else 0x48, 0x8B if load else 0x89]), register, at)

    def float_(load, register, at):
        put(b'\xF2' + (b'\x44' if register >= 8 else b'') + bytes([0x0F, 0x10 if load else 0x11]), register, at)

    def kept(load, register, at):
        put((b'\x44' if register >= 8 else b'') + bytes([0x0F, 0x10 if load else 0x11]), register, at)

    for i, t in enumerate(types[:4]):                   # the first four go to the room that the caller left for them
        float_(False, i, 8 + 8 * i) if t == 'd' else whole(False, (1, 2, 8, 9)[i], 8 + 8 * i)
    ints, floats, more = [], [], []
    for i, t in enumerate(types):
        group, most = (floats, 8) if t == 'd' else (ints, 6)
        (group if len(group) < most else more).append(i)
    saved = align(8 * len(more), 16)
    frame = saved + 160 + 8
    code += b'\x57\x56\x48\x81\xEC' + struct.pack('<i', frame)              # PUSH RDI; PUSH RSI; SUB RSP, frame
    for k in range(10):
        kept(False, 6 + k, saved + 16 * k)
    given = lambda i: frame + 16 + 8 + 8 * i
    for k, i in enumerate(more):
        whole(True, 0, given(i))
        whole(False, 0, 8 * k)
    for k, i in enumerate(floats):
        float_(True, k, given(i))
    for k, i in enumerate(ints):
        whole(True, (7, 6, 2, 1, 8, 9)[k], given(i))
    code += b'\xB8' + struct.pack('<i', len(floats)) + b'\xFF\x15'           # MOV EAX, how many floats; CALL [slot]
    fixups = [(len(code), 'slot', slot, 0)]
    code += bytes(4)
    for k in range(10):
        kept(True, 6 + k, saved + 16 * k)
    code += b'\x48\x81\xC4' + struct.pack('<i', frame) + b'\x5E\x5F\xC3'
    return ('', (), '', (), False, bytes(code), b'', fixups)


def linked(slots):
    """What the loader wants to know of {(library, symbol): None}: (its own name, symbols, names, a table to find them, names of the libraries)."""
    names, place = bytearray(b'\0'), {}

    def name(s):
        if s not in place:
            place[s] = len(names)
            names.extend(s.encode() + b'\0')
        return place[s]

    libraries = [name(x) for x in dict.fromkeys(library for library, _ in slots)]
    symbols = bytes(24) + b''.join(struct.pack('<IBBHQQ', name(symbol), 0x12, 0, 0, 0, 0) for _, symbol in slots)
    count = len(slots) + 1
    table = struct.pack(f'<III{count}I', 1, count, 1, 0, *[(i + 1) % count for i in range(1, count)])      # one chain with all of them
    return LOADER.ljust(align(len(LOADER), 8), b'\0'), symbols, bytes(names), table, libraries


def link(entries, storage, main, places=None, rank=None, begin=None):
    """Return the bytes of a program; see pe64_compact.link."""
    slots = {}

    def substitute(target):
        dll, symbol = target
        if dll == 'code':                               # machine code given in the source
            entries.setdefault('code:' + symbol, ('', (), '', (), False, bytes.fromhex(symbol), b'', ()))
            return 'code:' + symbol
        library = library_of(dll)
        if library:
            symbol, _, types = symbol.partition('/')
            name = f'so:{library}:{symbol}:{types}'
            slots[library, symbol] = None
            entries.setdefault(name, bridge(types if '.so' in dll else 'iiiiii', (library, symbol)))
            return name
        return f'lib:__os_{symbol}' if f'lib:__os_{symbol}' in entries else None

    order = reached(entries, [main, 'lib:__os_start', 'lib:__os_ExitProcess', 'lib:__fault'] + ([begin] if begin else []), substitute)
    parts = [('header', bytes(HEADER), b'', ()), startup(main, begin), on_signal()]
    parts += [(name, entries[name][5], b'', entries[name][7]) for name in order]
    image, _, starts, fixups, strings_at, positions = lay_code(parts, places, 0)
    code_end = strings_at
    if slots:
        image.extend(bytes(align(len(image), 8) - len(image)))
        loader, symbols, names, table, libraries = linked(slots)
        loader_at = len(image)
        symbols_at = loader_at + len(loader)
        names_at = symbols_at + len(symbols)
        table_at = align(names_at + len(names), 8)
        moves_at = align(table_at + len(table), 8)
        image += loader + symbols + names
        image = image.ljust(table_at, b'\0') + table
        list_at = moves_at + 24 * len(slots)
        image = image.ljust(moves_at, b'\0') + bytes(24 * len(slots) + 6 * 56)

    # The variables follow in the file at once; in memory they begin on another page, at the same place in it.
    data_at = align(len(image), 16)
    data_rva = align(data_at, 0x1000) + data_at % 0x1000
    front = b''
    if slots:
        places_of = {slot: data_rva + 8 * i for i, slot in enumerate(slots)}
        listed = [(1, library) for library in libraries] + [(4, table_at), (5, names_at), (6, symbols_at), (10, len(names)), (11, 24), (7, moves_at),
                                                            (8, 24 * len(slots)), (9, 24), (24, 0), (0x6FFFFFFB, 0x08000001), (0, 0)]
        dynamic_at = data_rva + align(8 * len(slots), 16)
        front = bytes(align(8 * len(slots), 16)) + b''.join(struct.pack('<QQ', *x) for x in listed)
        for i, slot in enumerate(slots):
            struct.pack_into('<QQq', image, moves_at + 24 * i, places_of[slot], (i + 1) << 32 | 6, 0)          # R_X86_64_GLOB_DAT
    data, data_size, variables = lay_globals(fixups, storage, rank, data_rva + len(front))
    data, data_size = front + data, len(front) + data_size

    for at, kind, target, tail in fixups:
        place = (strings_at + positions[target] if kind == 'data' else starts[target] if kind == 'fn' else
                 places_of[target] if kind == 'slot' else variables[target])
        struct.pack_into('<i', image, at, place - at - 4 - tail)

    # The list of parts stands behind the header. With libraries it is longer, and the loader wants to know where it is.
    heads = [(1, 5, 0, 0, len(image), len(image), 0x1000)]                                  # PT_LOAD: code and constants
    if data_size:
        heads.append((1, 6, data_at, data_rva, len(data), data_size, 0x1000))
    heads.append((0x6474E551, 6, 0, 0, 0, 0, 16))                                           # PT_GNU_STACK: no code on the stack
    if slots:
        heads[:0] = [(6, 4, list_at, list_at, 6 * 56, 6 * 56, 8),                            # PT_PHDR
                     (3, 4, loader_at, loader_at, len(LOADER), len(LOADER), 1)]              # PT_INTERP
        size = 16 * len(listed)
        heads.append((2, 6, data_at + dynamic_at - data_rva, dynamic_at, size, size, 8))    # PT_DYNAMIC
    listed_parts = b''.join(struct.pack('<IIQQQQQQ', kind, flags, offset, at, at, size, room, step) for kind, flags, offset, at, size, room, step in heads)
    at = list_at if slots else 64
    image[:64] = b'\x7FELF\x02\x01\x01' + bytes(9) + struct.pack('<HHIQQQIHHHHHH', 3, 62, 1, starts['start'], at, 0, 0, 64, 56, len(heads), 64, 0, 0)
    image[at:at + len(listed_parts)] = listed_parts
    struct.pack_into('<III', image, 376, data_size, data_rva, code_end)
    return bytes(image.ljust(data_at, b'\0') + data) if data else bytes(image)
