"""A small linker for programs of iOS (ARM64): puts the .o files of clang together into one Mach-O program.
   link(['a.o', 'b.o'], 'Program', libraries, chained=False)   chained: tell the places of the pointers as Xcode 13 and later do"""
import struct

PAGE = 0x4000
BASE = 0x100000000
SYSTEM = ['/usr/lib/libobjc.A.dylib', '/System/Library/Frameworks/Foundation.framework/Foundation',
          '/System/Library/Frameworks/UIKit.framework/UIKit', '/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics',
          '/usr/lib/libSystem.B.dylib']


def up(n, step):
    return (n + step - 1) // step * step


class Section:
    def __init__(self, segment, name, flags, align):
        self.segment, self.name, self.flags, self.align = segment, name, flags, align
        self.data, self.size, self.addr = bytearray(), 0, 0


class Piece:                                     # one section of one file
    def __init__(self, section, at, old, size):
        self.section, self.at, self.old, self.size = section, at, old, size


def uleb(n):
    out = bytearray()
    while True:
        b = n & 127
        n >>= 7
        out.append(b | (128 if n else 0))
        if not n:
            return bytes(out)


def link(files, out, libraries=SYSTEM, chained=False):
    sections, order = {}, []

    def section(segment, name, flags=0, align=3):
        k = segment, name
        if k not in sections:
            sections[k] = Section(segment, name, flags, align)
            order.append(sections[k])
        sections[k].align = max(sections[k].align, align)
        return sections[k]

    known, jobs = {}, []
    for f in files:
        d = open(f, 'rb').read()
        magic, _, _, kind, count = struct.unpack_from('<IIIII', d)
        assert magic == 0xFEEDFACF and kind == 1, f + ': not an object of clang for ARM64'
        at, pieces, symbols, raw = 32, [], [], []
        for _ in range(count):
            cmd, size = struct.unpack_from('<II', d, at)
            if cmd == 0x19:
                for i in range(struct.unpack_from('<I', d, at + 64)[0]):
                    q = at + 72 + 80 * i
                    name, seg = (d[q + k:q + k + 16].rstrip(b'\0').decode() for k in (0, 16))
                    addr, n, off, align, rel, nrel, flags = struct.unpack_from('<QQIIIII', d, q + 32)
                    if seg == '__DWARF':
                        pieces.append(None)
                        continue
                    s = section(seg, name, flags & ~0x700, align)
                    s.size = up(s.size, 1 << align)
                    s.data.extend(bytes(s.size - len(s.data)))
                    pieces.append(Piece(s, s.size, addr, n))
                    s.data += bytes(n) if flags & 255 in (1, 12) else d[off:off + n]
                    s.size += n
                    raw.append((pieces[-1], rel, nrel))
            elif cmd == 2:
                symoff, nsyms, stroff, _ = struct.unpack_from('<IIII', d, at + 8)
                for i in range(nsyms):
                    strx, kind, sect, desc, value = struct.unpack_from('<IBBHQ', d, symoff + 16 * i)
                    name = d[stroff + strx:d.index(b'\0', stroff + strx)].decode()
                    where = None
                    if kind & 14 == 14 and pieces[sect - 1]:
                        p = pieces[sect - 1]
                        where = p.section, p.at + value - p.old
                    elif kind & 14 == 0 and value and kind & 1:              # shared without a value: int x;
                        s = section('__DATA', '__common', 1)
                        s.size = up(s.size, 16)
                        where = known.get(name) or (s, s.size)
                        s.size += value
                        s.data.extend(bytes(s.size - len(s.data)))
                    symbols.append((name, where))
                    if where and kind & 1:
                        known[name] = where
            at += size
        jobs.append((d, pieces, symbols, raw))

    stubs, got, lazy = section('__TEXT', '__stubs', 0x80000408, 2), section('__DATA', '__got', 6), section('__DATA', '__la_symbol_ptr', 7)
    stub_of, got_of = {}, {}
    relocations = []
    for d, pieces, symbols, raw in jobs:
        for piece, rel, nrel in raw:
            for i in range(nrel):
                addr, w = struct.unpack_from('<iI', d, rel + 8 * i)
                number, pc, length, ext, kind = w & 0xFFFFFF, w >> 24 & 1, w >> 25 & 3, w >> 27 & 1, w >> 28
                relocations.append((piece, addr, number, length, ext, kind, symbols, pieces))
                person = piece.section.name == '__compact_unwind' and addr % 32 == 16        # who looks for a catch
                if ext and (kind in (5, 6, 7) or person) and symbols[number][0] not in got_of:
                    got_of[symbols[number][0]] = got.size
                    got.size += 8
                if ext and kind == 2 and not symbols[number][1] and symbols[number][0] not in known and symbols[number][0] not in stub_of:
                    stub_of[symbols[number][0]] = len(stub_of)
                    stubs.size += 12
                    lazy.size += 8
    for s in (stubs, got, lazy):
        s.data = bytearray(s.size)

    unwind = sections.pop(('__LD', '__compact_unwind'), None)
    if unwind:
        order.remove(unwind)
        info = section('__TEXT', '__unwind_info', 0, 2)
        n = unwind.size // 32
        info.size = 28 + 12 + 24 + 8 * n + 8 + 8 * n + 64
        info.data = bytearray(info.size)
    order = [s for s in order if s.size]
    text = [s for s in order if s.segment == '__TEXT']
    text.sort(key=lambda s: ['__text', '__stubs'].index(s.name) if s.name in ('__text', '__stubs') else 2)
    data = [s for s in order if s.segment != '__TEXT']
    data.sort(key=lambda s: s.flags & 255 == 1)
    head = 32 + 72 * 4 + 80 * len(order) + 48 + 24 + 80 + 24 + 24 + 16 + 24 + sum(24 + up(len(x) + 1, 8) for x in libraries)
    at = BASE + up(head, 64)
    for s in text:
        s.addr = at = up(at, 1 << s.align)
        at += s.size
    text_end = up(at, PAGE)
    at = text_end
    for s in data:
        s.addr = at = up(at, 1 << s.align)
        at += s.size
    data_end = up(at, PAGE)

    rebases, binds, lazies = [], [], []

    def place(piece, value):                     # an address of the file, where it is now
        return piece.section.addr + piece.at + value - piece.old

    def target(number, ext, symbols, pieces, value=0):
        if ext:
            name, where = symbols[number]
            where = known.get(name) or where
            return (where[0].addr + where[1] if where else None), name
        return None, None

    for name, i in stub_of.items():
        p, q = stubs.addr + 12 * i, lazy.addr + 8 * i
        v = (q >> 12) - (p >> 12)
        struct.pack_into('<III', stubs.data, 12 * i, 0x90000010 | (v & 3) << 29 | (v >> 2 & 0x7FFFF) << 5, 0xF9400210 | (q & 4095) // 8 << 10, 0xD61F0200)
        lazies.append((q, name, 0))
    for name, off in got_of.items():
        where = known.get(name)
        if where:
            struct.pack_into('<Q', got.data, off, where[0].addr + where[1])
            rebases.append(got.addr + off)
        else:
            binds.append((got.addr + off, name, 0))
    addend, minus = 0, None
    for piece, addr, number, length, ext, kind, symbols, pieces in relocations:
        s, off = piece.section, piece.at + addr
        here = s.addr + off
        if kind == 10:
            addend = number - (1 << 24) if number >> 23 else number
            continue
        to, name = target(number, ext, symbols, pieces)
        if kind == 1:
            minus = to if ext else None
            continue
        if kind == 0:
            size = 8 if length == 3 else 4
            value = int.from_bytes(s.data[off:off + size], 'little', signed=True)
            if not ext:
                to, value = place(pieces[number - 1], value), 0
            if minus is not None:
                s.data[off:off + size] = (to - minus + value).to_bytes(size, 'little', signed=True)
                minus = None
            elif to is None:
                binds.append((here, name, value))
            else:
                s.data[off:off + size] = (to + value).to_bytes(size, 'little', signed=True)
                if s.segment not in ('__TEXT', '__LD'):
                    rebases.append(here)
            continue
        w = struct.unpack_from('<I', s.data, off)[0]
        if kind in (5, 6):
            to = got.addr + got_of[name]
        elif kind == 7:
            struct.pack_into('<i' if length == 2 else '<q', s.data, off, got.addr + got_of[name] - (here if length == 2 else 0))
            continue
        elif to is None and kind == 2:
            to = stubs.addr + 12 * stub_of[name]
        assert to is not None, f'{name}: kind {kind} without a place'
        to += addend
        addend = 0
        if kind == 2:
            w = w & 0xFC000000 | (to - here >> 2) & 0x3FFFFFF
        elif kind in (3, 5, 8):
            v = (to >> 12) - (here >> 12)
            w = w & 0x9F00001F | (v & 3) << 29 | (v >> 2 & 0x7FFFF) << 5
        elif kind in (4, 6, 9):
            v = to & 4095
            if w & 0x3B000000 == 0x39000000:
                v >>= 4 if w & 0x04800000 == 0x04800000 else w >> 30
            w = w & 0xFFC003FF | v << 10
        struct.pack_into('<I', s.data, off, w)

    if unwind:
        rows, whose = [], {where: name for _, name, _ in binds for where in [_]}
        people = []
        for i in range(unwind.size // 32):
            f, n, how, person, lsda = struct.unpack_from('<QIIQQ', unwind.data, 32 * i)
            name = next((b[1] for b in binds if b[0] == unwind.addr + 32 * i + 16), None)
            if name:
                if name not in got_of:
                    raise ValueError(name + ' has no pointer')
                if name not in people:
                    people.append(name)
                how |= people.index(name) + 1 << 28 | 0x40000000
            rows.append((f - BASE, how, lsda - BASE if lsda else 0))
        binds = [b for b in binds if not unwind.addr <= b[0] < unwind.addr + unwind.size or b[0] >= BASE]
        rows.sort()
        own = [r for r in rows if r[2]]
        b = bytearray()
        first = 28 + 4 * len(people)
        list_ = first + 24
        page = list_ + 8 * len(own)
        b += struct.pack('<7I', 1, 28, 0, 28, len(people), first, 2)
        for name in people:
            b += struct.pack('<I', got.addr + got_of[name] - BASE)
        b += struct.pack('<6I', rows[0][0], page, list_, text_end - BASE, 0, page)
        for r in own:
            b += struct.pack('<II', r[0], r[2])
        b += struct.pack('<IHH', 2, 8, len(rows))
        for r in rows:
            b += struct.pack('<II', r[0], r[1])
        info.data[:len(b)] = b
    binds = [b for b in binds if b[0] >= BASE]

    # where the pointers are
    names = sorted({b[1] for b in binds + lazies})
    link_data, dyld = bytearray(), None
    if chained:
        everything = {a: None for a in rebases} | {a: (n, v) for a, n, v in binds + lazies}
        pages = [0xFFFF] * ((data_end - text_end) // PAGE)
        last = {}

        def put(a, v):
            for s in data:
                if s.addr <= a < s.addr + s.size:
                    struct.pack_into('<Q', s.data, a - s.addr, v)

        def get(a):
            for s in data:
                if s.addr <= a < s.addr + s.size:
                    return struct.unpack_from('<Q', s.data, a - s.addr)[0]
        for a in sorted(everything):
            i = (a - text_end) // PAGE
            if pages[i] == 0xFFFF:
                pages[i] = (a - text_end) % PAGE
            else:
                put(last[i], get(last[i]) | (a - last[i]) // 4 << 51)
            last[i] = a
            x = everything[a]
            put(a, get(a) - BASE if x is None else 1 << 63 | names.index(x[0]) | (x[1] & 255) << 24)
        starts = struct.pack('<IIIII', 4, 0, 0, 24, 0) + bytes(4)
        starts += struct.pack('<IHHQIH', 22 + 2 * len(pages), PAGE, 6, text_end - BASE, 0, len(pages)) + struct.pack(f'<{len(pages)}H', *pages)
        starts += bytes(-len(starts) % 8)
        texts, imports = b'\0', b''
        for n in names:
            imports += struct.pack('<I', 0xFE | len(texts) << 9)
            texts += n.encode() + b'\0'
        body = struct.pack('<7I', 0, 32, 32 + len(starts), 32 + len(starts) + len(imports), len(names), 1, 0) + bytes(4) + starts + imports + texts
        body += bytes(-len(body) % 8)
        dyld = struct.pack('<IIII', 0x80000034, 16, data_end - BASE, len(body))
        link_data += body
    else:
        def stream(list_, lazy_):
            b = bytearray()
            for a, n, v in list_:
                b += bytes([0x3E]) + bytes([0x40]) + n.encode() + b'\0' + bytes([0x51])
                b += bytes([0x60]) + (uleb(v & (1 << 64) - 1) if v >= 0 else (v & 127 if -64 <= v else 0).to_bytes(1, 'little'))
                b += bytes([0x72]) + uleb(a - text_end) + bytes([0x90])
                if lazy_:
                    b += b'\0'
            return bytes(b) + b'\0'
        b = bytearray([0x11])
        for a in sorted(rebases):
            b += bytes([0x22]) + uleb(a - text_end) + bytes([0x51])
        parts = [bytes(b) + b'\0', stream(binds, False), b'', stream(lazies, True), b'']
        where = []
        for p in parts:
            p += bytes(-len(p) % 8)
            where += [data_end - BASE + len(link_data) if p else 0, len(p)]
            link_data += p
        dyld = struct.pack('<12I', 0x80000022, 48, *where)

    table, texts = b'', b'\0'
    for name, (s, off) in known.items():
        table += struct.pack('<IBBHQ', len(texts), 15, (text + data).index(s) + 1, 0, s.addr + off)
        texts += name.encode() + b'\0'
    for name in names:
        table += struct.pack('<IBBHQ', len(texts), 1, 0, 0xFE00, 0)
        texts += name.encode() + b'\0'
    symoff = data_end - BASE + len(link_data)
    link_data += table
    stroff = data_end - BASE + len(link_data)
    link_data += texts

    commands = []

    def segment(name, addr, size, off, filled, how, parts):
        b = struct.pack('<II16sQQQQiiII', 0x19, 72 + 80 * len(parts), name.encode(), addr, size, off, filled, how, how, len(parts), 0)
        for s in parts:
            zero = s.flags & 255 == 1
            b += struct.pack('<16s16sQQIIIIIIII', s.name.encode(), name.encode(), s.addr, s.size, 0 if zero else s.addr - BASE, s.align, 0, 0, s.flags, 0, 12 if s is stubs else 0, 0)
        commands.append(b)
    segment('__PAGEZERO', 0, BASE, 0, 0, 0, [])
    segment('__TEXT', BASE, text_end - BASE, 0, text_end - BASE, 5, text)
    segment('__DATA', text_end, data_end - text_end, text_end - BASE, data_end - text_end, 3, data)
    segment('__LINKEDIT', data_end, up(len(link_data), PAGE), data_end - BASE, len(link_data), 1, [])
    commands.append(dyld)
    commands.append(struct.pack('<IIIIII', 2, 24, symoff, len(known) + len(names), stroff, len(texts)))
    commands.append(struct.pack('<II', 0x1B, 24) + bytes(range(16)))
    commands.append(struct.pack('<IIII', 0x25, 16, 9 << 16, 9 << 16))
    commands.append(struct.pack('<IIQQ', 0x80000028, 24, (known['_main'][0].addr + known['_main'][1]) - BASE, 0))
    for x in libraries:
        b = x.encode() + b'\0'
        b += bytes(-len(b) % 8)
        commands.append(struct.pack('<IIIIII', 0xC, 24 + len(b), 24, 2, 0x10000, 0x10000) + b)
    joined = b''.join(commands)
    image = bytearray(data_end - BASE)
    image[:32] = struct.pack('<8I', 0xFEEDFACF, 0x0100000C, 0, 2, len(commands), len(joined), 0x00200085, 0)
    assert 32 + len(joined) <= text[0].addr - BASE
    image[32:32 + len(joined)] = joined
    for s in text + data:
        if s.flags & 255 != 1:
            image[s.addr - BASE:s.addr - BASE + s.size] = s.data
    with open(out, 'wb') as f:
        f.write(image + link_data)
