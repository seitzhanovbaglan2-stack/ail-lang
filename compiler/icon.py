"""The picture of a program: what Explorer, the task bar and its window show. A line '# icon: car.png' in the program names it."""
import os
import re
import struct
import zlib

SIZES = 256, 64, 48, 32, 24, 16


def wanted(path):
    """The .png file that a line of the program names, or None."""
    try:
        with open(path, encoding='utf-8-sig', errors='replace') as f:
            found = re.search(r'^#\s*icon:\s*(\S.*?\.png)\s*$', f.read(20000), re.M | re.I)
    except OSError:
        return None
    return os.path.join(os.path.dirname(os.path.abspath(path)), found[1]) if found else None


def points(data):
    """(width, height, rows of red green blue solid) of a PNG file."""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError("not a .png file")
    at, packed, colors, clear = 8, b'', b'', b''
    while at < len(data):
        n, kind = struct.unpack_from('>I4s', data, at)
        part = data[at + 8:at + 8 + n]
        if kind == b'IHDR':
            width, height, depth, color, _, _, laced = struct.unpack('>IIBBBBB', part)
        elif kind == b'PLTE':
            colors = part
        elif kind == b'tRNS':
            clear = part
        elif kind == b'IDAT':
            packed += part
        at += 12 + n
    if depth != 8 or laced or color not in (0, 2, 3, 4, 6):
        raise ValueError("save it as a usual .png with 8 bits for each color")
    if width > 1024 or height > 1024:
        raise ValueError("at most 1024 x 1024 points; 256 x 256 is best")
    each = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    raw, size, rows, up = zlib.decompress(packed), width * each, [], bytes(width * each)
    for y in range(height):
        rule, row = raw[y * (size + 1)], bytearray(raw[y * (size + 1) + 1:(y + 1) * (size + 1)])
        if rule == 1:
            for i in range(each, size):
                row[i] = row[i] + row[i - each] & 255
        elif rule == 2:
            row = bytearray((a + b) & 255 for a, b in zip(row, up))
        elif rule == 3:
            for i in range(size):
                row[i] = row[i] + ((row[i - each] if i >= each else 0) + up[i] >> 1) & 255
        elif rule == 4:
            for i in range(size):
                a, b, c = (row[i - each], up[i], up[i - each]) if i >= each else (0, up[i], 0)
                p, q, r = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = row[i] + (a if p <= q and p <= r else b if q <= r else c) & 255
        up = bytes(row)
        rows.append(up)
    if color == 6:
        return width, height, rows
    solid = lambda i: clear[i] if i < len(clear) else 255
    show = {0: lambda p: (p[0],) * 3 + (255,), 2: lambda p: (*p, 255), 4: lambda p: (p[0],) * 3 + (p[1],),
            3: lambda p: (*colors[p[0] * 3:p[0] * 3 + 3], solid(p[0]))}[color]
    return width, height, [bytes(v for x in range(width) for v in show(row[x * each:x * each + each])) for row in rows]


def smaller(width, height, rows, size):
    """The picture in size x size points, each the mean of what it covers."""
    out, across = [], [(x * width // size, max((x + 1) * width // size, x * width // size + 1)) for x in range(size)]
    for y in range(size):
        top = y * height // size
        lines = rows[top:max((y + 1) * height // size, top + 1)]
        row = bytearray()
        for x0, x1 in across:
            dots = [line[x * 4:x * 4 + 4] for line in lines for x in range(x0, x1)]
            solid = sum(d[3] for d in dots)
            row += bytes(sum(d[k] * d[3] for d in dots) // solid if solid else 0 for k in range(3)) + bytes([solid // len(dots)])
        out.append(bytes(row))
    return out


def packed(size, rows):
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    lines, up = [], bytes(size * 4)
    for row in rows:                                                    # the smoother of two ways to write each row
        left = bytes((row[i] - (row[i - 4] if i >= 4 else 0)) & 255 for i in range(len(row)))
        above = bytes((a - b) & 255 for a, b in zip(row, up))
        cost = lambda line: sum(min(v, 256 - v) for v in line)
        lines.append(b'\1' + left if cost(left) < cost(above) else b'\2' + above)
        up = row
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(b''.join(lines), 9)) + chunk(b'IEND', b''))


def plain(size, rows):
    """As a bitmap: what every part of Windows reads in small sizes."""
    dots = b''.join(row[i + 2:i + 3] + row[i + 1:i + 2] + row[i:i + 1] + row[i + 3:i + 4] for row in reversed(rows) for i in range(0, size * 4, 4))
    line = (size + 31) // 32 * 4
    return struct.pack('<IiiHHIIiiII', 40, size, size * 2, 1, 32, 0, len(dots) + line * size, 0, 0, 0, 0) + dots + bytes(line * size)


def resources(pictures, rva):
    """The resource section: directories type / name / language, then the data."""
    group = struct.pack('<HHH', 0, 1, len(pictures))
    for i, (size, data) in enumerate(pictures):
        group += struct.pack('<BBBBHHIH', size & 255, size & 255, 0, 0, 1, 32, len(data), i + 1)
    items = [(3, i + 1, data) for i, (_, data) in enumerate(pictures)] + [(14, 1, group)]
    table = lambda entries: struct.pack('<IIHHHH', 0, 0, 0, 0, 0, len(entries)) + b''.join(struct.pack('<II', *e) for e in entries)
    many = len(pictures)
    names_at = 16 + 8 * 2
    group_at = names_at + 16 + 8 * many
    langs_at = group_at + 16 + 8
    leaves_at = langs_at + 24 * len(items)
    data_at = leaves_at + 16 * len(items)
    folder = 0x80000000
    out = table([(3, names_at | folder), (14, group_at | folder)])
    out += table([(i + 1, langs_at + 24 * i | folder) for i in range(many)]) + table([(1, langs_at + 24 * many | folder)])
    out += b''.join(table([(0, leaves_at + 16 * i)]) for i in range(len(items)))
    leaves, body = b'', b''
    for _, _, data in items:
        body += bytes(-len(body) % 8)
        leaves += struct.pack('<IIII', rva + data_at + len(body), len(data), 0, 0)
        body += data
    return out + leaves + body


def add_to(exe, picture):
    """The program with this .png as its icon, in a section of its own."""
    with open(picture, 'rb') as f:
        width, height, rows = points(f.read())
    pictures = []
    for size in SIZES:
        if size <= max(width, height) or size <= 48:
            dots = rows if width == height == size else smaller(width, height, rows, size)
            pictures.append((size, packed(size, dots) if size > 48 else plain(size, dots)))
    out = bytearray(exe)
    pe = struct.unpack_from('<I', out, 60)[0]
    count = struct.unpack_from('<H', out, pe + 6)[0]
    whole = struct.unpack_from('<I', out, pe + 24 + 56)[0]              # SizeOfImage: the first free address
    head = pe + 24 + 240 + 40 * count
    if any(out[head:head + 40]) or head + 40 > 0x200:
        raise ValueError("no room for an icon")
    data = resources(pictures, whole)
    raw = len(data) + 511 & -512
    out += bytes(-len(out) % 512)
    struct.pack_into('<8sIIIIIIHHI', out, head, b'.rsrc', len(data), whole, raw, len(out), 0, 0, 0, 0, 0x40000040)
    struct.pack_into('<H', out, pe + 6, count + 1)
    struct.pack_into('<I', out, pe + 24 + 56, whole + (len(data) + 4095 & -4096))
    struct.pack_into('<II', out, pe + 24 + 112 + 16, whole, len(data))
    return bytes(out) + data.ljust(raw, b'\0')
