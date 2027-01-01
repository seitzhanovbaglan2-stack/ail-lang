"""Makes ../font.bin: letters of several sizes as pictures. Needs Pillow and the two fonts (both free, SIL Open Font License / Bitstream Vera):
Inter (https://rsms.me/inter) and DejaVu Sans Mono (https://dejavu-fonts.github.io); Blender has both in datafiles/fonts.

Run: python fonts.py FOLDER_WITH_THE_FONTS

The file: count of sizes; for each size: height, ascent, count of letters, place of the table. A table entry (12 bytes): letter (u16), left (i8),
top (i8), width (u8), height (u8), advance in 1/16 points (u16), place of its points (u32). A point has 4 bits, a row begins at a whole byte.
"""
import glob
import os
import struct
import sys

from PIL import ImageFont

LETTERS = [*range(0x20, 0x7F), *range(0xA0, 0x180), *range(0x400, 0x530), *range(0x2010, 0x2028), 0x2030, 0x2039, 0x203A, 0x20AC, 0x20BD, 0x20B8,
           0x2116, 0x2122, *range(0x2190, 0x2196), 0x2212, 0x2248, 0x2260, 0x2264, 0x2265, 0x221A, 0x221E, 0x2713, 0x2715]
BOX = [*range(0x2500, 0x2580), *range(0x2580, 0x25A0), 0x25A0, 0x25B2, 0x25BA, 0x25BC, 0x25C4, 0x25CF]
# name, size, weight, letters
SIZES = [('Inter', 13, 400, LETTERS), ('Inter', 13, 600, LETTERS), ('Inter', 11, 400, LETTERS), ('Inter', 17, 400, LETTERS), ('Inter', 20, 600, LETTERS),
         ('Inter', 30, 400, LETTERS), ('Inter', 76, 300, [*range(0x20, 0x7F)]), ('DejaVuSansMono', 14, 0, LETTERS + BOX), ('Inter', 15, 400, LETTERS),
         ('Inter', 15, 600, LETTERS),
         ('Inter', 48, 400, LETTERS), ('Inter', 48, 600, LETTERS), ('DejaVuSansMono', 40, 0, LETTERS + BOX)]          # all other sizes are made of these


def main(folder):
    heads, tables, points = [], [], bytearray()
    for name, size, weight, letters in SIZES:
        font = ImageFont.truetype(glob.glob(os.path.join(folder, name + '.*'))[0], size)
        if weight:
            font.set_variation_by_axes([min(max(size, 14), 32), weight])
        ascent, descent = font.getmetrics()
        missing = bytes(font.getmask('\uFFFE', 'L'))
        table = []
        for c in letters:
            mask, (left, top) = font.getmask2(chr(c), 'L')
            width, height = mask.size
            if bytes(mask) == missing and c not in (0x20, 0xA0) and width:
                continue
            place = len(points)
            data = bytes(mask)
            for y in range(height):
                row = [(v + 8) // 17 for v in data[y * width:(y + 1) * width]]
                row += [0] * (len(row) % 2)
                points.extend(a << 4 | b for a, b in zip(row[::2], row[1::2]))
            if width > 255 or height > 255:
                raise SystemExit('a letter is too big')
            table.append(struct.pack('<HbbBBHI', c, left, top, width, height, round(font.getlength(chr(c)) * 16), place))
        heads.append((ascent + descent, ascent, len(table)))
        tables.append(b''.join(table))
    place = 4 + 16 * len(heads)
    out = struct.pack('<I', len(heads))
    base = place + sum(map(len, tables))
    for (height, ascent, count), table in zip(heads, tables):
        out += struct.pack('<4I', height, ascent, count, place)
        place += len(table)
    fixed = b''.join(t[i:i + 8] + struct.pack('<I', struct.unpack_from('<I', t, i + 8)[0] + base) for t in tables for i in range(0, len(t), 12))
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'font.bin'), 'wb') as f:
        f.write(out + fixed + points)
    print(len(out + fixed + points), 'bytes', heads)


main(*sys.argv[1:])
