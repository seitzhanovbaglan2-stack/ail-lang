"""Disks that a computer starts from: one FAT16 partition holding the program as EFI/BOOT/BOOTX64.EFI."""
import os
import struct
import time

SECTOR = 512
START = 2048                                    # the partition begins after 1 MB


def short_name(name, taken):
    """The 11 characters that every FAT entry has, unlike the others in its folder."""
    base, dot, end = name.upper().rpartition('.')
    if not dot:
        base, end = end, ''
    clean = lambda s: ''.join(c if c.isascii() and (c.isalnum() or c in '_-') else '_' for c in s)
    for n in range(100000):
        tail = f'~{n}' if n else ''
        short = (clean(base)[:8 - len(tail)] + tail).ljust(8) + clean(end)[:3].ljust(3)
        if short not in taken:
            taken.add(short)
            return short.encode('ascii')


def entries_for(name, short, attributes, cluster, size, stamp):
    """The directory entries of one file: its long name in pieces, last first, then the short one."""
    out = b''
    if short.decode() != name.upper().partition('.')[0].ljust(8) + name.upper().partition('.')[2].ljust(3) or name != name.upper():
        check = 0
        for c in short:
            check = ((check >> 1) | (check & 1) << 7) + c & 0xFF
        text = name.encode('utf-16-le')
        text += b'\0\0' if len(text) % 26 else b''
        text = text.ljust((len(text) + 25) // 26 * 26, b'\xFF')
        count = len(text) // 26
        for i in range(count, 0, -1):
            part = text[(i - 1) * 26:i * 26]
            out += struct.pack('<B10sBBB12sH4s', i | (0x40 if i == count else 0), part[:10], 15, 0, check, part[10:22], 0, part[22:])
    return out + struct.pack('<11sB10xHHHI', short, attributes, *stamp, cluster, size)


def tree(path):
    """A file as (name, bytes), a folder as (name, [what is in it])."""
    name = os.path.basename(os.path.abspath(path))
    if os.path.isdir(path):
        return name, [tree(os.path.join(path, x)) for x in sorted(os.listdir(path))]
    with open(path, 'rb') as f:
        return name, f.read()


def image(program, files=(), room=0):
    """A whole disk. `files` are more (name, bytes) for its main folder; for a folder, a list of such pairs stands in place of the
    bytes. `room` bytes stay free."""
    t = time.localtime()
    stamp = (t.tm_hour << 11 | t.tm_min << 5 | t.tm_sec // 2, max(t.tm_year - 1980, 0) << 9 | t.tm_mon << 5 | t.tm_mday)
    root = [(name, data) for name, data in files] + [('EFI', [('BOOT', [('BOOTX64.EFI', program)])])]

    def folder_size(items):
        return 64 + sum(32 * (len(name) // 13 + 2) for name, _ in items)

    def needed(items, step):
        """Clusters of `step` bytes for all of them."""
        return sum(needed(x, step) + folder_size(x) // step + 1 if isinstance(x, list) else -(-len(x) // step) for _, x in items)

    per = 1
    while (clusters := needed(root, per * SECTOR) + room // (per * SECTOR) + 100) > 60000:
        per *= 2
        if per > 128:
            raise ValueError("the files are too big for one disk (about 3 GB)")
    clusters = max(4200, clusters)                                    # FAT16 has at least 4085
    fat_sectors = (clusters + 2) * 2 // SECTOR + 1
    root_entries = max(512, (sum(len(name) // 13 + 2 for name, _ in files) + 16) // 16 * 16)
    first = 1 + 2 * fat_sectors + root_entries * 32 // SECTOR
    size = first + clusters * per
    fat, area = [0xFFF8, 0xFFFF], bytearray()

    def store(data):
        if not data:
            return 0
        begin, count = len(fat), (len(data) + per * SECTOR - 1) // (per * SECTOR)
        fat.extend(range(begin + 1, begin + count))
        fat.append(0xFFFF)
        area.extend(data.ljust(count * per * SECTOR, b'\0'))
        return begin

    def folder(items, parent=None):
        """Store a folder and return (cluster, its entries). Its own cluster must be known first, so it comes before its files."""
        taken, out, own = set(), b'', 0
        if parent is not None:
            at = len(area)
            own = store(bytes(folder_size(items)))
            out = b''.join(struct.pack('<11sB10xHHHI', name.ljust(11), 16, *stamp, cluster, 0) for name, cluster in ((b'.', own), (b'..', parent)))
        for name, data in items:
            short = short_name(name, taken)
            if isinstance(data, list):
                out += entries_for(name, short, 16, folder(data, own)[0], 0, stamp)
            else:
                out += entries_for(name, short, 32, store(data), len(data), stamp)
        if parent is not None:
            area[at:at + len(out)] = out
        return own, out

    _, top = folder(root)
    boot = b'\xEB\x3C\x90' + struct.pack('<8sHBHBHHBHHHIIBBBI11s8s', b'MSDOS5.0', SECTOR, per, 1, 2, root_entries, size if size < 65536 else 0,
                                         0xF8, fat_sectors, 63, 255, START, size if size >= 65536 else 0, 0x80, 0, 0x29,
                                         int(time.time()) & 0xFFFFFFFF, b'AIL        ', b'FAT16   ')
    table = struct.pack(f'<{len(fat)}H', *fat).ljust(fat_sectors * SECTOR, b'\0')
    whole = START + size
    whole += -whole % 2048                                                                # full megabytes
    out = bytearray(446) + struct.pack('<B3sB3sII', 0x80, b'\xFE\xFF\xFF', 0xEF, b'\xFE\xFF\xFF', START, size)
    out = out.ljust(510, b'\0') + b'\x55\xAA'
    out = out.ljust(START * SECTOR, b'\0')
    out += boot.ljust(510, b'\0') + b'\x55\xAA' + table + table + top.ljust(root_entries * 32, b'\0') + area
    return bytes(out.ljust(whole * SECTOR, b'\0'))


def virtual_disk(raw):
    """The same disk as a .vhd, which Hyper-V and VirtualBox open."""
    sectors = len(raw) // SECTOR
    heads, per = 16, 17
    if sectors // 17 // heads >= 1024:
        per = 63
    cylinders = min(sectors // (heads * per), 65535)
    identity = struct.pack('<QQ', len(raw) * 2654435761 % 2**64, int(time.time() * 1000))
    footer = struct.pack('>8sIIQI4sI4sQQHBBII16sB427x', b'conectix', 2, 0x10000, 2**64 - 1, int(time.time()) - 946684800, b'ail ', 0x10000,
                         b'Wi2k', len(raw), len(raw), cylinders, heads, per, 2, 0, identity, 0)
    check = ~sum(footer) & 0xFFFFFFFF
    return raw + footer[:64] + struct.pack('>I', check) + footer[68:]
