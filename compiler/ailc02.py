#!/usr/bin/env python3
"""AIL compiler driver: source files -> Windows x64 EXE. See ../ail.py for the friendly command.

Each function is compiled on its own. A cached function is reused while its text
and the signatures of the names it uses stay the same, so after an edit only
the changed functions are parsed, checked and generated again.
"""
import gc
import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import cache
import checker
from checker import Checker, CompileErrors, Symbol, clone, show, size_of, substitute, type_args
from friendly import Better, Module, Share, names_in, vague
from function_codegen import MOVED, FunctionCodeGenerator
from function_parser import FOREIGN_TYPES, AilError, FunctionParser, Node, calls, tokenize, written as changed
from pe64_compact import link

PRELUDE = os.path.join(cache.ROOT, 'runtime', 'prelude.ail')
LINUX = os.path.join(cache.ROOT, 'runtime', 'linux.ail')
# A function or test that can be compiled alone: one line, or an indented body closed by `end` in the first column.
CHUNK = re.compile(r'''^fn[ \t]+\w[^\n(=\#]*(?:\((?:[^()\n\#"]|"[^"\n]*"|\((?:[^()\n]|\([^()\n]*\))*\))*\))?[^\n=\#:{(]*(?:=|:)[ \t]*[^\s\#=][^\n]*(?:(?:(?<=[,(\[+*/%=&|-])|(?<=[ \t]or)|(?<=[ \t]and))\n[^\n]*|\n[ \t]*[\])][^\n]*)*$
                     |^fn[ \t][^\n]*\n(?:(?:[ \t\#][^\n]*)?\n)*end[ \t]*(?:\#[^\n]*)?$
                     |^test[ \t]+(?!"[^"\n]*"[ \t]*(?:\#|$))(?!-=)["\w(-][^\n]*$(?!\n[ \t]+[^\s\#])
                     |^test(?:[ \t]+"(?:[^"\\\n]|\\.)*"(?:[ \t]*\([^()\n]*\))?)?[ \t]*(?:\#[^\n]*)?\n(?:(?:[ \t\#][^\n]*)?\n)*end[ \t]*(?:\#[^\n]*)?$''', re.M | re.X)

EMBED = re.compile(r'\bembed\("([^"\\\n]+)"\)')
BEGIN = '='     # the id of the function that gives such globals their values, those of used files first


def begin_code(files):
    """Its code: one call for each file."""
    calls = b''.join(b'\xE8\0\0\0\0' for _ in files)
    return ('', (), '', (), False, b'\x48\x83\xEC\x28' + calls + b'\x48\x83\xC4\x28\xC3', b'\x01\x04\x01\x00\x04\x42\x00\x00',
            tuple((5 + 5 * i, 'fn', f'{file.path}:=', 0) for i, file in enumerate(files)))


# The program that runs tests: from the first number it is given to before the second. Global variables start afresh for each.
# A test with values runs as often as the third number says, with the seed in the fourth; what is before each case is its number.
# Then may come the number of one case, whose choices are shown, and the choices to take instead of its own.
RUNNER = """extern copy "kernel32.dll" "RtlMoveMemory" (ptr, ptr, i64)
global begin = 0
global finish = 0
fn main()
  let tests (fn())[] = [%s]
  size = address(addr(finish)) - address(addr(begin))
  saved = alloc(int(size))
  copy(saved, addr(begin), size)
  let many bool[] = [%s]
  words = args()
  count = int(words[3])
  seed = int(words[4])
  for i in int(words[1])..int(words[2])
    write("\\x01", i, "\\x02")
    f = tests[i]
    let choices i32[] = null
    one = len(words) > 5
    if len(words) > 6
      choices = new i32[0]
      if words[6] != "-"
        for word in split(words[6], ","): push(choices, int(word))
      end
    end
    first = int(words[5]) if one else 0
    last = first + 1 if one or not many[i] else count
    for number in first..last
      if many[i]: write("\\x06", number, "\\x02")
      copy(addr(begin), saved, size)
      test_case(number, seed, choices, one)
      begin_globals()
      f()
      if test_failed(): break
    end
  end
  write("\\x01\\x02")
end
"""


class Declaration:
    """A top-level name. `signature` is all that other functions depend on."""
    generics = ()   # type parameters with their defaults: (('T', 'i32'),)
    generic = None  # for a generic function or struct with chosen types: its general declaration
    loose = ()      # parameters without a type: each choice of types makes a function of its own
    names = None    # those of its parameters
    first = None    # the values of those that may be left out
    guessed = False  # its result type is not written, but found
    unsure = given = None   # parameters whose types were only guessed: what is open, and the better types found since
    broken = False  # its text has a mistake
    open = False    # ... and not known yet, or not known to be still right
    is_test = False
    entry = tree = text = source = make = key = binding = None
    def __init__(self, kind, name, id, file, at, **attrs):
        self.kind, self.name, self.id, self.file, self.at = kind, name, id, file, at
        self.__dict__.update(attrs)

    def head(self):
        """The names of its parameters, and the values of those that may be left out."""
        d = self.generic or self
        if d.names is None or d.first is None:
            tree = read_function(d)
            d.names, d.first = tuple(p[0] for p in tree.params), tree.first
        return d.names, d.first


def written(node):
    """What a value says, without where it stands."""
    if node.__class__ is Node:
        return f"{node.kind}({' '.join(written(v) for k, v in node.__dict__.items() if k not in ('kind', 'line', 'col'))})"
    return '[' + ' '.join(map(written, node)) + ']' if node.__class__ in (list, tuple) else repr(node)


def parse(file, tokens, action, types=None, source=''):
    """`action(parser)`; blocks end with `end`, or if that does not work out, where the lines stand further left again."""
    parsers, first = [], None
    for indented in (False, True):
        parser = FunctionParser(tokens, types, indented)
        parser.strict, parser.own = file.trusted, file.own
        parser.folder = os.path.dirname(file.path) if file.path else None
        try:
            return action(parser), indented
        except AilError as e:
            if file.trusted or first and (e.error_id == 'E006' or re.search(r'^[ \t]*end\b', source, re.M)):
                raise first or e
            if first:
                raise e
            first = e


def read_function(item, types=None):
    """The tree of a function or test as it was written, with these types for its type parameters."""
    if item.text:
        action = (lambda p: p.parse_test().tree) if item.is_test else lambda p: p.parse_function()
        return parse(item.file, tokenize(item.text, item.at.line), action, types, item.text)[0]
    tokens, start, owner, indented = item.source
    parser = FunctionParser(tokens, types, indented, start)
    parser.strict, parser.own = item.file.trusted, item.file.own
    parser.folder = os.path.dirname(item.file.path) if item.file.path else None
    if owner == 'test':
        return parser.parse_test().tree
    if owner and owner[0] == 'typed':                           # int add(int a, int b) {
        return parser.parse_function_rest(item.at, parser.next().value, ret=owner[1])
    if owner == 'arrow':
        return parser.parse_arrow()
    return parser.parse_receiver() if owner == 'receiver' else parser.parse_method(*owner) if owner else parser.parse_function()


OWN_TYPE = re.compile(r'\b(?:struct|class|enum|type|interface)[ \t]+(\w+)')
STD = os.path.normcase(os.path.join(cache.ROOT, 'std', ''))


class SourceFile:
    def __init__(self, path, stored):
        self.path = path
        self.trusted = bool(path) and (os.path.normcase(path).startswith(STD) or path in (PRELUDE, LINUX))
        self.stored = stored or {}  # cached functions of the previous build
        self.kept = {}              # those of this build
        self.checks, self.kept_checks = {}, {}  # the same for tests, and for generic functions that only tests use
        self.tested = False
        self.changed = False
        self.names = {}             # what this file defines
        self.uses = []              # files it names with `use`
        self.extra = {}             # modules of std that it needs without naming them: name -> file
        self.rest = None            # what is outside of its functions
        self.embedded = []          # and with embed()
        self.finder = None


class Compiler:
    library = None        # shared by all compilations in this process
    with_lines = False
    safe = None           # for --safe: the abilities that are allowed
    testing = None        # 'all': compile the tests of all files; 'own': only those of the main file

    def __init__(self, version=None):
        self.version = version  # None: do not use the disk
        self.errors, self.files, self.structs, self.functions = [], {}, {}, []
        self.waiting = []       # structs, constants and globals, in source order
        self.top = []           # statements of the main file
        self.tests = []
        self.late = {}          # by file: the globals whose values are calculated when the program starts
        self.instances = {}     # generic functions and structs with chosen types
        self.done = {}          # their machine code
        self.current = None     # the function being compiled
        self.enums = {}         # name: the type of its values
        self.objects = {}       # structs without a name, made of {a: 1, b: "x"}
        self.guesses = {}       # of variables whose lists are filled by other functions: id of the function -> what is known of them
        self.main_names, self.promoted, self.refused = {}, {}, set()    # variables of the main program; those that functions use
        self.settled, self.asking, self.trial = set(), [], False
        self.incomplete = False  # some names are missing, so checking would only repeat the problem

    def fail(self, file, error):
        error.file = error.file or file.path
        if any((e.file, e.line, e.col, e.error_id) == (error.file, error.line, error.col, error.error_id) for e in self.errors):
            return  # the same place in a generic function, with other types
        self.errors.append(error)

    # --- reading ---
    def add_file(self, path, source, prefix=''):
        is_main = not self.files
        file = SourceFile(path, cache.load(path, '.functions', self.version) if self.version and path else None)
        if is_main:
            self.main = file
        self.files[path and os.path.normcase(path)] = file
        if self.testing == 'all' or self.testing and is_main:
            file.tested = True
            if self.version and path:
                file.checks = cache.load(path, '.checks', self.version) or {}
        self.embeds(file, source)
        file.own = frozenset(OWN_TYPE.findall(source)) & FOREIGN_TYPES.keys()        # struct Int: not that of other languages
        own = ' '.join(sorted(file.own))
        found, rest = [], []  # `rest`: text outside separately compiled functions, line numbers preserved
        last = line = 0
        for m in CHUNK.finditer(source):
            text = m.group()
            line += source.count('\n', last, m.start())
            rest += [source[last:m.start()], '\n' * text.count('\n')]
            at = AilError('', '', line + 1, 1)
            if text[0] == 't':
                if file.tested:
                    key = cache.digest(f'test {path}\n{text}{self.embeds(file, text)}{own}'.encode())
                    self.add_test(file, at, file.checks.get(key), key, text)
                line += text.count('\n')
                last = m.end()
                continue
            key = cache.digest(f'{prefix}{path}\n{text}{self.embeds(file, text)}{own}'.encode())
            entry, tree = file.stored.get(key), None
            if not entry:
                tree = self.parse_chunk(file, text, line + 1)
                if tree:
                    found.append(self.function_node(tree, key, text))
            else:
                generics, head = entry[3] if len(entry) == 5 else (), entry[4 if len(entry) == 5 else 8]
                found.append(Node('fn', at, name=entry[0], types=entry[1], ret='?' if head[3] else entry[2], generics=generics, head=head,
                                  entry=entry if len(entry) != 5 else None, key=key, text=text, tree=None, source=None))
            line += text.count('\n')
            last = m.end()
        rest.append(source[last:])
        top = []
        try:
            tokens = tokenize(''.join(rest))
            (declarations, top), indented = parse(file, tokens, lambda p: p.parse_program(), source=source)
            file.rest = tokens, indented
            for d in declarations:
                if d.kind == 'use':
                    self.use(file, d)
                elif d.kind == 'enum':
                    self.enums[d.name] = d.type
                    found.append(d)
                elif d.kind == 'test':
                    if file.tested:
                        self.add_test(file, d, tree=d.tree)
                else:
                    found.append(self.function_node(d) if d.kind == 'fn' else d)
        except AilError as e:
            self.fail(file, e)
            self.incomplete = True
        for d in found:
            self.declare(file, d, prefix)
        for name in file.stored.get('extra') or ():
            self.add_module(file, name)
        if is_main:
            self.top = top
        elif top:
            self.fail(file, AilError('E015', "Statements outside a function in an imported file", top[0].line, top[0].col,
                                     "put them in a function; only the main file runs statements"))
        return file

    @staticmethod
    def embeds(file, text):
        """The digests of all files that embed() in this text puts into the EXE: when they change, it is compiled again."""
        if 'embed("' not in text:
            return ''
        found = ''
        for name in EMBED.findall(text):
            path = os.path.abspath(os.path.join(os.path.dirname(file.path) if file.path else os.getcwd(), name))
            try:
                with open(path, 'rb') as f:
                    found += cache.digest(f.read())
            except OSError:
                continue
            if path not in file.embedded:
                file.embedded.append(path)
        return found

    @staticmethod
    def function_node(tree, key=None, text=None):
        attrs = tree.__dict__
        first = attrs.get('first') or {}
        return Node('fn', tree, name=tree.name, types=[p[1] for p in tree.params], ret=tree.ret, entry=None, key=key, text=text, tree=tree,
                    generics=attrs.get('generics', ()), source=None if text else attrs.get('source'), first=first,
                    unsure=attrs.get('open'), head=(tuple(p[0] for p in tree.params), attrs.get('loose', ()), written([(n, v) for n, v in first.items()]) if first else '', tree.ret == '?'))

    def add_test(self, file, at, entry=None, key=None, text=None, tree=None):
        tree = tree or not entry and self.parse_chunk(file, text, at.line)
        if entry or tree:
            id = f'{file.path}:test {at.line}'
            item = Declaration('fn', entry[0] if entry else tree.name, id, file, at, types=[], ret='void', entry=entry, key=key, text=text,
                               tree=tree, is_test=True, signature=f"fn {id}()void", kept_head=((), (), '', False),
                               source=None if text else tree.source)
            self.functions.append(item)
            self.tests.append(item)

    def add_runner(self):
        """The program that runs all tests; return its main function."""
        order = {file: i for i, file in enumerate(self.files.values())}
        self.tests.sort(key=lambda t: (order[t.file], t.at.line))
        names = [f't{i}' for i in range(len(self.tests))]
        file = self.add_file('', RUNNER % (', '.join(names), ', '.join('true' if t.name[-1:] == ' ' else 'false' for t in self.tests)), prefix='test')
        file.names.update(zip(names, self.tests))
        file.names['begin_globals'] = Declaration('fn', 'begin_globals', BEGIN, file, AilError('', ''), types=[], ret='void', signature='fn begin()void')
        return file.names['main']

    def refuse_calls(self, entries, main, judge):
        """`judge(dll, symbol)` says what is wrong with calling a function of a DLL: (error, message, hint) or None.
        The errors are shown at the program's own functions that lead to such calls."""
        items = {f.id: f for f in self.functions}
        own = lambda name: name in items and not items[name].file.trusted
        order = [(main.id, main.id)] + ([(BEGIN, main.id)] if self.late else [])
        blamed = set(order)
        for name, owner in order:
            for _, kind, target, _ in entries[name][7]:
                if kind == 'fn':
                    step = target, target if own(target) else owner
                    if step not in blamed:
                        blamed.add(step)
                        order.append(step)
                elif kind == 'import' and target[0] != 'code' and judge(*target):
                    error, message, hint = judge(*target)
                    item = items[owner]
                    self.fail(item.file, AilError(error, f"'{item.name}' {message}", item.at.line, item.at.col, hint))
        if self.errors:
            raise CompileErrors(self.errors)

    def parse_chunk(self, file, text, line):
        try:
            tokens = tokenize(text, line)
            return parse(file, tokens, (lambda p: p.parse_test().tree) if text[0] == 't' else lambda p: p.parse_function(), source=text)[0]
        except AilError as e:
            self.fail(file, e)
            if text[0] == 't':
                return None
        try:  # still declare it, so its callers are checked properly
            tree = FunctionParser(tokenize(text.split('\n', 1)[0] + '\nend', line)).parse_function()
            tree.body = None
            return tree
        except AilError:
            self.incomplete = True

    def use(self, file, d):
        name = d.path if d.path.endswith('.ail') else d.path + '.ail'
        for folder in (os.path.dirname(file.path) if file.path else os.getcwd(), cache.ROOT):
            path = os.path.abspath(os.path.join(folder, name))
            known = self.files.get(os.path.normcase(path))
            if known:
                file.uses.append(known)
                return
            if os.path.isfile(path):
                try:
                    file.uses.append(self.add_file(path, read_source(path)))
                except CompileErrors as e:
                    self.fail(file, e.errors[0])
                return
        self.incomplete = True
        hint = "paths are relative to the file that says 'use'"
        if name.startswith('std/'):
            import habits
            hint = habits.module(name, sorted(x[:-4] for x in os.listdir(os.path.join(cache.ROOT, 'std')) if x.endswith('.ail')))
        self.fail(file, AilError('E017', f"File not found: {name}", d.line, d.col, hint))

    def add_module(self, file, name):
        """A module of std that `file` needs, but does not name."""
        path = os.path.join(cache.ROOT, 'std', name + '.ail')
        file.extra[name] = self.files.get(os.path.normcase(path)) or self.add_file(path, read_source(path))

    def declare(self, file, d, prefix=''):
        # Files may reuse each other's names, except for structs, whose name is their type.
        first = file.names.get(d.name) or d.kind == 'struct' and d.name[0] != '_' and self.structs.get(d.name)
        if first:
            where = f"line {first.at.line}" if first.file is file else f"{first.file.path}:{first.at.line}"
            self.fail(file, AilError('E009', f"'{d.name}' is defined twice", d.line, d.col,
                                     f"first defined at {where}"))
            return
        if d.kind == 'extern' and self.safe is not None and not file.trusted:
            self.fail(file, AilError('E021', f"Declaring '{d.name}' outside AIL is not allowed with --safe", d.line, d.col, "use the modules in std"))
        id = f'{prefix or file.path}:{d.name}'
        item = file.names[d.name] = Declaration(d.kind, d.name, id, file, d, signature=None)
        if d.kind == 'fn':
            item.types, item.ret, item.entry, item.key, item.text, item.tree, item.source = d.types, d.ret, d.entry, d.key, d.text, d.tree, d.source
            item.generics, item.kept_head = d.generics, d.head
            item.names, item.loose, _, item.guessed = d.head
            item.first = d.__dict__.get('first') if d.head[2] else {}
            item.unsure = d.__dict__.get('unsure')
            item.broken = d.tree is not None and d.tree.body is None
            self.sign(item)
            if not item.generics and not item.loose:
                item.open = item.guessed
                self.functions.append(item)
            elif d.key:
                file.kept[d.key] = item.name, item.types, item.ret, item.generics, d.head
        elif d.kind == 'enum':
            item.signature = f"enum {d.type}"
        elif d.kind == 'extern':
            item.types, item.ret, item.dll = d.params, d.ret, d.dll
            item.symbol = d.name[2:] if prefix and d.name.startswith('__') and d.dll != 'wasm' else d.symbol
            if d.dll == 'code':  # extern cycles "code" "0F 31 48 C1 E2 20 48 09 D0 C3" () i64
                item.symbol = ''.join(d.symbol.split()).upper()
                if not re.fullmatch('(?:[0-9A-F]{2})+', item.symbol):
                    self.fail(file, AilError('E003', f"The machine code of '{d.name}' must be pairs of hexadecimal digits", d.line, d.col,
                                             "end it with C3 (RET); arguments come in RCX, RDX, R8, R9 and the result is RAX"))
            item.signature = f"extern {item.dll} {item.symbol}({','.join(item.types)}){item.ret}"
        else:
            self.waiting.append(item)
            if d.kind == 'struct':
                self.structs[d.name] = item
                item.generics = d.generics
                self.lay_out(item, d.fields)

    @staticmethod
    def lay_out(item, fields):
        item.layout, offset = [], 0
        for name, type_ in fields:
            size = size_of(type_)
            offset = (offset + size - 1) & -size
            item.layout.append((name, type_, offset))
            offset += size
        item.size = max(checker.ADDRESS, (offset + checker.ADDRESS - 1) & -checker.ADDRESS)
        item.signature = f"struct {item.layout}{item.generics or ''}"
        tree = item.at.__dict__
        if tree.get('first') or tree.get('starts'):
            item.signature += f" {tree['starts']} {written([(n, v) for n, v in tree['first'].items()])}"

    @staticmethod
    def sign(item):
        head = item.kept_head
        item.signature = f"fn {item.id}({','.join(item.types)}){item.ret}{item.generics or ''} {' '.join(head[0])}{head[1] or ''}{head[2]}"

    @staticmethod
    def first_types(d):
        """What the parameters without types are when nobody calls the function: as their first values, or numbers."""
        first = d.head()[1] or {}
        kinds = {'bool': 'bool', 'str': 'str'}
        return [kinds.get(first[n].kind, 'f64' if first[n].kind == 'num' and isinstance(first[n].value, float) else 'i32') if n in first else 'i32' for n in d.loose]

    def instance(self, d, name, find):
        """The generic function or struct `d` with the types in `name`, such as 'Map<str,i32>'."""
        args, name = type_args(name)[1], name.lstrip('$')
        if d.loose:
            args = args or ['i32'] * len(d.loose)
        if len(args) != len(d.loose or d.generics):
            return None
        private = {w: find(w) for w in re.findall(r'\b_\w*', ','.join(args))}  # other files may have the same private names
        id = f"{d.id}{name[name.index('<'):]}{''.join(p.id for p in private.values() if p)}"
        item = self.instances.get(id)
        if item:
            return item
        if d.loose:
            own = dict(zip(d.loose, args))
            item = self.instances[id] = Declaration('fn', name if name[-2:] != '<>' else d.name, id, d.file, d.at, generic=d, private=private, user=self.current,
                                                    binding={'$' + n: t for n, t in own.items()}, types=[own.get(n, t) for n, t in zip(d.names, d.types)], ret=d.ret)
            return self.add_instance(item, d)
        binding = dict(zip((g for g, _ in d.generics), args))
        item = self.instances[id] = Declaration(d.kind, name, id, d.file, d.at, generic=d, binding=binding, private=private, user=self.current)
        if d.kind == 'struct':
            self.lay_out(item, [(n, substitute(t, binding)) for n, t in d.at.fields])
            return item
        item.types, item.ret = [substitute(t, binding) for t in d.types], substitute(d.ret, binding)
        return self.add_instance(item, d)

    def add_instance(self, item, d):
        """It is compiled only when a function that needs it is finished: see want()."""
        item.kept_head = d.kept_head[0], (), d.kept_head[2], d.guessed
        item.guessed = item.open = d.guessed
        self.sign(item)
        item.key = d.key and cache.digest(f"{d.key}{item.id}".encode())
        item.entry = self.done.get(item.id) or self.main.stored.get(item.key) or self.main.checks.get(item.key)
        return item

    def want(self, item, find):
        """Compile the generic functions that `item` uses, too."""
        for name, _ in item.entry[3]:
            if name[-1] == '>':
                d = find(name)
                if d and d.kind == 'fn' and not d.__dict__.get('wanted'):
                    d.wanted = True
                    self.todo.append(d)

    # --- names ---
    def finder(self, file):
        """How `file` sees top-level names: its own first, then those of the files it uses, nearest first,
        then the library's. A name that starts with _ stays in its file."""
        if file.finder:
            return file.finder
        names, seen, level = dict(file.names), {file}, [file]
        while level:
            level = [u for u in dict.fromkeys(u for f in level for u in f.uses) if u not in seen]
            seen.update(level)
            found = {}
            for used in level:
                for name, d in used.names.items():
                    if name[0] != '_' and name not in names:
                        if name in found and used in found[name].file.uses:
                            continue             # std/app stands on std/window: its own button is meant
                        if name in found and found[name].file not in used.uses:
                            both = f"{found[name].file.path} and {used.path}"
                            d = Declaration('conflict', name, '', used, d.at, both=both, signature='conflict ' + both)
                        found[name] = d
            names.update(found)
        library = self.library_names() if self.library else {}
        more = {}
        if not file.extra:
            own = lambda name: names.get(name) or (library.get(name) if name[:2] != '__' else None)
        else:                      # modules that are not named come last, one after the other
            seen = set(seen)
            for module in file.extra.values():
                level = [module]
                while level:
                    for used in level:
                        seen.add(used)
                        for name, d in used.names.items():
                            if name[0] != '_':
                                more.setdefault(name, d)
                    level = [u for f in level for u in f.uses if u not in seen]
            own = lambda name: names.get(name) or (library.get(name) if name[:2] != '__' else None) or more.get(name)

        def plain(name):
            if name[:1] == '$':                # that of std, though the program has one with the same name
                d = names.get(name[1:])
                return d if d and d.file.trusted else library.get(name[1:]) or more.get(name[1:])
            return own(name)
        file.finder = self.make_finder(plain, lambda: [*names, *library])
        if file is self.main:
            file.finder.main_names, file.finder.promoted = self.main_names, self.promoted
        if not file.trusted and self.library:
            file.finder.extra = lambda name: self.extra(file, name)
        return file.finder

    def make_finder(self, plain, names):
        def find(name):
            if name[-1:] != '>':
                d = plain(name) or name[:5] == 'Obj__' and self.object(name) or None
            else:
                d = find(name[:name.index('<')])
                d = self.instance(d, name, find) if d and (d.generics or d.loose) else None
            if d and d.open and d not in self.asking:
                self.find_result(d)
            return d
        find.names = names
        return find

    def object(self, name):
        """The struct of {name: "Ann", age: 30}, whose fields may have any types."""
        if name not in self.objects:
            fields = name[5:].split('__')
            types = [f'T{i}' for i in range(len(fields))]
            at = Node('struct', AilError('', '', 1, 1), name=name, fields=list(zip(fields, types)), generics=tuple((t, 'i32') for t in types), first={}, methods=[],
                      starts=False, constants=[], open={})
            item = self.objects[name] = Declaration('struct', name, 'object:' + name, self.main, at, signature=None, generics=at.generics)
            self.lay_out(item, at.fields)
        return self.objects[name]

    def extra(self, file, name):
        """`name` is not known: take the module of std that has it, and begin again."""
        import habits
        module = habits.common(name.lstrip('$'))
        if module and module not in file.extra:
            raise Module(file, module)

    def item_finder(self, item):
        """What function `item` sees. A generic one also knows the types chosen for it, wherever they are defined."""
        find = self.finder(item.file)
        if not item.generic:
            return find
        own = self.make_finder(lambda name: item.private.get(name) or find(name) or self.structs.get(name), find.names)
        own.__dict__.update((k, v) for k, v in find.__dict__.items() if k != 'names')
        return own

    def library_names(self):
        return next(iter((self.library or self).files.values())).names

    def settle(self, item):
        """Check a struct, or give a constant or global its value and signature."""
        check = Checker(self.finder(item.file), self.library_names())
        d = item.at
        if item.kind == 'struct':
            seen = set()
            for name, type_ in d.fields:
                type_ == 'null' or check.check_type(substitute(type_, dict(d.generics)), d)
                if name in seen or type_ == 'void':
                    raise AilError('E009', f"Field '{name}' of {d.name} is {'repeated' if name in seen else 'void'}", d.line, d.col)
                seen.add(name)
        elif item.kind == 'const':
            value = item.value = check.check_const(d)
            item.signature = f"const {value.type} {value.value!r}"
        else:
            open_ = vague(d.value) if d.type is None and d.value is not None else d.__dict__.get('vague')
            if d.type is None and open_ and open_[0] == '?' and d.value.kind == 'var':          # global hero = null: what it is follows later
                type_, array, values = 'null', None, []
            else:
                type_, array, values = check.check_global(d)
            if values is None:
                if self.testing or not d.__dict__.get('placed'):
                    self.late.setdefault(item.file, []).append(d)
                values = ()
            item.sym = Symbol(d.name, type_, array, item.id)
            item.sym.vague, item.sym.key = open_, item
            item.signature = f"global {item.id} {type_} {array}"
            if array:
                code = {1: '<B', 4: '<i', 8: '<d' if type_ == 'f64[]' else '<q'}[array[0]] if type_ != 'f32[]' else '<f'
                size, header = array[0] * array[1], struct.pack('<ii', array[1], 0) if type_ != 'ptr' else b''
            else:
                size, header = size_of(type_), b''
                code = '<d' if type_ == 'f64' else '<i' if size == 4 else '<q'
            data = b''.join(struct.pack(code, v.value & 255 if code == '<B' else v.value) for v in values)
            item.storage = size, header, data

    # --- functions ---
    def fresh(self, item):
        """The tree of a function to be checked, which changes it."""
        tree, item.tree = item.tree, None
        if item.make:
            return item.make()
        tree = tree or read_function(item.generic or item, item.binding)
        if item.given:
            tree.params = [(n, item.given.get(n, t), at) for n, t, at in tree.params]
        if self.enums:
            self.plain_types(tree)
        if not item.file.trusted and tree.body:                       # def f(xs=None): if xs is None: xs = []
            for i, (name, type_, at) in enumerate(tree.params):
                if type_ == 'null' and name in changed(tree.body):
                    tree.params = [*tree.params[:i], ('%' + name, type_, at), *tree.params[i + 1:]]
                    tree.body = [Node('let', at, name=name, type=None, value=Node('var', at, name='null')), *tree.body]
        return tree

    def plain_types(self, node):
        """The type of an enum is that of its values."""
        plain = lambda t: substitute(t, self.enums) if t.__class__ is str else (plain(t[0]), t[1]) if t.__class__ is tuple and len(t) == 2 else t
        if node.__class__ is list:
            for n in node:
                self.plain_types(n)
        elif node.__class__ is Node:
            for key, value in node.__dict__.items():
                if key == 'params':
                    node.params = [(n, plain(t), at) for n, t, at in value]
                elif key in ('type', 'item', 'ret', 'declared') and value.__class__ in (str, tuple):
                    node.__dict__[key] = plain(value)
                elif value.__class__ in (Node, list):
                    self.plain_types(value)

    def checker(self, item):
        check = Checker(self.item_finder(item), self.library_names(), self.library is None, item.file.trusted, self.safe is not None)
        check.id, check.item = item.id, item
        check.known = dict(self.guesses.get(item.id, ()))
        return check

    def still_right(self, item):
        """Is the machine code of `item` still that of its text? Otherwise forget it."""
        find = self.item_finder(item)
        for name, signature in item.entry[3]:
            d = find(name)
            if (d and d.signature) != signature:
                item.entry = None
                return False
        return True

    def find_result(self, item):
        """The type of what a function gives, which is not written."""
        self.asking.append(item)
        before, self.current = self.current, item
        try:
            if item.entry and self.still_right(item):
                ret = item.entry[2]
            elif (item.generic or item).broken:
                ret = 'i32'
            else:
                ret = self.checker(item).find_result(lambda: self.fresh(item))
        except Share:
            if not self.trial:
                raise
            return
        finally:
            self.asking.pop()
            self.current = before
        if ret == 'any':                              # it depends on one that is asked for now
            if self.asking:
                return
            self.fail(item.file, AilError('E014', f"The type of what '{item.name}' gives cannot be found out", item.at.line, item.at.col, "write it after the parameters: fn f(x) i32"))
            ret = 'i32'
        item.ret, item.open = 'void' if ret == 'null' else ret, False
        self.sign(item)

    def compile_function(self, item):
        """Fill item.entry: (name, types, ret, dependencies, non-ASCII text?, code, unwind data, fixups, head, functions inside, their variables)."""
        self.current = item
        if (item.generic or item).broken or item.entry and self.still_right(item):
            return
        if item.open:
            self.find_result(item)
        check = self.checker(item)
        again = lambda: self.typed_tree(item)
        tree = check.check_function(again(), again)
        if check.errors:
            for e in check.errors:
                if item.generic and item.binding and item.name[-1:] == '>':
                    types = ', '.join(f'{g.lstrip("$")} = {show(t)[:60]}' for g, t in item.binding.items())
                    e = AilError(e.error_id, f"{e.message} (with {types} for '{item.user.name[:60]}')", e.line, e.col, e.hint)
                self.fail(item.file, e)
            return
        code, item.lines = self.generate(item, tree)
        inside, todo, trees, seen = [], [code], {d.id: (d, t) for d, t in check.nested}, set()
        for part in todo:                               # those that are used
            for _, kind, target, *_ in part[2]:
                if kind == 'fn' and target in trees and target not in seen:
                    seen.add(target)
                    d, t = trees[target]
                    part, lines = self.generate(item, t, d)
                    todo.append(part)
                    inside.append((d.id, (f'{item.name}: {d.name}', tuple(d.types), d.ret, (), check.non_ascii, *part)))
                    item.lines_inside = {**item.__dict__.get('lines_inside', {}), d.id: lines}
        item.entry = (item.name, tuple(item.types), item.ret, tuple(check.deps.items()), check.non_ascii, *code, item.kept_head, tuple(inside), tuple(check.slots))
        if item.generic:
            self.done[item.id] = item.entry
        (self.main if item.generic else item.file).changed = True

    def typed_tree(self, item):
        tree = self.fresh(item)
        if item.guessed:
            tree.ret = item.ret
        return tree

    def generate(self, item, tree, inside=None):
        generator = self.generator(item)
        code, unwind, fixups = generator.generate(tree)
        return (code, unwind, tuple(fixups)), generator.lines

    def generator(self, item):
        return FunctionCodeGenerator(self.with_lines, isinstance(self, FirmwareCompiler) and self.library is not None)

    def compile_all(self):
        """Compile what the program needs. If that shows that a variable of the main program is used by functions, that a global has another type or
        that a module is missing, it begins again, with the finished functions that are still right."""
        if self.enums:
            self.replace_enums()
        errors = list(self.errors)
        for turn in range(1000):
            try:
                self.compile_once()
                break
            except (Share, Better, Module) as step:
                while step:
                    step = self.prepare(step)
            self.errors[:] = errors
            self.asking, self.instances = [], {}
            for item in self.functions:
                item.open = item.guessed                      # what they give may be another type now
            for file in self.files.values():
                file.finder = None
        self.keep()

    def prepare(self, step):
        """What has to be known before the next turn. That can show that something else is needed first."""
        try:
            if isinstance(step, Share):
                self.promote(step.name)
            elif isinstance(step, Better):
                self.refine(step)
            else:
                self.add_module(step.file, step.name)
        except (Better, Module) as more:
            return more

    def compile_once(self):
        self.todo, start = list(self.functions), len(self.errors)
        later = []
        for item in self.waiting:
            if item in self.settled:
                continue
            if item.kind == 'global' and not item.file.trusted and calls(item.at.value):      # what it calls may need the others
                later.append(item)
                continue
            self.settle_one(item)
        for item in later:
            self.settle_one(item)
        if later:
            for file, items in self.late.items():
                items.sort(key=lambda d: d.line)
        if self.incomplete:
            return
        for file, globals_ in self.late.items():
            make = lambda globals_=globals_: Node('fn', globals_[0], name='global values', params=[], ret='void', loose=(), first={}, body=[
                Node('assign', g, target=Node('var', g, name=g.name), value=clone(g.value)) for g in globals_])
            self.todo.append(Declaration('fn', 'global values', f'{file.path}:=', file, globals_[0], types=[], ret='void', make=make, kept_head=((), (), '', False)))
        self.compiled = self.todo
        for item in self.todo:                          # grows
            before = len(self.errors)
            try:
                self.compile_function(item)
            except AilError as e:
                self.fail(item.file, e)
            if item.entry:
                self.want(item, self.item_finder(item))
            if item is self.todo[-1] and len(self.errors) == before and not self.errors:
                self.want_loose()
        if len(self.errors) > start and self.library:
            self.ask_the_rest()

    def ask_the_rest(self):
        """The functions that failing code calls may say more about the types of variables and fields; then all begins again."""
        errors, seen = list(self.errors), set(self.todo)
        try:
            while rest := [d for d in self.instances.values() if d.kind == 'fn' and d not in seen]:
                seen.update(rest)
                for item in rest:
                    try:
                        self.compile_function(item)
                    except AilError:
                        pass
        finally:
            self.errors[:] = errors

    def want_loose(self):
        """Functions without types that nobody calls: check them too, with numbers."""
        used = {d.generic for d in self.instances.values()}
        for file in self.files.values():
            for d in file.names.values():
                if d.kind == 'fn' and d.loose and d not in used and not d.broken:
                    types = self.first_types(d)
                    item = self.finder(file)(f"{d.name}<{'' if all(t == 'i32' for t in types) else ','.join(types)}>")
                    if not item.__dict__.get('wanted'):
                        item.wanted = True
                        self.todo.append(item)

    def settle_one(self, item):
        try:
            self.settle(item)
            self.settled.add(item)
        except AilError as e:
            self.fail(item.file, e)
            self.incomplete = True

    def keep(self):
        """Store the compiled functions for the next time."""
        self.functions = self.__dict__.get('compiled', self.functions)
        for item in self.functions:
            if item.key and item.entry:
                file = self.main if item.generic else item.file
                for_tests = item.is_test or self.testing and item.generic and item.key not in file.stored
                (file.kept_checks if for_tests else file.kept)[item.key] = item.entry
        if self.version:
            if self.testing:                    # generic functions that the main program needs
                self.main.kept.update((k, e) for k, e in self.main.stored.items() if e[0][-1:] == '>' and k not in self.main.kept)
            for file in self.files.values():
                if file.extra:
                    file.kept['extra'] = tuple(file.extra)
                if file.path and file.tested and (file.changed or file.kept_checks.keys() != file.checks.keys()):
                    cache.save(file.path, '.checks', self.version, file.kept_checks)
                if file.path and (file.changed or file.kept.keys() != file.stored.keys()):
                    cache.save(file.path, '.functions', self.version, file.kept)

    def replace_enums(self):
        plain = lambda t: substitute(t, self.enums)
        for file in self.files.values():
            for d in file.names.values():
                if d.kind == 'fn':
                    d.types, d.ret = [plain(t) for t in d.types], plain(d.ret)
                    self.sign(d)
                    if d.tree:
                        self.plain_types(d.tree)
                elif d.kind == 'struct':
                    d.at.fields = [(n, plain(t)) for n, t in d.at.fields]
                    self.lay_out(d, d.at.fields)
                elif d.kind == 'global':
                    self.plain_types(d.at)

    # --- variables of the main program that functions use ---
    def main_tree(self):
        """The statements outside of functions as a function."""
        file = self.main
        tokens, indented = file.rest
        if self.top:
            top, self.top = self.top, None
        else:
            parser = FunctionParser(tokens, None, indented)
            parser.own = file.own
            parser.folder = os.path.dirname(file.path) if file.path else None
            top = parser.parse_program()[1]
        if self.calls_main:
            at = top[-1]
            top.append(Node('expr', at, expr=Node('call', at, name='main', args=[])))
        for i, s in enumerate(top):
            if s.kind == 'let' and s.name in self.promoted:
                top[i] = Node('assign', s, target=Node('var', s, name=s.name), value=s.value) if s.value is not None else Node('scope', s, body=[])
        tree = Node('fn', top[0], name='main', params=[], ret='i32', body=top, loose=(), first={}, style=FunctionParser(tokens, None, indented).style)
        if self.enums:
            self.plain_types(tree)
        return tree

    def promote(self, name):
        """A function uses this variable of the main program: make it a global with the type that it has there."""
        check = self.checker(self.main_item)
        self.trial, self.current, self.asking = True, self.main_item, []
        try:
            sym = (check.check_function(self.main_tree(), self.main_tree).__dict__.get('own') or {}).get(name)
        except (Better, Module):
            raise
        except (Share, AilError):
            sym = (check.fn.__dict__.get('own') or {}).get(name)
        finally:
            self.trial = False
        at = self.main_names.pop(name)
        if not sym or sym.type in ('any', 'void') or sym.local or at.kind == 'let' and at.type.__class__ is tuple:
            return
        node = Node('global', at, name=name, type=sym.type, value=None, placed=True, vague=sym.vague)
        if sym.type == 'null':                             # only the functions say what it is
            node.type, node.value = None, Node('var', at, name='null')
        item = Declaration('global', name, f'{self.main.path}:{name}', self.main, node, signature=None)
        self.main.names[name] = self.promoted[name] = item
        self.waiting.append(item)

    def refine(self, better):
        """The first value of a global said little about its type; its uses say more."""
        item = better.key
        if item.__class__ is tuple:
            what, item, name = item
            if what == 'arg':                                 # what was given to that function: a variable of the one that calls it, or again something given
                kind, of, _, key = item.sources[name]
                if kind == 'other':
                    return self.refine(Better(None, of, better.type, better.vague))
                self.guesses.setdefault(of.id, {})[key] = better.type, better.vague
                of.entry = None
                self.done.pop(of.id, None)
            elif what == 'field':
                item.at.fields = [(n, better.type if n == name else t) for n, t in item.at.fields]
                item.at.open[name] = better.vague
                self.lay_out(item, item.at.fields)
                self.settled.discard(item)
            else:
                item.types = [better.type if n == name else t for n, t in zip(item.names, item.types)]
                item.unsure[name], item.given, item.entry = better.vague, {**(item.given or {}), name: better.type}, None
                self.sign(item)
            return
        item.at.type, item.at.vague = better.type, better.vague
        if item.at.__dict__.get('placed'):
            item.at.value = None                                 # the main program gives it its value
        self.settled.discard(item)
        for items in self.late.values():
            if item.at in items:
                items.remove(item.at)
        self.late = {f: items for f, items in self.late.items() if items}


# What --safe allows only on request: --allow files,net,run
ABILITIES = {'files': "reads or changes files", 'net': "uses the network", 'run': "starts other programs", 'windows': "uses Windows directly"}
HARMLESS = {'GetStdHandle', 'SHCreateMemStream', 'WriteFile', 'ReadFile', 'ExitProcess', 'SetConsoleOutputCP', 'VirtualAlloc', 'VirtualFree', 'RtlZeroMemory',
            'GetModuleHandleW', 'GetCurrentThreadStackLimits', 'RtlMoveMemory', 'CloseHandle', 'MultiByteToWideChar', 'WideCharToMultiByte',
            'GetCommandLineW', 'GetTickCount', 'GetTickCount64', 'Sleep', 'GetLastError', 'GetLocalTime', 'GetSystemTimeAsFileTime',
            'FileTimeToSystemTime', 'SystemTimeToFileTime', 'FileTimeToLocalFileTime', 'LocalFree', 'GlobalFree', 'GetCurrentThreadId',
            'ConvertThreadToFiber', 'CreateFiberEx', 'SwitchToFiber', 'DeleteFiber', 'RtlCaptureContext', 'QueryPerformanceCounter', 'QueryPerformanceFrequency', 'AttachConsole', 'CreateActCtxW', 'ActivateActCtx', 'LoadLibraryW', 'GetSystemDirectoryW', 'GetConsoleMode', 'SetConsoleMode',
            'waveOutOpen', 'waveOutPrepareHeader', 'waveOutWrite', 'waveOutReset', 'Shell_NotifyIconW'}     # the last one: an icon beside the clock (std/tray)
HARMLESS_DLLS = {'msvcrt.dll', 'user32.dll', 'gdi32.dll', 'opengl32.dll', 'bcrypt.dll', 'comdlg32.dll', 'dwmapi.dll', 'gdiplus.dll'}
OF_DLL = {'winhttp.dll': 'net', 'ws2_32.dll': 'net', 'httpapi.dll': 'net', 'winsqlite3.dll': 'files', 'shell32.dll': 'run'}
OF_SYMBOL = {'CreateProcessW': 'run', 'GdipCreateBitmapFromFile': 'files', 'GdipLoadImageFromFile': 'files', 'GdipSaveImageToFile': 'files'}


def refused(dll, symbol, allowed):
    """Why a safe program may not call this function, or None. Only std can bring such calls into it."""
    dll = dll.lower()
    if symbol in OF_SYMBOL:
        ability = OF_SYMBOL[symbol]
    elif symbol in HARMLESS or dll in HARMLESS_DLLS:
        return None
    else:
        ability = OF_DLL.get(dll, 'files' if dll == 'kernel32.dll' else 'windows')
    return None if ability in allowed else ('E021', f"{ABILITIES[ability]} ({symbol}), which --safe does not allow", f"if you want that: --safe --allow {ability}")


# What std/fake has for tests in place of the library: fake_NAME there is called instead of NAME of this module ('' is the library).
FAKES = {'': ('read_file', 'write_file', 'time_ms', 'time_us', 'sleep'), 'time': ('now', 'seconds_now'), 'net': ('http',), 'process': ('run',), 'tasks': ('fetch', 'run_beside'),
         'file': ('file_exists', 'is_folder', 'file_size', 'list_files', 'append_file', 'copy_file', 'move_file', 'delete_file', 'make_folder', 'delete_folder')}


def replace_by_fakes(entries, files):
    """If the tests use std/fake, every function calls its files, clock and network, except std/fake itself."""
    place = lambda name: os.path.join(cache.ROOT, 'std', name + '.ail')
    known = {os.path.normcase(f.path): f.path for f in files.values() if f.path}
    fake = known.get(os.path.normcase(place('fake')))
    if not fake:
        return
    new = {}
    for module, names in FAKES.items():
        home = known.get(os.path.normcase(place(module))) if module else 'lib'
        if home:
            new.update({f'{home}:{name}': f'{fake}:fake_{name}' for name in names})
    for id, entry in entries.items():
        if not id.startswith(fake + ':') and any(f[1] == 'fn' and f[2] in new for f in entry[7]):
            entries[id] = (*entry[:7], tuple((at, kind, new.get(target, target) if kind == 'fn' else target, tail) for at, kind, target, tail in entry[7]), *entry[8:])


STEADY = {'GetStdHandle', 'WriteFile', 'ExitProcess', 'SetConsoleOutputCP', 'VirtualAlloc', 'VirtualFree', 'RtlZeroMemory', 'GetModuleHandleW',
          'GetCurrentThreadStackLimits', 'RtlMoveMemory', 'MultiByteToWideChar', 'WideCharToMultiByte'}


def proof(id, entries, storage):
    """A digest of all that the result of a test depends on, or '' if that is more than its code: files, time, chance, other programs."""
    seen, todo, parts = set(), [id, BEGIN], []
    while todo:
        name = todo.pop()
        if name in seen or name not in entries:
            continue
        seen.add(name)
        entry = entries[name]
        parts.append(repr((name, entry[5], sorted((f[0], f[1], repr(f[2]), f[3]) for f in entry[7]))))
        for _, kind, target, _ in entry[7]:
            if kind == 'import':
                if target[1] not in STEADY and target[0] != 'msvcrt.dll':
                    return ''
            elif target in entries:
                todo.append(target)
            elif target in storage:
                parts.append(f'{target} {storage[target]!r}')
    return cache.digest('\n'.join(sorted(parts)).encode('utf-8', 'replace'))


class FirmwareCompiler(Compiler):
    """For programs that start without Windows. Their library is the usual one plus runtime/uefi.ail, with a smaller heap."""
    library = None


def own_machine(source):
    """The library without what the other machine has instead."""
    begin = source.index('# --- what other machines')
    return source[:begin] + source[source.index('# --- system ---'):]


def firmware_prelude(megabytes):
    size = megabytes << 20
    table = size + size // 16
    values = {'SPAN': size, 'STATES': size, 'TABLE': table, 'LISTS': table + 0x10000 * (size // 0x100000000 + 1),
              'LAST': size >> 16}
    values['TODO'] = values['LISTS'] + 0x10000
    values['RESERVED'] = values['TODO'] + size // 2
    source = read_source(PRELUDE)
    for name, value in values.items():
        source = re.sub(rf'^const __{name} = \S+', f'const __{name} = {value}', source, flags=re.M)
    return own_machine(source) + read_source(os.path.join(cache.ROOT, 'runtime', 'uefi.ail')).replace('bytes[__PAGES]', f"bytes[{(values['RESERVED'] >> 16) + 1}]")


def load_firmware_library(megabytes):
    if FirmwareCompiler.library is None or FirmwareCompiler.library.megabytes != megabytes:
        FirmwareCompiler.library = None
        library = FirmwareCompiler()
        library.megabytes = megabytes
        library.add_file(PRELUDE, firmware_prelude(megabytes), prefix='lib')
        library.compile_all()
        if library.errors:
            raise CompileErrors(library.errors)
        FirmwareCompiler.library = library


class LinuxCompiler(Compiler):
    """For programs that run on Linux: the same code, but the library has runtime/linux.ail in place of Windows; see elf64.py."""
    library = None


def linux_library():
    """The usual library, with what runtime/linux.ail does in its own way left out, and the texts and numbers of runtime/uefi.ail."""
    usual, other = read_source(PRELUDE), read_source(os.path.join(cache.ROOT, 'runtime', 'uefi.ail'))
    for name in ('read_file', 'args'):
        usual = re.sub(rf'^fn {name}\(.*?^end\n', '', usual, flags=re.M | re.S)
    usual = re.sub(r'^const on_linux = false\n', '', usual, flags=re.M)
    part = lambda begin, end: other[other.index(begin):other.index(end) if end else None]
    return usual + part('extern __copy_down', 'extern __on_stack') + part('fn __os_MultiByteToWideChar', '# --- time ---') + \
        part('# --- numbers ---', None) + read_source(LINUX)


def load_linux_library(version):
    if LinuxCompiler.library is None:
        library = LinuxCompiler(version)
        library.add_file(LINUX, linux_library(), prefix='lib')
        library.compile_all()
        if library.errors:
            raise CompileErrors(library.errors)
        LinuxCompiler.library = library


class ChipCompiler(Compiler):
    """For programs that run on a RISC-V chip: see chip.py."""
    library = None
    far = False           # more single global variables than fit near GP

    def generator(self, item):
        import chip
        from riscv import ChipCodeGenerator
        own = self.library is not None
        number = [f for f in self.files.values()].index(item.file) + 1 if own else 0
        return ChipCodeGenerator(min(number, 255), self.far, chip.FRAME)

    def compile_all(self):
        import chip
        single = sum(d.kind == 'global' for d in self.waiting)
        self.far = self.library is not None and single * 8 > 3000
        super().compile_all()


def load_chip_library(board):
    if ChipCompiler.library is None or ChipCompiler.library.board is not board:
        import chip
        ChipCompiler.library = None
        library = ChipCompiler()
        library.board = board
        library.add_file(PRELUDE, chip.library(board), prefix='lib')
        library.compile_all()
        if library.errors:
            raise CompileErrors(library.errors)
        ChipCompiler.library = library


class WebCompiler(Compiler):
    """For programs that run in a browser: see wasm.py."""
    library = main_item = own_main = None
    safe_calls = 0

    def generate(self, item, tree, inside=None):
        """Memory is collected between the lines of the function that the program begins in. If that is a main which was written as
        a function, nobody may call it but the main program, in a line of its own: elsewhere addresses can be at hand that nobody sees."""
        from wasm import WebCodeGenerator
        if tree.name == 'main' and (inside or item).ret == 'void':
            tree.ret = 'void'                       # the checker gives every main a result
        generator = WebCodeGenerator(not inside and (item is self.main_item or item is self.own_main), self.own_main)
        code, unwind, fixups = generator.generate(tree)
        if item is self.main_item and not inside:
            self.safe_calls = generator.safe_calls
        return (code, unwind, tuple(fixups)), generator.lines

    def compile_all(self):
        super().compile_all()
        main = self.own_main
        if main and not self.errors:
            calls = sum(kind == 'fn' and target == main.id for f in self.functions
                        for entry in [f.entry, *(e for _, e in f.entry[9])] for _, kind, target, *_ in entry[7])
            if calls > self.safe_calls:
                self.own_main = main.entry = None
                self.compile_function(main)


def load_web_library():
    if WebCompiler.library is None:
        import wasm
        library = WebCompiler()
        library.add_file(PRELUDE, wasm.library(), prefix='lib')
        library.compile_all()
        if library.errors:
            raise CompileErrors(library.errors)
        WebCompiler.library = library


def load_library(version):
    if Compiler.library is None:
        library = Compiler(version)
        library.library = None  # stays so even if another thread finishes loading first
        library.add_file(PRELUDE, read_source(PRELUDE), prefix='lib')
        library.compile_all()
        if library.errors:
            raise CompileErrors(library.errors)
        Compiler.library = library


def without_echoes(errors):
    """Leave out what only follows from another error: a wrong type shows up again at each use."""
    unknown = {e.message.split("'")[1] for e in errors if e.message.startswith("Unknown type '")}
    return [e for e in errors if not (unknown and e.error_id == 'E011' and unknown & set(re.findall(r'\w+', e.message))
                                      or len(errors) > 1 and e.message == "Nothing to run")]


def assigned(node, found):
    """The variables that these statements give a value: name -> the first such statement."""
    if node.__class__ is list:
        for n in node:
            assigned(n, found)
    elif node.__class__ is Node and node.kind not in ('local', 'lambda'):
        targets = [node.target] if node.kind == 'assign' else node.targets if node.kind == 'multi' else ()
        for name in [t.name for t in targets if t.kind == 'var'] + ([node.name] if node.kind == 'let' else []):
            found.setdefault(name, node)
        for value in node.__dict__.values():
            if value.__class__ in (Node, list):
                assigned(value, found)


def drop_loops(node, found):
    """The variables of loops belong to the loops."""
    if node.__class__ is list:
        for n in node:
            drop_loops(n, found)
    elif node.__class__ is Node:
        if node.kind == 'for':
            for name in [node.name, node.second, *node.more]:
                found.pop(name, None)
        for value in node.__dict__.values():
            if value.__class__ in (Node, list):
                drop_loops(value, found)


def compile_program(source, path=None, version=None, functions=None, tests=None, testing=None, firmware=0, safe=None, chip=None, web=False, linux=False):
    """Return (EXE bytes, source files used). Raises CompileErrors listing every problem found.
    `functions`, if given, receives (start, end, name, file or None for the library, [(offset, line)]) for each one.
    `testing` makes an EXE that runs the tests, whose (file, line, name) go to `tests`; without any it is None.
    `firmware` makes a program that UEFI starts without Windows, with so many megabytes for its objects.
    `safe`, a collection of ABILITIES, refuses all others and everything that is not checked.
    `chip`, the name of one of chip.BOARDS, makes a program for that instead of Windows; `web` one for a browser,
    `linux` one for Linux."""
    if web:
        import wasm
        checker.ADDRESS = 4
    if chip:
        import chip as chips
        board = chips.BOARDS[chip]
        checker.ADDRESS = 4
    collecting = gc.isenabled()
    gc.disable()  # trees are short-lived; scanning them costs a third of the time
    try:
        kind = WebCompiler if web else ChipCompiler if chip else FirmwareCompiler if firmware else LinuxCompiler if linux else Compiler
        load_web_library() if web else load_chip_library(board) if chip else load_firmware_library(firmware) if firmware else \
            load_linux_library(version) if linux else load_library(version)
        library = kind.library
        program = kind(None if safe is not None or web else version)
        program.safe = safe
        program.with_lines, program.testing = functions is not None, testing
        file = program.add_file(path and os.path.abspath(path), source)
        main, top = file.names.get('main'), program.top
        program.calls_main = False
        found = {}
        if main and top:
            names_in(top, found, [])
            program.calls_main = 'main' not in found and all(s.kind in ('let', 'assign', 'multi') for s in top)     # variables above main
        if testing:
            main = program.add_runner() if program.tests else None
            if not program.tests and not program.errors:
                return None, [f.path for f in program.files.values() if f.path]
            tests += [(t.file.path, t.at.line, t.name) for t in program.tests]
        elif main and top and not program.calls_main and 'main' not in found:
            program.fail(file, AilError('E015', "Statements outside a function while 'main' exists", top[0].line, top[0].col,
                                        "move them into main, or remove 'fn main'"))
        elif top:
            assigned(top, program.main_names)
            drop_loops(top, program.main_names)
            for name in [n for n in program.main_names if n in file.names]:
                del program.main_names[name]
            main = Declaration('fn', 'main', f'{file.path}:main program' if main else f'{file.path}:main', file, top[0], types=[], ret='i32',
                               make=program.main_tree, kept_head=((), (), '', False), signature='main')
            program.main_item = main
            program.functions.append(main)
            if 'main' not in file.names:
                file.names['main'] = main
        elif not main and not program.errors:
            program.fail(file, AilError('E015', "Nothing to run", 1, 1, "add 'fn main()' or top-level statements"))
        if web and file.names.get('main') is not program.__dict__.get('main_item'):
            program.own_main = file.names['main']
        if main and (main.kind != 'fn' or main.types):
            program.fail(file, AilError('E015', "main must be a function without parameters", main.at.line, main.at.col))
        program.compile_all()
        if program.errors:
            order = {f.path: i for i, f in enumerate(program.files.values())}
            program.errors = without_echoes(program.errors)
            raise CompileErrors(sorted(program.errors, key=lambda e: (order.get(e.file, 0), e.line, e.col)))
        entries = {f.id: f.entry for f in library.functions + program.functions}
        slots = {}
        for f in program.functions:
            entries.update(f.entry[9])                  # functions inside of functions
            slots.update((id, (size, b'', b'')) for id, size in f.entry[10])
        if chip:
            entries.update(chips.helpers())
        elif not web:
            entries['lib:__moved'] = MOVED
        if program.late or testing:
            names = [f'{file.path}:=' for file in program.late]
            entries[BEGIN] = wasm.begin_code(names) if web else chips.begin_code(names) if chip else begin_code(program.late)
        storage = {**{g.id: g.storage for g in library.waiting + program.waiting if g.kind == 'global'}, **slots}
        if testing:
            replace_by_fakes(entries, program.files)
            tests[:] = [(*t, proof(f.id, entries, storage)) for t, f in zip(tests, program.tests)]
        places = {}
        rank = None
        if testing:                             # keep the program's own variables together, for the runner
            own = {g.id for g in program.waiting}
            rank = lambda n: {'test:begin': 1, 'test:finish': 4}.get(n) or (
                (2 if n in own else 0) if any(storage[n][1] + storage[n][2]) else 3 if n in own else 5)
        if web:
            here = wasm.known()
            program.refuse_calls(entries, main, lambda dll, symbol: None if symbol in here or f'lib:__os_{symbol}' in entries else (
                'E020', f"needs {symbol} of {dll}, but there is no Windows in a browser",
                "std/window, std/net, std/db and other modules made for Windows cannot be used there; std/3d, std/film and what belongs to them can"))
            spans = [] if functions is not None else None
            if main is not program.main_item:
                entries['main'] = wasm.start_code(main.id, main.ret)
            data = wasm.link(entries, storage, main.id if main is program.main_item else 'main', BEGIN if program.late else None, spans)
            if functions is not None:
                items = {}
                for item in library.functions + program.functions:
                    file = item.file.path if item.file is not library.main else None
                    items[item.id] = item.name, file, item.__dict__.get('lines') or []
                    for id, entry in item.entry[9]:
                        items[id] = entry[0], file, item.lines_inside[id]
                for start, end, name, moved in spans:
                    name, file, lines = items.get(name, (name, None, []))
                    functions.append((start, end, name, file, wasm.moved_lines(lines, moved)))
            return data, [path for f in program.files.values() if f.path for path in [f.path] + f.embedded]
        if chip:
            program.refuse_calls(entries, main, lambda dll, symbol: None if dll == 'chip' or f'lib:__os_{symbol}' in entries else (
                'E020', f"needs {symbol} of {dll}, but there is no Windows on a chip",
                "std/window, std/3d, std/net, files and other things of Windows cannot be used there"))
            names = [''] + [os.path.basename(f.path or 'program.ail') for f in program.files.values()]
            try:
                exe, program.free = chips.link(entries, storage, main.id, board, BEGIN if program.late else None, names, functions)
            except AilError as e:
                e.file = file.path
                raise CompileErrors([e])
            return exe, [path for f in program.files.values() if f.path for path in [f.path] + f.embedded]
        if firmware:
            program.refuse_calls(entries, main, lambda dll, symbol: None if f'lib:__os_{symbol}' in entries else (
                'E020', f"needs {symbol} of {dll}, but there is no Windows here",
                "std/window, std/3d, std/net and other modules made for Windows cannot be used with --os; see std/os"))
        if linux:
            from elf64 import library_of
            program.refuse_calls(entries, main, lambda dll, symbol: None if library_of(dll) or f'lib:__os_{symbol}' in entries else (
                'E020', f"needs {symbol} of {dll}, but there is no Windows on Linux",
                "std/window, std/3d, std/sound and what belongs to them cannot be used there; files, std/net, std/server, std/process, std/sql can"))
        elif not firmware:
            program.refuse_calls(entries, main, lambda dll, symbol: '.so' in dll and (
                'E020', f"needs {dll}, a library of Linux", "build it with --linux, or ask first: if on_linux"))
        if safe is not None:
            program.refuse_calls(entries, main, lambda dll, symbol: refused(dll, symbol, safe))
        begin = BEGIN if program.late and not testing else None
        if linux:
            import elf64
            exe = elf64.link(entries, storage, main.id, places, rank, begin)
        else:
            exe = link(entries, storage, main.id, places, rank, bool(firmware), begin)
        if functions is not None:
            for item in library.functions + program.functions:
                file = item.file.path if item.file is not library.main else None
                inside = [(id, entry, item.lines_inside[id]) for id, entry in item.entry[9]] if item.entry[9] else []
                for id, entry, lines in [(item.id, item.entry, item.__dict__.get('lines') or []), *inside]:
                    if id in places:
                        functions.append((places[id], places[id] + len(entry[5]), entry[0], file, lines))
        return exe, [path for f in program.files.values() if f.path for path in [f.path] + f.embedded]
    except RecursionError:
        raise CompileErrors([AilError('E014', "Expression is nested too deeply", 1, 1, "split it into several statements")])
    finally:
        checker.ADDRESS = 8
        if collecting:
            gc.enable()


def compile_source(source, path=None):
    """Compile text without touching the disk cache."""
    return compile_program(source, path)[0]


def code_map(path, data, testing=None, firmware=0, safe=None, linux=False):
    """The functions of the EXE `data`, built from `path`, by address. Empty if the source has changed since."""
    functions = []
    try:
        same = compile_program(read_source(path), path, None, functions, [], testing, firmware, safe, linux=linux)[0] == data
        return sorted(functions, key=lambda f: f[0]) if same else []
    except CompileErrors:
        return []


def web_lines(path, places):
    """The functions and lines of these bytes of the program for browsers: (name, file or None for the library, line) of each."""
    spans = []
    compile_program(read_source(path), path, web=True, functions=spans)
    return [(name, file, max((x for x in lines if start + x[0] <= at), default=(0, None))[1])
            for at in places for start, end, name, file, lines in spans if start <= at < end]


def linux_lines(path, places, safe=None):
    """The lines of an error that a program for Linux told, as 'a.ail:3 in f: x = y[i]'."""
    return linux_lines_of(read_source(path), places, path, safe)


def linux_lines_of(source, places, path=os.path.join(cache.ROOT, 'x.ail'), safe=None):
    from crash_linux import Stop, describe
    functions = []
    data = compile_program(source, path, functions=functions, safe=safe, linux=True)[0]
    places = [p for p in places if 5 < p < len(data)]
    return describe(1, Stop('', places, data), 0, path, lambda: sorted(functions, key=lambda f: f[0]))[1]


def compile_path(path, firmware=0, safe=None, chip=None, web=False, linux=False):
    """Compile a file, reusing everything that has not changed."""
    version, suffix = cache.compiler_version(), cache.build_suffix(firmware, safe, 'web' if web else 'linux' if linux else chip)
    data = cache.finished_build(path, version, suffix)
    if data is None:
        data, files = compile_program(read_source(path), path, None if firmware or chip or web else version, firmware=firmware, safe=safe,
                                       chip=chip, web=web, linux=linux)
        cache.save(path, suffix, version, (stamps(files), data))
    return data


def compile_tests(path, testing):
    """Return (an EXE that runs the tests of `path`, or None without any; their (file, line, name))."""
    version, linux = cache.compiler_version(), os.name != 'nt'
    build = cache.finished_build(path, version, '.' + testing)
    if build is None:
        tests = []
        data, files = compile_program(read_source(path), path, version, None, tests, testing, linux=linux)
        build = data, tests
        cache.save(path, '.' + testing, version, (stamps(files), build))
    return build


def stamps(files):
    found = []
    for name in files:
        with open(name, 'rb') as f:
            found.append((name, cache.digest(f.read())))
    return found


def read_source(path):
    try:
        with open(path, encoding='utf-8-sig') as f:
            return f.read()
    except OSError as e:
        raise CompileErrors([AilError('E017', f"Cannot read {path}: {e.strerror}")])
    except UnicodeDecodeError:
        raise CompileErrors([AilError('E017', f"{path} is not UTF-8", hint="save the file as UTF-8")])


def error_dict(e, path):
    return {'error_id': e.error_id, 'file': e.file or path, 'line': e.line, 'column': e.col, 'message': e.message, 'hint': e.hint}


def compile_file(input_path, output_path, json_errors=False):
    try:
        data = compile_path(input_path)
        with open(output_path, 'wb') as f:
            f.write(data)
    except CompileErrors as errors:
        for e in errors.errors:
            if json_errors:
                import json
                print(json.dumps(error_dict(e, input_path)))
            else:
                print(f"Error: {e}", file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Error: cannot write {output_path}: {e.strerror}", file=sys.stderr)
        return 1
    print(f"Compiled: {input_path} -> {output_path}")
    return 0


def main():
    import argparse
    for stream in (sys.stdout, sys.stderr):  # never crash on a character the console lacks
        stream.reconfigure(errors='backslashreplace')
    parser = argparse.ArgumentParser(description='AIL compiler')
    parser.add_argument('input', help='AIL source file')
    parser.add_argument('-o', '--output', required=True, help='EXE file to write')
    parser.add_argument('--json-errors', action='store_true', help='print one JSON object per error')
    args = parser.parse_args()
    sys.exit(compile_file(args.input, args.output, args.json_errors))


if __name__ == '__main__':
    main()
