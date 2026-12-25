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
from checker import Checker, CompileErrors, Symbol, show, size_of, substitute, type_args
from function_codegen import MOVED, FunctionCodeGenerator
from function_parser import AilError, FunctionParser, Node, tokenize
from pe64_compact import link

PRELUDE = os.path.join(cache.ROOT, 'runtime', 'prelude.ail')
# A function or test that can be compiled alone: one line, or an indented body closed by `end` in the first column.
CHUNK = re.compile(r'''^fn[ \t][^\n=\#]*(?:=|\)[^\n()=:\#]*:)[ \t]*[^\s\#=][^\n]*(?:(?:(?<=[,(\[+*/%=&|-])|(?<=[ \t]or)|(?<=[ \t]and))\n[^\n]*|\n[ \t]*[\])][^\n]*)*$
                     |^fn[ \t][^\n]*\n(?:(?:[ \t\#][^\n]*)?\n)*end[ \t]*(?:\#[^\n]*)?$
                     |^test[ \t]+(?!"[^"\n]*"[ \t]*(?:\#|$))(?!-=)["\w(-][^\n]*$(?!\n[ \t]+[^\s\#])
                     |^test(?:[ \t]+"(?:[^"\\\n]|\\.)*")?[ \t]*(?:\#[^\n]*)?\n(?:(?:[ \t\#][^\n]*)?\n)*end[ \t]*(?:\#[^\n]*)?$''', re.M | re.X)

EMBED = re.compile(r'\bembed\("([^"\\\n]+)"\)')
BEGIN = '='     # the id of the function that gives such globals their values, those of used files first


def begin_code(files):
    """Its code: one call for each file."""
    calls = b''.join(b'\xE8\0\0\0\0' for _ in files)
    return ('', (), '', (), False, b'\x48\x83\xEC\x28' + calls + b'\x48\x83\xC4\x28\xC3', b'\x01\x04\x01\x00\x04\x42\x00\x00',
            tuple((5 + 5 * i, 'fn', f'{file.path}:=', 0) for i, file in enumerate(files)))


# The program that runs tests, from the one whose number it is given. Global variables start afresh for each.
RUNNER = """extern copy "kernel32.dll" "RtlMoveMemory" (ptr, ptr, i64)
global begin = 0
global finish = 0
fn main()
  let tests (fn())[] = [%s]
  size = address(addr(finish)) - address(addr(begin))
  saved = alloc(int(size))
  copy(saved, addr(begin), size)
  for i in int(args()[1])..len(tests)
    copy(addr(begin), saved, size)
    begin_globals()
    write("\\x01", i, "\\x02")
    f = tests[i]
    f()
  end
  write("\\x01\\x02")
end
"""


class Declaration:
    """A top-level name. `signature` is all that other functions depend on."""
    generics = ()   # type parameters with their defaults: (('T', 'i32'),)
    generic = None  # for a generic function or struct with chosen types: its general declaration
    is_test = False
    def __init__(self, kind, name, id, file, at, **attrs):
        self.kind, self.name, self.id, self.file, self.at = kind, name, id, file, at
        self.__dict__.update(attrs)


STD = os.path.normcase(os.path.join(cache.ROOT, 'std', ''))


class SourceFile:
    def __init__(self, path, stored):
        self.path = path
        self.trusted = bool(path) and os.path.normcase(path).startswith(STD)
        self.stored = stored or {}  # cached functions of the previous build
        self.kept = {}              # those of this build
        self.checks, self.kept_checks = {}, {}  # the same for tests, and for generic functions that only tests use
        self.tested = False
        self.changed = False
        self.names = {}             # what this file defines
        self.uses = []              # files it names with `use`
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
        self.current = None     # the function being compiled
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
        found, rest = [], []  # `rest`: text outside separately compiled functions, line numbers preserved
        last = line = 0
        for m in CHUNK.finditer(source):
            text = m.group()
            line += source.count('\n', last, m.start())
            rest += [source[last:m.start()], '\n' * text.count('\n')]
            at = AilError('', '', line + 1, 1)
            if text[0] == 't':
                if file.tested:
                    key = cache.digest(f'test {path}\n{text}{self.embeds(file, text)}'.encode())
                    self.add_test(file, at, file.checks.get(key), key, text)
                line += text.count('\n')
                last = m.end()
                continue
            key = cache.digest(f'{prefix}{path}\n{text}{self.embeds(file, text)}'.encode())
            entry, tree = file.stored.get(key), None
            if not entry:
                tree = self.parse_chunk(file, text, line + 1)
            if entry and len(entry) == 4:  # a generic function has no code of its own
                found.append(Node('fn', at, name=entry[0], types=entry[1], ret=entry[2], generics=entry[3], entry=None, key=key,
                                  text=text, tree=None))
            elif entry:
                found.append(Node('fn', at, name=entry[0], types=entry[1], ret=entry[2], entry=entry, key=key, text=text, tree=None))
            elif tree:
                found.append(self.function_node(tree, key, text))
            line += text.count('\n')
            last = m.end()
        rest.append(source[last:])
        top = []
        try:
            parser = FunctionParser(tokenize(''.join(rest)))
            parser.folder = os.path.dirname(path) if path else None
            declarations, top = parser.parse_program()
            for d in declarations:
                if d.kind == 'use':
                    self.use(file, d)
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
        return Node('fn', tree, name=tree.name, types=[p[1] for p in tree.params], ret=tree.ret,
                    entry=None, key=key, text=text, tree=tree, generics=tree.__dict__.get('generics', ()))

    def add_test(self, file, at, entry=None, key=None, text=None, tree=None):
        tree = tree or not entry and self.parse_chunk(file, text, at.line)
        if entry or tree:
            id = f'{file.path}:test {at.line}'
            item = Declaration('fn', entry[0] if entry else tree.name, id, file, at, types=[], ret='void', entry=entry, key=key, text=text,
                               tree=tree, is_test=True, signature=f"fn {id}()void")
            self.functions.append(item)
            self.tests.append(item)

    def add_runner(self):
        """The program that runs all tests; return its main function."""
        order = {file: i for i, file in enumerate(self.files.values())}
        self.tests.sort(key=lambda t: (order[t.file], t.at.line))
        names = [f't{i}' for i in range(len(self.tests))]
        file = self.add_file('', RUNNER % ', '.join(names), prefix='test')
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
            parser = FunctionParser(tokenize(text, line))
            parser.folder = os.path.dirname(file.path) if file.path else None
            return parser.parse_test().tree if text[0] == 't' else parser.parse_function()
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
            item.types, item.ret, item.entry, item.key, item.text, item.tree = d.types, d.ret, d.entry, d.key, d.text, d.tree
            item.generics = d.__dict__.get('generics', ())
            item.signature = f"fn {id}({','.join(item.types)}){item.ret}{item.generics or ''}"
            if not item.generics:
                self.functions.append(item)
            elif d.key:
                file.kept[d.key] = item.name, item.types, item.ret, item.generics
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

    def instance(self, d, name, find):
        """The generic function or struct `d` with the types in `name`, such as 'Map<str,i32>'."""
        args = type_args(name)[1]
        if len(args) != len(d.generics):
            return None
        private = {w: find(w) for w in re.findall(r'\b_\w*', ','.join(args))}  # other files may have the same private names
        id = f"{d.id}{name[name.index('<'):]}{''.join(p.id for p in private.values() if p)}"
        item = self.instances.get(id)
        if item:
            return item
        binding = dict(zip((g for g, _ in d.generics), args))
        item = self.instances[id] = Declaration(d.kind, name, id, d.file, d.at, generic=d, binding=binding, private=private, user=self.current)
        if d.kind == 'struct':
            self.lay_out(item, [(n, substitute(t, binding)) for n, t in d.at.fields])
            return item
        item.types, item.ret = [substitute(t, binding) for t in d.types], substitute(d.ret, binding)
        item.signature = f"fn {id}({','.join(item.types)}){item.ret}"
        item.key = d.key and cache.digest(f"{d.key}{id}".encode())
        item.entry, item.tree = self.main.stored.get(item.key) or self.main.checks.get(item.key), None
        self.functions.append(item)
        return item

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
        file.finder = self.make_finder(lambda name: names.get(name) or (library.get(name) if name[:2] != '__' else None),
                                       lambda: [*names, *library])
        return file.finder

    def make_finder(self, plain, names):
        def find(name):
            if name[-1:] != '>':
                return plain(name)
            d = find(name[:name.index('<')])
            return self.instance(d, name, find) if d and d.generics else None
        find.names = names
        return find

    def item_finder(self, item):
        """What function `item` sees. A generic one also knows the types chosen for it, wherever they are defined."""
        find = self.finder(item.file)
        if not item.generic:
            return find
        return self.make_finder(lambda name: item.private.get(name) or find(name) or self.structs.get(name), find.names)

    def library_names(self):
        return next(iter((self.library or self).files.values())).names

    def settle(self, item):
        """Check a struct, or give a constant or global its value and signature."""
        check = Checker(self.finder(item.file), self.library_names())
        d = item.at
        if item.kind == 'struct':
            seen = set()
            for name, type_ in d.fields:
                check.check_type(substitute(type_, dict(d.generics)), d)
                if name in seen or type_ == 'void':
                    raise AilError('E009', f"Field '{name}' of {d.name} is {'repeated' if name in seen else 'void'}", d.line, d.col)
                seen.add(name)
        elif item.kind == 'const':
            value = item.value = check.check_const(d)
            item.signature = f"const {value.type} {value.value!r}"
        else:
            type_, array, values = check.check_global(d)
            if values is None:
                if self.testing or not d.__dict__.get('placed'):
                    self.late.setdefault(item.file, []).append(d)
                values = ()
            item.sym = Symbol(d.name, type_, array, item.id)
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
    def compile_function(self, item):
        """Fill item.entry: (name, types, ret, dependencies, non-ASCII text?, code, unwind data, fixups)."""
        find, self.current = self.item_finder(item), item
        if item.entry:
            for name, signature in item.entry[3]:
                d = find(name)
                if (d and d.signature) != signature:
                    item.entry = None
                    if not item.generic:
                        item.tree = self.parse_chunk(item.file, item.text, item.at.line)
                    break
            else:
                return
        if item.generic:
            d = item.generic
            tokens = d.tree.__dict__.get('tokens') if d.tree else tokenize(d.text, d.at.line)
            if d.tree and d.tree.body is None:
                return
            parser = FunctionParser(tokens, item.binding)
            parser.folder = os.path.dirname(item.file.path) if item.file.path else None
            item.tree = parser.parse_function()
        if item.tree is None or item.tree.body is None:
            return
        check = Checker(find, self.library_names(), self.library is None, item.file.trusted, self.safe is not None)
        check.check_function(item.tree)
        if check.errors:
            for e in check.errors:
                if item.generic:
                    types = ', '.join(f'{g} = {show(t)[:60]}' for g, t in item.binding.items())
                    e = AilError(e.error_id, f"{e.message} (with {types} for '{item.user.name[:60]}')", e.line, e.col, e.hint)
                self.fail(item.file, e)
            return
        generator = self.generator(item)
        code, unwind, fixups = generator.generate(item.tree)
        item.lines = generator.lines
        item.entry = (item.name, item.types, item.ret, tuple(check.deps.items()), check.non_ascii,
                      code, unwind, tuple(fixups))
        item.tree = None
        (self.main if item.generic else item.file).changed = True

    def generator(self, item):
        return FunctionCodeGenerator(self.with_lines, isinstance(self, FirmwareCompiler) and self.library is not None)

    def compile_all(self):
        for item in self.waiting:
            try:
                self.settle(item)
            except AilError as e:
                self.fail(item.file, e)
                self.incomplete = True
        if self.incomplete:
            return
        for file, globals_ in self.late.items():
            body = [Node('assign', g, target=Node('var', g, name=g.name), value=g.value) for g in globals_]
            self.functions.append(Declaration('fn', 'global values', f'{file.path}:=', file, globals_[0], types=[], ret='void', entry=None, key=None,
                                              tree=Node('fn', globals_[0], name='global values', params=[], ret='void', body=body)))
        for item in self.functions:
            try:
                self.compile_function(item)
            except AilError as e:
                self.fail(item.file, e)
            if item.key and item.entry:
                file = self.main if item.generic else item.file
                for_tests = item.is_test or self.testing and item.generic and item.key not in file.stored
                (file.kept_checks if for_tests else file.kept)[item.key] = item.entry
        if self.version:
            if self.testing:                    # generic functions that the main program needs
                self.main.kept.update((k, e) for k, e in self.main.stored.items() if e[0][-1] == '>' and k not in self.main.kept)
            for file in self.files.values():
                if file.path and file.tested and (file.changed or file.kept_checks.keys() != file.checks.keys()):
                    cache.save(file.path, '.checks', self.version, file.kept_checks)
                if file.path and (file.changed or file.kept.keys() != file.stored.keys()):
                    cache.save(file.path, '.functions', self.version, file.kept)


# What --safe allows only on request: --allow files,net,run
ABILITIES = {'files': "reads or changes files", 'net': "uses the network", 'run': "starts other programs", 'windows': "uses Windows directly"}
HARMLESS = {'GetStdHandle', 'SHCreateMemStream', 'WriteFile', 'ReadFile', 'ExitProcess', 'SetConsoleOutputCP', 'VirtualAlloc', 'VirtualFree', 'RtlZeroMemory',
            'GetModuleHandleW', 'GetCurrentThreadStackLimits', 'RtlMoveMemory', 'CloseHandle', 'MultiByteToWideChar', 'WideCharToMultiByte',
            'GetCommandLineW', 'GetTickCount', 'GetTickCount64', 'Sleep', 'GetLastError', 'GetLocalTime', 'GetSystemTimeAsFileTime',
            'FileTimeToSystemTime', 'SystemTimeToFileTime', 'FileTimeToLocalFileTime', 'LocalFree', 'GlobalFree', 'GetCurrentThreadId',
            'QueryPerformanceCounter', 'QueryPerformanceFrequency', 'AttachConsole', 'CreateActCtxW', 'ActivateActCtx', 'LoadLibraryW', 'GetSystemDirectoryW', 'GetConsoleMode', 'SetConsoleMode',
            'waveOutOpen', 'waveOutPrepareHeader', 'waveOutWrite', 'waveOutReset'}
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
    library = None

    def generator(self, item):
        from wasm import WebCodeGenerator
        return WebCodeGenerator()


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


def name_main_variables(errors, top, tree, path):
    """Functions used variables of the main program: say the line that shares each. Returns the errors that are left."""
    assigned = {s.target.name for s in top if s.kind == 'assign' and s.target.kind == 'var'}
    types = tree.__dict__.get('own') or {}
    shared = set()
    for e in errors:
        name = e.message.split("'")[1] if e.message.startswith("Unknown variable '") else None
        if name in assigned and e.file == path:
            shared.add(name)
            kind = show(types[name]) if types.get(name) else 'TYPE'
            e.hint = f"it belongs to the main program; add the line 'global {name} {kind}' above the functions, then they see it"
    return [e for e in errors if not (e.error_id == 'E019' and e.file == path and e.message.split("'")[1] in shared)]


def compile_program(source, path=None, version=None, functions=None, tests=None, testing=None, firmware=0, safe=None, chip=None, web=False):
    """Return (EXE bytes, source files used). Raises CompileErrors listing every problem found.
    `functions`, if given, receives (start, end, name, file or None for the library, [(offset, line)]) for each one.
    `testing` makes an EXE that runs the tests, whose (file, line, name) go to `tests`; without any it is None.
    `firmware` makes a program that UEFI starts without Windows, with so many megabytes for its objects.
    `safe`, a collection of ABILITIES, refuses all others and everything that is not checked.
    `chip`, the name of one of chip.BOARDS, makes a program for that instead of Windows; `web` one for a browser."""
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
        kind = WebCompiler if web else ChipCompiler if chip else FirmwareCompiler if firmware else Compiler
        load_web_library() if web else load_chip_library(board) if chip else load_firmware_library(firmware) if firmware else load_library(version)
        library = kind.library
        program = kind(None if safe is not None or web else version)
        program.safe = safe
        program.with_lines, program.testing = functions is not None, testing
        file = program.add_file(path and os.path.abspath(path), source)
        main, top = file.names.get('main'), program.top
        tree = None
        if testing:
            main = program.add_runner() if program.tests else None
            if not program.tests and not program.errors:
                return None, [f.path for f in program.files.values() if f.path]
            tests += [(t.file.path, t.at.line, t.name) for t in program.tests]
        elif main and top:
            program.fail(file, AilError('E015', "Statements outside a function while 'main' exists", top[0].line, top[0].col,
                                        "move them into main, or remove 'fn main'"))
        elif top:
            tree = Node('fn', top[0], name='main', params=[], ret='i32', body=top)
            program.declare(file, program.function_node(tree))
            main = file.names['main']
        elif not main and not program.errors:
            program.fail(file, AilError('E015', "Nothing to run", 1, 1, "add 'fn main()' or top-level statements"))
        if main and (main.kind != 'fn' or main.types):
            program.fail(file, AilError('E015', "main must be a function without parameters", main.at.line, main.at.col))
        program.compile_all()
        if program.errors:
            order = {f.path: i for i, f in enumerate(program.files.values())}
            program.errors = without_echoes(program.errors)
            if top and tree:
                program.errors = name_main_variables(program.errors, top, tree, file.path)
            raise CompileErrors(sorted(program.errors, key=lambda e: (order.get(e.file, 0), e.line, e.col)))
        entries = {f.id: f.entry for f in library.functions + program.functions}
        if chip:
            entries.update(chips.helpers())
        elif not web:
            entries['lib:__moved'] = MOVED
        if program.late or testing:
            names = [f'{file.path}:=' for file in program.late]
            entries[BEGIN] = wasm.begin_code(names) if web else chips.begin_code(names) if chip else begin_code(program.late)
        storage = {g.id: g.storage for g in library.waiting + program.waiting if g.kind == 'global'}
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
            data = wasm.link(entries, storage, main.id, BEGIN if program.late else None, spans)
            if functions is not None:
                items = {item.id: item for item in library.functions + program.functions}
                for start, end, name, moved in spans:
                    item = items.get(name)
                    file = item.file.path if item and item.file is not library.main else None
                    lines = item.__dict__.get('lines') or [] if item else []
                    functions.append((start, end, item.name if item else name, file, wasm.moved_lines(lines, moved)))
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
        if safe is not None:
            program.refuse_calls(entries, main, lambda dll, symbol: refused(dll, symbol, safe))
        exe = link(entries, storage, main.id, places, rank, bool(firmware), BEGIN if program.late and not testing else None)
        if functions is not None:
            for item in library.functions + program.functions:
                if item.id in places:
                    file = item.file.path if item.file is not library.main else None
                    functions.append((places[item.id], places[item.id] + len(item.entry[5]), item.name, file, item.__dict__.get('lines') or []))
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


def code_map(path, data, testing=None, firmware=0, safe=None):
    """The functions of the EXE `data`, built from `path`, by address. Empty if the source has changed since."""
    functions = []
    try:
        same = compile_program(read_source(path), path, None, functions, [], testing, firmware, safe)[0] == data
        return sorted(functions, key=lambda f: f[0]) if same else []
    except CompileErrors:
        return []


def web_lines(path, places):
    """The functions and lines of these bytes of the program for browsers: (name, file or None for the library, line) of each."""
    spans = []
    compile_program(read_source(path), path, web=True, functions=spans)
    return [(name, file, max((x for x in lines if start + x[0] <= at), default=(0, None))[1])
            for at in places for start, end, name, file, lines in spans if start <= at < end]


def compile_path(path, firmware=0, safe=None, chip=None, web=False):
    """Compile a file, reusing everything that has not changed."""
    version, suffix = cache.compiler_version(), cache.build_suffix(firmware, safe, 'web' if web else chip)
    data = cache.finished_build(path, version, suffix)
    if data is None:
        data, files = compile_program(read_source(path), path, None if firmware or chip or web else version, firmware=firmware, safe=safe,
                                       chip=chip, web=web)
        cache.save(path, suffix, version, (stamps(files), data))
    return data


def compile_tests(path, testing):
    """Return (an EXE that runs the tests of `path`, or None without any; their (file, line, name))."""
    version = cache.compiler_version()
    build = cache.finished_build(path, version, '.' + testing)
    if build is None:
        tests = []
        data, files = compile_program(read_source(path), path, version, None, tests, testing)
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
