"""AIL parser: source text -> syntax tree.

Accepts the current syntax (`x = a + b`, `f(a, b)`) and the older prefix
syntax (`set x (add a b)`, `(call f a b)`); both build the same tree.
"""
import copy
import os
import re

import habits


class AilError(Exception):
    """One diagnostic. `hint` says how to fix it."""
    def __init__(self, error_id, message, line=0, col=0, hint=''):
        self.error_id, self.message, self.line, self.col, self.hint = error_id, message, line, col, hint
        self.file = None  # set when the error is in a known file
        super().__init__(f"[{error_id}] Line {line}:{col}: {message}" + (f" (hint: {hint})" if hint else ''))


class Node:
    """Syntax tree node; `kind` names it, other attributes depend on the kind."""
    def __init__(self, kind, at, **attrs):
        attrs['kind'], attrs['line'], attrs['col'] = kind, at.line, at.col
        self.__dict__ = attrs

    def __repr__(self):
        return f"Node({self.__dict__})"


class Token:
    __slots__ = ('type', 'value', 'line', 'col', 'end', 'nl')

    def __init__(self, type, value, line, col, end, nl):
        self.type, self.value, self.line, self.col, self.end, self.nl = type, value, line, col, end, nl


KEYWORDS = {'fn', 'extern', 'const', 'let', 'set', 'if', 'elif', 'else', 'while', 'for', 'in',
            'break', 'continue', 'ret', 'return', 'end', 'true', 'false', 'and', 'or', 'not',
            'new', 'struct', 'global', 'use'}
WORDS = {**{word: word for word in KEYWORDS}, 'elsif': 'elif', 'elseif': 'elif'}
TYPE_ALIASES = {'int': 'i32', 'float': 'f64', 'string': 'str', 'bytes': 'ptr', 'integer': 'i32', 'double': 'f64', 'long': 'i64', 'boolean': 'bool',
                'String': 'str'}
ESCAPES = {'n': '\n', 'r': '\r', 't': '\t', '0': '\0', '\\': '\\', '"': '"', "'": "'"}
TOKEN_RE = re.compile(r'''(?P<note>^[ \t]*//[^\n]*)|[ \t\r]*(?:
    (?P<name>[^\W\d]\w*)
  | (?P<nl>\n)
  | (?P<float>\d[\d_]*(?:\.\d+(?:[eE][-+]?\d+)?|[eE][-+]?\d+)|(?<![\w)\]\"'.])\.\d+(?:[eE][-+]?\d+)?)
  | (?P<num>0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*)
  | (?P<op>->|=>|\.\.|//|/\*|\*\*|<<|>>|<=|>=|<>|[=!]==|==|!=|:=|&&|\|\||[-+*/%&|^]=|[-+*/%&|^~!<>=()\[\],:{};.])
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<char>'(?:\\x[0-9a-fA-F]{2}|\\.|[^'\\\n])')
  | (?P<comment>\#[^\n]*)
  | (?P<bad>[^ \t\r\n])
)''', re.X | re.M)
OP_ALIASES = {'&&': 'and', '||': 'or', '!': 'not', ':=': '=', '===': '==', '!==': '!=', '<>': '!='}
OP_HINTS = {'//': "use / for integer division and # for comments", '{': "blocks have no braces; close them with 'end'",
            '}': "close blocks with 'end'", ';': "put each statement on its own line",
            '**': "pow(a, b) gives a power", '/*': "a comment starts with # and ends with the line",
            '=>': "write a function outside, fn twice(x) = x * 2, and pass its name: twice"}
TEXT_RE = re.compile(r'[^{}]+|\{\{|\}\}')
LOOP_HINT = "write for i in 0..n, or for i in range(a, b, step)"
FUNCTION_HINT = "write a function outside, fn twice(x) = x * 2, and pass its name: twice"
BAD_HINTS = {'?': "write a if condition else b", "'": """text has double quotes: "abc"; 'a' is the number of one byte""",
             '`': 'text has double quotes; f"text {x}" puts values into it', '$': 'write f"text {x}"', '@': "leave it out"}


def utf8(text):
    """The bytes of a text; \\x80 .. \\xFF in it are single bytes, as in C, not letters."""
    return text.encode('utf-8', 'surrogateescape')


def unescape(body, line, col):
    def sub(m):
        c = m.group(1)
        if c[0] == 'x' and len(c) == 3:
            value = int(c[1:], 16)
            return chr(value if value < 128 else 0xDC00 + value)
        if c in ESCAPES:
            return ESCAPES[c]
        raise AilError('E001', f"Unknown escape \\{c}", line, col, r'use \n \r \t \0 \\ \" or \xHH')
    return re.sub(r'\\(x[0-9a-fA-F]{2}|.)', sub, body)


def tokenize(source, line=1):
    """Return the tokens of `source`, whose first line is number `line`."""
    tokens, start, nl = [], 0, True
    append = tokens.append
    for m in TOKEN_RE.finditer(source):
        kind = m.lastgroup
        if kind == 'nl':
            line, start, nl = line + 1, m.end(), True
            continue
        if kind is None or kind in ('comment', 'note'):
            continue
        text, end = m.group(kind), m.end() - start + 1
        if kind == 'name':
            append(Token(WORDS.get(text, 'name'), text, line, end - len(text), end, nl))
        elif kind == 'op':
            if text in OP_HINTS:
                rest = re.compile(r'[^\n#]*').match(source, m.end()).group().strip()
                if text == ';' and not rest:  # at the end of a line it does no harm
                    continue
                hint = OP_HINTS[text]
                if text == ';' and any(t.type == 'for' and t.line == line for t in tokens):
                    hint = LOOP_HINT
                if text == '{' and tokens and re.match(r'\w+\s*:', rest) and tokens[-1].type == 'name':
                    hint = f"write {tokens[-1].value}(1, 2): the fields in their order"
                elif text == '{' and tokens and tokens[-1].type in ('=', '(', ',', '[', 'ret', 'return'):
                    hint = 'there are no {} values: use "std/map", then m = new_map<str, i32>() and map_set(m, "a", 1)'
                raise AilError('E001', f"Unexpected '{text}'", line, end - len(text), hint)
            text = OP_ALIASES.get(text, text)
            append(Token(text, text, line, end - (m.end() - m.start(kind)), end, nl))
        else:
            append(literal(kind, text, line, end - len(text), end, nl))
        nl = False
    append(Token('eof', 'end of file', line, len(source) - start + 1, 0, True))
    return tokens


class Bits(int):
    """0xFFFFFFFF and the like: -1 as an i32, but 4294967295 where an i64 or f64 is wanted, so that `long & 0xFFFFFFFF` cuts."""
    __slots__ = ()


def literal(kind, text, line, col, end, nl):
    if kind == 'num':
        digits = text.replace('_', '')
        if digits[:2].lower() in ('0x', '0b'):  # bit patterns: 0xFFFFFFFF is -1 as an i32
            value = int(digits, 0)
            if value >> 64 == 0:
                bits = 64 if value >> 32 else 32
                value -= (value >> bits - 1) << bits
                if bits == 32 and value < 0:
                    value = Bits(value)
        else:
            value = int(digits)
        if value > 0x8000000000000000:
            raise AilError('E004', f"Number {text} does not fit in 64 bits", line, col, "write it with .0 for f64")
    elif kind == 'float':
        kind, value = 'num', float(text.replace('_', ''))
    elif kind == 'str':
        value = unescape(text[1:-1], line, col)
    elif kind == 'char':
        kind, value = 'num', ord(unescape(text[1:-1], line, col))
        if 0xDC80 <= value < 0xDD00:
            value -= 0xDC00
        if value > 255:
            raise AilError('E004', f"Character {text} is not one byte", line, col, "use a string for non-ASCII text")
    elif text == '"':
        raise AilError('E001', "Unterminated string", line, col, 'close it with " on the same line')
    else:
        raise AilError('E001', f"Unexpected character {text!r}", line, col, BAD_HINTS.get(text, ''))
    return Token(kind, value, line, col, end, nl)


PREFIX_BINARY = {'add': '+', 'sub': '-', 'mul': '*', 'div': '/', 'mod': '%', 'eq': '==', 'ne': '!=',
                 'lt': '<', 'le': '<=', 'gt': '>', 'ge': '>=', 'and': 'and', 'or': 'or'}
PREFIX_INTRINSICS = {'addr', 'load', 'store', 'null', 'byte_load', 'byte_store', 'buf_addr'}
COMPARE = ('==', '!=', '<', '<=', '>', '>=')
# Larger numbers bind tighter; `not` sits between `and` and the comparisons.
POWER = {'or': 1, 'and': 2, **dict.fromkeys(COMPARE, 4), 'in': 4, '|': 5, '^': 6, '&': 7, '<<': 8, '>>': 8,
         '+': 9, '-': 9, '*': 10, '/': 10, '%': 10}
NOT_POWER = 3


def calls(node):
    """Does this value call a function?"""
    if isinstance(node, list):
        return any(map(calls, node))
    return isinstance(node, Node) and (node.kind == 'call' or any(calls(v) for v in node.__dict__.values() if v.__class__ in (Node, list)))


class FunctionParser:
    def __init__(self, tokens, types=None):
        self.tokens, self.pos, self.depth, self.tok = tokens, 0, 0, tokens[0]
        self.types = types or {}  # what each type parameter stands for: {'T': 'i32'}
        self.suspect = None  # first block whose 'end' is indented less than the block

    def next(self):
        t = self.tok
        if t.type != 'eof':
            self.pos += 1
            self.tok = self.tokens[self.pos]
        return t

    def error(self, message, hint='', at=None, error_id='E003'):
        at = at or self.tok
        raise AilError(error_id, message, at.line, at.col, hint)

    def accept(self, type):
        if self.tok.type == type:
            return self.next()

    def expect(self, type, what=None, hint=''):
        if self.tok.type != type:
            self.error(f"Expected {what or repr(type)}, got '{self.tok.value}'", hint)
        return self.next()

    def word(self, *words):
        """Take a word such as 'then' that other languages have at the end of a line."""
        if self.tok.type == 'name' and self.tok.value in words and not self.tok.nl and self.tokens[self.pos + 1].nl:
            self.next()

    def unexpected(self, t):
        self.error(f"Unexpected '{t.value}'", habits.BETWEEN.get(t.value) or
                   "one statement on a line; float(x), int(x) and str(x) convert", t)

    def name(self, what):
        t = self.tok
        if what in ('field name', 'parameter name') and t.value in habits.SIMPLE and self.tokens[self.pos + 1].type == 'name':
            self.error(f"The name stands before its type", f"write {self.tokens[self.pos + 1].value} {TYPE_ALIASES.get(t.value, t.value)}")
        if t.type in KEYWORDS:
            self.error(f"'{t.value}' is a keyword and cannot be a {what}", "choose another name")
        return self.expect('name', f"a {what}")

    # --- top level ---
    def parse_program(self):
        """Return (declarations, top-level statements)."""
        declarations, top = [], []
        while self.tok.type != 'eof':
            t = self.tok.type
            if t in ('fn', 'extern', 'const', 'global', 'struct', 'use'):
                declarations.append(getattr(self, 'parse_' + {'fn': 'function'}.get(t, t))())
                if t == 'global' and top and calls(declarations[-1].value):     # calculated here, not before the first statement
                    g = declarations[-1]
                    g.placed = True
                    top.append(Node('assign', g, target=Node('var', g, name=g.name), value=copy.deepcopy(g.value)))
                while t == 'use' and not self.tok.nl and (self.tok.type == 'str' or self.accept(',')):      # use "std/3d" "std/film"
                    declarations.append(Node('use', self.tok, path=self.expect('str', 'a file name in quotes').value))
            elif t == 'name' and self.tok.value == 'test' and self.starts_check():
                declarations.append(self.parse_test())
            elif t == 'end':
                self.error("'end' without a block to close", "remove it, or check for an extra 'end' above")
            else:
                top.append(self.parse_statement())
        return declarations, top

    def starts_check(self):
        """Is this the word of `test ...` or `assert ...`, not a variable or function with that name?"""
        t, after = self.tok, self.tokens[self.pos + 1]
        if after.nl:
            return t.value == 'test'
        if after.type in ('(', '[') and after.col == t.end:
            return False
        return after.type not in ('=', '.', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=')

    def parse_test(self):
        """test f(2) == 3 | test "name" ... end. A function that only `ail test` compiles."""
        at, t, name = self.next(), self.tok, 'test'
        after = t.type == 'str' and not t.nl and self.tokens[self.pos + 1]
        if after and (after.nl or after.type == ':'):
            name = f'test "{self.next().value}"'
        if t.nl or name != 'test':
            body = self.parse_body(at, name)
        else:
            body = [self.finish_assert(at)]
        if not self.tok.nl:
            self.error(f"Unexpected '{self.tok.value}'")
        return Node('test', at, tree=Node('fn', at, name=name, params=[], ret='void', body=body, is_test=True))

    def finish_assert(self, at):
        condition = self.parse_expression()
        if self.accept(','):
            self.expect('str', 'a text in quotes', "it is shown with the line that failed")
        return Node('assert', at, cond=condition)

    def parse_use(self):
        at = self.next()
        if self.tok.type == 'name' and self.tok.value == 'std':
            self.error("The name of a module is written in quotes", 'use "std/map"')
        return Node('use', at, path=self.expect('str', 'a file name in quotes', 'use "geometry.ail"').value)

    def parse_const(self):
        at = self.next()
        name = self.name('constant name').value
        self.accept('=')
        return Node('const', at, name=name, value=self.parse_expression())

    def parse_global(self):
        if self.tokens[self.pos + 2].nl:
            self.error("This global has no value", f"write global {self.tokens[self.pos + 1].value} = 0", self.tokens[self.pos + 1])
        node = self.parse_let()
        node.kind = 'global'
        return node

    def parse_struct(self):
        at = self.next()
        name, fields = self.name('struct name').value, []
        generics = self.parse_generics()
        self.accept(':')
        while not self.accept('end'):
            if self.tok.type == 'fn' and self.tok.col > at.col:
                self.error("Functions do not go inside a struct", f"after its 'end' write fn show(p {name}); then p.show() calls it")
            if self.tok.type in ('eof', 'fn', 'struct'):
                self.error(f"Missing 'end' for 'struct {name}' at line {at.line}", "one field per line, then 'end'", at, 'E006')
            field = self.name('field name')
            self.accept(':')
            fields.append((field.value, self.parse_type()))
            self.accept(',')
        return Node('struct', at, name=name, fields=fields, generics=generics)

    def parse_generics(self):
        """The type parameters after a name: <T> or <K = str, V>, as ((name, default), ...)."""
        found = []
        if self.tok.type == '<' and not self.tok.nl:
            self.next()
            while not found or self.accept(','):
                name = self.name('type parameter').value
                found.append((name, self.parse_type() if self.accept('=') else 'i32'))
            self.close_types()
        return tuple(found)

    def parse_type_list(self):
        """<i32, str> after the name of a type or function, as '<i32,str>'."""
        self.next()
        types = [self.parse_type()]
        while self.accept(','):
            types.append(self.parse_type())
        return f"<{','.join(types)}>", self.close_types()

    def close_types(self):
        """Take one '>', also from '>>' or '>='. Return the column after it."""
        t = self.tok
        if t.type in ('>>', '>='):
            self.tok = Token(t.type[1], t.type[1], t.line, t.col + 1, t.end, False)
            return t.col + 1
        return self.expect('>').end

    def parse_type(self, sized=False):
        """A type name such as 'i32' or 'Point[]', or (element, size expression) if `sized`."""
        if self.tok.type == 'fn':  # fn(i32, str) bool; stored as 'fn(i32,str)bool;'
            self.next()
            self.expect('(')
            params = []
            while not self.accept(')'):
                params.append(self.parse_type())
                self.accept(',')
            self.accept('->')
            returns = not self.tok.nl and self.tok.type in ('name', 'fn')
            return f"fn({','.join(params)}){self.parse_type() if returns else 'void'};"
        if self.tok.type == '(':  # (fn(i32) i32)[] is an array of functions
            self.next()
            base = self.parse_type()
            end = self.expect(')').end
            t = None
        else:
            if self.tok.type == '[':
                self.error("An array type starts with its element", "write i32[]")
            t = self.expect('name', 'a type', "types: i32, i64, f64, f32, bool, str, ptr, a struct, T[], T[N], bytes[N], fn(T) T")
            base, end = self.types.get(t.value) or TYPE_ALIASES.get(t.value, t.value), t.end
            if self.tok.type == '<' and self.tok.col == end and not self.tok.nl:
                types, end = self.parse_type_list()
                base += types
        is_bytes = t is not None and t.value == 'bytes'
        while self.tok.type == '[' and self.tok.col == end and not self.tok.nl:
            self.next()
            if self.tok.type != ']':
                if not sized:
                    self.error("A size is only allowed in 'let' and 'global'", "write T[] here")
                size = self.parse_expression()
                self.expect(']')
                return ('bytes' if is_bytes else base, size)
            end = self.next().end
            if not is_bytes:
                base += '[]'
        if is_bytes and sized:
            self.error("bytes needs a size", "write bytes[256]")
        return base

    def parse_extern(self):
        at = self.next()
        self.accept('fn')
        name = self.name('function name').value
        dll = self.expect('str', 'the DLL name in quotes', 'extern Beep "kernel32.dll" (i32, i32) i32').value
        symbol = self.next().value if self.tok.type == 'str' else name  # extern copy "msvcrt.dll" "memcpy" (...)
        params = []
        self.expect('(')
        while not self.accept(')'):
            params.append(self.parse_type())
            self.accept(',')
        self.accept('->')
        ret = 'void' if self.tok.nl else self.parse_type()
        return Node('extern', at, name=name, symbol=symbol, dll=dll.lower(), params=params, ret=ret)

    def parse_function(self):
        start, at = self.pos, self.next()
        name, generics = self.name('function name').value, self.parse_generics()
        node = self.parse_function_rest(at, name)
        node.generics = generics
        if generics:  # parsed again for each choice of types
            node.tokens = self.tokens[start:self.pos] + [Token('eof', 'end of file', self.tok.line, 1, 0, True)]
        return node

    def parse_function_rest(self, at, name):
        params = []
        while self.tok.type == '(' and not self.tok.nl:
            self.next()
            while not self.accept(')'):
                p = self.name('parameter name')
                typed = self.accept(':') or self.tok.type in ('name', 'fn', '(')
                params.append((p.value, self.parse_type() if typed else 'i32', p))
                if self.tok.type == '=':
                    self.error("Parameters have no default values", "give every argument in the call")
                if self.tok.type != ')':
                    self.expect(',', "',' or ')'")
        self.accept('->')
        ret = self.parse_type() if self.tok.type in ('name', 'fn', '(') and not self.tok.nl else None
        if self.accept('='):  # fn double(x) = x * 2
            value = self.parse_expression()
            return Node('fn', at, name=name, params=params, ret=ret or 'i32', body=[Node('ret', value, value=value)])
        return Node('fn', at, name=name, params=params, ret=ret or 'void', body=self.parse_body(at, 'fn ' + name))

    # --- statements ---
    def parse_block(self, opener, label, stops=()):
        """Parse up to 'end' (consumed) or one of `stops` (not consumed)."""
        body = []
        while self.tok.type not in (stops or ('end',)):
            if self.tok.type == 'global' and self.tok.col > 1 and self.tokens[self.pos + 2].nl:
                self.error("Inside a function 'global' is not needed", f"leave this line out; outside write global {self.tokens[self.pos + 1].value} = 0")
            if self.tok.type == 'global' and self.tok.col > opener.col:
                name = self.tokens[self.pos + 1].value
                self.error("A 'global' stands outside of functions", f"put this line above the function; inside write {name} = ... and the function changes it")
            if self.tok.type in ('eof', 'fn', 'extern', 'struct', 'global', 'use'):
                if self.suspect:
                    opener, label = self.suspect
                self.error(f"Missing 'end' for '{label}' at line {opener.line}", "every fn, if, while and for closes with 'end'",
                           opener, 'E006')
            body.append(self.parse_statement())
        if self.tok.type == 'end' and self.tok.nl and self.tok.col < opener.col and not self.suspect and opener.nl:
            self.suspect = opener, label
        if not stops:
            self.next()
        return body

    def parse_body(self, opener, label):
        """`: statement` on the same line, or lines up to 'end'."""
        if self.accept(':') and not self.tok.nl:
            return [self.parse_statement()]
        self.word('do', 'then')
        if not self.tok.nl:
            self.unexpected(self.tok)
        return self.parse_block(opener, label)

    def parse_statement(self):
        t = self.tok
        handler = getattr(self, 'parse_' + {'return': 'ret'}.get(t.type, t.type), None) \
            if t.type in ('let', 'set', 'if', 'while', 'for', 'ret', 'return') else None
        if handler:
            return handler()
        if t.type in ('break', 'continue'):
            return Node(self.next().type, t)
        if t.type in ('name', '(', 'new'):
            start = self.pos
            if t.value == 'assert' and t.type == 'name' and self.starts_check():
                return self.finish_assert(self.next())
            target = self.parse_primary()
            op = self.tok
            if t.value == 'assert' and target.kind == 'call' and op.type in POWER and not op.nl:  # assert(a + b) == c
                self.pos, self.tok = start, t
                return self.finish_assert(self.next())
            if op.type == '=' or (len(op.type) == 2 and op.type[1] == '=' and op.type[0] in '+-*/%&|^'):
                if target.kind not in ('var', 'index', 'field'):
                    self.error("Cannot assign to this", "only variables, elements a[i] and fields p.x can be assigned")
                self.next()
                value = self.parse_expression()
                if op.type != '=':
                    value = Node('bin', op, op=op.type[0], left=target, right=value, augmented=True)
                return Node('assign', t, target=target, value=value)
            if op.type in ('+', '-') and self.tokens[self.pos + 1].type == op.type and self.tokens[self.pos + 2].nl and not op.nl:  # i++
                self.next(), self.next()
                one = Node('num', op, value=1)
                return Node('assign', t, target=target, value=Node('bin', op, op=op.type, left=target, right=one, augmented=True))
            if op.type == ',' and target.kind == 'var':
                self.error("One variable gets one value", f"write each on its own line: {target.name} = ...")
            if target.kind == 'var':
                if op.type == ':' and self.tokens[self.pos + 1].type == 'name' and not op.nl and t.nl:  # x: i32 = 5
                    self.next()
                    type_ = self.parse_type(sized=True)
                    self.expect('=')
                    return Node('let', t, name=target.name, type=type_, value=self.parse_expression())
                if not t.nl:
                    self.unexpected(t)
                self.error(f"'{target.name}' alone does nothing", habits.WORDS.get(target.name) or
                           f"call it with {target.name}(...) or assign with {target.name} = ...", t, 'E001')
            return Node('expr', t, expr=target)
        self.error(f"Unexpected '{t.value}'", {'=': "one = in a statement; == compares", 'elif': "elif must follow an if block without 'end' before it",
                   'else': "else must follow an if block without 'end' before it",
                   'const': "put constants outside functions"}.get(t.type, ''), error_id='E001')

    def parse_let(self):
        at = self.next()
        if self.tok.value == 'mut' and self.tokens[self.pos + 1].type == 'name' and not self.tokens[self.pos + 1].nl:
            self.next()
        name = self.name('variable name').value
        self.accept(':')
        type_ = None if self.tok.type == '=' else self.parse_type(sized=True)
        value = None
        if self.accept('=') or not (self.tok.nl or isinstance(type_, tuple)):
            value = self.parse_expression()
        return Node('let', at, name=name, type=type_, value=value)

    def parse_set(self):
        at = self.next()
        name = self.name('variable name')
        self.accept('=')
        return Node('assign', at, target=Node('var', name, name=name.value), value=self.parse_expression())

    def parse_if(self):
        at = self.next()
        condition = self.parse_expression()
        if self.accept(':') and not self.tok.nl:
            then = [self.parse_statement()]
            # An else in the same column belongs here; any other belongs to an outer if.
            more = self.tok.type in ('elif', 'else') and (not self.tok.nl or self.tok.col == at.col)
            closed = True
        else:
            self.word('then')
            if not self.tok.nl:
                self.unexpected(self.tok)
            then = self.parse_block(at, 'if', ('elif', 'else', 'end'))
            more = closed = self.tok.type != 'end'
        other = []
        after = self.tokens[self.pos + 1 - (self.tok.type == 'eof')]
        if more and self.tok.type == 'else' and after.type == 'if' and not after.nl:
            self.next()
            self.tok = Token('elif', 'elif', after.line, after.col, after.end, False)
        if more and self.tok.type == 'elif':
            other = [self.parse_if()]
        elif more:
            self.next()
            other = self.parse_body(at, 'if')
        if not closed:
            self.expect('end')
        return Node('if', at, cond=condition, then=then, other=other)

    def parse_while(self):
        at = self.next()
        condition = self.parse_expression()
        return Node('while', at, cond=condition, body=self.parse_body(at, 'while'))

    def parse_for(self):
        """for i in 0..n | for i in n | for x in array | for i, x in array"""
        at = self.next()
        if self.tok.type == '(':
            self.error("A loop has no parentheses", LOOP_HINT)
        name, second = self.name('loop variable').value, None
        if self.accept(','):
            second = self.name('loop variable').value
        self.expect('in', "'in'", "for i in 0..10")
        start, stop = self.parse_expression(), None
        if self.accept('..'):
            stop = self.parse_expression()
        return Node('for', at, name=name, second=second, start=start, stop=stop, body=self.parse_body(at, 'for'))

    def parse_ret(self):
        at = self.next()
        value = None if self.tok.nl or self.tok.type == 'end' else self.parse_expression()
        return Node('ret', at, value=value)

    # --- expressions ---
    def parse_expression(self, power=1):
        if self.tok.type == 'not':
            at = self.next()
            left = Node('un', at, op='not', operand=self.parse_expression(NOT_POWER))
        else:
            left = self.parse_unary()
        while True:
            op = self.tok
            level = POWER.get(op.type)
            if op.type == 'not' and self.tokens[self.pos + 1].type == 'in':
                level = 4
            if level is None or level < power or (op.nl and not self.depth):
                break
            self.next()
            if op.type in ('in', 'not'):
                if op.type == 'not':
                    self.next()
                left = Node('has', op, item=left, within=self.parse_expression(level + 1))
                if op.type == 'not':
                    left = Node('un', op, op='not', operand=left)
                continue
            left = Node('bin', op, op=op.type, left=left, right=self.parse_expression(level + 1), augmented=False)
            if level == 4 and self.tok.type in COMPARE:
                self.error("Comparisons cannot be chained", "write a < b and b < c")
        if power == 1 and op.type == 'if' and (not op.nl or self.depth):  # a if condition else b
            self.next()
            condition = self.parse_expression()
            self.expect('else', "'else'", "x = a if condition else b")
            return Node('pick', op, cond=condition, left=left, right=self.parse_expression())
        return left

    def parse_unary(self):
        t = self.tok
        if t.type in ('-', '~', '+'):
            self.next()
            if t.type == '-' and self.tok.type == 'num':
                return Node('num', t, value=-self.next().value)
            operand = self.parse_unary()
            return operand if t.type == '+' else Node('un', t, op=t.type, operand=operand)
        if t.type == 'not':
            self.next()
            return Node('un', t, op='not', operand=self.parse_unary())
        return self.parse_primary()

    def parse_primary(self):
        """An atom followed by any calls, [index] and .field parts."""
        t = self.tok
        node = self.parse_atom()
        while self.tok.type in ('[', '.', '(') and not self.tok.nl and self.tok.col == self.tokens[self.pos - 1].end:
            if self.tok.type == '(':  # f(x)(y) and table[i](x) call the function they give
                if t.type != 'name' or node.kind not in ('call', 'index'):
                    break
                node = Node('call', t, name=t.value, target=node, args=self.parse_list('(', ')'))
                continue
            at = self.next()
            if at.type == '.':
                name = self.tok
                node = Node('field', t, base=node, name=name.value if name.type in KEYWORDS else self.tok.value)
                if name.type not in KEYWORDS and name.type != 'name':
                    self.error(f"Expected a field name, got '{name.value}'")
                self.next()
                if self.adjacent('(', name):  # a function kept in a field
                    node = Node('call', name, name=name.value, target=node, args=self.parse_list('(', ')'))
            else:
                self.depth += 1
                index = None if self.tok.type in (':', '..') else self.parse_expression()
                if self.accept(':') or self.accept('..'):  # a part: s[1:3], s[:3], s[1:]
                    index = [node, index, None if self.tok.type == ']' else self.parse_expression()]
                self.depth -= 1
                self.expect(']')
                node = Node('part', t, args=index) if index.__class__ is list else Node('index', t, base=node, index=index)
        return node

    folder = None    # of the file that is read, for embed()

    def parse_embedded(self, t):
        """embed("logo.png"): the bytes of a file, as a text inside of the EXE."""
        self.next()
        name = self.next().value
        self.next()
        try:
            with open(os.path.join(self.folder or os.getcwd(), name), 'rb') as f:
                return Node('str', t, value=f.read().decode('utf-8', 'surrogateescape'))
        except OSError:
            self.error(f"File not found: {name}", "paths are relative to the file that says embed", t, 'E017')

    def parse_atom(self):
        t = self.tok
        if t.type == 'num':
            self.next()
            return Node('num', t, value=t.value)
        if t.type in ('true', 'false'):
            self.next()
            return Node('bool', t, value=t.type == 'true')
        if t.type == 'str':
            self.next()
            return Node('str', t, value=t.value)
        if t.type == 'name':
            self.next()
            if t.value == 'lambda' and self.tok.type == 'name' and not self.tok.nl:
                self.error("Functions have names", FUNCTION_HINT, t)
            if self.adjacent('(', t):
                if t.value == 'embed' and self.tokens[self.pos + 1].type == 'str' and self.tokens[self.pos + 2].type == ')':
                    return self.parse_embedded(t)
                return Node('call', t, name=t.value, args=self.parse_list('(', ')'))
            if t.value == 'f' and self.adjacent('str', t):
                return self.parse_text(self.next())
            if self.adjacent('<', t) and self.tokens[self.pos + 1].type in ('name', 'fn', '('):
                place = self.pos, self.tok
                try:  # f<i32>(x); anything else is a comparison
                    types, end = self.parse_type_list()
                    if self.tok.type == '(' and self.tok.col == end and self.tok.line == t.line:
                        return Node('call', t, name=t.value + types, args=self.parse_list('(', ')'))
                except AilError:
                    pass
                self.pos, self.tok = place
            return Node('var', t, name=t.value)
        if t.type == 'new':
            self.next()
            type_ = self.parse_type(sized=True)
            if isinstance(type_, tuple):
                return Node('new_array', t, item=type_[0], count=type_[1])
            args = self.parse_list('(', ')') if self.tok.type == '(' and not self.tok.nl else []
            return Node('call', t, name=type_, args=args)
        if t.type == '[':
            return Node('array', t, items=self.parse_list('[', ']'))
        if t.type == '(':
            return self.parse_paren()
        self.error(f"Expected a value, got '{t.value}'", FUNCTION_HINT if t.type == 'fn' else '')

    def adjacent(self, type, before):
        return self.tok.type == type and self.tok.line == before.line and self.tok.col == before.end

    def parse_list(self, opening, closing):
        self.expect(opening)
        self.depth += 1
        items = []
        while self.tok.type != closing:
            if self.tok.type == 'end' and self.tokens[self.pos + 1].type == '=':
                self.error("Arguments have no names in a call", "write(...) prints without a new line")
            items.append(self.parse_expression())
            if self.tok.type == '=' and items[-1].kind == 'var':
                self.error("Arguments have no names in a call", "give the values in their order")
            if self.tok.type != closing:
                self.expect(',', f"',' or '{closing}'")
        self.next()
        self.depth -= 1
        return items

    def parse_text(self, t):
        """f"a {x} {y:.2f}": texts and expressions; .2 is a number of decimals."""
        parts, text, at = [], t.value, 0
        while at < len(text):
            m = TEXT_RE.match(text, at)
            if m:
                parts.append(m.group()[:1] if m.group()[0] in '{}' else m.group())
                at = m.end()
                continue
            stop, colon, depth, quote = at + 1, None, 0, False
            while stop < len(text) and (depth or quote or text[stop] != '}'):
                c = text[stop]
                quote ^= c == '"'
                depth += not quote and (c in '([{') - (c in ')]}')
                if c == ':' and not depth and not quote and colon is None:
                    colon = stop
                stop += 1
            if text[at] == '}' or stop >= len(text):
                self.error("A { without }" if text[at] == '{' else "A } without {", "write {{ or }} for the sign itself", t)
            tokens = tokenize(text[at + 1:stop if colon is None else colon], t.line)
            for x in tokens:
                x.col += t.col + 2 + at
                x.end += t.col + 2 + at
            inner = FunctionParser(tokens, self.types)
            inner.depth = 1
            value, spec = inner.parse_expression(), text[colon + 1:stop].strip() if colon else ''
            if inner.tok.type != 'eof':
                inner.unexpected(inner.tok)
            if spec:
                if not re.fullmatch(r'\.\d+f?', spec):
                    self.error(f"Unknown format '{spec}'", "{x:.2f} gives two decimals; pad_left(str(x), 5) of std/text gives a width", t)
                value = Node('call', t, name='@fixed', args=[value, Node('num', t, value=int(spec.strip('.f')))])
            parts.append(value)
            at = stop + 1
        return Node('text', t, parts=parts)

    def parse_paren(self):
        at = self.next()
        self.depth += 1
        node = self.parse_prefix(at) if self.is_prefix() else self.parse_expression()
        self.expect(')', "')'")
        self.depth -= 1
        return node

    def is_prefix(self):
        """True for `(add a b)` and friends, False for infix `(add + b)` or `(add(1, 2) * 3)`."""
        t, after = self.tok, self.tokens[self.pos + 1]
        if t.value == 'null' and after.type == ')':
            return True
        if t.type not in ('name', 'and', 'or') or t.value not in PREFIX_BINARY.keys() | PREFIX_INTRINSICS | {'call'}:
            return False
        touching = after.line == t.line and after.col == t.end
        if after.type == '-':  # (add -1 2) is prefix, (add - 1) is infix
            number = self.tokens[self.pos + 2]
            return not touching and number.type == 'num' and number.col == after.end
        return not touching and after.type not in POWER and after.type not in (')', ',', 'eof', ']', '.')

    def parse_prefix(self, at):
        op = self.next().value
        binary = op in PREFIX_BINARY
        if op == 'call':
            op = self.name('function name').value
        elif op in PREFIX_INTRINSICS:
            op = '@' + op
        args = []
        while self.tok.type not in (')', 'eof'):
            args.append(self.parse_unary())
        if binary:
            if len(args) != 2:
                self.error(f"'{op}' takes 2 operands, got {len(args)}", at=at)
            return Node('bin', at, op=PREFIX_BINARY[op], left=args[0], right=args[1], augmented=False)
        return Node('call', at, name=op, args=args)

