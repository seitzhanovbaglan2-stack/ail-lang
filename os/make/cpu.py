"""Turns cpu.s into ../cpu.bin and native.s into ../native.txt. Needed only after a change of them.

Run: python cpu.py CC1      CC1 is a clang that takes the options of `clang -cc1`, or the word clang for a usual one.
"""
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def text_of(data):
    """The bytes of .text in an ELF file."""
    at, = struct.unpack_from('<Q', data, 40)
    size, count, names = struct.unpack_from('<HHH', data, 58)
    heads = [struct.unpack_from('<IIQQQQ', data, at + size * i) for i in range(count)]
    for name, _, _, _, offset, length in heads:
        start = heads[names][4] + name
        title = data[start:data.index(0, start)]
        if title in (b'.rela.text', b'.rel.text') and length:
            raise SystemExit('cpu.s refers to something outside of itself')
        if title == b'.text':
            text = data[offset:offset + length]
    return text


def labels_of(data):
    """The labels in an ELF file: [(place, name)]."""
    at, = struct.unpack_from('<Q', data, 40)
    size, count, _ = struct.unpack_from('<HHH', data, 58)
    heads = [struct.unpack_from('<IIQQQQII', data, at + size * i) for i in range(count)]
    out = []
    for h in heads:
        if h[1] == 2:
            texts = heads[h[6]][4]
            for i in range(h[4], h[4] + h[5], 24):
                name, info, _, section, value = struct.unpack_from('<IBBHQ', data, i)
                title = data[texts + name:data.index(0, texts + name)].decode()
                if title and section and info & 15 == 0:
                    out.append((value, title))
    return sorted(out)


def assembled(compiler, name):
    with open(os.path.join(HERE, name), encoding='utf-8') as f:
        lines = [x.split('#')[0].rstrip() for x in f]
    with tempfile.TemporaryDirectory() as folder:
        c, o = os.path.join(folder, 'x.c'), os.path.join(folder, 'x.o')
        with open(c, 'w') as f:
            f.write('__asm__(\n' + '\n'.join('"%s\\n"' % x for x in lines if x.strip()) + '\n);\n')
        usual = compiler == 'clang'
        subprocess.run([compiler, *(['-target', 'x86_64-pc-linux', '-c'] if usual else ['-triple', 'x86_64-pc-linux', '-emit-obj', '-x', 'c']), '-o', o, c], check=True)
        with open(o, 'rb') as f:
            return f.read()


def main(compiler):
    text = text_of(assembled(compiler, 'cpu.s'))
    with open(os.path.join(HERE, '..', 'cpu.bin'), 'wb') as f:
        f.write(text)
    data = assembled(compiler, 'native.s')
    code, labels = text_of(data), labels_of(data)
    places = sorted({at for at, _ in labels}) + [len(code)]
    with open(os.path.join(HERE, '..', 'native.txt'), 'w', encoding='ascii', newline='\n') as f:
        for at, end in zip(places, places[1:]):
            f.write(' '.join(name for a, name in labels if a == at) + ' = ' + code[at:end].hex().upper() + '\n')
    print(len(text), 'bytes,', len(labels), 'functions')


main(*sys.argv[1:])
