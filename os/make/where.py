"""Finds the lines of the system for the numbers in a message like "fault in ...: null value used in the system (at 0x3D81AFEE) [28E3A 10CBC]".

Run: python where.py 28E3A 10CBC      or with the file of messages: python where.py os.img.txt
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'compiler'))


def functions(memory=256):
    from ailc02 import compile_program
    out, path = [], os.path.join(ROOT, 'os', 'os.ail')
    with open(path, encoding='utf-8') as f:
        compile_program(f.read(), path, functions=out, firmware=memory)
    return out


def lines(numbers, known=None):
    known = known or functions()
    base = next(x[0] for x in known if x[2] == 'start_cpu')
    out = []
    for n in numbers:
        at = base + (int(n, 16) - (1 << 64) if int(n, 16) >> 63 else int(n, 16))
        for start, end, name, file, places in known:
            if start <= at < end:
                line = max((x for x in places if start + x[0] < at), default=(0, 0))[1] if places else 0
                out.append(f"{os.path.basename(file or '')}:{line} {name}")
    return out


if __name__ == '__main__':
    numbers = sys.argv[1:]
    if os.path.isfile(numbers[0]):
        with open(numbers[0], encoding='utf-8', errors='replace') as f:
            numbers = re.findall(r'\[([0-9A-F ]+)\]', f.read())[0].split()
    print('\n'.join(lines(numbers)))
