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
FOREIGN_TYPES = {**dict.fromkeys(('Int', 'Integer', 'usize', 'isize', 'u32', 'u16', 'u8', 'i16', 'i8', 'int32', 'uint', 'short', 'byte', 'char', 'size_t', 'unsigned'), 'i32'),
                 **dict.fromkeys(('Float', 'Double', 'float64', 'float32'), 'f64'), **dict.fromkeys(('Long', 'u64', 'int64'), 'i64'),
                 'Boolean': 'bool', 'Bool': 'bool'}                       # where the file has no struct with that name
ESCAPES = {'n': '\n', 'r': '\r', 't': '\t', '0': '\0', '\\': '\\', '"': '"', "'": "'"}
TOKEN_RE = re.compile(r'''(?P<note>^[ \t]*//[^\n]*)|[ \t\r]*(?:
    (?P<text>[fF](?:"""(?:\\.|[^\\])*?"""
                 |"(?:\{\{|\{(?:[^{}"\n]|"(?:\\.|[^"\\\n])*")*\}|\\.|[^"\\\n])*"
                 |'(?:\{\{|\{(?:[^{}'\n]|'(?:\\.|[^'\\\n])*')*\}|\\.|[^'\\\n])*')|`(?:\\.|[^`\\])*`)
  | (?P<long>"""(?:\\.|[^\\])*?""")
  | (?P<remark>/\*(?:[^*]|\*(?!/))*\*/|(?<=&)'[a-z]+(?=[ \t]+\w))
  | (?P<raw>[rR]"[^"\n]*")
  | (?P<name>[^\W\d]\w*)
  | (?P<nl>\n)
  | (?P<float>\d[\d_]*(?:\.\d+(?:[eE][-+]?\d+)?|[eE][-+]?\d+)|(?<![\w)\]\"'.])\.\d+(?:[eE][-+]?\d+)?)
  | (?P<num>0[xX][0-9a-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*)
  | (?P<op>->|=>|\.\.\.|\.\.|//=|\*\*=|//|\*\*|<<|>>>|>>|\?\?=|\?\?|\?\.(?!\d)|\|\|=|&&=|<=|>=|<>|[=!]==|==|!=|:=|&&|\|\||[-+*/%&|^]=|[-+*/%&|^~!<>=()\[\],:{};.?])
  | (?P<str>"(?:\\.|[^"\\\n])*")
  | (?P<char>'(?:\\x[0-9a-fA-F]{2}|\\.|[ -&(-\[\]-~])')
  | (?P<quoted>'(?:\\.|[^'\\\n])*')
  | (?P<comment>\#[^\n]*)
  | (?P<bad>[^ \t\r\n])
)''', re.X | re.M)
OP_ALIASES = {'&&': 'and', '||': 'or', '!': 'not', ':=': '=', '===': '==', '!==': '!=', '<>': '!='}
PERCENT = re.compile(r'%(?P<side>[-+0 ,#]*)(?P<width>\d+)?(?:\.(?P<digits>\d+))?(?:ll|l|h|z)?(?P<way>[dsfcxXiugvqteE%nbro])')     # of printf
PLACE = re.compile(r'\{\{|\}\}|\{(?P<name>\w*)(?::(?P<spec>[^{}]*))?\}')                                                            # of format
SPEC_RE = re.compile(r'(?:(?P<fill>.)?(?P<side>[<>^]))?(?P<plus>[+-])?(?P<before>\#)?(?P<zero>0)?(?P<width>\d+)?(?P<comma>[,_])?(?:\.(?P<digits>\d+))?(?P<way>[dfsxXboeg%])?')
TEXT_RE = re.compile(r'[^{}]+|\{\{|\}\}')
LOOP_HINT = "write for i in 0..n, or for i in range(a, b, step)"
FUNCTION_HINT = "write a function outside, fn twice(x) = x * 2, and pass its name: twice"
BAD_HINTS = {"'": "close the text with ' on the same line; one with an apostrophe goes in double quotes", '`': 'close it with `',
             '$': 'write f"text {x}"', '@': "leave it out"}
# Words for the start of a function or a struct in other languages, and what has to follow for them to be that.
STARTS = {**dict.fromkeys(('def', 'func', 'function', 'fun'), ('fn', re.compile(r'[ \t]+(?:\([^()\n]*\)[ \t]*)?[^\W\d]\w*[ \t]*[(<]'))),
          'class': ('struct', re.compile(r'[ \t]+[^\W\d]\w*(?:<[^\n]*>)?[ \t]*(?:\([^()\n]*\)[ \t]*)?(?:extends[ \t]+\w+[ \t]*)?(?:\{[^\n]*|:?[ \t]*(?:\#[^\n]*)?)$', re.M))}
DIVIDES = re.compile(r'[ \t]*(?:\d|\(|[^\W\d])')      # what can follow the // of Python; two words in a row are a comment
WORDY = re.compile(r'[^\W\d]\w*[ \t]+(?!(?:and|or|not|in|if|else|for|then|do)\b)[^\W\d]')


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


class Tokens(list):
    """`arrows`: is there a => in it? `style`: 'py' or 'js' if it is written in that language; then letters of a text and / mean what they mean there."""
    arrows = colons = kotlin = False
    style = ''
    data = ()       # the lines after @dataclass: two of these with the same values are equal
    free = ()       # words of AIL that are plain names here: start, end = 0, 5


# What only one language has, beside def and function: there / and s[i] mean what they mean in it
TELLING = {'console': [('js', re.compile(r'\.(?:log|error|warn|info)\('))], 'constructor': [('js', re.compile(r'\('))],
           'from': [('py', re.compile(r'[ \t]+[\w.]+[ \t]+import\b'))],
           'import': [('py', re.compile(r'[ \t]+(?:math|random|sys|os|re|json|time|datetime|collections|itertools|functools|heapq|string|typing|numpy|copy|bisect)\b(?![.;*]\*?)'))]}

# Words of AIL that are names in other languages, and what follows each of them in AIL
OWN_WORDS = {'fn': ('name',), 'new': ('name',), 'use': ('str', 'name'), 'set': ('name',), 'let': ('name', '[', '{'), 'struct': ('name',), 'extern': ('name',), 'global': ('name',),
             'const': ('name', '[', '{'), 'ret': ('num', 'str', 'text', 'name', 'true', 'false', 'not', '['), 'end': ()}
NAMELY = re.compile(r'\b(?:%s)[ \t]*(?:[,.)\]:]|[-+*/%%<>&|]?=|[-+*/%%<>][ \t]|\n?$)' % '|'.join(OWN_WORDS), re.M)
END_LINE = re.compile(r'^[ \t]*end[ \t]*(?:#.*)?$', re.M)
AFTER_NAME = {'=', ',', ')', '.', ']', ':', '=>', '<', '>', '<=', '>=', '==', '!=', '+', '-', '*', '/', '%', '+=', '-=', '*=', '/='}


def free_words(tokens, source):
    """Where a word such as `end` is only used as a name, it is one: Python and JavaScript have no such keyword."""
    named, kept = set(), {'end'} if END_LINE.search(source) else set()
    for i in range(len(tokens) - 1):
        word = tokens[i].value
        if word.__class__ is str and word in OWN_WORDS and tokens[i].type in KEYWORDS and word not in kept:
            after = tokens[i + 1]
            if not after.nl and after.type in OWN_WORDS[word] and (word != 'ret' or tokens[i].nl):
                kept.add(word)
            elif not after.nl and after.type in AFTER_NAME and not (word == 'ret' and after.type == '-'):
                named.add(word)
    tokens.free = named - kept
    set_free(tokens, tokens.free)


def set_free(tokens, words):
    for t in tokens if words else ():
        if t.value.__class__ is str and t.value in words and t.type in KEYWORDS:
            t.type = 'name'


def tokenize(source, line=1):
    """Return the tokens of `source`, whose first line is number `line`."""
    tokens, start, nl = Tokens(), 0, True
    append = tokens.append
    skip = 0
    for m in TOKEN_RE.finditer(source):
        kind = m.lastgroup
        if kind == 'nl':
            if tokens and tokens[-1].type == ':' and tokens[-1].line == line:
                tokens.colons = True
            line, start, nl = line + 1, m.end(), True
            continue
        if kind is None or kind in ('comment', 'note') or m.end() <= skip:
            continue
        text, end = m.group(kind), m.end() - start + 1
        if kind == 'name':
            type_ = WORDS.get(text, 'name')
            if text in TELLING and not tokens.style:
                tokens.style = next((style for style, follows in TELLING[text] if follows.match(source, m.end())), '')
            if text == 'std' and source.startswith('::', m.end()):
                skip = m.end() + 2
                continue
            if type_ == 'name' and text in STARTS and STARTS[text][1].match(source, m.end()) and (nl or text != 'class' or tokens[-1].value in LEAVE):
                type_ = STARTS[text][0]
                tokens.style = tokens.style or {'def': 'py', 'function': 'js'}.get(text, '')
                tokens.kotlin = tokens.kotlin or text == 'fun'
            append(Token(type_, text, line, end - len(text), end, nl))
            if source.startswith('::', m.end()) and (text[0].isupper() or text in LISTS) and source[m.end() + 2:m.end() + 3].isalpha():      # Point::new(1, 2)
                append(Token('.', '.', line, end, end + 2, False))
                skip = m.end() + 2
            elif text in MACROS and source[m.end():m.end() + 1] == '!' and source[m.end() + 1:m.end() + 2] in ('(', '['):       # println!("{}", x)
                tokens[-1].value, tokens[-1].end = text + '!', end + 1
                skip = m.end() + 1
        elif kind == 'op':
            if text == ';':                      # another line; but not in for (i = 0; i < 3; i++)
                first, depth = len(tokens), 0
                while first and depth >= 0 and tokens[first - 1].line == line:          # the bracket that is open here: for (i = 0; ...
                    first -= 1
                    depth += (tokens[first].type in (')', '}')) - (tokens[first].type in ('(', '{'))
                if depth < 0 and first and tokens[first].type == '(' and tokens[first - 1].type == 'for':
                    append(Token(';', ';', line, end, end + 1, nl))
                    nl = False
                    continue
                first = len(tokens)
                while first and tokens[first - 1].line == line and not tokens[first - 1].nl:
                    first -= 1
                kinds = [t.type for t in tokens[first:]]
                if not (first and tokens[first - 1].type == 'for') or '{' in kinds or kinds[:1] == ['('] and kinds.count('(') == kinds.count(')'):
                    nl = nl or 2
                    continue
            elif text == '//':
                rest = re.compile(r'[^\n#]*').match(source, m.end())
                if not DIVIDES.match(rest.group()) or WORDY.search(rest.group()):
                    skip = rest.end()
                    continue
            elif text == '=>':
                tokens.arrows = True
            elif text in ('===', '!=='):
                tokens.style = tokens.style or 'js'
            elif text == '->' and tokens and tokens[-1].type in ('name', ']') and tokens[-1].end == end - 2 and source[m.end():m.end() + 1].isalpha():     # p->x
                text = '.'
            text = OP_ALIASES.get(text, text)
            append(Token(text, text, line, end - (m.end() - m.start(kind)), end, nl))
        elif kind in ('text', 'long', 'remark'):
            append_ = kind != 'remark'
            col, lines = end - len(text), text.count('\n')
            if lines:                            # it ends on another line
                start = m.start(kind) + text.rindex('\n') + 1
                end = m.end() - start + 1
            if append_:
                body = text[3:-3] if kind == 'long' else text[4:-3] if text[1:4] == '"""' else text[1:-1] if text[0] == '`' else text[2:-1]
                if text[0] == '`':
                    body = re.sub(r'[{}]', lambda x: x.group() * 2, body)
                    body = re.sub(r'\$\{\{(.*?)\}\}', lambda x: '{' + x[1].replace('{{', '{').replace('}}', '}') + '}', body)
                append(Token('str' if kind == 'long' else 'text', unescape(body, line, col), line, col, end, nl))
            line += lines
            if not append_:
                nl = nl or bool(lines)
                continue
        elif kind == 'bad' and text == '@' and nl:                         # @dataclass, @property, @staticmethod
            if source.startswith('dataclass', m.end()):
                tokens.data = (*tokens.data, line + 1)
            elif line in tokens.data:
                tokens.data = (*tokens.data, line + 1)
            skip = source.find('\n', m.start(kind)) if '\n' in source[m.start(kind):] else len(source)
            continue
        elif kind == 'str' and (tokens.kotlin or '${' in text) and re.search(r'\$(?:\{|[^\W\d])', text):               # "Hello $name, ${x + 1}"
            body = re.sub(r'\$\{(.*?)\}|\$([^\W\d]\w*)|[{}]', lambda x: '{%s}' % (x[1] or x[2]) if x[1] or x[2] else x.group() * 2, text[1:-1])
            append(Token('text', unescape(body, line, end - len(text)), line, end - len(text), end, nl))
        else:
            append(literal(kind, text, line, end - len(text), end, nl))
        nl = False
    append(Token('eof', 'end of file', line, len(source) - start + 1, 0, True))
    if NAMELY.search(source):
        free_words(tokens, source)
    return tokens


class Char(int):
    """'a': the number of a byte, or a text of one letter where a text is wanted."""
    __slots__ = ()


class Bits(int):
    """0xFFFFFFFF and the like: -1 as an i32, but 4294967295 where an i64 or f64 is wanted, so that `long & 0xFFFFFFFF` cuts."""
    __slots__ = ()


def literal(kind, text, line, col, end, nl):
    if kind == 'num':
        digits = text.replace('_', '')
        if digits[:2].lower() in ('0x', '0b', '0o'):  # bit patterns: 0xFFFFFFFF is -1 as an i32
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
    elif kind in ('str', 'quoted'):
        kind, value = 'str', unescape(text[1:-1], line, col)
    elif kind == 'raw':
        kind, value = 'str', text[2:-1]
    elif kind == 'char':
        kind, value = 'num', ord(unescape(text[1:-1], line, col))
        value = Char(value - 0xDC00 if 0xDC80 <= value < 0xDD00 else value)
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
POWER = {'or': 1, '??': 1, '>>>': 8, 'and': 2, **dict.fromkeys(COMPARE, 4), 'in': 4, '|': 5, '^': 6, '&': 7, '<<': 8, '>>': 8,
         '+': 9, '-': 9, '*': 10, '/': 10, '%': 10, '//': 10, '**': 12}
CHANGES = {'+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '//=', '**='}
GROWING = {'push', 'append', 'add', 'pop', 'shift', 'unshift', 'insert', 'remove', 'splice', 'clear', 'extend', 'popleft', 'appendleft', 'addAll', 'push_back', 'pop_back'}
MACROS = {'println', 'print', 'format', 'vec', 'eprintln', 'panic', 'write', 'writeln'}
MAKERS = {'listOf', 'mutableListOf', 'arrayOf', 'arrayListOf', 'intArrayOf', 'deque', 'List.of'}     # listOf(1, 2) is [1, 2]
# Types that say too little: as if nothing was written there.
BARE = {'list', 'List', 'dict', 'Dict', 'tuple', 'Tuple', 'set', 'Set', 'object', 'Object', 'any', 'Any', 'array', 'Array', 'callable', 'Callable', 'function', 'Function',
        'number', 'iterable', 'Iterable', 'Iterator', 'dynamic', 'unknown', 'deque', 'Sequence', 'number[]', 'any[]', 'Self'}
CASES = {'case', 'when', 'default'}
VALUE_WORDS = {'var': None, 'val': None, 'auto': None, 'mut': None, 'final': None, **{t: TYPE_ALIASES.get(t) or FOREIGN_TYPES.get(t, t) for t in habits.SIMPLE}}
NO_VALUE = {'None': 'void', 'none': 'void', 'Void': 'void', 'unit': 'void', 'NoneType': 'void'}
LISTS = {'list', 'List', 'Vec', 'vec', 'Array', 'array', 'vector', 'Sequence', 'Iterable', 'ArrayList'}
MAPS = {'dict', 'Dict', 'map', 'HashMap', 'Dictionary', 'Record'}
LEAVE = {'data', 'open', 'abstract', 'sealed', 'virtual', 'readonly', 'default', 'pub', 'export', 'public', 'private', 'static', 'async', 'protected', 'inline', 'override', 'unsafe', 'internal'}
NOTHING = {'math', 'random', 'sys', 'typing', 'dataclasses', 'enum', 'collections', 'functools', 'itertools', 'string', '__future__', 'std', 'stdio', 'time', 're',
           'os', 'json', 'datetime', 'copy', 'fmt', 'strings', 'strconv', 'time', 'abc', 'heapq', 'operator', 'argparse', 'pprint', 'decimal', 'java', 'Foundation', 'numpy'}    # an import of these changes nothing; a name that is not there is explained where it is used
NOT_POWER = 3
SHORT = {'and', 'or', '?', 'if', '+', '-', '*', '/', '%', *COMPARE}     # what can stand in a condition that begins a statement
FOLLOWS = {')', ']', '}', ',', ';', ':', '?', '*', '/', '%', 'and', 'or', *COMPARE}     # what can stand after n++


def calls(node):
    """Does this value call a function?"""
    if isinstance(node, list):
        return any(map(calls, node))
    return isinstance(node, Node) and (node.kind in ('call', 'map', 'set', 'comp') or any(calls(v) for v in node.__dict__.values() if v.__class__ in (Node, list)))


def returns_value(body):
    """Is there a `ret value` in it? Not in the functions inside of it."""
    if body.__class__ is list:
        return any(map(returns_value, body))
    if body.__class__ is not Node or body.kind in ('lambda', 'local'):
        return False
    return body.kind == 'ret' and body.value is not None or any(returns_value(v) for v in body.__dict__.values() if v.__class__ in (Node, list))


def give_last(body):
    """fn f() -> i32 { a + b }: the last value is the result, as in Rust."""
    last = body[-1]
    if last.kind == 'expr' and not last.__dict__.get('ended'):
        body[-1] = Node('ret', last, value=last.expr)
    elif last.kind == 'if' and last.other:
        last.then and give_last(last.then)
        give_last(last.other)
    elif last.kind == 'match':
        for part in [c.body for c in last.cases] + [last.other]:
            part and give_last(part)


def declared(node):
    """The names that `let` and the loops in these statements make."""
    if node.__class__ is list:
        return {n for x in node for n in declared(x)}
    if node.__class__ is not Node or node.kind == 'lambda':
        return set()
    names = {node.name} if node.kind in ('let', 'local') else {n for n in (node.name, node.second, *node.more) if n} if node.kind == 'for' else set()
    return names if node.kind == 'local' else names.union(*(declared(v) for v in node.__dict__.values() if v.__class__ in (Node, list)))


def written(node, inside=False):
    """The variables that these statements change; `inside`: also in the functions inside of them."""
    if node.__class__ is list:
        return {n for x in node for n in written(x, inside)}
    if node.__class__ is not Node:
        return set()
    if node.kind in ('lambda', 'local'):
        return written(node.tree.body, True) - declared(node.tree.body) - {p[0] for p in node.tree.params} if inside else set()
    targets = [node.target] if node.kind == 'assign' else node.targets if node.kind == 'multi' else ()
    return {t.name for t in targets if t.kind == 'var'}.union(*(written(v, inside) for v in node.__dict__.values() if v.__class__ in (Node, list)))


def changed_inside(node, style):
    """The variables that functions inside of these statements change, though they belong around them."""
    if node.__class__ is list:
        return {n for x in node for n in changed_inside(x, style)}
    if node.__class__ is not Node:
        return set()
    if node.kind in ('lambda', 'local'):
        if style == 'py':
            return outer_names(node.tree.body)                # there it has to be said: nonlocal total
        return written(node, True)
    return set().union(*(changed_inside(v, style) for v in node.__dict__.values() if v.__class__ in (Node, list)))


def outer_names(node):
    if node.__class__ is list:
        return {n for x in node for n in outer_names(x)}
    if node.__class__ is not Node:
        return set()
    return set(node.__dict__.get('outer', ())).union(*(outer_names(v) for v in node.__dict__.values() if v.__class__ in (Node, list)),
                                                      outer_names(node.tree.body) if node.kind in ('lambda', 'local') else ())


def boxed(body, params, style):
    """A variable that a function inside changes is kept in an array of one element, which both reach: total becomes box[0]."""
    given = {p[0] for p in params}
    names = changed_inside(body, style)
    names &= given | declared(body) | written(body)
    names -= {n for n in names if n not in given and n not in declared(body) and not any(
        s.kind == 'assign' and s.target.kind == 'var' and s.target.name == n for s in body)}       # it begins in a block
    names -= loops(body)
    if not names:
        return body
    begun = set(given & names)
    element = lambda at: Node('index', at, base=Node('var', at, name=f'%box {at.name}'), index=Node('num', at, value=0))
    first = lambda at, name, value: Node('let', at, name=f'%box {name}', type=None, value=Node('array', at, items=[value or Node('num', at, value=0)]))

    def change(node, names):
        if node.__class__ is list:
            return [change(x, names) for x in node]
        if node.__class__ is tuple or node.__class__ is not Node:
            return node
        if node.kind == 'var':
            return element(node) if node.name in names else node
        if node.kind in ('lambda', 'local'):
            inner = names - {p[0] for p in node.tree.params} - declared(node.tree.body)
            node.tree.body = change(node.tree.body, inner)
            return node
        if node.kind == 'let' and node.name in names or node.kind == 'assign' and node.target.kind == 'var' and node.target.name in names - begun:
            name = node.name if node.kind == 'let' else node.target.name
            begun.add(name)
            made = first(node, name, node.value and change(node.value, names))
            if node.kind == 'let' and node.type.__class__ is str:
                made.type = node.type + '[]'
            return made
        for key, value in node.__dict__.items():
            if value.__class__ in (Node, list):
                node.__dict__[key] = change(value, names)
        return node

    at = body[0]
    start = [first(at, n, Node('var', at, name=n)) for n in sorted(given & names)]
    return start + change(body, names)


def loops(node):
    if node.__class__ is list:
        return {n for x in node for n in loops(x)}
    if node.__class__ is not Node:
        return set()
    return ({n for n in (node.name, node.second, *node.more) if n} if node.kind == 'for' else set()).union(*(loops(v) for v in node.__dict__.values() if v.__class__ in (Node, list)))


def before_continue(body, make):
    """Put the statements of `make()` before each `continue` of this loop, not of loops inside of it."""
    out = []
    for s in body:
        if s.kind == 'continue':
            out += make()
        elif s.kind not in ('while', 'for', 'local'):
            for key, value in s.__dict__.items():
                if value.__class__ is list and value and value[0].__class__ is Node:
                    if s.kind == 'match' and key == 'cases':
                        for case in value:
                            case.body = before_continue(case.body, make)
                    elif key in ('then', 'other', 'body'):
                        s.__dict__[key] = before_continue(value, make)
        out.append(s)
    return out


def type_of(node, params=()):
    """The type a value has at first sight, or None."""
    if node.kind == 'num':
        return 'f64' if isinstance(node.value, float) else 'i32'
    if node.kind in ('str', 'text'):
        return 'str'
    if node.kind == 'bin' and node.op == 'or' and node.right.kind in ('num', 'str', 'text', 'array', 'map', 'set', 'new_array'):       # name or "nobody"
        return type_of(node.right, params)
    if node.kind == 'bool' or node.kind == 'bin' and node.op in COMPARE + ('and', 'or'):
        return 'bool'
    if node.kind == 'un':
        return 'bool' if node.op == 'not' else type_of(node.operand, params)
    if node.kind == 'array':
        item = type_of(node.items[0], params) if node.items else None
        return item and item + '[]'
    if node.kind == 'new_array':
        return node.item + '[]' if node.item != 'bytes' else 'ptr'
    if node.kind == 'var':
        if node.name in ('True', 'False'):
            return 'bool'
        return next((p[1] for p in params if p[0] == node.name), None)
    if node.kind == 'bin':
        a, b = type_of(node.left, params), type_of(node.right, params)
        return 'f64' if 'f64' in (a, b) else a or b
    if node.kind == 'call' and 'target' not in node.__dict__ and (node.name[:1].isupper() or '<' in node.name):
        return node.name.replace('new_map<', 'Map<')


class FunctionParser:
    static = False          # does `static` stand before the method that is read?

    def __init__(self, tokens, types=None, indented=False, pos=0):
        self.tokens, self.pos, self.depth, self.tok = tokens, pos, 0, tokens[pos]
        self.strict = False
        self.style = getattr(tokens, 'style', '') or ('py' if indented and getattr(tokens, 'colons', False) else '')      # `if x:` with a block that has no end
        self.own = ()              # names that other languages have for numbers, but this file for a struct of its own
        self.owner = None          # the struct whose function is read
        self.steps = []            # what has to run before the statement that is read: the n += 1 of xs[n++]
        self.began = pos           # where that statement begins
        self.yields = False        # `yield` in the function that is read
        self.parts = []            # for ({ name, age }) => ...: the variables that its body begins with
        self.kotlin = getattr(tokens, 'kotlin', False)
        self.indented = indented    # blocks end where the lines stand further left again, as in Python; an `end` there does no harm
        self.columns = {t.line: t.col for t in reversed(tokens)} if indented else None      # where each line begins
        self.arrows = getattr(tokens, 'arrows', True)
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
        if self.tok.type == 'name' and self.tok.value in words and not self.tok.nl and (self.tokens[self.pos + 1].nl or self.tokens[self.pos + 1].type == '{'):
            self.next()

    def after(self, count=1):
        """The token `count` places after this one."""
        return self.tokens[min(self.pos + count, len(self.tokens) - 1)]

    def one(self, kind, at=None, **attrs):
        return Node(kind, at or self.tok, **attrs)

    def unexpected(self, t):
        self.error(f"Unexpected '{t.value}'", habits.BETWEEN.get(t.value) or
                   "one statement on a line; float(x), int(x) and str(x) convert", t)

    def name(self, what):
        t = self.tok
        if t.type in KEYWORDS:
            self.error(f"'{t.value}' is a keyword and cannot be a {what}", "choose another name")
        return self.expect('name', f"a {what}")

    # --- top level ---
    def parse_program(self):
        """Return (declarations, top-level statements)."""
        declarations, top, arrows = [], [], []
        while self.tok.type != 'eof':
            t = self.tok.type
            if t == 'name':
                self.leave_out()
                t = self.tok.type
                if self.tok.value in ('import', 'from', 'enum') and self.parse_foreign(declarations):
                    continue
                if self.tok.value in ('package', 'using', 'namespace') and self.after().type == 'name' and not self.after().nl:       # package main
                    line = self.tok.line
                    while self.tok.line == line and self.tok.type != 'eof':
                        self.next()
                    continue
                if self.tok.value == 'impl' and self.after().type == 'name':
                    declarations += self.parse_impl()
                    continue
                if self.tok.value == 'type' and self.after().type == 'name' and self.after(2).type == 'struct':           # type Point struct {
                    word, name, struct = self.tok, self.after(), self.after(2)
                    self.tokens[self.pos:self.pos + 3] = [Token('struct', 'struct', word.line, word.col, word.end, True), name, Token('nothing', '', struct.line, struct.col, struct.end, False)]
                    self.tokens.pop(self.pos + 2)
                    self.tok = self.tokens[self.pos]
                elif self.starts_typed():                                      # int add(int a, int b) {
                    declarations.append(self.parse_typed())
                    continue
                t = self.tok.type
            if t in ('fn', 'extern', 'const', 'global', 'struct', 'use'):
                if t == 'fn' and self.after().type == '(':                            # func (p Point) Sum() int
                    declarations.append(self.parse_receiver())
                    continue
                start = self.pos
                declarations.append(getattr(self, 'parse_' + {'fn': 'function'}.get(t, t))())
                last = declarations[-1]
                if last.kind in ('group', 'multi'):
                    top += [declarations.pop()]
                    continue
                if last.kind == 'let' or t == 'const' and last.kind == 'const' and top and self.mentions(last.value, top):      # const n = f(x): known only when it runs
                    last.kind = 'let'
                    last.__dict__.setdefault('type', None)
                    top += self.steps
                    self.steps = []
                    top.append(declarations.pop())
                    if last.value is not None and last.value.kind == 'lambda':
                        arrows.append((last, start))
                    continue
                if t == 'global' and top and calls(last.value):     # calculated here, not before the first statement
                    last.placed = True
                    top.append(Node('assign', last, target=Node('var', last, name=last.name), value=copy.deepcopy(last.value)))
                if t == 'struct':
                    declarations += last.__dict__.pop('methods')
                    for name, value in last.__dict__.pop('constants'):
                        kind = 'const' if name.isupper() or self.strict else 'global'
                        declarations.append(Node(kind, last, name=f'{last.name}.{name}', value=value, **({} if kind == 'const' else {'type': None})))
                while t == 'use' and not self.tok.nl and (self.tok.type == 'str' or self.accept(',')):      # use "std/3d" "std/film"
                    declarations.append(Node('use', self.tok, path=self.expect('str', 'a file name in quotes').value))
            elif t == 'name' and self.tok.value == 'test' and self.starts_check():
                declarations.append(self.parse_test())
            elif t == 'end':
                self.error("'end' without a block to close", "remove it, or check for an extra 'end' above")
            else:
                start = self.pos
                node = self.parse_statement()
                if node.kind in ('let', 'assign') and node.value is not None and node.value.kind == 'lambda':
                    arrows.append((node, start))
                top += node.body if node.kind == 'group' else [node]
        for node, start in arrows:                              # const area = (r) => r * r, never changed: a function as any other
            name = node.name if node.kind == 'let' else node.target.name if node.target.kind == 'var' else None
            if name and sum(n.kind == 'let' and n.name == name or n.kind == 'assign' and n.target.kind == 'var' and n.target.name == name for n in top) == 1 and name not in [
                    n for x in top if x is not node for n in written(x, True)] and name not in [d.__dict__.get('name') for d in declarations]:
                top.remove(node)
                declarations.append(self.named_arrow(node, name, start))
        return declarations, top

    def named_arrow(self, node, name, start):
        tree = node.value.tree
        tree.name, tree.generics, tree.style = name, (), self.style
        tree.params = [(n, self.types.get('$' + n) or t or 'i32', at) for n, t, at in tree.params]
        tree.loose = () if any(n in tree.loose and '$' + n in self.types for n, _, _ in tree.params) else tuple(n for n, _, _ in tree.params if n in tree.loose)
        tree.source = self.tokens, start, 'arrow', self.indented
        return tree

    def parse_arrow(self):
        """The same once more, when it is compiled."""
        start = self.pos
        node = self.parse_const() if self.tok.type == 'const' else self.parse_statement()
        return self.named_arrow(node, node.name if node.kind == 'let' else node.target.name, start)

    def grows(self, name):
        """Does this file change how many elements the list has?"""
        tokens = self.tokens
        return any(t.value == name and t.type == 'name' and (tokens[i + 1].type == '.' and tokens[i + 2].value in GROWING or tokens[i + 1].type == '(' and False or
                                                             i > 1 and tokens[i - 1].type == '(' and tokens[i - 2].value in ('push', 'pop')) for i, t in enumerate(tokens[:-2]))

    def mentions(self, value, top):
        """Does this value use a variable that the main program has set?"""
        names = {s.name for s in top if s.kind == 'let'} | {s.target.name for s in top if s.kind == 'assign' and s.target.kind == 'var'}

        def uses(node):
            return any(map(uses, node)) if node.__class__ is list else node.__class__ is Node and (
                node.kind == 'var' and node.name in names or any(uses(v) for v in node.__dict__.values() if v.__class__ in (Node, list)))
        return uses(value)

    def closing(self, place, opening='(', closing=')'):
        """The place after the bracket that closes the one at `place`."""
        depth = 0
        while self.tokens[place].type != 'eof':
            kind = self.tokens[place].type
            depth += (kind == opening) - (kind == closing)
            place += 1
            if not depth:
                break
        return place

    def starts_typed(self):
        """int add(int a, int b) { ... } as in C, Java and C#"""
        t, name, opening = self.tok, self.after(), self.after(2)
        shift = 0
        if name.type == '[' and opening.type == ']':               # int[] numbers() {
            name, opening, shift = self.after(3), self.after(4), 2
        return t.type == name.type == 'name' and opening.type == '(' and not name.nl and opening.col == name.end and \
            t.value not in habits.WORDS.keys() - set(habits.SIMPLE) - {'void'} and self.tokens[self.closing(self.pos + 2 + shift)].type == '{'

    def parse_typed(self, owner=None):
        at = self.tok
        ret = self.parse_type()
        if owner:
            return self.parse_method(*owner, ret=ret)
        name = self.name('function name').value
        start = self.pos - 1
        node = self.parse_function_rest(at, name, ret=ret)
        node.generics, node.source = (), (self.tokens, start, ('typed', ret), self.indented)
        return node

    def parse_receiver(self):
        """func (p *Point) Move(dx int) { ... }: a function that belongs to Point."""
        start = self.pos
        at = self.next()
        self.next()
        self_ = self.name('name').value
        owner = self.parse_type()
        self.expect(')')
        name = self.name('function name').value
        node = self.parse_function_rest(at, f'{owner.lower()}_{name}')
        node.params.insert(0, (self_, owner, at))
        node.generics, node.source = (), (self.tokens, start, 'receiver', self.indented)
        return node

    def parse_impl(self):
        """impl Point { fn sum(&self) -> i32 { ... } }"""
        self.next()
        name, out = self.parse_type(), []
        if self.accept('for'):                       # impl Display for Point
            name = self.parse_type()
        base = name.split('<')[0]
        generics = tuple((g, 'i32') for g in name[len(base) + 1:-1].split(',')) if '<' in name else ()
        self.accept(':')
        braces = self.accept('{')
        while self.tok.type not in ('}', 'end', 'eof'):
            self.leave_out()
            if self.tok.type != 'fn':
                self.error(f"Expected a function, got '{self.tok.value}'")
            out.append(self.parse_method((base, generics), name))
        self.expect('}' if braces else 'end')
        return out

    def leave_out(self):
        """Skip `export`, `public` and the like before a declaration."""
        while self.tok.type == 'name' and self.tok.value in LEAVE and not self.after().nl and not self.strict and \
                (self.after().type in ('fn', 'struct', 'const', 'let', 'global') and self.after(2).type == 'name' or self.after().value in LEAVE or self.after().value == 'enum'):
            self.next()
            self.tok.nl = True

    def parse_foreign(self, declarations):
        """import math, enum Color ...: True if this was one of them."""
        t, after = self.tok, self.after()
        if after.nl or after.type in ('=', '.', '(', '[') and not (t.value == 'import' and after.type == '(' and self.after(2).type == 'str'):
            return False
        if t.value == 'enum':
            declarations += self.parse_enum()
            return True
        words, at = [], self.pos
        if after.type == '(':                       # import ( "fmt" "os" )
            place = self.closing(self.pos + 1)
            words = [w for w in self.tokens[self.pos:place] if w.type not in ('(', ')')]
            self.pos, self.tok = place, self.tokens[place]
        else:
            while not self.tok.nl or self.pos == at:
                words.append(self.next())
        first = words[1].value if len(words) > 1 else ''
        named = [str(w.value).split('/')[0] for w in words[1:] if w.type in ('name', 'str')] if t.value == 'import' else [first]
        if first in ('java', 'javax', 'kotlin') or named and all(n in NOTHING or n.capitalize() in ('Enum',) for n in named if n != 'as'):
            return True
        std = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'std', f'{first}.ail')
        if isinstance(first, str) and re.fullmatch(r'[\w/]+', first) and os.path.isfile(std):
            declarations.append(Node('use', t, path=f'std/{first}'))
            return True
        self.error(f"'{t.value}' alone does nothing", habits.WORDS[t.value], t, 'E001')

    def parse_enum(self):
        """enum Color ... end: the constants Color.RED = 0, Color.GREEN = 1; the type is that of its values."""
        at = self.next()
        name = self.name('enum name').value
        while not self.tok.nl and self.tok.type == 'name' and self.tok.value in ('class', 'extends', 'str', 'int'):
            self.next()
        return self.finish_enum(at, name)

    def finish_enum(self, at, name):
        out, last = [], None
        self.accept(':')
        line = not self.tok.nl and self.tok.type != '{'       # enum Dir: UP, DOWN
        braces = self.accept('{')
        base = self.columns.get(at.line, 1) if self.indented else 0
        while self.tok.type not in ('end', '}', 'eof') and not (line and self.tok.nl) and not (self.indented and not braces and self.tok.nl and self.tok.col <= base):
            self.accept('const') or self.tok.value == 'case' and self.next()
            item = self.name('name of a value')
            value = self.parse_unary() if self.accept('=') else None
            if value is None:
                if last is not None and not isinstance(last.value, int):
                    self.error(f"'{item.value}' needs a value", f"write {item.value} = ...", item)
                value = Node('num', item, value=0 if last is None else last.value + 1)
            elif value.kind == 'call' and value.name == 'auto':
                value = Node('num', item, value=1 if last is None else last.value + 1)
            if value.kind not in ('num', 'str', 'bool'):
                self.error("The value of an enum is a number or a text", "for example RED = 1", value)
            last = value
            out.append(Node('const', item, name=f'{name}.{item.value}', value=value))
            self.accept(',')
        if braces:
            self.expect('}')
        elif self.tok.type == 'end' and (not line or not self.tok.nl):
            self.next()
        elif not line and not self.indented:
            self.error(f"Missing 'end' for 'enum {name}' at line {at.line}", "one name per line, then 'end'", at, 'E006')
        if not out:
            self.error("An enum needs names", "enum Color, then one name per line, then end", at)
        out.append(Node('enum', at, name=name, type=type_of(out[0].value), count=len(out)))
        return out

    def starts_check(self):
        """Is this the word of `test ...` or `assert ...`, not a variable or function with that name?"""
        t, after = self.tok, self.tokens[self.pos + 1]
        if after.nl:
            return t.value == 'test'
        if after.type in ('(', '[') and after.col == t.end:
            return False
        return after.type not in ('=', '.') and after.type not in CHANGES

    def parse_test(self):
        """test f(2) == 3 | test "name" ... end. A function that only `ail test` compiles."""
        start = self.pos
        at, t, name = self.next(), self.tok, 'test'
        after = t.type == 'str' and not t.nl and self.tokens[self.pos + 1]
        given = []
        if after and after.type == '(' and not after.nl:            # test "name" (n i32, s str): with many values
            name = f'test "{self.next().value}"'
            self.next()
            given = self.parse_params(')')[0]
        if after and (after.nl or after.type == ':'):
            name = f'test "{self.next().value}"'
        if t.nl or name != 'test':
            body = [Node('let', p, name=n, type=type_, value=Node('draw', p, of=type_, name=n)) for n, type_, p in given] + self.parse_body(at, name)
        else:
            body = [self.finish_assert(at)]
        if not self.tok.nl:
            self.error(f"Unexpected '{self.tok.value}'")
        return Node('test', at, tree=Node('fn', at, name=name + ' ' * bool(given), params=[], ret='void', body=body, is_test=True, loose=(), first={},
                                          source=(self.tokens, start, 'test', self.indented)))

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
        if self.tok.type in ('[', '{') and not self.strict:                   # const { name, age } = f()
            return self.parse_unpacked(at)
        name = self.name('constant name').value
        type_ = self.parse_open_type() if self.accept(':') or self.tok.type == 'name' else None
        self.accept('=')
        self.began = self.pos
        value = self.parse_expression()
        self.next_one(at)
        if self.steps:
            return Node('let', at, name=name, type=type_, value=value)
        if not self.strict and (calls(value) and value.kind != 'comp' and not (value.kind == 'call' and value.name[:1].isupper()) or value.kind in (
                'text', 'lambda', 'index', 'part', 'pick', 'has')):
            return Node('let', at, name=name, type=type_, value=value)
        if value.kind == 'array' and not self.strict and (self.style == 'js' or self.grows(name)):
            return Node('let', at, name=name, type=type_, value=value)
        if value.kind in ('array', 'map', 'set', 'tuple', 'comp', 'new_array') or value.kind == 'call' and value.name[:1].isupper():
            return Node('global', at, name=name, type=type_, value=value, grows=value.kind == 'array')    # const DAYS = ["Mon", "Tue"]
        return Node('const', at, name=name, value=value)

    def parse_global(self):
        if self.tokens[self.pos + 2].nl:
            self.error("This global has no value", f"write global {self.tokens[self.pos + 1].value} = 0", self.tokens[self.pos + 1])
        node = self.parse_let()
        node.kind = 'global'
        return node

    def parse_struct(self):
        """Fields, their first values, and functions that belong to it: fn show(self)."""
        whole = self.tok.line in getattr(self.tokens, 'data', ()) or self.pos and self.tokens[self.pos - 1].value == 'data'
        node = self.parse_fields_of()
        node.whole = bool(whole) and not any(m.name.endswith('___eq__') for m in node.methods)
        return node

    def parse_fields_of(self):
        at = self.next()
        name, fields, first, methods, constants = self.name('struct name').value, [], {}, [], []
        open_ = {}                  # fields whose type is only a guess: what is known of them, see friendly.vague
        generics = self.parse_generics()
        if self.tok.type == '(' and not self.tok.nl and (self.after().value in ('val', 'var') or self.after(2).type == ':'):     # data class User(val name: String)
            self.next()
            while not self.accept(')'):
                if self.tok.value in ('val', 'var', 'private') and self.after().type == 'name':
                    self.next()
                field = self.name('field name').value
                self.expect(':')
                fields.append((field, self.parse_type()))
                if self.accept('='):
                    first[field] = self.parse_expression()
                self.accept(',')
            if self.tok.type != '{':
                return Node('struct', at, name=name, fields=fields, generics=generics, first=first, methods=[], starts=False, constants=[], open=open_)
        if self.tok.type == '(' and not self.tok.nl or self.tok.value in ('extends', 'implements'):   # class Color(Enum):
            parents = []
            self.next()
            while not self.tok.nl and self.tok.type not in (':', '{'):
                t = self.next()
                t.type == 'name' and parents.append(t.value)
            if any(p in ('Enum', 'IntEnum', 'StrEnum', 'Flag', 'enum') for p in parents):
                items = self.finish_enum(at, name)
                enum = items.pop()
                return Node('enum', at, name=name, type=enum.type, count=enum.count, methods=items, constants=[])
            if any(p not in ('object', 'Generic', 'T', 'NamedTuple') for p in parents):
                self.error("A struct has no parent", f"give {name} the fields of {parents[0]}, or one field: base {parents[0]}", at)
        self.accept(':')
        braces = self.accept('{')
        base = self.columns.get(at.line, 1) if self.indented else 0
        generic = f"{name}<{','.join(g for g, _ in generics)}>" if generics else name
        while True:
            if self.tok.type == '}' and braces or self.tok.type == 'end' and not braces and (not self.indented or self.tok.col == base):
                self.next()
                break
            if self.indented and not braces and self.tok.nl and self.tok.col <= base:
                break
            self.leave_out()
            begins = self.tok.nl is not False or self.tokens[self.pos - 1].type in ('{', '}', ';')
            after, then = self.after(), self.after(2)
            if self.tok.value in LEAVE and not (self.strict or after.nl or then.nl) and after.type == 'name' and then.type in (':', 'name', '=', '(', '[') and not (
                    then.type in ('=', '[') and (after.value in habits.SIMPLE or after.value[0].isupper())):           # private int x, but data str = ""
                self.next()
                after = self.after()
            if self.tok.type == 'name' and self.tok.value in ('get', 'set', 'function', 'override') and after.type == 'name' and self.after(2).type == '(':     # get area() {
                self.next()
                after = self.after()
            if self.tok.type == 'fn' and self.tok.col > at.col or self.tok.type in ('name', 'set') and after.type == '(' and begins and (
                    self.tok.value in ('constructor', 'init', '__init__') or after.col == self.tok.end and self.tokens[self.closing(self.pos + 1)].type in ('{', ':')):
                methods.append(self.parse_method((name, generics), generic, fields, first, open_))
                continue
            if self.tok.type == 'name' and self.starts_typed():                # int area() {
                methods.append(self.parse_typed(((name, generics), generic, fields, first, open_)))
                continue
            if self.tok.type == 'str' and self.tok.nl and self.after().nl:     # a text that only explains
                self.next()
                continue
            if self.tok.value == 'pass' and self.after().nl:
                self.next()
                continue
            if self.tok.type in ('eof', 'fn', 'struct'):
                self.error(f"Missing 'end' for 'struct {name}' at line {at.line}", "one field per line, then 'end'", at, 'E006')
            self.accept('let') or self.tok.value in ('var', 'val', 'mut') and not self.after().nl and self.next()
            if self.tok.value in habits.SIMPLE and self.after().type == 'name' and not self.after().nl and self.after().value not in habits.SIMPLE:    # int x
                type_ = self.parse_type()
                field = self.name('field name')
            else:
                field = self.name('field name')
                self.accept(':')
                type_ = None if self.tok.type == '=' else self.parse_open_type()
                if type_ is None and self.tok.type != '=':                                # items: list
                    type_, open_[field.value] = 'null', '?'
            if self.accept('='):
                value = self.parse_expression()
                if value.kind == 'call' and value.name == 'field' and value.args:      # field(default_factory=list)
                    if type_ == 'null':
                        type_ = None
                    value = Node('map' if getattr(value.args[0], 'value', value).__dict__.get('name') == 'dict' else 'array', value, items=[], keys=[], values=[])
                if type_ is None and value.kind != 'array' and (field.value.isupper() or self.of_class(name, field.value)):
                    constants.append((field.value, value))
                    self.accept(',')
                    continue
                if type_ is None or type_ == 'null':
                    type_, open_[field.value] = self.guess(value, field.value, ())
                first[field.value] = value
            fields.append((field.value, type_))
            self.accept(',')
        starts = next((m for m in methods if m.name == f'{name.lower()}_init'), None)
        return Node('struct', at, name=name, fields=fields, generics=generics, first=first, methods=methods, starts=starts is not None, constants=constants, open=open_)

    def of_class(self, name, field):
        """Dog.count is a variable of the class, if nobody says self.count"""
        ends = [self.tokens[i - 2].value for i, t in enumerate(self.tokens) if i > 1 and t.value == field and self.tokens[i - 1].type == '.']
        return bool(ends) and set(ends) == {name}

    def guess(self, value, name, params):
        """The type of a field that starts with `value`, and what that leaves open."""
        from friendly import vague
        if value.kind == 'bin' and value.op == 'or' and value.right.kind in ('array', 'map', 'set'):         # goods or {}
            value = value.right
        open_, type_ = vague(value), type_of(value, params)
        if value.kind == 'var' and value.name in [p[0] for p in params]:
            return type_ or 'i32', '?'                      # as open as the parameter
        if value.kind == 'array' and not value.items:
            return (self.pushed(name, params) or 'i32') + '[]', '?[]'
        if value.kind == 'map' and not value.keys or value.kind == 'call' and value.name in ('dict', 'defaultdict', 'Map', 'HashMap') and not value.args:
            return 'Map<str,i32>', 'Map<?k,?>'
        if value.kind in ('set', 'map') or value.kind == 'call' and value.name in ('set', 'Set') and not value.args:
            return ('Map<i32,bool>', 'Map<?,*>') if value.kind != 'map' else ('Map<str,i32>', 'Map<?k,?>')
        return type_ or 'null', open_ if type_ else '?'

    def parse_method(self, owner, generic, fields=None, first=None, open_=None, ret=None):
        """A function inside of a struct: fn move(self, dx) of Point is point_move(self Point, dx)."""
        name, generics = owner
        start = self.pos
        at = self.next() if self.tok.type == 'fn' else self.tok
        word = self.next().value if self.tok.type in KEYWORDS else self.name('function name').value
        starts = word in ('init', '__init__', 'constructor', '_init')
        own = 'init' if starts else {'__str__': 'text', '__repr__': 'text', 'toString': 'text', '__len__': 'len'}.get(word, word)
        extra = self.parse_generics()
        before, self.owner, self.types = self.owner, generic, {**self.types, 'Self': generic}
        place = start - 1                                   # static async load(x) {: also when the function is read once more
        while self.tokens[place].value in LEAVE and self.tokens[place].value != 'static':
            place -= 1
        self.static = self.tokens[place].value == 'static'
        node = self.parse_function_rest(at, f'{name.lower()}_{own}', generic, ret=ret, starts=starts)
        self.owner = before
        node.generics = generics + extra
        if starts:
            node.open = {}
            node.body = [p for s in node.body for p in (s.body if s.kind == 'group' else [s])]
            if node.loose:                               # their types are those of the values given somewhere: Dog("Rex", 3)
                found, params = self.values_given(name, len(node.params) - 1), []
                for i, (n, t, p) in enumerate(node.params):
                    if n in node.loose and '$' + n not in self.types:
                        value = node.first.get(n)
                        t = found.get(i - 1) or value and type_of(value) or ('null' if value else 'i32')
                    if n in node.loose:
                        node.open[n] = '?n' if t in ('i32', 'f64') and (i - 1 in found or n in node.first) else '?'
                    params.append((n, t, p))
                node.params, node.loose = params, ()
            for s in node.body:
                t = s.__dict__.get('target')
                if s.kind == 'assign' and t is not None and t.kind == 'field' and t.base.kind == 'var' and t.base.name == node.params[0][0] and fields is not None \
                        and t.name not in [f for f, _ in fields]:
                    type_ = s.__dict__.get('declared')
                    if not type_:
                        type_, what = self.guess(s.value, t.name, node.params)
                        if what and not (s.value.kind == 'var' and s.value.name in [p[0] for p in node.params] and s.value.name not in node.open):
                            open_[t.name] = what
                    fields.append((t.name, type_))
            node.ret = generic
            node.body.append(Node('ret', at, value=Node('var', at, name=node.params[0][0])))
        node.source = self.tokens, start, (owner, generic, None, None, None, ret), self.indented
        return node

    def values_given(self, name, count):
        """The types of the values in the calls name(...) of this file, by place, as far as they are plain to see."""
        found = {}
        for i, t in enumerate(self.tokens):
            if t.value == name and t.type == 'name' and self.tokens[i + 1].type == '(' and self.tokens[i - 1].type not in ('struct', 'fn'):
                try:
                    values = self.another(self.tokens, i + 1).parse_list('(', ')')
                except AilError:
                    continue
                for place, value in enumerate(values[:count]):
                    type_ = type_of(value)
                    if type_ and (place not in found or type_ == 'f64'):
                        found[place] = type_
        return found

    def pushed(self, name, types):
        for i, t in enumerate(self.tokens[:-4]):
            if t.type == '.' and self.tokens[i + 1].value == name and self.tokens[i + 2].type == '.' and self.tokens[i + 3].value in ('append', 'push') \
                    and self.tokens[i + 4].type == '(':
                try:
                    type_ = type_of(self.another(self.tokens, i + 4).parse_list('(', ')')[0], types)
                except (AilError, IndexError):
                    continue
                if type_:
                    return type_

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

    @staticmethod
    def type_name(name):
        """Is it a type in `fun half(x: Double): Double = x / 2`? But fn reset(): count = 0 gives a variable a value."""
        return name in TYPE_ALIASES or name in FOREIGN_TYPES or name in habits.SIMPLE or name[0].isupper() and not name.isupper()

    def another(self, tokens, pos=0):
        parser = FunctionParser(tokens, self.types, pos=pos)
        parser.own = self.own
        return parser

    def foreign(self, name):
        """Int of Kotlin, usize of Rust, unless the file has a struct with that name."""
        return name not in self.own and not self.strict and FOREIGN_TYPES[name]

    def parse_open_type(self, sized=False):
        """A type, or None for words such as `list` that leave open of what."""
        type_ = self.parse_type(sized)
        return None if type_ in BARE and type_ not in self.types.values() and not self.strict else type_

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
        if self.tok.type == '(':  # (fn(i32) i32)[] is an array of functions; (i32, str) two values
            self.next()
            base = [self.parse_type()]
            while self.accept(','):
                base.append(self.parse_type())
            base = base[0] if len(base) == 1 else self.tuple_type(base)
            end = self.expect(')').end
            t = None
        elif self.tok.type == '[':  # []i32 and [i32]
            self.next()
            base = None if self.tok.type == ']' else self.parse_type()
            end = self.expect(']').end
            base = (base or self.parse_type()) + '[]'
            end = self.tokens[self.pos - 1].end
            t = None
        else:
            if self.tok.type in ('*', '&'):                    # *Point, &str
                self.next()
                self.tok.value == 'mut' and self.next()
            elif self.tok.type == 'set' and self.after().type != 'name' or self.tok.type == 'str' and re.fullmatch(r'[^\W\d]\w*', self.tok.value) and not self.strict:    # "Node"
                self.tok = Token('name', self.tok.value, self.tok.line, self.tok.col, self.tok.end, self.tok.nl)
            t = self.expect('name', 'a type', "types: i32, i64, f64, f32, bool, str, ptr, a struct, T[], T[N], bytes[N], fn(T) T")
            base, end = self.types.get(t.value) or TYPE_ALIASES.get(t.value) or t.value in FOREIGN_TYPES and self.foreign(t.value) or NO_VALUE.get(t.value, t.value), t.end
            if self.tok.type == '[' and self.tok.col == end and not self.tok.nl and self.after().type != ']' and (
                    t.value in LISTS or t.value in MAPS or t.value in ('Optional', 'tuple', 'Tuple', 'Callable')):     # list[int]
                self.next()
                if t.value == 'Callable':
                    self.expect('[')
                    types = []
                    while not self.accept(']'):
                        types.append(self.parse_type())
                        self.accept(',')
                    self.expect(',')
                    base = f"fn({','.join(types)}){self.parse_type()};"
                    end = self.expect(']').end
                else:
                    types = [self.parse_type()]
                    while self.accept(','):
                        types.append(self.parse_type())
                    end = self.expect(']').end
                    if t.value == 'map' and len(types) == 1:    # map[str]i32
                        types.append(self.parse_type())
                        end = self.tokens[self.pos - 1].end
                    types = ['i32' if x == 'number' else x for x in types]
                    base = types[0] + '[]' if t.value in LISTS else types[0] if t.value == 'Optional' else self.tuple_type(types) \
                        if t.value in ('tuple', 'Tuple') else f"Map<{','.join(types)}>"
            elif self.tok.type == '<' and self.tok.col == end and not self.tok.nl:
                types, end = self.parse_type_list()
                types = re.sub(r'\bnumber\b', 'i32', types)
                base = types[1:-1] + '[]' if t.value in LISTS and ',' not in types else ('Map' if t.value in MAPS else base) + types
        while t is not None and self.tok.type in ('*', '&') and not self.strict and not self.tok.nl and self.after().type in ('name', '*', ')', ','):          # char* name, Node* next
            end = self.next().end
            base = 'str' if t.value == 'char' else base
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
        if self.tok.type == '|' and self.after().value in ('None', 'null') and not self.tok.nl:    # str | None
            self.next(), self.next()
        return base

    @staticmethod
    def tuple_type(types):
        return f"Tuple{len(types)}<{','.join(types)}>"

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
        node.source = self.tokens, start, None, self.indented
        return node

    def parse_params(self, closing, owner=None, untyped='i32'):
        """The parameters up to `closing`: ((name, type, token), ...), the names without a type, and the values of those that may be left out."""
        params, loose, first = [], [], {}
        self.depth += 1
        while not self.accept(closing):
            if self.tok.type == '&':        # &self, &mut self
                self.next()
            if self.tok.value in ('mut', 'let', 'var', 'const') and self.after().type == 'name':
                self.next()
            type_ = None
            if self.tok.value in habits.SIMPLE and self.after().type in ('name', '[') and self.after().value not in habits.SIMPLE:    # int x
                type_ = self.parse_type()
            if not self.strict and self.tok.type in ('*', '/') and self.after().type in (',', closing):      # Python: what follows is given by name
                self.next()
                self.accept(',')
                continue
            rest = not self.strict and untyped and self.tok.type in ('*', '...') and self.after().type == 'name' and self.next()
            if self.tok.type in ('*', '**', '...') and self.after().type == 'name':
                self.error("A function has a fixed number of parameters", "take an array: fn total(xs i32[])")
            if self.tok.type in ('{', '[') and not self.strict:                        # ({ name, age }) => ..., ([key, value]) => ...
                t, fields = self.tok, self.parse_fields()
                p = Token('name', f'%given{len(params)}', t.line, t.col, t.end, t.nl)
                self.parts += self.take_fields(fields, p.value, t)
            else:
                p = self.name('parameter name')
            if owner and not params and p.value in ('self', 'this'):
                type_ = owner
                if self.accept(':'):
                    self.parse_type()
            elif not type_ and closing != ':' and (self.accept(':') or self.tok.type in ('name', 'fn', '(', '[', '*', '&')):
                type_ = self.parse_open_type()
            if rest:                                                                    # *nums, ...nums: an array of all that follow
                if type_ and rest.type == '...' and type_[-2:] == '[]':
                    type_ = type_[:-2]
                first[p.value] = Node('rest', p)
                if not type_:
                    loose.append(p.value)
                type_ = self.types.get('$' + p.value, 'i32[]') if not type_ else type_ + '[]'
            elif self.accept('='):
                value = first[p.value] = self.parse_expression()
                if not type_ and not self.strict:
                    loose.append(p.value)
                    type_ = self.types.get('$' + p.value, type_of(value) or ('null' if value.kind == 'var' else 'i32'))
                    if value.kind == 'array' and not value.items:
                        type_ = self.types.get('$' + p.value, 'i32[]')
            elif first and closing == ')' and p.value not in first and not any(v.kind == 'rest' for v in first.values()):
                if self.style != 'js':
                    self.error(f"'{p.value}' needs a value too, as one before it has one", "put the parameters that have values last", p)
                first[p.value] = Node('var', p, name='null')
                if not type_:
                    loose.append(p.value)
                    type_ = self.types.get('$' + p.value, 'null')
            if not type_:
                loose.append(p.value)
                type_ = self.types.get('$' + p.value, untyped)
            params.append((p.value, type_, p))
            if self.tok.type != closing:
                self.expect(',', f"',' or '{closing}'")
        self.depth -= 1
        return params, tuple(loose), first

    def parse_fields(self):
        """{ name, age: years } of a parameter or loop: [(field, variable), ...]"""
        closing = '}' if self.next().type == '{' else ']'
        fields, place = [], 0
        while not self.accept(closing):
            place += 1
            if closing == ']' and self.accept(','):                                # [, price]
                continue
            t = self.name('field name')
            fields.append((t if closing == '}' else place - 1, self.name('variable name') if self.accept(':') else t, self.parse_expression() if self.accept('=') else None))
            if self.tok.type != closing:
                self.expect(',', f"',' or '{closing}'")
        return fields

    @staticmethod
    def take_fields(fields, whole, at):
        out = []
        for t, name, other in fields:
            value = Node('index', name, base=Node('var', name, name=whole), index=Node('num', name, value=t)) if t.__class__ is int else Node('field', t, base=Node('var', t, name=whole), name=t.value)
            out.append(Node('let', at, name=name.value, type=None, value=Node('bin', name, op='??', left=value, right=other, augmented=False) if other else value))
        return out

    def beginning(self, read):
        """What `read()` gives, and the variables that the parameters taken apart by it make."""
        outer, self.parts = self.parts, []
        found = read()
        parts, self.parts = self.parts, outer
        return found, parts

    def parse_function_rest(self, at, name, owner=None, untyped='i32', arrow=False, ret=None, starts=False):
        params, loose, first, parts = [], (), {}, []
        if self.tok.type == '(' and not self.tok.nl:
            self.next()
            (params, loose, first), parts = self.beginning(lambda: self.parse_params(')', owner, untyped))
            while self.tok.type == '(' and not self.tok.nl and self.after().type == self.after(2).type == 'name':      # fn add (a i32) (b i32)
                self.next()
                params += self.parse_params(')')[0]
        if owner and (not params or params[0][1] != owner):     # void show() { ... this.x ... }
            place, word = self.pos, None
            last = self.closing(place, '{', '}') if self.tok.type == '{' else len(self.tokens)
            while place < last and self.tokens[place].type not in ('fn', 'eof', 'struct') and not (self.tokens[place].nl and self.tokens[place].col <= at.col):
                if self.tokens[place].value in ('this', 'self'):
                    word = self.tokens[place].value
                    break
                if self.tokens[place].type == 'text' and re.search(r'\{[^{}]*\bthis\b', self.tokens[place].value):         # `${this.name}`
                    word = 'this'
                    break
                place += 1
            if starts or not self.static and (word or self.style == 'js' and at.type != 'fn'):            # two() { return 2; }
                params.insert(0, (word or 'this', owner, at))
            self.static = False
        self.accept('->') or self.tok.type == ':' and self.after().type in ('name', '[') and not self.after().nl and (
            self.after(2).type in ('{', '[', '<') or self.after(2).type == '=' and self.type_name(self.after().value)) and self.next()   # f(): number {
        if not ret and self.tok.type in ('name', 'fn', '(', '[', '*', '&', 'str') and not self.tok.nl and self.tok.value not in ('do', 'then'):
            ret = self.parse_open_type()
        if self.accept('=') or (arrow or not self.tok.nl) and self.accept('=>'):  # fn double(x) = x * 2
            if self.tok.type == '{' and self.after().nl:
                body = self.parse_braces()
            else:
                value = self.parse_expression()
                body = [Node('ret', value, value=value)]
                ret = ret or '?'
        else:
            braces = self.tok.type == '{'
            yields, self.yields = self.yields, False
            body = self.parse_body(at, 'fn ' + name)
            if self.yields:
                body, ret = self.collected(at, name, body), None
            self.yields = yields
            if parts and body is not None:
                body = parts + body
            if not self.strict and body:
                body = boxed(body, params, self.style)
            if braces and body and ret not in (None, 'void') and not starts:
                give_last(body)
        ret = ret or (('i32' if name == 'main' else '?') if returns_value(body) else 'void')
        if self.strict:                    # std says all its types
            loose, ret = (), 'i32' if ret == '?' else ret
        return Node('fn', at, name=name, params=params, ret=ret, body=body, loose=loose, first=first, generics=(), style=self.style)

    def collected(self, at, name, body):
        """A function with `yield` gives an array of all that it yields."""
        def kinds(node):
            if node.__class__ is list:
                return {k for n in node for k in kinds(n)}
            if node.__class__ is not Node or node.kind in ('lambda', 'local'):
                return set()
            if node.kind == 'ret' and node.value is None:
                node.value = Node('var', node, name='%out')
            inner = {k for v in node.__dict__.values() if v.__class__ in (Node, list) for k in kinds(v)}
            if node.kind == 'while' and node.cond.__dict__.get('value', node.cond.__dict__.get('name')) in (True, 'True') and 'yield' in inner and not inner & {'break', 'ret'}:
                self.error(f"'{name}' would never end", "a function with yield gives an array of all its values; stop at a limit that it is given", node)
            return inner | {'yield' if node.__dict__.get('yielded') else node.kind}
        kinds(body)
        out = Node('var', at, name='%out')
        return [Node('let', at, name='%out', type=None, value=Node('array', at, items=[])), *body, Node('ret', at, value=out)]

    def parse_lambda(self, params, loose, at, parts=(), first=None):
        """What follows the => or : of a function without a name."""
        if self.tok.type == '{' and (self.after().nl or not self.strict and self.after(2).type not in (':', ',', '}') and self.after().type != '}'):      # but {a: 1} is a value
            depth, self.depth = self.depth, 0
            body = self.parse_braces()
            self.depth = depth
        else:
            (steps, began), self.steps, self.began = (self.steps, self.began), [], self.pos
            value = self.parse_expression()
            body, self.steps, self.began = [*self.steps, Node('ret', value, value=value)], steps, began
        body = [*parts, *body]
        body = body if self.strict else boxed(body, params, self.style)
        tree = Node('fn', at, name='lambda', params=params, ret='?', body=body, loose=loose, first=first or {}, generics=())
        return Node('lambda', at, tree=tree)

    # --- statements ---
    def parse_block(self, opener, label, stops=()):
        """Parse up to 'end' (consumed) or one of `stops` (not consumed)."""
        if self.indented:
            return self.parse_indented(opener, stops)
        body = []
        while self.tok.type not in (stops or ('end',)):
            if self.tok.type == 'fn' and self.tok.nl and self.tok.col > opener.col:
                body.append(self.parse_local())
                continue
            if self.tok.type == 'global' and self.tok.col > opener.col and self.after(2).type == '=' and self.tok.nl:
                name = self.tokens[self.pos + 1].value
                self.error("A 'global' stands outside of functions", f"put this line above the function; inside write {name} = ... and the function changes it")
            if self.tok.type in ('eof', 'fn', 'extern', 'struct', 'use') or self.tok.type == 'global' and self.tok.col <= opener.col:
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

    def parse_indented(self, opener, stops):
        """The lines that stand further right than that of `opener`."""
        base, body = self.columns[opener.line], []
        while self.tok.type != 'eof' and (not self.tok.nl or self.tok.col > base):
            body.append(self.parse_local() if self.tok.type == 'fn' else self.parse_statement())
        if not body and not self.tok.type == 'end':
            self.error("This block is empty", "its lines stand further right", opener, 'E006')
        if not stops and self.tok.type == 'end' and self.tok.col == base:
            self.next()
        return body

    def parse_braces(self, named=False):
        """{ statements }, or { x -> statements }"""
        opener, body = self.expect('{'), []
        if named:
            self.next(), self.next()
        while not self.accept('}'):
            if self.tok.type in ('eof', 'end'):
                self.error("Missing '}' for this '{'", "", opener, 'E006')
            place = self.pos, self.tok
            try:
                body.append(self.parse_local() if self.tok.type == 'fn' else self.parse_statement())
                if self.tok.type == '}' or self.tok.nl or body[-1].kind != 'expr':
                    continue
            except AilError as e:
                problem = e
            else:
                body.pop()
                problem = None
            self.pos, self.tok = place                       # a value alone is what the block gives: { a + b }
            try:
                value = self.parse_expression()
            except AilError as e:
                raise problem or e
            if self.tok.type != '}':
                raise problem or AilError('E003', f"Unexpected '{self.tok.value}'", self.tok.line, self.tok.col)
            body.append(Node('expr', value, expr=value))
        return body

    def parse_local(self):
        """A function inside of a function."""
        tree = self.parse_function()
        if tree.generics:
            self.error("A function inside of another one cannot be generic", "put it outside", tree)
        return Node('local', tree, name=tree.name, tree=tree)

    def parse_line(self):
        """The rest of a line after ':', a statement or several with ; between them. But `if (x) a(); b();` of C and JavaScript holds one."""
        one = self.tokens[self.pos - 1].type != ':'
        body = [self.parse_statement()]
        while (self.tok.nl == 3 or self.tok.nl == 2 and not one) and self.tok.type not in ('eof', '}', 'else', 'elif', 'end'):
            body.append(self.parse_statement())
        return body

    def parse_body(self, opener, label):
        """`: statement` on the same line, or lines up to 'end', or { ... }."""
        if self.accept(':') and self.tok.nl != True:
            return self.parse_line()
        self.word('do', 'then')
        if self.tok.type == '{':
            return self.parse_braces()
        if label == 'if' and not self.tok.nl and not self.strict and self.tok.type in ('name', 'ret', 'return', 'break', 'continue', 'for', 'while'):        # else f(x);
            return self.parse_line()
        if not self.tok.nl:
            self.unexpected(self.tok)
        return self.parse_block(opener, label)

    def parse_statement(self):
        """A statement; one with n++ in it becomes several."""
        (steps, began), self.steps, self.began = (self.steps, self.began), [], self.pos
        at, node = self.tok, None
        try:
            node = self.parse_one()
        finally:
            (steps, began), self.steps, self.began = (self.steps, self.began), steps, began
        if not steps:
            return node
        if node.kind == 'while':                                           # while (n--) { ... }
            stop = Node('if', at, cond=Node('un', at, op='not', operand=node.cond), then=[Node('break', at)], other=[])
            node.cond, node.body = Node('bool', at, value=True), [*steps, stop, *node.body]
            return node
        if node.kind not in ('let', 'assign', 'expr', 'ret', 'if', 'multi', 'match', 'for'):
            self.error("++ cannot stand here", "write n += 1 on its own line", at)
        return Node('group', at, body=[*steps, node])

    def step(self, target, op, after):
        """n++ or ++n as a value: the change happens before the statement, and n++ is the value from before."""
        if target.kind not in ('var', 'field', 'index'):
            self.error("Cannot assign to this", "only variables, elements a[i] and fields p.x can be assigned", op)
        if target.kind == 'var' and any(t.type == 'name' and t.value == target.name for t in self.tokens[self.began:self.tokens.index(op) - 1]):
            self.error(f"'{target.name}' is used twice in this statement", f"write {target.name} {op.type[0]}= 1 on its own line", op)
        change = Node('assign', op, target=target, value=Node('bin', op, op=op.type[0], left=target, right=Node('num', op, value=1), augmented=True))
        if not after:
            self.steps.append(change)
            return copy.deepcopy(target)
        name = f'%n{self.pos}'
        self.steps += [Node('let', op, name=name, type=None, value=copy.deepcopy(target)), change]
        return Node('var', op, name=name)

    def gathered(self, call, base, function, start):
        """xs.reduce((all, x) => { ...; return all; }, {}) is a loop that fills a new map or list."""
        params, body = function.tree.params, function.tree.body
        if len(params) not in (2, 3) or not body or body[-1].kind != 'ret':
            return
        name, results = params[0][0], self.results_of(body)
        if self.results_of([s for s in body if s.kind in ('for', 'while')]) or any(r.value is None or r.value.kind != 'var' or r.value.name != name for r in results):
            return
        for r in results[:-1]:
            r.kind = 'continue'
            del r.value
        whole = f'%all{self.pos}'

        def renamed(node):
            if node.__class__ is list:
                for n in node:
                    renamed(n)
            elif node.__class__ is Node:
                if node.kind == 'var' and node.name == name:
                    node.name = whole
                for v in node.__dict__.values():
                    v.__class__ in (Node, list) and renamed(v)
        renamed(body)
        loop = Node('for', call, name=params[1][0], second=None, more=[], start=base, stop=None, body=body[:-1])
        if len(params) == 3:
            loop.name, loop.second = params[2][0], params[1][0]
        self.steps += [Node('let', call, name=whole, type=None, value=start), loop]
        return Node('var', call, name=whole)

    @staticmethod
    def results_of(node):
        """The return statements in it, in their order, not those of functions inside."""
        if node.__class__ is list:
            return [r for n in node for r in FunctionParser.results_of(n)]
        if node.__class__ is not Node or node.kind in ('lambda', 'local'):
            return []
        return [node] if node.kind == 'ret' else [r for v in node.__dict__.values() if v.__class__ in (Node, list) for r in FunctionParser.results_of(v)]

    def surely(self, count, op):
        if any(s.kind == 'for' for s in self.steps[count:]):
            self.error("This reduce would not always run", "give its result a name on a line of its own, above", op)
        if len(self.steps) > count:
            self.error("This ++ would not always run", "write n += 1 on its own line, inside of an if", op)

    def parse_one(self):
        t = self.tok
        handler = getattr(self, 'parse_' + {'return': 'ret'}.get(t.type, t.type), None) \
            if t.type in ('let', 'set', 'if', 'while', 'for', 'ret', 'return') else None
        if handler:
            return handler()
        if t.type in ('break', 'continue'):
            return Node(self.next().type, t)
        if t.type == 'name' and not (after := self.after()).nl | (after.type in ('=', '.', ',')):
            node = self.parse_word(t, after)
            if node:
                return node
        elif t.type == 'name' and after.nl and t.value in ('pass', 'loop', 'do', 'repeat') or t.type == 'name' and t.value in ('loop', 'do') and after.type in '{:':
            node = self.parse_word(t, after)
            if node:
                return node
        if t.type == 'global':                       # inside of a function: these names are not its own
            return self.parse_share()
        if t.type == 'const':
            self.next()
            if self.tok.type in ('[', '{'):                        # const [a, b] = f()
                return self.parse_unpacked(t)
            name = self.name('variable name').value
            type_ = self.parse_open_type() if self.accept(':') or self.tok.type == 'name' else None
            self.expect('=')
            return Node('let', t, name=name, type=type_, value=self.parse_expression())
        if t.type == '[' and not self.strict and self.starts_swap():                           # [a, b] = [b, a]
            self.next()
            targets = []
            while not self.accept(']'):
                rest = self.accept('...') or self.accept('*')
                target = self.parse_primary()
                targets.append(Node('rest', rest, target=target) if rest else target)
                self.accept(',')
            self.expect('=')
            return self.finish_multi(t, targets)
        if t.type in ('++', '--'):
            self.next()
        if t.type == 'not' and not self.strict:                                       # !ok && stop()
            short = self.short_choice(self.pos)
            if short:
                return short
        if t.type in ('name', '(', 'new'):
            start = self.pos
            if t.value == 'assert' and t.type == 'name' and self.starts_check():
                return self.finish_assert(self.next())
            target = self.parse_primary()
            op = self.tok
            if op.type in SHORT and not op.nl and not self.strict and self.after().type != op.type:                                       # n > 1 && print(n)
                short = self.short_choice(start)
                if short:
                    return short
            if t.value == 'assert' and target.kind == 'call' and op.type in POWER and not op.nl:  # assert(a + b) == c
                self.pos, self.tok = start, t
                return self.finish_assert(self.next())
            if op.type in ('||=', '&&=', '??=') and not self.strict:
                self.next()
                value = Node('bin', op, op={'||=': 'or', '&&=': 'and', '??=': '??'}[op.type], left=copy.deepcopy(target), right=self.parse_expression(), augmented=False)
                return Node('assign', t, target=target, value=value)
            if op.type == '=' or op.type in CHANGES:
                if target.kind == 'tuple' and op.type == '=':
                    self.next()
                    return self.finish_multi(t, target.items)
                if target.kind == 'part' and op.type == '=' and not self.strict and len(target.args) == 3:                   # xs[1:3] = [9]
                    self.next()
                    whole, first, last = target.args
                    return Node('expr', t, expr=Node('call', t, name='set_part', args=[
                        whole, first or Node('num', t, value=0), last or Node('call', t, name='len', args=[copy.deepcopy(whole)]), self.parse_expression()]))
                if target.kind not in ('var', 'index', 'field'):
                    self.error("Cannot assign to this", "only variables, elements a[i] and fields p.x can be assigned")
                self.next()
                value = self.parse_expression()
                if op.type != '=':
                    value = Node('bin', op, op=op.type[:-1], left=target, right=value, augmented=True)
                elif self.tok.type == '=' and value.kind in ('var', 'index', 'field') and not self.tok.nl:      # a = b = 0
                    targets = [target]
                    while self.tok.type == '=' and value.kind in ('var', 'index', 'field'):
                        self.next()
                        targets.append(value)
                        value = self.parse_expression()
                    return Node('multi', t, targets=targets, values=[value], same=True)
                elif self.tok.type == ',' and not self.tok.nl:      # t = 1, 2
                    items = [value]
                    while self.accept(','):
                        items.append(self.parse_expression())
                    value = Node('tuple', value, items=items)
                return Node('assign', t, target=target, value=value)
            if op.type in ('+', '-') and self.tokens[self.pos + 1].type == op.type and self.tokens[self.pos + 2].nl | (self.after(2).type in ('{', ')')) and not op.nl:  # i++
                self.next(), self.next()
                one = Node('num', op, value=1)
                return Node('assign', t, target=target, value=Node('bin', op, op=op.type, left=target, right=one, augmented=True))
            if op.type == ',' and not op.nl and target.kind in ('var', 'index', 'field'):
                place, targets = self.pos, [target]
                while self.accept(','):
                    if self.tok.type not in ('name', '(', '*') or self.tok.type == '*' and self.strict:
                        break
                    rest = self.accept('*')
                    targets.append(self.parse_primary())
                    if rest:
                        targets[-1] = Node('rest', rest, target=targets[-1])
                if self.accept('='):
                    return self.finish_multi(t, targets)
                self.pos, self.tok = place, op
                self.error("One variable gets one value", f"write each on its own line, or all: a, b = 1, 2")
            if target.kind == 'var':
                if op.type == ':' and self.tokens[self.pos + 1].type in ('name', 'fn', '(', '[') and not op.nl and t.nl:  # x: i32 = 5
                    self.next()
                    type_ = self.parse_open_type(sized=True)
                    if self.tok.type != '=':
                        return Node('let', t, name=target.name, type=type_, value=None)
                    self.next()
                    return Node('let', t, name=target.name, type=type_, value=self.parse_expression())
                if not t.nl:
                    self.unexpected(t)
                self.error(f"'{target.name}' alone does nothing", habits.WORDS.get(target.name) or
                           f"call it with {target.name}(...) or assign with {target.name} = ...", t, 'E001')
            if target.kind == 'field' and op.type == ':' and self.after().type in ('name', 'fn', '(', '[') and not op.nl:     # self.x: int = 5
                self.next()
                type_ = self.parse_open_type()
                self.expect('=')
                return Node('assign', t, target=target, value=self.parse_expression(), declared=type_)
            if target.kind == 'text' or target.kind == 'tuple':
                self.error("This expression's value is not used", "assign it, print it, or remove it", t, 'E014')
            return Node('expr', t, expr=target)
        if t.type == 'str' and t.nl and self.after().nl:         # a text that only explains, as in Python
            self.next()
            return Node('scope', t, body=[])
        self.error(f"Unexpected '{t.value}'", {'=': "one = in a statement; == compares", 'elif': "elif must follow an if block without 'end' before it",
                   'else': "else must follow an if block without 'end' before it", '}': "it closes nothing here",
                   'use': "put use at the top of the file"}.get(t.type, ''), error_id='E001')

    def short_choice(self, start):
        """ready && go(), n > 1 ? a() : b(): a choice that is a whole statement; None if this is something else."""
        place, steps = self.pos, len(self.steps)
        self.pos, self.tok = start, self.tokens[start]
        at = self.tok
        try:
            value = self.parse_expression()
        except AilError:
            value = None
        last = value
        while last and last.kind == 'bin' and last.op in ('and', 'or'):
            last = last.right
        if value and (value.kind == 'pick' or last is not value and last.kind in ('call', 'pick')) and (self.tok.nl or self.tok.type in ('}', ';')):
            return Node('expr', at, expr=value)
        del self.steps[steps:]
        self.pos, self.tok = place, self.tokens[place]

    def starts_swap(self):
        depth, place = 0, self.pos
        while self.tokens[place].type != 'eof':
            depth += (self.tokens[place].type == '[') - (self.tokens[place].type == ']')
            place += 1
            if not depth:
                return self.tokens[place].type == '=' and not self.tokens[place].nl
        return False

    def finish_multi(self, at, targets):
        """a, b = b, a   or   a, b = f()"""
        values = [self.parse_expression()]
        while self.accept(','):
            values.append(self.parse_expression())
        if len(values) == 1 and (values[0].kind == 'tuple' or values[0].kind == 'array' and not self.strict and len(values[0].items) == len(targets) and not any(
                i.kind == 'spread' for i in values[0].items)):
            values = values[0].items
        if any(t.kind in ('rest', 'tuple') for t in targets) and not self.strict:
            return self.take_apart(at, targets, values)
        for t in targets:
            if t.kind not in ('var', 'index', 'field'):
                self.error("Cannot assign to this", "only variables, elements a[i] and fields p.x can be assigned", t)
        if len(values) not in (1, len(targets)):
            self.error(f"{len(targets)} variables get {len(values)} values", "one for each", at)
        if not self.strict and len(values) > 1 and all(t.kind == 'field' and t.base.kind == 'var' for t in targets) and all(
                v.kind in ('num', 'str', 'bool', 'var') or v.kind in ('array', 'map') and not v.__dict__.get('items') and not v.__dict__.get('keys') for v in values):
            return Node('group', at, body=[Node('assign', at, target=t, value=v) for t, v in zip(targets, values)])            # self.left, self.right = None, None
        return Node('multi', at, targets=targets, values=values, same=False)

    def take_apart(self, at, targets, values):
        """first, *rest = xs   a, (b, c) = 1, (2, 3)"""
        number, out = lambda value: Node('num', at, value=value), []
        rest = [i for i, t in enumerate(targets) if t.kind == 'rest']
        if len(rest) > 1 or not rest and len(values) not in (1, len(targets)):
            self.error("These do not fit together", "one value for each, and at most one *rest", at)
        name = f'%whole{self.pos}'
        if len(values) == 1 or rest:
            out.append(Node('let', at, name=name, type=None, value=values[0] if len(values) == 1 else Node('array', at, items=values)))
            whole = lambda: Node('var', at, name=name)
            after = len(targets) - rest[0] - 1 if rest else 0
            values = [Node('index', at, base=whole(), index=number(i if not rest or i < rest[0] else i - len(targets))) for i in range(len(targets))]
            if rest:
                values[rest[0]] = Node('part', at, args=[whole(), number(rest[0]), number(-after) if after else None])
        for t, value in zip(targets, values):
            t = t.target if t.kind == 'rest' else t
            out.append(self.finish_split(at, t.items, value) if t.kind == 'tuple' else Node('assign', at, target=t, value=value))
        return Node('group', at, body=out)

    def finish_split(self, at, targets, value):
        if any(t.kind in ('rest', 'tuple') for t in targets):
            return self.take_apart(at, targets, value.items if value.kind == 'tuple' else [value])
        return Node('multi', at, targets=targets, values=value.items if value.kind == 'tuple' else [value], same=False)

    def parse_share(self):
        at, names = self.next(), []
        while True:
            names.append(self.name('variable name').value)
            if not self.accept(','):
                return Node('share', at, names=names)

    def parse_word(self, t, after):
        """Statements that begin with a word which is no keyword: match x, var y = 5, do ... while."""
        word = t.value
        joined = after.type in ('(', '[') and after.col == t.end
        if word == 'pass':
            self.next()
            return Node('scope', t, body=[])
        if word == 'cout' and after.type == '<<':
            self.next()
            args = []
            while self.accept('<<'):
                value = self.parse_expression(9)
                args.append(Node('str', value, value='\n') if value.kind == 'var' and value.name == 'endl' else value)
            return Node('expr', t, expr=Node('call', t, name='write', args=args))
        if word in VALUE_WORDS and after.type == 'name' and self.after(2).type == '[' and word in habits.SIMPLE + ('char',):          # int a[5] = {1, 2}
            self.next()
            type_, name = VALUE_WORDS[word] or 'i32', self.name('variable name').value
            self.next()
            size = None if self.tok.type == ']' else self.parse_expression()
            self.expect(']')
            value = self.parse_expression() if self.accept('=') else None
            if value and value.kind in ('set', 'map'):
                value = Node('array', value, items=value.__dict__.get('items') or [])
            if value and value.kind == 'str':
                type_, size = 'str', None
            elif size is None or value and value.kind == 'array' and size.kind == 'num' and len(value.items) >= size.value:
                type_ += '[]'
            else:
                type_ = type_, size
            self.next_one(t)
            return Node('let', t, name=name, type=type_, value=value)
        if word in VALUE_WORDS and after.type == 'name' and self.after(2).type in ('name', '[') and word in ('var', 'val') and not self.after(2).nl:      # var x int = 5
            self.next()
            name = self.name('variable name').value
            type_ = self.parse_open_type(sized=True)
            return Node('let', t, name=name, type=type_, value=self.parse_expression() if self.accept('=') else None)
        if word in VALUE_WORDS and after.type == 'name' and self.after(2).type in ('=', ':', ',') or word in VALUE_WORDS and after.type == 'name' and self.after(2).nl \
                and word in habits.SIMPLE or word in habits.SIMPLE and after.type == '[' and after.col == t.end and self.after(2).type == ']' and self.after(3).type == 'name':
            type_ = None
            if VALUE_WORDS[word]:
                type_ = self.parse_type()
            else:
                self.next()
            name = self.name('variable name').value
            if self.accept(':'):
                type_ = self.parse_open_type()
            value = self.parse_expression() if self.accept('=') else None
            if value and value.kind == 'set' and type_ and type_[-2:] == '[]':                 # int[] a = {1, 2}
                value = Node('array', value, items=value.items)
            self.next_one(t)
            return Node('let', t, name=name, type=type_, value=value)
        if word in ('match', 'switch') and not (joined and self.closes_line()) or word == 'when' and not self.strict and (after.type == '{' or joined and self.tokens[
                self.closing(self.pos + 1)].type == '{'):
            return self.parse_match()
        if word == 'loop' and (after.nl or after.type in ('{', ':')):
            self.next()
            return Node('while', t, cond=Node('bool', t, value=True), body=self.parse_body(t, 'loop'))
        if word in ('do', 'repeat') and (after.nl or after.type in ('{', ':')):
            return self.parse_do()
        if word == 'nonlocal':
            node = self.parse_share()
            return Node('scope', t, body=[], outer=node.names)
        if word == 'delete' or word == 'del':                                  # del m[key], delete m.key; there is nothing to do for memory
            self.next()
            if self.tok.type == '[' and self.after().type == ']':
                self.next(), self.next()
            out = []
            while True:
                target = self.parse_primary()
                if target.kind == 'field' and word == 'delete':
                    target = Node('index', target, base=target.base, index=Node('str', target, value=target.name))
                if target.kind in ('index', 'part'):
                    out.append(Node('delete', t, target=target))
                if not self.accept(','):
                    return Node('scope', t, body=out)
        if word == 'yield' and after.type not in ('=', '.', '[') and not joined and not self.strict:
            self.next()
            self.yields = True
            out = Node('var', t, name='%out')
            if self.tok.value == 'from' and not self.after().nl:
                self.next()
                return Node('assign', t, target=out, value=Node('bin', t, op='+', left=out, right=Node('call', t, name='list', args=[self.parse_expression()]), augmented=True))
            value = self.parse_expression()
            if self.tok.type == ',' and not self.tok.nl:
                value = Node('tuple', value, items=[value])
                while self.accept(','):
                    value.items.append(self.parse_expression())
            return Node('expr', t, expr=Node('call', t, name='push', args=[out, value], yielded=True))

    def closes_line(self):
        """Does the bracket after this word end the line? Then it is a call."""
        depth, place = 0, self.pos + 1
        while self.tokens[place].type != 'eof':
            kind = self.tokens[place].type
            depth += (kind in ('(', '[')) - (kind in (')', ']'))
            place += 1
            if not depth:
                return self.tokens[place].nl and self.tokens[place].value not in ('case', 'when', 'default') and self.tokens[place].type != '{' \
                    or self.tokens[place].type in ('=', '.')
        return True

    def wrapped(self):
        """A value, perhaps in { }."""
        braces = self.accept('{')
        depth, self.depth = self.depth, 0 if braces else self.depth
        value = self.parse_expression()
        self.depth = depth
        braces and self.expect('}')
        return value

    def opens_choice(self):
        """match x { ... }: is there a { on this line, before anything else could end it?"""
        place, depth = self.pos + 1, 0
        while not self.tokens[place].nl and self.tokens[place].type != 'eof':
            kind = self.tokens[place].type
            if kind == '{' and not depth:
                return True
            depth += (kind in ('(', '[')) - (kind in (')', ']'))
            if depth < 0 or kind in (',', '=') and not depth:
                return False
            place += 1
        return False

    def starts_case(self):
        t, after = self.tok, self.after()
        if t.type != 'name' or not (t.nl or self.tokens[self.pos - 1].type in ('{', ',', ':')):
            return False
        if t.value == 'default' or t.value == '_':
            return after.type in (':', '=>', '->') or t.value == 'default' and after.nl
        return t.value in ('case', 'when') and after.type not in ('=', '.', ':') and not after.nl

    def parse_match(self):
        """match x, then case 1: ..., case 2, 3: ..., else: ..., end. Also switch, and arms such as 1 => ..."""
        at = self.next()
        bare = self.tok.type == '{'                                      # switch { case x > 5: ... }
        subject = Node('bool', at, value=True) if bare else self.parse_expression()
        ranges = []

        def value_of():
            value = self.parse_expression(pick=False) if bare else self.parse_expression(6)
            if self.tok.type == '..' and not self.strict:                # 90..=100 => ...
                ranges.append(value)
                return self.within(value)
            return value
        self.accept(':')
        self.word('in', 'do', 'of')
        braces = self.accept('{')
        base = self.columns[at.line] if self.indented else 0
        cases, other = [], None
        over = lambda: self.tok.type in ('eof', '}') or self.tok.type == 'end' or self.indented and not braces and self.tok.nl == True and (
            self.tok.col < base or self.tok.col == base and not (self.starts_case() or self.tok.type == 'else'))
        while not over():
            t, values = self.tok, []
            if self.starts_case() and t.value in ('default', '_') or t.type == 'else':
                self.next()
            elif self.starts_case():
                self.next()
                while True:
                    values.append(value_of())
                    if not (self.accept(',') or self.accept('|') or self.accept('or')):
                        break
                if self.tok.type == 'if' and not self.tok.nl:       # on the next line it is the first statement
                    self.error("A case has no condition", "use if and elif", self.tok)
                if len(values) == 1 and values[0].kind == 'var' and values[0].name == '_':
                    values = []
            else:                                   # 1, 2 => statement
                while True:
                    values.append(value_of())
                    if not (self.accept(',') or self.accept('|')):
                        break
                if self.tok.type not in ('=>', '->'):
                    self.error(f"Expected 'case', got '{t.value}'", "case 1: ..., case 2, 3: ..., else: ...", t)
            arrow = self.accept('=>') or self.accept('->')
            arrow or self.accept(':')
            self.word('then')
            if self.tok.type == '{':
                body = self.parse_braces()
            elif arrow and not self.tok.nl:
                body = [self.parse_statement()]
            else:
                body = []
                while not over() and not self.starts_case() and self.tok.type != 'else' and not (self.indented and self.tok.nl == True and self.tok.col <= self.columns[t.line]):
                    body.append(self.parse_statement())
            self.accept(',')
            if at.value == 'switch' and body and body[-1].kind == 'break':      # as in C; here a case ends by itself
                body.pop()
            if values:
                cases.append(Node('case', t, values=values, body=body))
            else:
                other = body
        if braces:
            self.expect('}')
        elif self.tok.type == 'end' and (not self.indented or self.tok.col == base):
            self.next()
        elif not self.indented:
            self.error(f"Missing 'end' for '{at.value}' at line {at.line}", "every match closes with 'end'", at, 'E006')
        if not ranges:
            return Node('match', at, subject=subject, cases=cases, other=other or [])
        name, other = f'%subject{self.pos}', other or []
        self.steps.append(Node('let', at, name=name, type=None, value=subject))
        for case in reversed(cases):
            other = [Node('if', case, cond=self.one_of(Node('var', case, name=name), case.values), then=case.body, other=other)]
        return other[0]

    def within(self, low):
        """The rest of 90..=100 or 90..100 in a case."""
        self.next()
        last = self.accept('=')
        return Node('within', low, low=low, high=self.parse_expression(6), last=bool(last))

    @staticmethod
    def one_of(subject, values):
        """Is `subject` one of these values or in one of these ranges?"""
        found = None
        for v in values:
            test = lambda op, left, right: Node('bin', v, op=op, left=left, right=right, augmented=False)
            x = lambda: copy.deepcopy(subject)
            same = test('and', test('<=', v.low, x()), test('<=' if v.last else '<', x(), v.high)) if v.kind == 'within' else test('==', x(), v)
            found = Node('bin', v, op='or', left=found, right=same, augmented=False) if found else same
        return found

    def parse_choice(self):
        """match n { 1 | 2 => "a", _ => "b" } as a value; also when (n) { 1 -> "a"; else -> "b" }"""
        at = self.next()
        subject = None if self.tok.type == '{' else self.parse_expression()
        if subject and subject.kind not in ('var', 'num', 'str', 'field'):
            self.steps.append(Node('let', at, name=f'%subject{self.pos}', type=None, value=subject))
            subject = Node('var', at, name=self.steps[-1].name)
        self.expect('{')
        depth, self.depth, arms, other = self.depth, 0, [], None
        while not self.accept('}'):
            if self.tok.type == 'else' or self.tok.value in ('_', 'default') and self.after().type in ('=>', '->'):
                condition = self.next() and None
            else:
                values = []
                while True:
                    value = self.parse_expression(6) if subject else self.parse_expression(pick=False)
                    values.append(self.within(value) if subject and self.tok.type == '..' else value)
                    if not (self.accept(',') or self.accept('|')):
                        break
                condition = self.one_of(subject, values) if subject else values[0]
            self.accept('=>') or self.expect('->', "'=>' or '->'", 'match n { 1 => "a", _ => "b" }')
            value = self.wrapped()
            self.accept(',')
            if condition:
                arms.append((condition, value))
            else:
                other = value
        self.depth = depth
        if other is None:
            self.error("This choice says nothing for other values", "end it with _ => value, or else -> value", at)
        for condition, value in reversed(arms):
            other = Node('pick', at, cond=condition, left=value, right=other)
        return other

    def parse_do(self):
        """do ... while x < 3, repeat ... until x > 2"""
        at = self.next()
        ends = 'while' if at.value == 'do' else 'until'
        self.accept(':')
        if self.tok.type == '{':
            body = self.parse_braces()
        else:
            body, base = [], self.columns[at.line] if self.indented else at.col
            while not (self.tok.nl and self.tok.col <= base and (self.tok.type in ('while', 'end') or self.tok.value == 'until')):
                if self.tok.type == 'eof':
                    self.error(f"Missing '{ends}' for '{at.value}' at line {at.line}", f"{at.value} ... {ends} condition", at, 'E006')
                body.append(self.parse_statement())
            self.accept('end')
        word = self.next()
        if word.value not in ('while', 'until'):
            self.error(f"Expected '{ends}', got '{word.value}'", f"{at.value} ... {ends} condition", word)
        condition = self.parse_expression()
        stop = condition if word.value == 'until' else Node('un', condition, op='not', operand=condition)
        check = lambda: [Node('if', word, cond=copy.deepcopy(stop), then=[Node('break', word)], other=[])]
        return Node('while', at, cond=Node('bool', at, value=True), body=before_continue(body, check) + check())

    def parse_let(self):
        at = self.next()
        if self.tok.value == 'mut' and self.tokens[self.pos + 1].type == 'name' and not self.tokens[self.pos + 1].nl:
            self.next()
        if self.tok.type in ('[', '{', '('):                                # let [a, b] = f()
            return self.parse_unpacked(at)
        name = self.name('variable name').value
        if self.tok.type == ',' and not self.strict:
            place, names = self.pos, [name]
            while self.accept(','):
                names.append(self.name('variable name').value)
            if self.accept('=') and self.style != 'js':                     # let a, b = f()
                return self.finish_multi(at, [Node('var', at, name=n) for n in names])
            self.pos, self.tok = place, self.tokens[place]
        self.accept(':')
        type_ = None if self.tok.type == '=' or (self.tok.nl or self.tok.type == ',') and not self.strict else self.parse_open_type(sized=True)
        value = None
        if self.accept('=') or not (self.tok.nl or isinstance(type_, tuple) or self.tok.type == ',' and not self.strict):
            value = self.parse_expression()
        if value and type_ and type_[-2:] == '[]' and value.kind == 'set':
            value = Node('array', value, items=value.items)
        self.next_one(at)
        return Node('let', at, name=name, type=type_, value=value)

    def next_one(self, *words):
        """let a = 1, b = 2: the comma begins another `let`."""
        if self.tok.type == ',' and not self.tok.nl and not self.strict and self.after().type == 'name' and not self.depth:       # also int xs[3] = {1, 2, 3}, sum = 0;
            t = self.tok
            word = words[0]
            self.tokens[self.pos] = self.tok = Token(word.type, word.value, t.line, t.col, t.end, 3)

    def parse_unpacked(self, at):
        """[a, b] = f(), or { x, y } = p"""
        opening, targets = self.next().type, []
        fields, others = [], []
        while self.tok.type not in (']', '}', ')'):
            rest = self.accept('...') or self.accept('*')
            t = self.name('variable name')
            fields.append(t.value)
            if opening == '{' and self.accept(':'):                               # { name: who }
                t = self.name('variable name')
            targets.append(Node('rest', rest, target=Node('var', t, name=t.value)) if rest else Node('var', t, name=t.value))
            others.append(self.parse_expression() if self.accept('=') else None)   # { a, b = 5 }
            self.accept(',')
        self.next()
        self.expect('=')
        if opening == '{':
            value = self.parse_expression()
            first = None
            if value.kind != 'var' and not self.strict:                            # it is calculated once
                first = Node('let', at, name=f'%whole{self.pos}', type=None, value=value)
                value = Node('var', at, name=first.name)
            out = [Node('field', t, base=copy.deepcopy(value), name=n) for t, n in zip(targets, fields)]
            out = [Node('bin', v, op='??', left=v, right=o, augmented=False) if o else v for v, o in zip(out, others)]
            node = Node('multi', at, targets=targets, values=out, same=False) if len(targets) > 1 or self.strict else Node('let', at, name=targets[0].name, type=None, value=out[0])
            return Node('group', at, body=[first, node]) if first else node
        return self.finish_multi(at, targets)

    def parse_set(self):
        at = self.next()
        name = self.name('variable name')
        self.accept('=')
        return Node('assign', at, target=Node('var', name, name=name.value), value=self.parse_expression())

    def parse_if(self):
        at = self.next()
        first = self.pos
        while not self.tokens[first].nl and self.tokens[first].type not in ('{', ':', 'eof'):
            first += 1
        if self.tokens[first].nl == 2 and not self.strict and self.tokens[first].line == at.line and self.tok.type == 'name':              # if v, ok := m[k]; ok { ... }
            place = first
            while self.tokens[place].line == at.line and self.tokens[place].type not in ('{', 'eof'):
                place += 1
            if self.tokens[place].type == '{' and self.tokens[place - 1].type != ')' and self.tokens[place].line == at.line:
                self.steps.append(self.parse_statement())
        condition = self.parse_expression()
        base = self.columns[at.line] if self.indented else at.col
        self.word('then')
        braces = False
        if self.tok.type == '{':
            then = self.parse_braces()
            braces = closed = True
            more = self.tok.type in ('elif', 'else')
        elif self.accept(':') and self.tok.nl != True or not self.tok.nl and (self.tok.type in ('ret', 'return', 'break', 'continue') or self.tokens[self.pos - 1].type == ')'
                                                                             and self.tok.type == 'name' and self.tokens[self.pos - 1].line == self.tok.line):
            then = self.parse_line()
            # An else in the same column belongs here; any other belongs to an outer if.
            more = self.tok.type in ('elif', 'else') and (self.tok.nl != True or self.tok.col == base)
            closed = True
        else:
            if not self.tok.nl:
                self.unexpected(self.tok)
            then = self.parse_block(at, 'if', ('elif', 'else', 'end'))
            more = closed = self.tok.type != 'end'
            if self.indented:
                more, closed = self.tok.type in ('elif', 'else') and self.tok.col == base, True
                if self.tok.type == 'end' and self.tok.col == base:
                    self.next()
        other = []
        after = self.tokens[self.pos + 1 - (self.tok.type == 'eof')]
        if more and self.tok.type == 'else' and after.type == 'if' and not after.nl:
            self.next()
            self.tok = Token('elif', 'elif', after.line, after.col, after.end, False)
        if more and self.tok.type == 'elif':
            steps, self.steps = self.steps, []
            other = [self.parse_if()]
            other, self.steps = self.steps + other, steps
        elif more:
            opener = self.next()
            other = self.parse_body(opener if self.indented else at, 'if')
        if not closed:
            self.expect('end')
        return Node('if', at, cond=condition, then=then, other=other)

    def parse_while(self):
        at = self.next()
        condition = self.parse_expression()
        if self.tok.type == 'name' and not self.tok.nl and self.tokens[self.pos - 1].type == ')' and self.tok.value not in ('do', 'then'):         # while (x < 3) x++;
            return Node('while', at, cond=condition, body=[self.parse_statement()])
        return self.with_else(at, Node('while', at, cond=condition, body=self.parse_body(at, 'while')))

    def with_else(self, at, loop):
        """for ... else: what happens if there was no break"""
        if not (self.indented and self.tok.type == 'else' and self.tok.nl and self.tok.col == self.columns[at.line]):
            return loop
        other = self.parse_body(self.next(), 'if')
        name = f'%through{self.pos}'
        set_ = lambda value: Node('assign', at, target=Node('var', at, name=name), value=Node('bool', at, value=value))

        def mark(body):
            out = []
            for s in body:
                if s.kind == 'break':
                    out.append(set_(False))
                elif s.kind not in ('for', 'while', 'loop', 'fn'):
                    for part in ('then', 'other', 'body'):
                        inner = s.__dict__.get(part)
                        if inner.__class__ is list:
                            s.__dict__[part] = mark(inner)
                    for case in s.__dict__.get('cases') or ():
                        case.body = mark(case.body)
                out.append(s)
            return out
        loop.body = mark(loop.body)
        first = Node('let', at, name=name, type=None, value=Node('bool', at, value=True))
        return Node('group', at, body=[first, loop, Node('if', at, cond=Node('var', at, name=name), then=other, other=[])])

    def parse_names(self):
        """The names before `in`: i, or i, x, or (a, b)."""
        braces, names = self.accept('(') or self.accept('['), []
        while True:
            names += self.parse_names() if self.tok.type in ('(', '[') else [self.name('loop variable').value]
            if not self.accept(','):
                break
        if braces:
            self.expect(')' if braces.type == '(' else ']')
        return names

    def parse_for(self):
        """for i in 0..n | for i in n | for x in array | for i, x in array"""
        at = self.next()
        place = self.pos
        if self.tok.type == '(' and any(t.type == ';' for t in self.tokens[place:self.closing(place)]):
            return self.parse_count(at)
        while self.tokens[place].nl in (False, 3) or place == self.pos:
            if self.tokens[place].type == ';':
                return self.parse_count(at)
            place += 1
        if self.tok.type == '{':                                    # for { ... } and for x < 3 { ... } of Go
            return Node('while', at, cond=Node('bool', at, value=True), body=self.parse_braces())
        names, loop = None, self.pos
        braces = self.tok.type == '(' and self.accept('(')       # for (x in xs), for (const x of xs)
        while self.tok.value in ('let', 'const', 'var', 'val', 'auto', 'int', 'String', 'string', 'double', 'str', 'float', 'char') and self.after().type in ('name', '[', '(', '{'):
            self.next()
        fields = self.tok.type == '{' and braces and not self.strict and self.tok        # for (const { name, age } of people)
        if fields:
            parts = self.take_fields(self.parse_fields(), '%item', fields)
            self.tok.value == 'of' or self.error("Expected of", "for (const { name } of people)")
            self.next()
            start = self.parse_expression()
            self.expect(')')
            body = [self.parse_statement()] if self.tok.type != '{' else self.parse_body(at, 'for')
            return self.loop_over(at, ['%item'], start, None, parts + body)
        if self.tok.type == 'name' and self.after().type == 'name' and self.after().value not in ('in', 'of', 'range') and self.after(2).type == ':':     # for (Item x : xs)
            self.next()
        try:
            names = self.parse_names()
            word = self.accept('in') or (self.tok.value == 'of' or braces and self.tok.type == ':') and self.next()
            if not word and braces:                 # for (a, b) in pairs
                raise AilError('', '')
        except AilError:
            self.pos, self.tok, braces = loop, self.tokens[loop], None
            names, word = self.parse_names(), None
        if not word and self.tok.type in COMPARE:                    # for i < 10 { ... }
            self.pos, self.tok = loop, self.tokens[loop]
            condition = self.parse_expression()
            return Node('while', at, cond=condition, body=self.parse_body(at, 'for'))
        if not word and self.accept('=') and self.tok.value == 'range' and self.after().type != '(':     # for i, x := range xs
            self.next()
            start = self.parse_expression()
            return self.loop_over(at, names + ['_'] * (len(names) == 1 and start.kind != 'num'), start, None, self.parse_body(at, 'for'))
        if not word:
            self.tok.value == 'range' and self.tok.type != 'in' or self.expect('in', "'in'", "for i in 0..10")
        start, stop = self.parse_expression(), None
        if self.accept('..'):
            if self.accept('='):       # 1..=5
                last = self.parse_expression()
                stop = Node('bin', last, op='+', left=last, right=Node('num', last, value=1), augmented=False)
            else:
                stop = self.parse_expression()
        if braces:
            self.expect(')')
            if self.style == 'js' and word and word.type == 'in' and stop is None and len(names) == 1:             # there `in` gives the places
                start = Node('places', at, value=start)
            if self.tok.type != '{' and not self.tok.nl:     # for (x of xs) print(x)
                return self.loop_over(at, names, start, stop, [self.parse_statement()])
        return self.with_else(at, self.loop_over(at, names, start, stop, self.parse_body(at, 'for')))

    def loop_over(self, at, names, start, stop, body):
        return Node('for', at, name=names[0], second=names[1] if len(names) > 1 else None, more=names[2:], start=start, stop=stop, body=body)

    def parse_count(self, at):
        """for (i = 0; i < 3; i++) as a while loop with a step."""
        braces = self.accept('(')
        self.fresh_line()
        first = [] if self.tok.type == ';' else [self.parse_statement()]
        while self.tok.type != ';' and self.tok.nl == 3:                  # for (let i = 0, n = xs.length; ...)
            first.append(self.parse_statement())
        self.expect(';')
        condition = Node('bool', at, value=True) if self.tok.type == ';' else self.parse_expression()
        self.expect(';')
        begin = self.pos
        if self.tok.type in ('+', '-'):       # ++i
            self.next(), self.next()
            begin = self.pos
            sign = self.tokens[begin - 1]
            target = self.parse_primary()
            step = Node('assign', at, target=target, value=Node('bin', at, op=sign.type, left=target, right=Node('num', at, value=1), augmented=True))
        else:
            self.fresh_line()
            step = self.parse_statement()
        if braces:
            self.expect(')')
        if braces and self.tok.type not in ('{', ':', ';') and not self.tok.nl:
            body = [self.parse_statement()]
        else:
            body = self.parse_body(at, 'for')
        body = before_continue(body, lambda: [copy.deepcopy(step)]) + [step]
        return Node('scope', at, body=first + [Node('while', at, cond=condition, body=body)])

    def fresh_line(self):
        """What comes now is a statement, as if on a line of its own. The list of the tokens stays as it is: it may be read again."""
        t = self.tok
        self.tok = Token(t.type, t.value, t.line, t.col, t.end, True)

    def parse_ret(self):
        at = self.next()
        value = None if self.tok.nl or self.tok.type in ('end', '}') else self.parse_expression()
        if value and self.tok.type == ',' and not self.tok.nl:       # ret a, b
            items = [value]
            while self.accept(','):
                items.append(self.parse_expression())
            value = Node('tuple', at, items=items)
        return Node('ret', at, value=value)

    # --- expressions ---
    def parse_expression(self, power=1, pick=True):
        if self.tok.type == 'not':
            at = self.next()
            left = Node('un', at, op='not', operand=self.parse_expression(NOT_POWER, pick))
        else:
            left = self.parse_unary()
        while True:
            op = self.tok
            level = POWER.get(op.type)
            if level is None:
                if op.type == 'not' and self.tokens[self.pos + 1].type == 'in':
                    level = 4
                elif op.value == 'is' and not op.nl:
                    level = 4
                else:
                    break
            if level < power or (op.nl and not self.depth and not self.goes_on(op)):
                break
            self.next()
            if op.type in ('in', 'not'):
                if op.type == 'not':
                    self.next()
                left = Node('has', op, item=left, within=self.parse_expression(level + 1, pick))
                if op.type == 'not':
                    left = Node('un', op, op='not', operand=left)
                continue
            sign = op.type
            if op.value == 'is':                     # x is None, x is not None
                sign = '!=' if self.accept('not') else '=='
            count = len(self.steps)
            right = self.parse_expression(level + (sign != '**'), pick)
            sign in ('and', 'or') and self.surely(count, op)
            if sign == '%' and left.kind == 'str' and '%' in left.value:                   # "%d" % x
                left = self.fill_percent(op, [left, *(right.items if right.kind == 'tuple' else [right])])
                continue
            left = Node('bin', op, op=sign, left=left, right=right, augmented=False)
            if level == 4 and self.tok.type in COMPARE and (not self.tok.nl or self.depth):     # 0 <= x < 10
                items, signs = [left.left, left.right], [sign]
                while self.tok.type in COMPARE and (not self.tok.nl or self.depth):
                    signs.append(self.next().type)
                    items.append(self.parse_expression(5, pick))
                left = Node('chain', op, items=items, signs=signs)
        if power == 1:
            op = self.tok
            if op.type == 'if' and pick and (not op.nl or self.depth):  # a if condition else b
                self.next()
                condition = self.parse_expression()
                self.expect('else', "'else'", "x = a if condition else b")
                count = len(self.steps)
                node = Node('pick', op, cond=condition, left=left, right=self.parse_expression())
                self.surely(count, op)
                return node
            if op.type == '?' and (not op.nl or self.depth or self.goes_on(op)):          # condition ? a : b
                self.next()
                count = len(self.steps)
                first = self.parse_expression()
                self.expect(':', "':'", "x = condition ? a : b")
                node = Node('pick', op, cond=left, left=first, right=self.parse_expression())
                self.surely(count, op)
                return node
        return left

    def goes_on(self, op):
        """Does the line that begins with this sign continue the one before? No statement begins with it."""
        return op.nl == True and op.type not in ('in', 'not', '*', '&') and (op.type != '-' or self.after().type != '>') and not (
            op.type in ('-', '+') and self.after().type == op.type)

    def parse_unary(self):
        t = self.tok
        if t.type in ('-', '+') and self.after().type == t.type and self.after().col == t.end and self.after(2).type == 'name' and self.after(2).col == t.end + 1 \
                and not self.strict and self.style != 'py':                                      # ++n
            self.next(), self.next()
            return self.step(self.parse_primary(), t, False)
        if t.type in ('-', '~', '+'):
            self.next()
            if t.type == '-' and self.tok.type == 'num' and self.after().type != '**':
                return Node('num', t, value=-self.next().value)
            operand = self.parse_unary()
            if self.tok.type == '**' and not self.tok.nl:         # -2 ** 2 is -4
                op = self.next()
                operand = Node('bin', op, op='**', left=operand, right=self.parse_expression(12), augmented=False)
            if t.type == '+' and self.style == 'js' and operand.kind not in ('num', 'float'):                  # +"5"
                return Node('call', t, name='plus', args=[operand])
            return operand if t.type == '+' else Node('un', t, op=t.type, operand=operand)
        if t.type == 'not':
            self.next()
            return Node('un', t, op='not', operand=self.parse_unary())
        if t.value == 'typeof' and t.type == 'name' and not self.strict and self.after().type in ('name', 'num', 'float', 'str', 'text', 'true', 'false', '[', '(', '{', 'char', 'quoted') and not self.after().nl:
            self.next()
            return Node('call', t, name='typeof', args=[self.parse_unary()])
        node, op = self.parse_primary(), self.tok
        if op.type in ('+', '-') and not self.strict and self.after().type == op.type and self.after().col == op.end and op.col == self.tokens[self.pos - 1].end and (
                self.after(2).nl or self.after(2).type in FOLLOWS) and node.kind in ('var', 'field', 'index'):                # n++
            self.next(), self.next()
            return self.step(node, op, True)
        return node

    def parse_primary(self):
        """An atom followed by any calls, [index] and .field parts."""
        t = self.tok
        node = self.parse_atom()
        while self.kotlin and node.kind in ('call', 'field') and self.tok.type == '{' and not self.tok.nl and 'target' not in node.__dict__ and node.kind == 'field' and self.tokens[self.pos - 1].type != ')' or self.tok.type in ('[', '.', '(', '?.') and (not self.tok.nl and self.tok.col == self.tokens[self.pos - 1].end or
                                                    self.tok.type in ('.', '?.') and self.tok.nl == True and self.after().type == 'name'):    # .filter(...) on the next line
            if self.tok.type == '(':  # f(x)(y) and table[i](x) call the function they give
                if node.kind not in ('call', 'index', 'lambda'):
                    break
                node = Node('call', t, name=t.value if t.type == 'name' else 'this', target=node, args=self.parse_list('(', ')'))
                continue
            if self.tok.type == '{':                                   # users.filter { it.age > 18 }
                given = self.after(2).type == '->'
                at = self.tok
                body = self.parse_braces(given)
                give_last(body)
                word = self.tokens[self.tokens.index(at) + 1].value if given else 'it'
                tree = Node('fn', at, name='lambda', params=[(word, None, at)], ret='?', body=body, loose=(word,), first={}, generics=())
                node = Node('call', at, name=node.name, target=node, args=[Node('lambda', at, tree=tree)])
                continue
            at = self.next()
            if at.type == '?.' and self.tok.type in ('[', '('):                        # xs?.[0], f?.(1)
                self.tok.nl, self.tok.col = False, self.tokens[self.pos - 1].end
                continue
            if at.type in ('.', '?.'):
                name = self.tok
                node = Node('field', t, base=node, name=name.value if name.type in KEYWORDS else self.tok.value)
                if name.type not in KEYWORDS and name.type != 'name':
                    self.error(f"Expected a field name, got '{name.value}'")
                self.next()
                if self.adjacent('(', name):  # a function kept in a field
                    args, base = self.parse_list('(', ')'), node.base
                    made = base.kind == 'var' and not self.strict and self.made_of(name, base.name, name.value, args)            # String::from("a"), Vec::new()
                    if made:
                        node = made
                        continue
                    filled = args and args[0].kind == 'str' and name.value in ('format', 'printf', 'Printf', 'Sprintf') and base.kind in ('var', 'field')
                    if base.kind == 'str' and name.value == 'format':
                        node = self.fill_places(name, [base, *args])
                    elif filled:                       # fmt.Printf("%d", x), String.format("%d", x)
                        node = self.fill_percent(name, args)
                        node = node if name.value in ('format', 'Sprintf') else Node('call', name, name='write', args=[node])
                    elif base.kind == 'field' and base.base.kind == 'var' and base.base.name == 'System' and name.value in ('println', 'print'):
                        node = Node('call', name, name='print' if name.value == 'println' else 'write', args=args)
                    else:
                        node = Node('call', name, name=name.value, target=node, args=args)
                        if name.value == 'reduce' and len(args) == 2 and args[0].kind == 'lambda' and args[1].kind in ('map', 'array') and not self.strict:
                            node = self.gathered(node, base, *args) or node
            else:
                self.depth += 1
                index = None if self.tok.type in (':', '..') else self.parse_expression()
                if self.accept(':') or self.accept('..'):  # a part: s[1:3], s[:3], s[1:], s[::-1]
                    index = [node, index, None if self.tok.type in (']', ':') else self.parse_expression()]
                    if self.accept(':') and self.tok.type != ']':
                        index.append(self.parse_expression())
                elif self.tok.type == ',':              # t[1, 2]
                    index = Node('tuple', self.tok, items=[index])
                    while self.accept(','):
                        index.items.append(self.parse_expression())
                self.depth -= 1
                self.expect(']')
                node = Node('part', t, args=index) if index.__class__ is list else Node('index', t, base=node, index=index)
        return node

    folder = None    # of the file that is read, for embed()

    @staticmethod
    def made_of(at, type_, how, args):
        if how in ('new', 'with_capacity') and type_ in ('Vec', 'VecDeque', 'BinaryHeap'):
            return Node('array', at, items=[])
        if how == 'new' and type_ in ('HashMap', 'BTreeMap'):
            return Node('map', at, keys=[], values=[])
        if how == 'new' and type_ in ('HashSet', 'BTreeSet'):
            return Node('call', at, name='set', args=[])
        if type_ == 'String' and how in ('new', 'from') and len(args) < 2:
            return args[0] if args else Node('str', at, value='')
        if type_ == 'Vec' and how == 'from' and len(args) == 1 or type_ in ('Box', 'Rc', 'Some') and how == 'new' and len(args) == 1:
            return args[0]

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
        if t.type == '|' and not self.strict:                                        # |x| x * 2 of Rust
            self.next()
            params = []
            while not self.accept('|'):
                self.accept('&')
                p = self.name('parameter name')
                params.append((p.value, self.parse_open_type() if self.accept(':') else None, p))
                self.accept(',')
            return self.parse_lambda(params, tuple(n for n, type_, _ in params if not type_), t)
        if t.type == 'name' and t.value in ('match', 'when') and not self.strict and self.after().type in ('name', '(', '{', 'num', 'str') and not self.after().nl and self.opens_choice():
            return self.parse_choice()
        if t.type == 'if' and not self.strict:                                        # if a > b { a } else { b }, if (a > b) a else b
            self.next()
            condition = self.parse_expression(pick=False)
            first = self.wrapped()
            self.expect('else', "'else'", "x = a if condition else b")
            return Node('pick', t, cond=condition, left=first, right=self.parse_atom() if self.tok.type == 'if' else self.wrapped())
        if t.type == 'num':
            self.next()
            if self.style and type(t.value) is Char and t.value < 128:                                # 'a' is a text there
                return Node('str', t, value=chr(t.value))
            return Node('num', t, value=t.value)
        if t.type in ('true', 'false'):
            self.next()
            return Node('bool', t, value=t.type == 'true')
        if t.type == 'str':
            self.next()
            return Node('str', t, value=t.value)
        if t.type == 'text':
            return self.parse_text(self.next())
        if t.type == 'set' and self.after().type == '(' and self.after().col == t.end:            # set(xs)
            self.next()
            return Node('call', t, name='set', args=self.parse_list('(', ')'))
        if t.type == '&' and self.after().col == t.end:                                                 # &x of Rust and Go: every struct is an address anyway
            self.next()
            self.tok.value == 'mut' and self.next()
            return self.parse_primary()
        if t.value == 'make' and self.after().type == '(' and (self.after(2).type == '[' or self.after(2).value == 'map') and not self.strict:       # make([]int, n)
            self.next(), self.next()
            type_ = self.parse_type()
            size = self.parse_expression() if self.accept(',') else Node('num', t, value=0)
            self.accept(',') and self.parse_expression()
            self.expect(')')
            if type_[-2:] == '[]':
                return Node('new_array', t, item=type_[:-2], count=size)
            return Node('typed', t, type=type_, value=Node('map', t, keys=[], values=[]))
        if t.type == '[' and self.after().type == ']' and self.after(2).type == 'name' and self.after(2).col == self.after().end or t.value == 'map' and self.after().type == '[':
            place = self.pos, self.tok                                                             # []int{1, 2}, map[string]int{}
            try:
                type_ = self.parse_type()
                if self.tok.type == '{':
                    value = self.parse_map()
                    if type_[-2:] == '[]':
                        items = value.__dict__.get('items') or []
                        if type_[:1].isupper() and type_[-3:-2].isalnum():                       # []Item{{"tea", 2.5}, {Name: "nut"}}
                            items = [Node('call', i, name=type_[:-2], args=i.items) if i.kind == 'set' else
                                     Node('call', i, name=type_[:-2], args=[Node('named', k, name=k.value if k.kind == 'str' else k.name, value=v) for k, v in zip(i.keys, i.values)])
                                     if i.kind == 'map' and all(k.kind in ('str', 'var') for k in i.keys) else i for i in items]
                        return Node('typed', t, type=type_, value=Node('array', t, items=items))
                    return Node('typed', t, type=type_, value=value)
            except AilError:
                pass
            self.pos, self.tok = place
        if t.type == 'name' and t.value in ('function', 'func', 'fun') and not self.strict and (self.after().type == '(' or self.after(2).type == '(' and self.after().type == 'name') and self.tokens[
                self.closing(self.pos + 1 + (self.after().type == 'name'))].type != '=':                          # xs.map(function (x) { return x * 2; })
            self.next()
            self.tok.type == 'name' and self.next()
            return self.parse_nameless(t)
        if t.type == 'name':
            self.next()
            if t.value[-1] == '!':                                                          # vec![1, 2], println!("{}", x)
                items = self.parse_list(self.tok.type, ']' if self.tok.type == '[' else ')')
                if t.value == 'vec!':
                    return Node('array', t, items=items)
                if items and items[0].kind == 'str':
                    items = [self.fill_places(t, items)]
                return items[0] if t.value == 'format!' and items else Node('call', t, name='write' if t.value == 'print!' else 'print', args=items)
            if t.value == 'Self' and self.owner:
                t = Token('name', self.owner, t.line, t.col, t.end, t.nl)
            if t.value in MAKERS and self.adjacent('(', t):
                items = self.parse_list('(', ')')
                if t.value == 'deque' and items:
                    return Node('call', t, name='list', args=items[:1])
                return Node('array', t, items=items)
            if t.value == 'lambda' and (self.tok.type in ('name', ':') and not self.tok.nl):
                params, loose, first = self.parse_params(':', untyped=None)
                return self.parse_lambda(params, loose, t, (), first)
            if self.tok.type == '=>' and self.arrows and not self.tok.nl:          # x => x + 1
                self.next()
                return self.parse_lambda([(t.value, None, t)], (t.value,), t)
            if self.adjacent('(', t):
                if t.value in ('printf', 'sprintf') and self.after().type == 'str' and not self.strict:
                    text = self.fill_percent(t, self.parse_list('(', ')'))
                    return text if t.value == 'sprintf' else Node('call', t, name='write', args=[text])
                if t.value == 'embed' and self.tokens[self.pos + 1].type == 'str' and self.tokens[self.pos + 2].type == ')':
                    return self.parse_embedded(t)
                if t.value in STARTS and self.closing_brace():                      # function(x) { ... }
                    return self.parse_nameless(t)
                return Node('call', t, name=t.value, args=self.parse_list('(', ')'))
            if self.tok.type == '{' and t.value[:1].isupper() and not self.tok.nl and (self.after().type == 'name' and self.after(2).type in (':', ',', '}')
                                                                                  or self.after().type == '}' and self.tok.col == t.end):   # Point{x: 1}, Point { x, y }
                self.next()
                self.depth += 1
                args = []
                while self.tok.type != '}':
                    field = self.name('field name')
                    args.append(Node('named', field, name=field.value, value=self.parse_expression() if self.accept(':') else Node('var', field, name=field.value)))
                    if self.tok.type != '}':
                        self.expect(',', "',' or '}'")
                self.next()
                self.depth -= 1
                return Node('call', t, name=t.value, args=args)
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
            items = self.parse_list('[', ']')
            if len(items) == 1 and items[0].kind == 'comp' and items[0].bare:      # [x * x for x in xs]
                items[0].bare = False
                return items[0]
            return Node('array', t, items=items)
        if t.type == '(':
            return self.parse_paren()
        if t.type == '{':
            return self.parse_map()
        if t.type == 'fn':                                       # fn(x) = x > 2
            self.next()
            return self.parse_nameless(t)
        if t.type in ('+', '-') or t.type == 'else':
            self.error(f"Expected a value, got '{t.value}'")
        if t.type == '/':
            self.error("There are no patterns like /[a-z]+/", "go through the letters: [c for c in s if is_letters(c)], or use replace, find, split")
        self.error(f"Expected a value, got '{t.value}'", "write a value here" if t.type in ('eof', 'end') else '')

    def closing_brace(self):
        """Is there a { after the brackets that begin here?"""
        depth, place = 0, self.pos
        while self.tokens[place].type != 'eof':
            kind = self.tokens[place].type
            depth += (kind == '(') - (kind == ')')
            place += 1
            if not depth:
                return self.tokens[place].type == '{'

    def parse_nameless(self, at):
        depth, self.depth = self.depth, 0
        tree = self.parse_function_rest(at, 'lambda', untyped=None, arrow=True)
        self.depth = depth
        return Node('lambda', at, tree=tree)

    def parse_map(self):
        """{"a": 1, "b": 2}, {1, 2} or {k: v for k, v in m}"""
        at = self.next()
        self.depth += 1
        keys, values, items = [], [], []
        while self.tok.type != '}':
            if self.tok.type in ('**', '...'):                                                      # {**a, "x": 1}
                t = self.next()
                items.append(Node('spread', t, value=self.parse_expression()))
                if self.tok.type != '}':
                    self.expect(',', "',' or '}'")
                continue
            key = self.parse_expression()
            if self.accept(':'):
                value = self.parse_expression()
                if self.tok.type == 'for':
                    node = self.parse_clauses(at, value, key)
                    self.expect('}')
                    self.depth -= 1
                    return node
                keys.append(key)
                values.append(value)
            elif self.tok.type == 'for' and not items:
                node = self.parse_clauses(at, Node('bool', at, value=True), key)
                self.expect('}')
                self.depth -= 1
                return node
            elif self.style == 'js' and key.kind == 'var':                                          # { name, age: 5 }
                keys.append(Node('str', key, value=key.name))
                values.append(key)
            else:
                items.append(key)
            if key.kind == 'call' and self.tok.type == '{' and not self.strict:
                self.error("An object with functions of its own is a class here", "class Cart { constructor() { this.items = []; } total() { ... } }, then new Cart()", key)
            if keys and any(i.kind != 'spread' for i in items):
                self.error("This mixes a map and a set", '{"a": 1} is a map, {1, 2} a set', key)
            if self.tok.type != '}':
                self.expect(',', "',' or '}'")
        self.next()
        self.depth -= 1
        if any(i.kind == 'spread' for i in items):
            whole = Node('map', at, keys=keys, values=values) if keys or not items else None
            for i in reversed(items):                          # the later ones win; what stands beside them wins over all
                whole = Node('call', at, name='map_union', args=[i.value, whole]) if whole else i.value
            return Node('merged', at, whole=whole, first=[i.value for i in items], keys=keys, values=values) if keys else whole
        return Node('set', at, items=items) if items else Node('map', at, keys=keys, values=values)

    def parse_clauses(self, at, value, key=None):
        """The `for x in xs if x > 2` after a value."""
        clauses, count = [], len(self.steps)
        while self.tok.type in ('for', 'if'):
            word = self.next()
            if word.type == 'if':
                clauses.append(Node('if', word, cond=self.parse_expression(pick=False), then=[], other=[]))
                if len(self.steps) > count:
                    self.error("A variable cannot get its value inside of [... for ... if ...]", "write a loop: for x in xs, then y = x * 2, if y > 2 and push(out, y)", word)
                continue
            names = self.parse_names()
            self.expect('in', "'in'", "[x * 2 for x in xs]")
            start, stop = self.parse_expression(pick=False), None
            if self.accept('..'):
                stop = self.parse_expression(pick=False)
            clauses.append(self.loop_over(word, names, start, stop, []))
        return Node('comp', at, value=value, key=key, clauses=clauses, bare=True)

    def adjacent(self, type, before):
        return self.tok.type == type and self.tok.line == before.line and self.tok.col == before.end

    def parse_list(self, opening, closing):
        self.expect(opening)
        self.depth += 1
        items = []
        while self.tok.type != closing:
            t, after = self.tok, self.after()
            if t.type in ('*', '...') and not self.strict:                                          # print(*xs), [...a, ...b]
                self.next()
                items.append(Node('spread', t, value=self.parse_expression()))
            elif after.type == '=' and closing == ')' and (t.type == 'name' or t.type in KEYWORDS):       # f(1, size = 2)
                self.next(), self.next()
                items.append(Node('named', t, name=t.value, value=self.parse_expression()))
            else:
                items.append(self.parse_expression())
                if self.tok.type == 'for' and not self.tok.nl | (self.depth > 0) or self.tok.type == 'for' and len(items) == 1:
                    items[0] = self.parse_clauses(items[0], items[0])
                elif len(items) > 1 and items[-2].kind == 'named' and items[-1].kind != 'named':
                    self.error("An argument without a name stands after one with a name", "give the named ones last", items[-1])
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
            stop, colon, depth, quote, asked = at + 1, None, 0, False, 0
            while stop < len(text) and (depth or quote or text[stop] != '}'):
                c = text[stop]
                if c in '"\'' and quote in (False, c):
                    quote = False if quote else c
                depth += not quote and (c in '([{') - (c in ')]}')
                if c == ':' and not depth and not quote and asked:                 # {ok ? "yes" : "no"}
                    asked -= 1
                elif c == ':' and not depth and not quote and colon is None:
                    colon = stop
                asked += c == '?' and not depth and not quote and colon is None
                stop += 1
            if text[at] == '}' or stop >= len(text):
                self.error("A { without }" if text[at] == '{' else "A } without {", "write {{ or }} for the sign itself", t)
            inside = text[at + 1:stop if colon is None else colon]
            shown = re.fullmatch(r'(.*?)(![rsa])?', inside, re.S) if inside[-2:-1] == '!' else None                       # {name!r}
            inside = shown[1] if shown else inside
            if inside.rstrip()[-1:] == '=' and inside.rstrip()[-2:-1] not in ('=', '!', '<', '>', ''):                    # {n=}
                parts.append(inside)
                inside = inside.rstrip()[:-1]
            tokens = tokenize(inside, t.line)
            set_free(tokens, self.tokens.free)
            for x in tokens:
                x.col += t.col + 2 + at
                x.end += t.col + 2 + at
            inner = self.another(tokens)
            inner.depth, inner.style = 1, self.style
            value, spec = inner.parse_expression(), text[colon + 1:stop] if colon else ''
            if inner.tok.type != 'eof':
                inner.unexpected(inner.tok)
            if shown and shown[2] != '!s':
                value = Node('call', t, name='repr', args=[value])
            parts.append(self.formed(value, spec, t))
            at = stop + 1
        return Node('text', t, parts=parts)

    def formed(self, value, spec, t):
        """The value in the form that .2f or >8 say."""
        if not spec.strip():
            return value
        m = SPEC_RE.fullmatch(spec) or SPEC_RE.fullmatch(spec.strip())
        if not m:
            self.error(f"Unknown format '{spec}'", "{x:.2f} two decimals, {x:8} a width, {x:<8} {x:>8} {x:^8} its side, {n:05} zeros, {n:,} thousands, {n:x} hexadecimal", t)
        return Node('form', t, value=value, fill=m['fill'] or ('0' if m['zero'] else ' '), side=m['side'] or ('>' if m['zero'] else ''), plus=m['plus'] == '+',
                    width=int(m['width'] or 0), comma=bool(m['comma']), digits=m['digits'] and int(m['digits']), way=m['way'] or '', before=bool(m['before']))

    def fill_places(self, t, args):
        """"{} is {:.2f}".format(a, b), as in Python and Rust"""
        text, parts, at, count = args[0].value, [], 0, 0
        named = {a.name: a.value for a in args if a.kind == 'named'}
        args = [a for a in args[1:] if a.kind != 'named']
        for m in PLACE.finditer(text):
            parts += [text[at:m.start()]] if m.start() > at else []
            at = m.end()
            if m['name'] is None:
                parts.append(m.group()[0])
                continue
            if m['name'] and not m['name'].isdigit():
                value = named.get(m['name']) or Node('var', t, name=m['name'])
            else:
                place = int(m['name']) if m['name'] else count
                count += not m['name']
                if place >= len(args):
                    self.error(f"This text has more places than values", 'one value for each {}', t)
                value = args[place]
            parts.append(self.formed(value, (m['spec'] or '').rstrip('?#'), t))
        return Node('text', t, parts=parts + [text[at:]] if at < len(text) else parts)

    def fill_percent(self, t, args):
        """printf("%d %5.2f", a, b), and "%s" % a of Python"""
        text, parts, at, args = args[0].value, [], 0, list(args[1:])
        for m in PERCENT.finditer(text):
            parts += [text[at:m.start()]] if m.start() > at else []
            at, way = m.end(), m['way']
            if way in ('%', 'n'):
                parts.append('%' if way == '%' else '\n')
                continue
            if not args:
                self.error("This text has more places than values", 'write f"text {x}", or one value for each %d', t)
            value, side = args.pop(0), m['side']
            if way == 'r':
                value = Node('call', t, name='repr', args=[value])
            if way == 'c':
                value = Node('call', t, name='chr', args=[value]) if value.kind != 'str' else value
            if m['width'] or m['digits'] or way in ('f', 'x', 'X', 'b', 'o', 'e', 'E') or '+' in side or ',' in side:
                value = Node('form', t, value=value, fill='0' if '0' in side and '-' not in side else ' ', side='<' if '-' in side else '>', plus='+' in side, comma=',' in side,
                             width=int(m['width'] or 0), digits=m['digits'] and int(m['digits']), way=way.lower() if way in ('f', 'x', 'b', 'o', 'e', 'E') else 'X' if way == 'X' else '')
            parts.append(value)
        if args:
            self.error("This text has fewer places than values", 'write f"text {x}"', t)
        return Node('text', t, parts=parts + [text[at:]] if at < len(text) else parts)

    def parse_paren(self):
        if self.arrows and self.closes_arrow():            # (a, b) => a + b
            at = self.next()
            (params, loose, first), parts = self.beginning(lambda: self.parse_params(')', untyped=None))
            self.accept('->') and self.parse_type()
            self.expect('=>')
            return self.parse_lambda(params, loose, at, parts, first)
        at = self.next()
        self.depth += 1
        if self.tok.type == ')':
            self.error("These brackets are empty", "null is the empty value")
        node = self.parse_prefix(at) if self.is_prefix() else self.parse_expression()
        if self.tok.type == ',':                                                     # (1, "a")
            items = [node]
            while self.accept(','):
                if self.tok.type == ')':
                    break
                items.append(self.parse_expression())
            node = Node('tuple', at, items=items)
        elif self.tok.type == 'for':
            node = self.parse_clauses(at, node)
            node.bare = False
        elif self.tok.type == '..' and not self.strict:                              # (1..=4).sum()
            op = self.next()
            last = self.accept('=')
            high = self.parse_expression()
            node = Node('call', op, name='range', args=[node, Node('bin', op, op='+', left=high, right=Node('num', op, value=1), augmented=False) if last else high])
        elif self.tok.type in ('=', ':=', '||=', '??=') and node.kind in ('var', 'field', 'index') and not self.strict:       # while ((line = input()) != null)
            op = self.next()
            value = self.parse_expression()
            if op.type in ('||=', '??='):                                              # (m[k] ||= []).push(x)
                value = Node('bin', op, op='or' if op.type == '||=' else '??', left=copy.deepcopy(node), right=value, augmented=False)
            self.steps.append(Node('assign', op, target=node, value=value))
            node = copy.deepcopy(node)
        self.expect(')', "')'")
        self.depth -= 1
        return node

    def closes_arrow(self):
        """Does => follow the brackets that begin here?"""
        depth, place = 0, self.pos
        while self.tokens[place].type != 'eof':
            kind = self.tokens[place].type
            depth += (kind == '(') - (kind == ')')
            place += 1
            if not depth:
                return self.tokens[place].type == '=>'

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

