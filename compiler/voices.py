"""Speech for std/voice: finds what a program says, lets voice/kazakh_emotion.py speak it, keeps the results next to the program
in voices/*.wav and puts them behind the EXE, where std/voice finds them."""
import os
import re
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = b'AILVOICE'
# the feelings of std/person, as far as the voice knows them
FEELINGS = {'neutral': 'neutral', 'happy': 'happy', 'sad': 'sad', 'angry': 'angry', 'surprised': 'surprise', 'scared': 'fear',
            'tired': 'sad', 'smug': 'neutral', 'pain': 'sad', 'laugh': 'happy'}
KINDS = {'man': 'male', 'woman': 'female', 'boy': 'boy', 'girl': 'girl', 'old_man': 'old_man', 'old_woman': 'old_woman'}
VOICES = ('male', 'male2', 'female', 'boy', 'girl', 'old_man', 'old_woman', 'storyteller', 'young', 'quick', 'deep', 'giant', 'jolly', 'king', 'iron')
MOST = 300                      # lines in one program


def sources(path, seen):
    """The text of the program and of its own files."""
    path = os.path.normpath(os.path.abspath(path))
    if path not in seen:
        try:
            with open(path, encoding='utf-8-sig') as f:
                seen[path] = f.read()
        except (OSError, UnicodeDecodeError):
            return seen
        for name in re.findall(r'(?m)^\s*use\s+"([^"]+)"', seen[path]):
            if not name.startswith('std/'):
                sources(os.path.join(os.path.dirname(path), name if name.endswith('.ail') else name + '.ail'), seen)
    return seen


def spoken(texts):
    """[(voice, feeling, text)] of each speak() and narrate() whose words stand in the program."""
    from function_parser import AilError, tokenize
    found, who, calls, own, begun = {}, {}, [], [], []
    for text in texts:
        try:
            t = tokenize(text)
            t += t[-1:] * 8     # the last line of the program is looked at like all others
        except AilError:
            continue
        i = 1
        while i < len(t) - 1:   # h.speaker is a name like any other
            if t[i].type == '.' and t[i + 1].value == 'speaker' and t[i - 1].type == 'name':
                t[i - 1:i + 2] = [_named(t[i - 1])]
            i += 1
        for i in range(len(t) - 4):      # fn tell(words str) = narrate(words, "neutral", "storyteller")
            if t[i].value == 'fn' and t[i + 2].value == '(' and t[i + 3].type == 'name':
                for j in range(i + 4, min(i + 60, len(t) - 8)):
                    if t[j].value == 'fn':
                        break
                    if t[j].value == 'narrate' and [x.type for x in t[j + 1:j + 8]] == ['(', 'name', ',', 'str', ',', 'str', ')'] and t[j + 2].value == t[i + 3].value:
                        own.append((t[i + 1].value, t[j + 4].value, t[j + 6].value))
        for i in range(len(t) - 8):
            kinds = [x.type for x in t[i:i + 8]]
            words = [x.value for x in t[i:i + 8]]
            if kinds[:5] == ['name', '=', 'name', '(', 'str'] and words[2] == 'person':
                who.setdefault(words[0], set()).add(KINDS.get(words[4], 'male'))
            elif kinds[:5] == ['name', '.', 'name', '=', 'str'] and words[2] == 'voice':
                who.setdefault(words[0], set()).add(words[4])
            elif kinds[:3] == ['name', '(', 'str']:
                begun.append((words[0], words[2]))
            if kinds == ['name', '(', 'name', ',', 'str', ',', 'str', ')'] and words[0] == 'speak':
                calls.append((words[2], words[6], words[4]))
            elif kinds == ['name', '(', 'str', ',', 'str', ',', 'str', ')'] and words[0] == 'narrate':
                found[words[6], FEELINGS.get(words[4], 'neutral'), words[2]] = 1
    for name, text in begun:
        for fn, feeling, voice in own:
            if fn == name:
                found[voice, FEELINGS.get(feeling, 'neutral'), text] = 1
    for name, feeling, text in calls:
        for voice in sorted(who.get(name) or ('male', 'female')):
            found[voice, FEELINGS.get(feeling, 'neutral'), text] = 1
    return [x for x in found if x[0] in VOICES]


def _named(token):
    import copy
    token = copy.copy(token)
    token.value += '.speaker'
    return token


def number_of(line):
    """The number std/voice asks for: hash(voice|feeling|text) of AIL."""
    h = 5381
    for c in '|'.join(line).encode():
        h = (h * 33 ^ c) & 0xFFFFFFFF
    signed = h - (h >> 31 << 32)
    return (h ^ signed >> 15) & 0xFFFFFFFF


def add_to(data, path, quiet=False):
    """The program with its speech behind it. What is not spoken yet is made now, once."""
    texts = sources(path, {})
    if not any('"std/voice"' in x for x in texts.values()):
        return data
    folder = os.path.join(os.path.dirname(os.path.abspath(path)), 'voices')
    lines = spoken(texts.values())
    os.makedirs(folder, exist_ok=True)
    os.environ['AIL_WANTED'] = os.path.join(folder, 'wanted.txt')
    try:                        # words the program put together while it ran, the last time
        with open(os.path.join(folder, 'wanted.txt'), encoding='utf-8') as f:
            lines += [tuple(x.rstrip('\n').split('|', 2)) for x in f if x.count('|') >= 2]
    except (OSError, UnicodeDecodeError):
        pass
    lines = list(dict.fromkeys(x for x in lines if x[0] in VOICES and x[1] in FEELINGS.values() and x[2].strip()))[:MOST]
    names = {x: os.path.join(folder, f"{x[0]}_{x[1]}_{number_of(x):08x}.wav") for x in lines}
    missing = [x for x in lines if not os.path.exists(names[x])]
    if missing:
        make(missing, names, folder, quiet)
    parts, table, at = [], [], 0
    for x in lines:
        try:
            with open(names[x], 'rb') as f:
                wave = f.read()
        except OSError:
            continue
        table.append(struct.pack('<Iii', number_of(x), at, len(wave)))
        parts.append(wave)
        at += len(wave)
    if not parts:
        return data
    head = struct.pack('<i', len(parts)) + b''.join(table)
    pack = head + b''.join(parts)
    return data + pack + struct.pack('<i', len(pack)) + MARK


def make(lines, names, folder, quiet):
    """A process of its own: it needs torch, which takes long to load and much memory."""
    import json
    if not os.path.exists(os.path.join(ROOT, 'voice', 'speak.py')):
        print("voice: no speech, the lips move without it: the voice is not part of this copy of AIL (see README)", file=sys.stderr, flush=True)
        return
    if not quiet:
        print(f"voice: {len(lines)} new line{'s' if len(lines) > 1 else ''} to speak, about {5 + sum(len(x[2]) for x in lines) // 4} s; kept in the folder voices, so only this once ...", file=sys.stderr, flush=True)
    done = subprocess.run([sys.executable, '-X', 'utf8', '-B', os.path.join(ROOT, 'voice', 'speak.py')], capture_output=True,
                          input=json.dumps([[*x, names[x]] for x in lines]).encode())
    if done.returncode:
        why = (done.stderr.decode('utf-8', 'replace').strip().splitlines() or ['?'])[-1]
        print("voice: no speech this time, the lips move without it: " + why, file=sys.stderr, flush=True)
