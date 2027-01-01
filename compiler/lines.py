"""From places in a program to lines of its source, for crash.py (Windows) and crash_linux.py."""
import os
from bisect import bisect_right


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
