"""`ail new`: ready programs to start from. `ail help`: the language and its modules, taken from README.md and the files in std."""
import difflib
import os
import re
import sys

from cache import ROOT

TEMPLATES, STD = os.path.join(ROOT, 'templates'), os.path.join(ROOT, 'std')


def read(*path):
    with open(os.path.join(*path), encoding='utf-8') as f:
        return f.read()


def names(folder):
    return sorted(n[:-4] for n in os.listdir(folder) if n.endswith('.ail'))


def names_in(folder):
    try:
        return [n for n in os.listdir(folder) if n.endswith('.wav')]
    except OSError:
        return []


def new(words):
    """Copy a template; never over an existing file."""
    kinds = names(TEMPLATES)
    if not words or words[0] not in kinds:
        close = difflib.get_close_matches(words[0], kinds, 1) if words else []
        if words:
            print(f"no kind '{words[0]}'" + (f"; did you mean '{close[0]}'?" if close else ''), file=sys.stderr)
        print("ail new KIND [prog.ail]    writes a program that works; then change it. Kinds:")
        for kind in kinds:
            print('  ' + read(TEMPLATES, kind + '.ail').split('\n', 1)[0].lstrip('# '))
        return 2 if words else 0
    kind, path = words[0], words[1] if len(words) > 1 else words[0] + '.ail'
    if not path.endswith('.ail'):
        path += '.ail'
    text = read(TEMPLATES, kind + '.ail')
    try:
        with open(path, 'x', encoding='utf-8', newline='\n') as f:
            f.write(text.replace(f'ail {kind}.ail', 'ail ' + path.replace('\\', '/')))
    except FileExistsError:
        print(f"{path} exists already; choose another name: ail new {kind} other.ail", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"cannot write {path}: {e.strerror}", file=sys.stderr)
        return 1
    if re.search(r'^use .*"std/voice"', text, re.M):                      # its lines are spoken already
        import shutil
        folder = os.path.join(os.path.dirname(os.path.abspath(path)), 'voices')
        for name in names_in(os.path.join(TEMPLATES, 'voices')):
            os.makedirs(folder, exist_ok=True)
            if not os.path.exists(os.path.join(folder, name)):
                shutil.copy(os.path.join(TEMPLATES, 'voices', name), folder)
    picture = re.search(r'^# icon: (\S+\.png)$', text, re.M)                   # its icon comes along
    if picture and not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(path)), picture[1])):
        import shutil
        shutil.copy(os.path.join(TEMPLATES, picture[1]), os.path.dirname(os.path.abspath(path)))
    print(f"{path} is ready. Run it: ail {path}" + ("    its tests: ail test " + path if re.search(r'^test\b', text, re.M) else ''))
    return 0


def module(name):
    """The comment at the top of a module, and its functions that the comment does not mention."""
    text = read(STD, name + '.ail')
    head = re.match(r'(?:#.*\n)+', text).group()
    lines = [f'use "std/{name}"', *(line[2:] for line in head.rstrip('\n').split('\n'))]
    more = [m.group(1) for m in re.finditer(r'^fn ([a-z]\w*.*?)(?: = .*|: .*)?$', text, re.M)
            if not re.search(r'\b' + re.match(r'\w+', m.group(1)).group() + r'\b', head)
            and not re.match(r'\w+3d\b', m.group(1))]            # those serve only other modules
    return '\n'.join(lines + (['also:', *('  ' + m for m in more)] if more else []))


def section(title):
    text = read(ROOT, 'README.md')
    start = text.index(f'## {title}\n')
    end = text.find('\n## ', start + 3)
    return text[start:end if end > 0 else len(text)].strip().replace('\\|', '|')       # as a table of GitHub needs it


def explain(words, usage):
    if not words:
        print("AIL compiles to small programs for Windows, for Linux (--linux), or for a computer without a system. The quickest way to write one:\n"
              "  1. ail new              shows ready programs: window, game, 3d, model, film, game3d, city3d, server, os ...\n"
              "  2. ail new game my.ail  writes one that works; change it\n"
              "  3. ail my.ail           runs it, or lists every mistake with its line and how to fix it\n")
        print(section('The language'))
        print("\nail help WORD shows a module: " + ', '.join(names(STD)) + "; or: ail help movie (all that a film can do, on one page), ail help commands, ail help habits (for those who know Python, "
              "JavaScript or C)")
        return 0
    word = words[0].lower().removeprefix('std/').removesuffix('.ail')
    if os.path.exists(os.path.join(TEMPLATES, word + '.txt')) and word.isalnum():      # a whole kind of program on one page
        print(read(TEMPLATES, word + '.txt'), end='')
        return 0
    if word in names(STD):
        print(module(word))
        return 0
    if word in ('commands', 'command', 'options'):
        print(usage)
        return 0
    if word in ('habits', 'python', 'javascript', 'js', 'c', 'c++', 'rust', 'go', 'java', 'kotlin'):
        print(section('If you know another language'))
        return 0
    found = [f'std/{name}: {line.lstrip("# ")}' for name in names(STD) for line in read(STD, name + '.ail').split('\n')
             if re.match(r'#|fn [a-z]', line) and word in line.lower()]
    found += [f'README: {line}' for line in read(ROOT, 'README.md').split('\n') if word in line.lower()]
    if found:
        print('\n'.join(found[:40]))
        return 0
    print(f"nothing about '{words[0]}'. ail help shows the language and the names of the modules.", file=sys.stderr)
    return 1
