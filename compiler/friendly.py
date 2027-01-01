"""The parts of the checker for what people and models write out of habit: maps in braces, lambdas, lists made by a loop,
several results, named arguments, types that are found out instead of written.

A function without a name, a function inside of another one and [x * 2 for x in xs] all become hidden functions. What they use
of the function around them is given to them as further arguments.
"""
import re

import habits
from function_parser import AilError, Bits, Char, Node, utf8

NUMBERS = ('bool', 'i32', 'i64', 'f32', 'f64')
SIMPLE = ('num', 'bool', 'str', 'var')
MODULES = ('json', 'math', 'Math', 'random', 'sys', 'os', 'time', 'string', 'std', 'cmath')
MAPS = ('dict', 'Map', 'HashMap', 'OrderedDict', 'new_map', 'Counter')          # called without anything they give an empty map
SETS = ('set', 'Set', 'HashSet', 'frozenset')
LISTED = ('list', 'sorted', 'set', 'Set', 'HashSet', 'frozenset', 'tuple', 'sum', 'min', 'max', 'any', 'all', 'reversed', 'Counter', 'deque')    # these go through what they are given
SAME = ('iter', 'into_iter', 'iter_mut', 'collect', 'cloned', 'copied', 'unwrap', 'to_owned', 'as_str', 'toArray', 'toList', 'to_vec', 'stream', 'to_list')
SIGNS = {'+': '__add__', '-': '__sub__', '*': '__mul__', '/': '__truediv__', '%': '__mod__', '==': '__eq__', '<': '__lt__', '>': '__gt__', '<=': '__le__', '>=': '__ge__'}
OPEN_VALUES = {'int': ('i32', '?n'), 'float': ('f64', '*'), 'str': ('str', '*'), 'bool': ('bool', '*'), 'list': ('i32[]', '?[]'), 'set': ('Map<i32,bool>', 'Map<?,*>'),
               'dict': ('Map<str,i32>', 'Map<?k,?>')}
OF_MODULE = {'math': {'pi': 3.141592653589793, 'e': 2.718281828459045, 'tau': 6.283185307179586, 'inf': float('inf')}}
OF_MODULE['Math'] = {'PI': OF_MODULE['math']['pi'], 'E': OF_MODULE['math']['e']}
ASIDE = re.compile(r'Tuple\d<.*>$')


class Better(Exception):
    """A variable got its type from a first value that says little (0, [], {}, null), and now a better type is known: check again.
    `owner` is the checker of its function, or None for a global."""
    def __init__(self, owner, key, type_, vague=None):
        self.owner, self.key, self.type, self.vague = owner, key, type_, vague


class Share(Exception):
    """A function uses a variable of the main program: it has to become a global."""
    def __init__(self, name):
        self.name = name


class Module(Exception):
    """A name belongs to a module of std that the file does not use yet."""
    def __init__(self, file, name):
        self.file, self.name = file, name


class Local:
    """A function inside of another one, or without a name. `made`: one for each choice of types."""
    def __init__(self, tree, used):
        self.tree, self.used, self.made = tree, used, {}


def vague(node):
    """What the first value of a variable leaves open: '?' anything, '?n' a wider number, '?c' a text, '?k' the key of a map; None: nothing."""
    kind = node.kind
    if kind == 'num':
        return '?c' if type(node.value) is Char else '?n' if isinstance(node.value, int) else None
    if kind == 'un' and node.op == '-':
        return vague(node.operand)
    if kind == 'array':
        inner = [vague(i) for i in node.items]
        return '?[]' if not inner else inner[0] + '[]' if inner[0] and all(i == inner[0] for i in inner) else None
    if kind == 'map':
        return 'Map<?k,?>' if not node.keys else 'Map<*,%s>' % (vague(node.values[0]) or '*')
    if kind == 'set':
        return None
    if kind == 'call' and 'target' not in node.__dict__ or kind == 'call' and node.target.kind == 'field' and node.target.base.kind == 'var' and node.target.base.name == 'collections':
        if node.name in SETS and not node.args:
            return 'Map<?,*>'
        if node.name in MAPS and not node.args:
            return 'Map<?k,?>'
        if node.name == 'defaultdict':
            return f"Map<?k,{OPEN_VALUES.get(node.args[0].__dict__.get('name') if node.args else 'dict', ('', '?'))[1]}>"
    if kind == 'var':
        return '?' if node.name in ('null', 'None', 'nil', 'undefined') else None
    if kind == 'bin' and node.op in ('+', '-', '*'):
        a, b = vague(node.left), vague(node.right)
        return a if a and a[-1] == ']' and node.op == '*' else '?n' if a == b == '?n' else None
    if kind == 'comp':
        inner = vague(node.value)
        return inner and (inner + '[]' if node.key is None else f'Map<*,{inner}>')
    if kind == 'pick':
        a, b = vague(node.left), vague(node.right)
        return a if a == b else None
    return None


def soft(old, new):
    """May a guessed type become `new`? Only what was i32 for want of better, or a number that needs more room."""
    if old == new:
        return True
    if old in ('i32', 'null'):
        return new not in ('null', 'any', 'void')
    if old in NUMBERS and new in NUMBERS:
        return NUMBERS.index(old) < NUMBERS.index(new)
    if old[-2:] == new[-2:] == '[]':
        return soft(old[:-2], new[:-2])
    if old[-1:] == new[-1:] == '>':
        from checker import type_args
        (a, xs), (b, ys) = type_args(old), type_args(new)
        return a == b and all(map(soft, xs, ys))
    return False


def better(open_, old, new):
    """Does the first value, which leaves `open_`, allow the step from `old` to `new`?"""
    if old == new:
        return True
    if not open_ or open_ == '*':
        return False
    if open_ == '?':
        return soft(old, new)
    if open_ == '?b':
        return new not in ('null', 'any', 'void')
    if open_ == '?k':
        return new not in ('null', 'any', 'void')
    if open_ == '?c':
        return new == 'str'
    if open_ == '?n':
        return old in NUMBERS and new in NUMBERS and NUMBERS.index(old) < NUMBERS.index(new)
    if open_[-2:] == '[]':
        return old[-2:] == new[-2:] == '[]' and better(open_[:-2], old[:-2], new[:-2])
    from checker import type_args
    if old[:4] != 'Map<' or new[:4] != 'Map<':
        return False
    return all(better(o, a, b) for o, a, b in zip(type_args(open_)[1], type_args(old)[1], type_args(new)[1]))


def same_place(a, b):
    """Do both say the same variable or field?"""
    return a.kind == b.kind and (a.kind == 'var' and a.name == b.name or a.kind == 'field' and a.name == b.name and same_place(a.base, b.base))


def closer(open_, old, new):
    """What is left open after that step."""
    if not open_ or open_ in ('?k', '?b'):
        return '*' if old != new else open_
    if open_ == '?' and new == 'bool' and old != new:         # true went in first; a number may still follow
        return '?b'
    if open_[:4] == 'Map<' and old[:4] == new[:4] == 'Map<':
        from checker import type_args
        return 'Map<%s>' % ','.join(map(closer, type_args(open_)[1], type_args(old)[1], type_args(new)[1]))
    if open_[-2:] == old[-2:] == new[-2:] == '[]':
        return closer(open_[:-2], old[:-2], new[:-2]) + '[]'
    return open_


def names_in(node, found, bound):
    """Collect the names that `node` uses (`found`: name -> 'read' or 'write', whichever comes first) in the order of running."""
    if node.__class__ is list:
        for n in node:
            names_in(n, found, bound)
        return
    if node.__class__ is not Node:
        return
    kind = node.kind
    if kind == 'var':
        found.setdefault(node.name, 'read')
    elif kind == 'assign':
        names_in(node.value, found, bound)
        if node.target.kind == 'var':
            found.setdefault(node.target.name, 'write')
            bound.append((node.target.name, node.target))
        else:
            names_in(node.target, found, bound)
    elif kind == 'multi':
        names_in(node.values, found, bound)
        for t in node.targets:
            if t.kind == 'var':
                found.setdefault(t.name, 'write')
                bound.append((t.name, t))
            else:
                names_in(t, found, bound)
    elif kind == 'let':
        names_in(node.value, found, bound)
        found.setdefault(node.name, 'write')
    elif kind == 'for':
        names_in(node.start, found, bound)
        names_in(node.stop, found, bound)
        for name in [node.name, node.second, *node.more]:
            name and found.setdefault(name, 'write')
        names_in(node.body, found, bound)
    elif kind in ('lambda', 'local'):
        inner, own = {}, []
        if kind == 'local':
            found.setdefault(node.name, 'write')
        names_in(node.tree.body, inner, own)
        for name, how in inner.items():
            if how == 'read' and name not in [p[0] for p in node.tree.params]:
                found.setdefault(name, 'read')
    elif kind == 'comp':
        inner, own = {}, []
        names_in(tree_of(node), inner, own)
        for name, how in inner.items():
            if how == 'read':
                found.setdefault(name, 'read')
    else:
        if kind == 'call' and 'target' not in node.__dict__:
            found.setdefault(node.name, 'read')
        for key, value in node.__dict__.items():
            if value.__class__ in (Node, list) and key != 'fn':
                names_in(value, found, bound)


def tree_of(e, want=None):
    """The statements that make the list or map of a comprehension."""
    result = lambda: Node('var', e, name='%list')
    if e.key is None:
        inner = Node('expr', e, expr=Node('call', e, name='push', args=[result(), e.value]))
    else:
        inner = Node('assign', e, target=Node('index', e, base=result(), index=e.key), value=e.value)
    for c in reversed(e.clauses):
        if c.kind == 'if':
            inner = Node('if', c, cond=c.cond, then=[inner], other=[])
        else:
            inner = Node('for', c, name=c.name, second=c.second, more=c.more, start=c.start, stop=c.stop, body=[inner])
    empty = Node('array', e, items=[]) if e.key is None else Node('map', e, keys=[], values=[])
    return [Node('let', e, name='%list', type=want, value=empty), inner, Node('ret', e, value=result())]


class Friendly:
    """Methods of the checker."""
    again = None        # gives the tree of the function once more, as it was read

    # --- types that are found out ---
    def origin(self, e):
        """The variable whose guessed type decides that of `e`, and how its type looks if that of `e` is $."""
        kind = e.kind
        if kind == 'var':
            return (e.sym, '$') if e.sym.vague else None
        if kind in ('widen', 'convert'):
            return self.origin(e.operand)
        if kind == 'field' and not self.trusted:
            from checker import Symbol
            d = self.lookup(e.base.type)
            open_ = d and d.kind == 'struct' and not d.generic and d.at.__dict__.get('open', {}).get(e.name)
            if open_:
                sym = Symbol(e.name, e.type)
                sym.vague, sym.key = open_, ('field', d, e.name)
                return sym, '$'
        if kind == 'index' and e.base.type[-2:] == '[]':
            found = self.origin(e.base)
            return found and (found[0], found[1].replace('$', '$[]'))
        if kind == 'call' and e.__dict__.get('of_map'):
            from checker import type_args
            found = self.origin(e.of_map)
            return found and (found[0], found[1].replace('$', f'Map<{type_args(e.of_map.type)[1][0]},$>'))
        if kind == 'call' and e.name in ('__fresh', '__part_array') and e.args:
            return self.origin(e.args[0])

    def improve(self, e, type_):
        """`e` would have to be a `type_`. If its type was only a guess, begin again with the better one."""
        if type_ == 'null' and e.type == 'i32' and e.kind == 'field':
            found = self.origin(e)
            if found and found[0].vague == '?' and found[0].key[0] == 'field':
                self.improve_part(found[0].key[1], e.name, 'i32', Node('num', e, value=0, type='null'), 'field')
        if type_ in ('any', 'void', 'null') or '%' in type_:
            return
        found = self.origin(e)
        if found:
            sym, how = found
            new = how.replace('$', type_)
            if (sym.owner is None or sym.owner.again) and new != sym.type and better(sym.vague, sym.type, new):
                raise Better(sym.owner, sym.key, new, closer(sym.vague, sym.type, new))

    def improve_part(self, d, name, type_, a, what):
        """The same for a parameter or field that `a` is given to."""
        open_ = (d.at.__dict__.get('open') if what == 'field' else d.__dict__.get('unsure') or {}).get(name)
        if a.type == 'null' and open_ == '?' and type_ == 'i32' and name not in d.__dict__.setdefault('empty', set()):    # Node(1, None): not a number then
            d.empty.add(name)
            raise Better(None, (what, d, name), 'null', '?')
        if open_ and a.type not in ('any', 'void', 'null') and not self.becomes(a.type, type_) and better(open_, type_, a.type):
            raise Better(None, (what, d, name), a.type, closer(open_, type_, a.type))

    def becomes(self, t, type_):
        """Does a value of type `t` turn into `type_` by itself?"""
        return t == type_ or 'any' in (t, type_) or (t, type_) != ('bool', 'i32') and t in NUMBERS and type_ in NUMBERS and (NUMBERS.index(t) < NUMBERS.index(type_) or type_ == 'f32') \
            or t == 'null' and type_ not in NUMBERS or type_ == 'ptr' and t not in NUMBERS or t == 'ptr' and type_ == 'str'

    def adapt(self, target, value):
        """Before `value` goes into `target`: a target whose type was a guess takes the type of the value."""
        if value.type not in ('any', 'void') and not self.becomes(value.type, target.type) and not (type_is_letter(value) and target.type == 'str'):
            self.improve(target, value.type)

    # --- calls ---
    def place(self, e, names, first, usage):
        """Put named arguments where they belong, and first values where none is given."""
        rest = next((i for i, n in enumerate(names) if n in first and first[n].kind == 'rest'), None) if first and not e.__dict__.get('packed') else None
        if rest is not None:                                # total(1, 2, 3) for fn total(*nums)
            given = [a for a in e.args if a.kind != 'named']
            more = given[rest:]
            e.args = given[:rest] + [more[0].value if len(more) == 1 and more[0].kind == 'spread' else Node('array', e, items=more)] * (len(given) >= rest) \
                + [a for a in e.args if a.kind == 'named']
            e.packed = True
        args = e.args
        if len(args) == len(names) and not any(a.kind == 'named' for a in args):
            return
        given = [a for a in args if a.kind != 'named']
        if len(given) > len(names) or not first and len(given) == len(args):
            return                                      # count() says what is wrong
        row = given + [None] * (len(names) - len(given))
        for a in args:
            if a.kind == 'named':
                name = a.name if a.name in names else a.name + '_' if a.name + '_' in names else None
                if name is None:
                    self.fail('E008', f"'{e.name}' has no '{a.name}'", a, self.suggest(a.name, names) or usage)
                if row[names.index(name)] is not None:
                    self.fail('E008', f"'{a.name}' is given twice", a, usage)
                row[names.index(name)] = a.value
        for i, name in enumerate(names):
            if row[i] is None:
                if name not in first:
                    self.fail('E008', f"'{e.name}' needs '{name}'", e, usage)
                row[i] = Node('default', e, value=first[name])
        e.args = row

    def expr_default(self, e, want=None):
        """The first value of a parameter or field. It does not see the variables around the call."""
        from checker import clone
        scopes, self.scopes = self.scopes, [{}]
        try:
            return self.expr(clone(e.value), want)
        finally:
            self.scopes = scopes

    def expr_named(self, e, want=None):
        self.fail('E003', f"'{e.name} =' does not belong here", e, "only functions and structs of AIL take arguments by name")

    # --- hidden functions ---
    def used_from(self, tree, own=()):
        """The names that a hidden function takes from the functions around it: [(name, symbol)]."""
        found, bound = {}, []
        names_in(tree.body, found, bound)
        params, used = {p[0] for p in tree.params} | set(own), []
        for name, how in found.items():
            sym = name not in params and self.known_symbol(name)
            if not sym or how == 'write':
                continue
            if sym.local:
                used += [u for u in sym.local.used if u[0] not in [n for n, _ in used]]
            changed = next((t for n, t in bound if n == name), None)
            if changed:
                self.fail('E010', f"'{name}' belongs to the function around this one, and changes here do not reach it", changed,
                          f"write nonlocal {name} at the beginning of this function" if self.style == 'py' else
                          f"make it a global: global {name} = 0 above the functions, or keep it in a struct")
            if name not in [n for n, _ in used]:
                used.append((name, sym))
        return used

    def known_symbol(self, name):
        return next((scope[name] for scope in reversed(self.scopes) if name in scope), None)

    def make_local(self, local, types, ret=None, at=None, lists=None):
        """The hidden function for these types of its parameters; what it uses from around follows them."""
        from checker import clone
        key = (*types, ret)
        d = local.made.get(key)
        if d:
            return d
        used = [(n, s) for n, s in local.used if not s.local]
        tree = clone(local.tree)
        tree.params = [(p[0], t, p[2]) for p, t in zip(tree.params, types)] + [(n, s.type, at or tree) for n, s in used]
        tree.ret = ret or tree.ret
        d = self.hide(tree, clone, {n: s for n, s in local.used}, key, local, lists)
        return d

    def hide(self, tree, clone, outside, key=None, local=None, lists=None):
        """Check a hidden function and keep it beside the one that is checked now."""
        from checker import Checker
        root = self.root or self
        root.hidden_count = getattr(root, 'hidden_count', 0) + 1
        d = Node('fn', tree, name=tree.name, types=[p[1] for p in tree.params], ret=tree.ret, id=f'{root.id}@{root.hidden_count}', generics=(), signature='')
        if local:
            local.made[key] = d
        original = tree
        sub = Checker(self.find, self.library, self.raw, self.trusted, self.safe)
        sub.deps, sub.root, sub.outside, sub.style, sub.lists = self.deps, root, outside, self.style, lists or {}
        if tree.ret == '?':
            d.ret = '?'
            d.ret = sub.find_result(lambda: clone(original))
            d.ret = original.ret = 'void' if d.ret == 'null' else d.ret
            sub.known, sub.errors = {}, []
        sub.again = lambda: clone(original)
        tree = sub.check_function(clone(original), sub.again)
        self.errors += [e for e in sub.errors if not any((e.line, e.col, e.message) == (o.line, o.col, o.message) for o in self.errors)]
        self.non_ascii |= sub.non_ascii
        root.nested.append((d, tree))
        return d

    def find_result(self, again):
        """The type of what the function gives back."""
        self.again = again
        tree = again()
        tree.ret = '?'
        self.results = []

        def fresh():
            tree = again()
            tree.ret = '?'
            return tree
        self.again, count = fresh, len(self.errors)
        self.check_function(tree, fresh)
        known = [(t, open_) for t, open_ in self.results if t not in ('any', 'null', 'void')]
        firm = [t for t, open_ in known if not open_]
        if known and not firm:                                     # all of them are guesses: the one that says most
            best = known[0]
            for t, open_ in known[1:]:
                if t != best[0] and better(best[1], best[0], t):
                    best = t, open_
            firm = [best[0]]
        if not firm:
            return 'i32' if self.errors else 'any' if any(t == 'any' for t, _ in self.results) else 'null'
        from checker import PLAIN, widest
        return widest(firm) if all(t in PLAIN for t in firm) else firm[0]

    def stmt_local(self, s):
        """fn inside of a function."""
        from checker import Symbol
        sym = Symbol(s.name, 'fn')
        self.scopes[-1][s.name] = sym
        sym.local = Local(s.tree, [])
        sym.local.used = [u for u in self.used_from(s.tree, [s.name])]
        if s.tree.name == s.name:
            sym.local.used.append((s.name, sym))
        return []

    def call_local(self, e, sym):
        """Call it with the types that the arguments have."""
        local, tree = sym.local, sym.local.tree
        names = [p[0] for p in tree.params]
        self.place(e, names, tree.first, f"{e.name}({', '.join(names)})")
        if len(e.args) != len(names):
            self.fail('E008', f"'{e.name}' takes {len(names)} argument{'s' * (len(names) != 1)}, got {len(e.args)}", e, f"{e.name}({', '.join(names)})")
        args, types = [], []
        for a, (name, type_, _) in zip(e.args, tree.params):
            wish = None if name in tree.loose else type_
            a = self.expr(a, wish)
            if name in tree.loose:
                type_ = 'i32' if a.type in ('any', 'null') else a.type
            args.append(self.need(a, type_, f"'{name}' of '{e.name}'"))
            types.append(type_)
        d = self.make_local(local, types, None, e, {n: a.sym for n, a in zip(names, args) if a.kind == 'var' and a.sym.vague})
        return self.call_node(d, args + self.taken(local, e), e, 'any' if d.ret == '?' else d.ret)

    def taken(self, local, at):
        """The values of what a hidden function uses from around it."""
        return [self.expr_var(Node('var', at, name=n)) for n, s in local.used if not s.local]

    def expr_lambda(self, e, want=None):
        """x => x + 1, where a function is wanted."""
        return self.as_value(Local(e.tree, self.used_from(e.tree)), e, want)

    def as_value(self, local, at, want):
        from checker import fn_parts
        tree, ret = local.tree, None
        types = [p[1] for p in tree.params]
        if want and want[-1:] == ';':
            wanted, ret = fn_parts(want)
            if len(wanted) < len(types):
                self.fail('E008', f"This function takes {len(types)} arguments, but it is given {len(wanted)}", at)
            if len(wanted) > len(types):        # as in JavaScript: the others are not looked at
                tree = local.tree = Node('fn', tree, name=tree.name, params=tree.params + [(f'%{i}', t, tree) for i, t in enumerate(wanted[len(types):])],
                                         ret=tree.ret, body=tree.body, loose=tree.loose, first={}, generics=())
                types = [p[1] for p in tree.params]
            types = [w if not t or p[0] in tree.loose else t for w, t, p in zip(wanted, types, tree.params)]
            ret = None if '?' in ret else ret
        types = [t or 'i32' for t in types]
        if ret == 'void' and tree.body and tree.body[-1].kind == 'ret' and len(tree.body) == 1 and tree.ret == '?':      # x => print(x)
            local.tree = Node('fn', tree, name=tree.name, params=tree.params, ret='void', loose=tree.loose, first={}, generics=(),
                              body=[Node('expr', tree, expr=tree.body[0].value)])
        d = self.make_local(local, types, ret, at)
        type_ = f"fn({','.join(types)}){d.ret};"
        used = self.taken(local, at)
        if not used:
            return Node('fnref', at, id=d.id, type=type_)
        return self.keep_values(local, d, types, used, at, type_)

    def keep_values(self, local, d, types, used, at, type_):
        """A function value that uses variables around it: they are put into places of their own when it is made. That is enough where it is
        called at once, and arguments() refuses it elsewhere. The places get their values back after each call, as it may come here again."""
        from checker import Symbol, clone, size_of
        root = self.root or self
        slots, outside = [], {}
        for i, value in enumerate(used):
            id_ = f'{root.id}@{d.id.rsplit("@", 1)[1]}.{i}'
            sym = Symbol(f'%slot{i}', value.type, None, id_)
            root.slots.append((id_, size_of(value.type)))
            slots.append(sym)
            outside[f'%slot{i}'] = sym
        var = lambda name: Node('var', at, name=name)
        n = len(used)
        call = Node('hidden', at, fn=d, args=[var(f'%p{i}') for i in range(len(types))] + [var(f'%v{i}') for i in range(n)])
        put = [Node('assign', at, target=var(f'%slot{i}'), value=var(f'%v{i}')) for i in range(n)]
        body = [Node('let', at, name=f'%v{i}', type=None, value=var(f'%slot{i}')) for i in range(n)]
        if d.ret == 'void':
            body += [Node('expr', at, expr=call)] + put
        else:
            body += [Node('let', at, name='%r', type=None, value=call)] + put + [Node('ret', at, value=var('%r'))]
        wrapper = Node('fn', at, name=d.name, params=[(f'%p{i}', t, at) for i, t in enumerate(types)], ret=d.ret, body=body, loose=(), first={}, generics=())
        w = self.hide(wrapper, clone, outside)
        setter = Node('fn', at, name=d.name, params=[(f'%v{i}', v.type, at) for i, v in enumerate(used)], ret=type_, loose=(), first={}, generics=(),
                      body=clone(put) + [Node('ret', at, value=Node('ready', at, node=Node('fnref', at, id=w.id, type=type_)))])
        s = self.hide(setter, clone, outside)
        call = self.call_node(s, used, at, type_)
        call.takes = [name for name, sym in local.used if not sym.local]
        return call

    def expr_hidden(self, e, want=None):
        return self.call_node(e.fn, [self.expr(a) for a in e.args], e, e.fn.ret)

    def refuse_kept(self, e, fn, args):
        """A lambda that uses variables around it must not be kept for later: they would have changed."""
        for i, a in enumerate(args):
            if a.__dict__.get('takes') and not self.only_calls(fn, i):
                self.fail('E022', f"This function uses '{a.takes[0]}' from around it, but '{e.name}' keeps it for later", a,
                          f"make '{a.takes[0]}' a global, or give the function only its own parameters and globals")

    def only_calls(self, fn, index):
        """Does this function only call its parameter, and not store it or hand it on?"""
        d = fn.__dict__.get('generic') or fn
        from function_parser import tokenize
        text, source = d.__dict__.get('text'), d.__dict__.get('source')
        if text:
            tokens = tokenize(text)
        elif source:
            tokens = source[0][source[1]:]
        else:
            return False
        name, depth, inside, seen = None, 0, False, 0
        for i, t in enumerate(tokens):
            if not inside:                              # the head: find the name of the parameter
                if t.type == '(':
                    depth += 1
                    if depth == 1 and index == 0:
                        name = tokens[i + 1].value
                elif t.type == ')':
                    depth -= 1
                    inside = depth == 0
                elif t.type == ',' and depth == 1:
                    seen += 1
                    if seen == index:
                        name = tokens[i + 1].value
            elif t.type == 'fn' and t.col == 1 and not text:
                return True
            elif t.value == name and t.type == 'name' and tokens[i - 1].type != '.' and not (tokens[i + 1].type == '(' and tokens[i + 1].col == t.end):
                return False
        return True

    def call_made(self, params, ret, body, args, at, name='lambda', key=None):
        """Call a small hidden function made here. `params`: (name, type)."""
        from checker import clone
        root = self.root or self
        d = key and root.made.get(key)
        if not d:
            tree = Node('fn', at, name=name, params=[(n, t, at) for n, t in params], ret=ret, body=body, loose=(), first={}, generics=())
            d = self.hide(tree, clone, {}, key, key and root)
        return self.call_node(d, args, at, d.ret)

    # --- values ---
    def expr_comp(self, e, want=None):
        """[x * x for x in xs if x > 2], {k: v for ...}"""
        listed = want and (want[-2:] == '[]' if e.key is None else want[:4] == 'Map<')
        body = tree_of(e, want if listed else None)
        tree = Node('fn', e, name='list', params=[], ret=want if listed else '?', body=body, loose=(), first={}, generics=())
        local = Local(tree, self.used_from(tree))
        d = self.make_local(local, [], None, e)
        return self.call_node(d, self.taken(local, e), e, d.ret)

    def expr_map(self, e, want=None):
        """{"a": 1}"""
        names = [k for k in e.keys if k.kind == 'var']                      # {name: 1} of JavaScript
        if names and (self.style == 'js' or any(not self.known_symbol(k.name) and not self.lookup(k.name) for k in names) and not self.trusted):
            e.keys = [Node('str', k, value=k.name) if k.kind == 'var' else k for k in e.keys]
        if self.style == 'js':                                               # {[key]: 1}
            e.keys = [k.items[0] if k.kind == 'array' and len(k.items) == 1 else k for k in e.keys]
        if not self.lookup('new_map') and not self.wanted('new_map'):
            self.fail('E010', "Unknown function 'new_map'", e, 'add this line at the top: use "std/map"')
        if not e.keys:
            types = want[3:] if want and want[:4] == 'Map<' else ''
            return self.expr(Node('call', e, name='new_map' + types, args=[]))
        made = not (want and want[:4] == 'Map<') and self.object_of(e, want)
        if made:
            return made
        wide = lambda items, type_: self.expr(Node('array', e, items=items), type_ and type_ + '[]')
        from checker import type_args
        k, v = type_args(want)[1] if want and want[:4] == 'Map<' else (None, None)
        if v is None and len(e.values) > 1 and e.values[0].kind == 'map' and not self.trusted:
            v = self.one_shape(e.values, Node('array', e, items=e.values))
        return self.expr(Node('call', e, name='map_of', args=[ready(wide(e.keys, k)), ready(wide(e.values, v))]))

    def object_of(self, e, want):
        """{name: "Ann", age: 30}: values of several types are the fields of a struct that has no name."""
        names = [k.value for k in e.keys if k.kind == 'str' and k.value.isidentifier()]
        if len(names) != len(e.keys) or len(set(names)) != len(names) or self.trusted:
            return None
        if want and want[:5] == 'Obj__' and list(self.fields(want)) == names:
            return self.expr(Node('call', e, name=want, args=e.values, plain=True))
        from checker import clone
        types = [self.expr(clone(v)).type for v in e.values if not (v.kind == 'array' and not v.items)]            # [] fits any array
        if len(set(types)) == 1 or all(t in ('i32', 'i64', 'f64') for t in types) or any(t in ('any', 'void', 'null') for t in types):
            return None
        return self.expr(Node('call', e, name='Obj__' + '__'.join(names), args=e.values, plain=True))

    def expr_merged(self, e, want=None):
        """{...p, age: 5}, where p is an object with fields of several types"""
        from checker import clone
        types = [self.expr(clone(p)).type for p in e.first]
        if not all(t[:5] == 'Obj__' for t in types) or any(k.kind not in ('str', 'var') for k in e.keys):
            return self.expr(e.whole, want)
        fields = {n: Node('field', e, base=clone(p), name=n) for p, t in zip(e.first, types) for n in self.fields(t)}
        fields.update((k.value if k.kind == 'str' else k.name, v) for k, v in zip(e.keys, e.values))
        return self.expr(Node('call', e, name='Obj__' + '__'.join(fields), args=list(fields.values()), plain=True), want)

    def one_shape(self, items, e):
        """[{price: 10}, {price: 2.5}]: the type that all of them can have, or None."""
        from checker import clone, type_args, widest
        if e.items[0].kind == 'array':
            full = next((self.expr(clone(i)).type for i in items if i.kind != 'array' or i.items), None)
            return full if any(i.kind == 'array' and not i.items for i in items) else None
        types = [self.expr(clone(i)).type for i in items]
        same = {tuple(k.value for k in i.keys if k.kind == 'str' and k.value.isidentifier()) if i.kind == 'map' else () for i in items}
        if len(same) == 1 and all(t == 'Map<str,f64>' for t in types) and len(next(iter(same))) == len(items[0].keys) > 1:         # {price: 0.5, qty: 10} in each: fields of their own
            rows = [[self.expr(clone(v)).type for v in i.values] for i in items]
            if any(len(set(row)) > 1 for row in rows):
                types = [f"Obj__{'__'.join(k.value for k in i.keys)}<{','.join(row)}>" for i, row in zip(items, rows)]
                if len(set(types)) == 1:
                    return types[0]
        if len(set(types)) == 1 or any(t[:5] != 'Obj__' for t in types):
            return None
        parts = [type_args(t) for t in types]
        if any(name != parts[0][0] for name, _ in parts):
            return None
        if all(i.kind == 'map' for i in items):                               # [{tags: ["a"]}, {tags: []}]: an empty list says nothing
            rows = [[None if v.kind == 'array' and not v.items else t for v, t in zip(i.values, args)] for i, (_, args) in zip(items, parts)]
            rows = [[t or next((r[at] for r in rows if r[at]), 'i32[]') for at, t in enumerate(row)] for row in rows]
            parts = [(parts[0][0], row) for row in rows]
        wide = [row[0] if len(set(row)) == 1 else widest(row) if all(t in NUMBERS for t in row) else None for row in zip(*(args for _, args in parts))]
        return None if None in wide else f"{parts[0][0]}<{','.join(wide)}>"

    def expr_typed(self, e, want=None):
        """[]int{1, 2}"""
        self.check_type(e.type, e)
        return self.need(self.expr(e.value, e.type), e.type, "value")

    def expr_spread(self, e, want=None):
        self.fail('E003', "These values cannot be spread here", e, "[*a, *b] joins arrays, print(*xs) shows the elements, max(*xs) takes them all")

    def expr_set(self, e, want=None):
        """{1, 2, 3}: a map whose values are true."""
        if self.style == 'js' and all(i.kind == 'var' for i in e.items):                # {name, age}
            return self.expr_map(Node('map', e, keys=[Node('str', i, value=i.name) for i in e.items], values=e.items), want)
        return self.expr_map(Node('map', e, keys=e.items, values=[Node('bool', e, value=True) for _ in e.items]), want)

    def expr_tuple(self, e, want=None):
        if len(e.items) > 6 or len(e.items) == 1:
            return self.expr(Node('array', e, items=e.items), want)
        if not 2 <= len(e.items) <= 6:
            self.fail('E003', "2 to 6 values go together", e, "use a struct for more")
        return self.expr(Node('call', e, name=f'Tuple{len(e.items)}', args=e.items), want)

    def expr_chain(self, e):
        """0 <= x < 10"""
        items = [self.expr(i) for i in e.items]
        if any(i.type in ('any', 'void') for i in items):
            return Node('bool', e, value=False, type='bool')
        simple = all(i.kind in SIMPLE or not has_call(i) for i in items[1:-1])
        parts = [ready(i) for i in items] if simple else [Node('var', e, name=f'%{n}') for n in range(len(items))]
        whole = None
        for a, op, b in zip(parts, e.signs, parts[1:]):
            part = Node('bin', e, op=op, left=a, right=b, augmented=False)
            whole = Node('bin', e, op='and', left=whole, right=part, augmented=False) if whole else part
        if simple:
            return self.expr(whole)
        return self.call_made([(f'%{n}', i.type) for n, i in enumerate(items)], 'bool', [Node('ret', e, value=whole)], items, e)

    def expr_form(self, e):
        """{x:>8.2f}"""
        x, way = self.expr(e.value), e.way
        number = x.type in NUMBERS and x.type != 'bool' and not type_is_letter(x)
        int_ = lambda v: Node('num', e, value=v, type='i32')
        if not number and (way in tuple('dfxXboeg%') and way or e.digits is not None or e.comma) and x.type != 'any':
            self.fail('E011', f"This format is for numbers, got {self.type_name(x.type)}", e)
        if way == '%':
            x = self.expr(Node('bin', e, op='*', left=ready(x), right=Node('num', e, value=100.0), augmented=False))
            text = self.make_call('__concat', [self.make_call('fixed', [x, int_(6 if e.digits is None else e.digits)], e), Node('str', e, value='%', type='str', raw=False)], e)
        elif way in ('x', 'X', 'b', 'o') and way:
            text = self.make_call('__str_base', [self.need(x, 'i64', "number"), int_({'b': 2, 'o': 8}.get(way, 16)), int_(way == 'X')], e)
            if e.__dict__.get('before'):
                text = self.make_call('__concat', [Node('str', e, value='0' + way, type='str', raw=False), text], e)
        elif way in ('e',):
            self.fail('E003', "Unknown format 'e'", e, "{x:.3f} gives three decimals")
        elif e.digits is not None and way != 'g':
            text = self.make_call('fixed', [self.need(x, 'f64', "number"), int_(e.digits)], e)
        elif way == 'f':
            text = self.make_call('fixed', [self.need(x, 'f64', "number"), int_(6)], e)
        else:
            text = self.call_str(Node('call', e, name='str', args=[ready(x)]))
        if e.comma:
            text = self.make_call('__commas', [text], e)
        if e.plus and number:
            text = self.make_call('__plus', [text], e)
        if e.width:
            side = {'<': 0, '>': 1, '^': 2}.get(e.side, 1 if number else 0)
            side = 3 if e.fill == '0' and number and side == 1 else side
            text = self.make_call('__pad', [text, int_(e.width), int_(side), int_(utf8(e.fill)[0])], e)
        return text

    def type_name(self, type_):
        from checker import show
        return show(type_)

    def text_of(self, x, at):
        """The text of an array, a map, several values or a struct."""
        type_ = x.type
        var = lambda name: Node('var', at, name=name)
        text = lambda value: Node('str', at, value=value)
        add = lambda value: Node('assign', at, target=var('%t'), value=Node('bin', at, op='+', left=var('%t'), right=value, augmented=True))
        say = lambda value: Node('call', at, name='str', args=[value])
        body = [Node('let', at, name='%t', type=None, value=text(''))]
        comma = Node('if', at, cond=Node('bin', at, op='>', left=var('%i'), right=Node('num', at, value=0), augmented=False), then=[add(text(', '))], other=[])
        fields = self.fields(type_)
        if type_[-2:] == '[]':
            body += [add(text('[')), Node('for', at, name='%i', second='%v', more=[], start=var('%x'), stop=None, body=[comma, add(say(var('%v')))]), add(text(']'))]
        elif fields.keys() >= {'keys', 'values', 'slots'}:
            of = lambda name: Node('index', at, base=Node('field', at, base=var('%x'), name=name), index=var('%i'))
            entry = [comma, add(say(of('keys')))]
            if type_[-6:] != ',bool>':
                entry += [add(text(': ')), add(say(of('values')))]
            body += [add(text('{')), Node('for', at, name='%i', second=None, more=[], start=Node('num', at, value=0), stop=Node('field', at, base=Node(
                'field', at, base=var('%x'), name='keys'), name='length'), body=entry), add(text('}'))]
        elif fields:
            own = type_.split('<')[0].lower() + '_text'
            if self.lookup(own):
                return self.expr(Node('call', at, name=own, args=[ready(x)]))
            body.insert(0, Node('if', at, cond=Node('bin', at, op='==', left=var('%x'), right=var('null'), augmented=False), then=[Node('ret', at, value=text('null'))], other=[]))
            object_ = type_[:5] == 'Obj__'
            body.append(add(text('{' if object_ else '(' if ASIDE.match(type_) else type_.split('<')[0] + '(')))
            for i, (name, (_, t, _)) in enumerate(fields.items()):
                (i or object_) and body.append(add(text(', ' * bool(i) + (name + ': ') * object_)))
                body.append(add(text('...') if t in ('ptr',) or t[-1:] == ';' else say(Node('field', at, base=var('%x'), name=name))))
            body.append(add(text('}' if object_ else ')')))
        else:
            self.fail('E011', f"Cannot turn {self.type_name(type_)} into str", at)
        body.append(Node('ret', at, value=var('%t')))
        return self.call_made([('%x', type_)], 'str', body, [x], at, 'text', ('text', type_))

    def json_of(self, x, at, tight):
        """json.dumps(x), JSON.stringify(x): the text follows from the type."""
        type_, var = x.type, lambda name: Node('var', at, name=name)
        if type_ == 'str':
            return self.expr(Node('call', at, name=self.of_std('json_quoted'), args=[ready(x)]))
        if type_ in NUMBERS or type_ == 'null':
            return self.expr(Node('call', at, name='str', args=[ready(x)])) if type_ != 'null' else self.expr(Node('str', at, value='null'))
        text = lambda value: Node('str', at, value=value)
        add = lambda value: Node('assign', at, target=var('%t'), value=Node('bin', at, op='+', left=var('%t'), right=value, augmented=True))
        say = lambda value: Node('call', at, name='%json', args=[value], tight=tight)
        comma, colon = (',', ':') if tight else (', ', ': ')
        between = Node('if', at, cond=Node('bin', at, op='>', left=var('%i'), right=Node('num', at, value=0), augmented=False), then=[add(text(comma))], other=[])
        fields = self.fields(type_)
        empty = Node('if', at, cond=Node('bin', at, op='==', left=var('%x'), right=var('null'), augmented=False), then=[Node('ret', at, value=text('null'))], other=[])
        body = [empty, Node('let', at, name='%t', type=None, value=text(''))]
        if type_[-2:] == '[]' or type_[:4] == 'Map<' and type_[-6:] == ',bool>' and self.style == 'py':
            xs = var('%x') if type_[-2:] == '[]' else Node('field', at, base=var('%x'), name='keys')
            body += [add(text('[')), Node('for', at, name='%i', second='%v', more=[], start=xs, stop=None, body=[between, add(say(var('%v')))]), add(text(']'))]
        elif type_[:4] == 'Map<':
            entry = [between, add(Node('call', at, name=self.of_std('json_quoted'), args=[Node('call', at, name='str', args=[var('%k')])])), add(text(colon)), add(say(var('%v')))]
            count = Node('let', at, name='%i', type=None, value=Node('num', at, value=0))
            more = Node('assign', at, target=var('%i'), value=Node('bin', at, op='+', left=var('%i'), right=Node('num', at, value=1), augmented=True))
            body += [add(text('{')), count, Node('for', at, name='%k', second='%v', more=[], start=var('%x'), stop=None, body=[*entry, more]), add(text('}'))]
        elif ASIDE.match(type_):
            for i, name in enumerate(fields):
                body += [add(text(comma if i else '[')), add(say(Node('field', at, base=var('%x'), name=name)))]
            body.append(add(text(']')))
        elif fields:
            for i, name in enumerate(fields):
                body += [add(text((comma if i else '{') + f'"{name}"' + colon)), add(say(Node('field', at, base=var('%x'), name=name)))]
            body.append(add(text('}')))
        else:
            self.fail('E011', f"Cannot turn {self.type_name(type_)} into JSON", at)
        body.append(Node('ret', at, value=var('%t')))
        return self.call_made([('%x', type_)], 'str', body, [x], at, 'json', ('json', type_, tight))

    def from_json(self, e, type_):
        """from_json<Item>(text): the value that the text describes, or what is empty where a field is missing or of another kind."""
        return self.expr(Node('call', e, name='%from', args=[Node('call', e, name=self.of_std('json_parse'), args=e.args)], of=type_))

    def of_json(self, e, type_):
        """The value of this type that a Json holds."""
        kinds = {'i32': 'json_int', 'i64': 'json_long', 'f64': 'json_float', 'bool': 'json_bool', 'str': 'json_string'}
        if type_ in kinds:
            return self.expr(Node('call', e, name=self.of_std(kinds[type_]), args=e.args))
        var = lambda name: Node('var', e, name=name)
        of = lambda value, t: Node('call', e, name='%from', args=[value], of=t)
        field = lambda name: Node('field', e, base=var('%j'), name=name)
        empty = Node('if', e, cond=Node('bin', e, op='==', left=var('%j'), right=var('null'), augmented=False), then=[Node('ret', e, value=var('null'))], other=[])
        fields = self.fields(type_)
        if type_[-2:] == '[]':
            body = [Node('let', e, name='%t', type=type_, value=Node('array', e, items=[])),
                    Node('for', e, name='%i', second='%v', more=[], start=field('items'), stop=None, body=[
                        Node('expr', e, expr=Node('call', e, name='push', args=[var('%t'), of(var('%v'), type_[:-2])]))]),
                    Node('ret', e, value=var('%t'))]
        elif type_[:8] == 'Map<str,':
            body = [Node('let', e, name='%t', type=type_, value=Node('map', e, items=[], keys=[], values=[])),
                    Node('for', e, name='%i', second='%v', more=[], start=field('items'), stop=None, body=[
                        Node('expr', e, expr=Node('call', e, name='map_set', args=[
                            var('%t'), Node('index', e, base=field('keys'), index=var('%i')), of(var('%v'), type_[8:-1])]))]),
                    Node('ret', e, value=var('%t'))]
        elif fields and not ASIDE.match(type_) and type_[:4] != 'Map<':
            body = [Node('ret', e, value=Node('call', e, name=type_, args=[
                of(Node('call', e, name=self.of_std('json_get'), args=[var('%j'), Node('str', e, value=n)]), f[1]) for n, f in fields.items()]))]
        else:
            self.fail('E011', f"Cannot make {self.type_name(type_)} from JSON", e)
        j = self.expr(e.args[0])
        return self.call_made([('%j', j.type)], type_, [empty, *body], [j], e, 'from_json', ('from_json', type_))

    def expr_draw(self, e, want=None):
        """A value for a test that runs with many; shown when it failed. 0 or nothing is what a smaller example tends to."""
        value = self.drawn(e, e.of, ())
        if not e.__dict__.get('name'):
            return value
        show = Node('if', e, cond=Node('call', e, name='test_showing', args=[]), then=[Node('expr', e, expr=Node('call', e, name='test_show', args=[
            Node('str', e, value=e.name), Node('call', e, name='%json', args=[Node('var', e, name='%x')], tight=False)]))], other=[])
        return self.call_made([('%x', e.of)], e.of, [show, Node('ret', e, value=Node('var', e, name='%x'))], [value], e, 'show', ('show', e.of, e.name))

    def drawn(self, e, type_, around):
        if type_ in ('i32', 'i64', 'f64', 'bool', 'str'):
            return self.expr(Node('call', e, name='test_' + type_, args=[]))
        var = lambda name: Node('var', e, name=name)
        fields = self.fields(type_)
        if type_[-2:] == '[]':
            more = Node('call', e, name='test_more', args=[Node('call', e, name='len', args=[var('%t')])])
            body = [Node('let', e, name='%t', type=type_, value=Node('array', e, items=[])), Node('while', e, cond=more, body=[
                Node('expr', e, expr=Node('call', e, name='push', args=[var('%t'), Node('draw', e, of=type_[:-2])]))]), Node('ret', e, value=var('%t'))]
        elif fields and type_[:4] != 'Map<':
            if type_ in self.__dict__.setdefault('drawing', []):
                return self.expr(var('null'))
            body = [Node('ret', e, value=Node('call', e, name=type_, args=[
                var('null') if f[1] == type_ else Node('draw', e, of=f[1]) for f in fields.values()]))]
        else:
            self.fail('E011', f"Cannot make values of {self.type_name(type_)} for a test", e, "take numbers, texts, arrays or structs of them and build it from these")
        return self.call_made([], type_, body, [], e, 'draw', ('draw', type_))

    # --- methods of other languages ---
    def of_struct(self, e, struct, name, args):
        """Point.new(1, 2), Point::origin(): a function of the struct itself."""
        own = f'{struct.lower()}_{name}'
        if self.lookup(own):
            return Node('call', e, name=own, args=args)
        if name in ('new', 'create', 'of'):
            return Node('call', e, name=struct, args=args)

    def familiar_method(self, e, x, base, name, args, value):
        """What texts, arrays and numbers are asked elsewhere; None if it is as usual. `value`: is the result used?"""
        known = self.lookup(name)
        if self.trusted or known and known.kind == 'fn' and known is not self.library.get(name) and not known.file.trusted and not self.style:
            return None
        call = lambda name, *more: Node('call', e, name=self.of_std(name), args=[base, *more])
        number = lambda v: Node('num', e, value=v)
        type_, one, none = x.type, len(args) == 1, not args
        if name in SAME and none:
            return base
        if type_ == 'i32' and habits.METHODS.get(name, '')[:3] == 'is_' and none:           # of a byte
            return Node('call', e, name=habits.METHODS[name], args=[Node('call', e, name='chr', args=[ready(x)])])
        if type_ != 'str' and type_[-2:] != '[]':
            return None
        if name in ('isEmpty', 'is_empty', 'empty') and none:
            return Node('bin', e, op='==', left=call('len'), right=number(0), augmented=False)
        if name in ('slice', 'substring') and len(args) < 3:
            return Node('part', e, args=[base, *args, None, None][:3])
        if name == 'concat' and one:
            return Node('bin', e, op='+', left=base, right=args[0], augmented=False)
        if type_ == 'str':
            if name == 'split' and (none or one and args[0].kind == 'str' and not args[0].value):
                return call('words' if none else 'letters')
            if name == 'count' and one:
                return call('count_text', args[0])
            if name == 'equals' and one:
                return Node('bin', e, op='==', left=base, right=args[0], augmented=False)
            if name == 'at' and one:
                return call('letter_at', args[0])
            if name in ('index', 'rindex') and one:
                return call('find' if name == 'index' else 'find_last', args[0])
            if name == 'replace' and len(args) == 2 and self.style == 'js':                   # there only the first one
                return call('replace_some', *args, number(1))
            return None
        item = type_[:-2]
        if name in ('map', 'filter', 'transform', 'flatMap') and one and args[0].kind == 'lambda' and (len(args[0].tree.params) == 2 or name == 'flatMap'):      # xs.map((x, i) => x * i)
            two = len(args[0].tree.params) == 2
            made = Node('call', e, name='this', target=args[0], args=[Node('var', e, name='%v'), Node('var', e, name='%k')][:2 if two else 1])
            clauses = [Node('for', e, name='%k', second='%v', more=[], start=base, stop=None, body=[])]
            if name == 'filter':
                clauses.append(Node('if', e, cond=made, then=[], other=[]))
            out = Node('comp', e, value=Node('var', e, name='%v') if name == 'filter' else made, key=None, clauses=clauses, bare=False)
            return Node('call', e, name=self.of_std('flat'), args=[out]) if name == 'flatMap' else out
        if name == 'at' and one:
            return Node('index', e, base=base, index=args[0])
        if name == 'splice' and (len(args) > 2 or one):                       # xs.splice(1, 0, 9), xs.splice(2)
            if one:
                return call('splice', args[0], call('len'))
            return call('splice_in', args[0], args[1], Node('array', e, items=args[2:]))
        if name == 'lastIndexOf' and one:
            return call('last_index_of', args[0])
        if name in ('popleft', 'shift', 'pop_front', 'removeFirst') and none:
            return call('remove', number(0))
        if name in ('appendleft', 'unshift', 'push_front', 'addFirst') and one:
            return call('insert', number(0), args[0])
        if name in ('add', 'offer', 'enqueue', 'addLast') and one:
            return call('push', args[0])
        if name == 'get' and one:
            return Node('index', e, base=base, index=args[0])
        if name == 'join' and len(args) < 2 and (item != 'str' or none):
            whole = base if item == 'str' else call('transform', Node('var', e, name='chr' if x.kind == 'var' and x.sym.letter else 'str'))
            return Node('call', e, name='join', args=[whole, args[0] if args else Node('str', e, value=',')])
        if name in ('reverse', 'sort') and none and value:
            return call('reversed' if name == 'reverse' else 'sorted')
        if name == 'sort' and value:
            two = len(args) == 1 and args[0].kind == 'lambda' and len(args[0].tree.params) == 2
            return call('sorted_by' if two else 'sorted', *args)
        if name == 'fill' and one and base.kind == 'call' and base.name == 'Array' and len(base.args) == 1:
            return Node('bin', e, op='*', left=Node('array', e, items=args), right=base.args[0], augmented=False)
        if name == 'reduce' and one:
            return Node('call', e, name='reduce', args=[Node('part', e, args=[base, number(1), None]), args[0], Node('index', e, base=base, index=number(0))])
        return None

    def or_nothing(self, e):
        """a ?? b: b only where there is no a"""
        from checker import clone
        a, b = e.left, e.right
        pick = lambda cond, left: Node('pick', e, cond=cond, left=left, right=b)
        if a.kind in ('field', 'index'):
            base = self.expr(clone(a.base))
            if 'keys' in self.fields(base.type):
                key = Node('str', a, value=a.name) if a.kind == 'field' else a.index
                return pick(Node('has', e, item=clone(key), within=clone(a.base)), Node('index', a, base=a.base, index=key))
            if a.kind == 'field' and self.fields(base.type) and a.name not in self.fields(base.type):
                return b
        x = self.expr(clone(a))
        if x.type in NUMBERS:
            return ready(x)
        if x.type == 'null':
            return b
        there = lambda v: Node('bin', e, op='!=', left=v, right=Node('var', e, name='null'), augmented=False)
        if a.kind == 'var':
            return pick(there(clone(a)), a)
        y = self.expr(clone(b), x.type)
        return ready(self.call_made([('%a', x.type), ('%b', y.type)], x.type, [Node('ret', e, value=Node('pick', e, cond=there(Node('var', e, name='%a')), left=Node('var', e, name='%a'),
                                    right=Node('var', e, name='%b')))], [x, y], e))

    def kind_of(self, x, e):
        """typeof x"""
        name = 'boolean' if x.type == 'bool' else 'number' if x.type in NUMBERS else 'string' if x.type == 'str' else 'undefined' if x.type == 'null' else 'function' if x.type[-1:] == ';' else 'object'
        return Node('str', e, value=name)

    def is_kind(self, x, wanted, e):
        """isinstance(x, int), type(x) == str"""
        names = [n.name for n in (wanted.items if wanted.kind == 'tuple' else [wanted]) if n.kind == 'var']
        kinds = {'int': ('i32', 'i64'), 'float': ('f64', 'f32'), 'str': ('str',), 'bool': ('bool',)}
        type_ = x.type.split('<')[0]
        found = any(type_ in kinds.get(n, (n,)) or n in ('list', 'List') and x.type[-2:] == '[]' or n in ('dict', 'set', 'Dict', 'Set', 'Map') and type_ == 'Map' or n in (
            'tuple', 'Tuple') and ASIDE.match(x.type) or n == 'int' and type_ == 'bool' for n in names)
        return Node('bool', e, value=bool(found))

    def for_each(self, e):
        """xs.forEach(x => print(x)) is a loop."""
        if not (e.kind == 'call' and e.name in ('forEach', 'for_each') and 'target' in e.__dict__ and e.target.kind == 'field' and len(e.args) == 1 and e.args[0].kind == 'lambda'):
            return None
        tree, base = e.args[0].tree, e.target.base
        names = [p[0] for p in tree.params]
        body = [Node('expr', s, expr=s.value) if s.kind == 'ret' and s.value is not None else Node('continue', s) if s.kind == 'ret' else s for s in tree.body]
        if not names or len(names) > 2:
            return None
        if len(names) == 2:
            names.reverse()                                       # (value, place), and here the place comes first
        return Node('for', e, name=names[0], second=names[1] if len(names) > 1 else None, more=[], start=base, stop=None, body=body)

    def listed(self, a):
        """What a loop goes through, as an array: the keys of a map, the letters of a text, the values of (1, 2, 3)."""
        from checker import clone
        if a.kind == 'spread':
            return a.value
        if a.kind == 'tuple':
            return Node('array', a, items=a.items)
        if a.kind not in ('var', 'call', 'index', 'field', 'str', 'bin', 'set', 'map', 'pick', 'part', 'text') or a.kind == 'call' and 'target' not in a.__dict__ and a.name in (
                'range', 'map', 'filter', 'zip', 'list', 'reversed', 'sorted', 'transform', 'letters'):
            return a
        x = self.expr(clone(a))
        if x.type == 'str':
            return Node('call', a, name='letters', args=[a])
        if ASIDE.match(x.type):
            return Node('array', a, items=[Node('field', a, base=clone(a), name=n) for n in self.fields(x.type)])
        if 'keys' in self.fields(x.type):
            return Node('field', a, base=a, name='keys')
        return a

    def first_of(self, body):
        """(a, b) => a.age - b.age says with a number below 0 that a comes first; here that is true or false."""
        less = lambda at, a, b: Node('bin', at, op='<', left=a, right=b, augmented=False)

        def turn(v):
            if v.kind == 'bin' and v.op == '-':
                return less(v, v.left, v.right)
            if v.kind == 'bin' and v.op == 'or' and v.left.kind == 'bin' and v.left.op == '-':               # b.n - a.n || a.name.localeCompare(b.name)
                a, b = v.left.left, v.left.right
                same = Node('bin', v, op='==', left=copy.deepcopy(a), right=copy.deepcopy(b), augmented=False)
                return Node('bin', v, op='or', left=less(v, a, b), right=Node('bin', v, op='and', left=same, right=turn(v.right), augmented=False), augmented=False)
            if v.kind == 'call' and v.name in ('localeCompare', 'compareTo') and 'target' in v.__dict__ and v.target.kind == 'field' and v.args:
                return less(v, v.target.base, v.args[0])
            if v.kind == 'num':
                return Node('bool', v, value=v.value < 0)
            if v.kind == 'un' and v.op == '-':
                x = v.operand
                return less(v, x.right, x.left) if x.kind == 'bin' and x.op == '-' else less(v, v, Node('num', v, value=0))
            if v.kind == 'pick':
                return Node('pick', v, cond=v.cond, left=turn(v.left), right=turn(v.right))
            return v

        for s in body:
            if s.kind == 'ret' and s.value is not None:
                s.value = turn(s.value)
            elif s.kind not in ('lambda', 'local'):
                for value in s.__dict__.values():
                    if value.__class__ is list and value and value[0].__class__ is Node:
                        self.first_of(value)

    def small_lambda(self, at, make):
        """A function without a name, of one parameter."""
        body = [Node('ret', at, value=make(Node('var', at, name='%k')))]
        return Node('lambda', at, tree=Node('fn', at, name='lambda', params=[('%k', None, at)], ret='?', body=body, loose=('%k',), first={}, generics=()))

    def as_key(self, by):
        """key = counts.get, itemgetter(1), attrgetter("age"), str.lower"""
        if by.kind == 'field' and by.name in ('get', '__getitem__'):
            return self.small_lambda(by, lambda k: Node('index', by, base=by.base, index=k))
        if by.kind == 'field' and by.base.kind == 'var' and by.base.name in ('str', 'String') and not self.known_symbol(by.base.name):
            return Node('var', by, name=habits.METHODS.get(by.name, by.name))
        if by.kind == 'call' and by.name in ('itemgetter', 'attrgetter') and len(by.args) == 1:
            if by.name == 'itemgetter':
                return self.small_lambda(by, lambda k: Node('index', by, base=k, index=by.args[0]))
            return self.small_lambda(by, lambda k: Node('field', by, base=k, name=by.args[0].value))
        return by

    # --- signs ---
    def special_op(self, e, op, a, b):
        """What + * == mean for texts and arrays beyond the plain cases, ** and //. None if nothing special."""
        from checker import is_number, memory_size, wrap
        numbers = a.type in NUMBERS and b.type in NUMBERS
        if not numbers and not self.trusted and a.type not in NUMBERS + ('str', 'ptr', 'null') and a.type[-1:] not in '];':
            own = f"{a.type.split('<')[0].lower()}_"
            for name in (SIGNS.get(op), SIGNS.get(op, '__')[2:-2]):
                d = name and self.lookup(own + name)
                if d and d.kind == 'fn' and b.type != 'null' and len(d.types) == 2:
                    return self.expr(Node('call', e, name=own + name, args=[ready(a), ready(b)]))
            other = SIGNS.get({'<': '>', '>': '<', '<=': '>=', '>=': '<='}.get(op))
            if other and b.type == a.type and (self.lookup(own + other) or self.lookup(own + other[2:-2])):            # a > b is b < a
                return self.special_op(e, {'<': '>', '>': '<', '<=': '>=', '>=': '<='}[op], b, a)
            if op == '!=' and b.type != 'null' and self.lookup(own + '__eq__'):
                return Node('un', e, op='not', operand=self.special_op(e, '==', a, b), type='bool')
            if a.type[:4] == b.type[:4] == 'Map<' and op == '^':
                parts = [Node('call', e, name='map_difference', args=[ready(x), ready(y)]) for x, y in ((a, b), (b, a))]
                return self.expr(Node('call', e, name='map_union', args=parts))
            if a.type[:4] == b.type[:4] == 'Map<' and op in ('|', '&', '-'):
                return self.expr(Node('call', e, name={'|': 'map_union', '&': 'map_intersection', '-': 'map_difference'}[op], args=[ready(a), ready(b)]))
        if op == '**' and numbers:
            if 'f64' in (a.type, b.type) or b.kind == 'num' and b.value < 0:
                return self.make_call('pow', [self.need(a, 'f64', "left side of **"), self.need(b, 'f64', "right side of **")], e)
            type_ = 'i64' if 'i64' in (a.type, b.type) else 'i32'
            if a.kind == b.kind == 'num' and b.value < 64:
                return Node('num', e, value=wrap(int(a.value) ** int(b.value), type_), type=type_)
            return self.make_call('__power_' + type_, [self.need(a, type_, "left side of **"), self.need(b, 'i32', "right side of **")], e)
        if op == '//' and numbers:
            type_ = 'f64' if 'f64' in (a.type, b.type) else 'i64' if 'i64' in (a.type, b.type) else 'i32'
            if is_number(b) and b.value == 0:
                self.fail('E016', "Division by zero", e)
            if type_ != 'f64' and a.kind == b.kind == 'num':
                return Node('num', e, value=int(a.value) // int(b.value), type=type_)
            return self.make_call('__floor_' + type_, [self.need(a, type_, "left side of //"), self.need(b, type_, "right side of //")], e)
        if op == '*' and 'i32' in (a.type, b.type):
            x, n = (b, a) if a.type == 'i32' else (a, b)
            if x.type == 'str':
                return self.make_call('__times_text', [x, n], e)
            if x.type[-2:] == '[]':
                return self.make_call('__times_array', [self.fresh(x), n, Node('num', e, value=memory_size(x.type[:-2]), type='i32')], e, x.type)
        if op == '+' and a.type[-2:] == b.type[-2:] == '[]' and not self.trusted:
            if a.type != b.type:
                self.improve(a, b.type)
                self.improve(b, a.type)
            if a.type == b.type:
                return self.make_call('__join_arrays', [self.fresh(a), self.fresh(b), Node('num', e, value=memory_size(a.type[:-2]), type='i32')], e, a.type)
        maps = a.type[:4] == b.type[:4] == 'Map<' and op in ('==', '!=') and not self.trusted and self.style != 'js'         # there two objects are never the same
        if maps and a.type != b.type:
            self.improve(a, b.type)
            self.improve(b, a.type)
        if op in ('==', '!=') and a.type == b.type and (a.type[-2:] == '[]' and not self.trusted or ASIDE.match(a.type) or maps or self.compares(a.type)):
            same = self.same_values(a, b, e)
            return same if op == '==' else Node('un', e, op='not', operand=same, type='bool')
        if op in ('<', '>', '<=', '>=') and a.type == b.type and (ASIDE.match(a.type) or a.type[-2:] == '[]' and not self.trusted):
            return self.order(op, a, b, e)
        if op in ('<=', '>=') and a.type[:4] == 'Map<' and a.type == b.type and not self.trusted:                  # is every one of these there, too?
            rest = Node('call', e, name='map_difference', args=[ready(a), ready(b)] if op == '<=' else [ready(b), ready(a)])
            return self.expr(Node('bin', e, op='==', left=Node('call', e, name='len', args=[rest]), right=Node('num', e, value=0), augmented=False))

    def deep(self, type_):
        """Are two values of this type equal when they hold the same? In JavaScript two objects never are."""
        return not self.trusted and self.style != 'js' and (type_[-2:] == '[]' or type_[:4] == 'Map<' or self.compares(type_))

    def search(self, what, within, item, at):
        """x in xs, index_of, count_of and remove_value for elements that are compared by what they hold."""
        var = lambda name: Node('var', at, name=name)
        number = lambda value: Node('num', at, value=value)
        give = lambda value: Node('ret', at, value=value)
        yes, no = Node('bool', at, value=True), Node('bool', at, value=False)
        type_, before, ret = within.type[:-2], [], 'bool'
        if what == 'in':
            found, last = [give(yes)], no
        elif what == 'index_of':
            found, last, ret = [give(var('%i'))], number(-1), 'i32'
        elif what == 'count_of':
            before = [Node('let', at, name='%n', type=None, value=number(0))]
            found, last, ret = [Node('assign', at, target=var('%n'), value=Node('bin', at, op='+', left=var('%n'), right=number(1), augmented=True))], var('%n'), 'i32'
        else:
            found, last = [Node('expr', at, expr=Node('call', at, name=self.of_std('remove'), args=[var('%xs'), var('%i')])), give(yes)], no
        test = Node('if', at, cond=Node('bin', at, op='==', left=var('%v'), right=var('%x'), augmented=False), then=found, other=[])
        body = [*before, Node('for', at, name='%i', second='%v', more=[], start=var('%xs'), stop=None, body=[test]), give(last)]
        return self.call_made([('%xs', within.type), ('%x', type_)], ret, body, [within, self.need(item, type_, 'the value to look for')], at, what, (what, type_))

    def compares(self, type_):
        """Is it a dataclass? Two of these are equal when their fields are."""
        d = not self.trusted and type_ not in NUMBERS + ('str', 'ptr', 'null') and type_[-1:] not in '];' and self.lookup(type_)
        return bool(d) and d.kind == 'struct' and bool(d.at.__dict__.get('whole'))

    def same_values(self, a, b, at):
        """[1, 2] == [1, 2] compares what is inside."""
        var = lambda name: Node('var', at, name=name)
        differ = lambda x, y: Node('if', at, cond=Node('bin', at, op='!=', left=x, right=y, augmented=False), then=[Node('ret', at, value=Node('bool', at, value=False))], other=[])
        size = lambda name: Node('call', at, name='len', args=[var(name)])
        none = lambda name: Node('bin', at, op='==', left=var(name), right=var('null'), augmented=False)
        missing = [Node('if', at, cond=none('%a'), then=[Node('ret', at, value=none('%b'))], other=[]),
                   Node('if', at, cond=none('%b'), then=[Node('ret', at, value=Node('bool', at, value=False))], other=[])]
        if a.type[:4] == 'Map<':                                  # Counter(a) == Counter(b)
            body = [*missing, differ(size('%a'), size('%b')), Node('for', at, name='%k', second='%v', more=[], start=var('%a'), stop=None, body=[
                        Node('if', at, cond=Node('un', at, op='not', operand=Node('has', at, item=var('%k'), within=var('%b'))), then=[
                            Node('ret', at, value=Node('bool', at, value=False))], other=[]),
                        differ(var('%v'), Node('index', at, base=var('%b'), index=var('%k')))])]
        elif a.type[-2:] == '[]':
            body = [differ(size('%a'), size('%b')), Node('for', at, name='%i', second='%v', more=[], start=var('%a'), stop=None, body=[
                differ(var('%v'), Node('index', at, base=var('%b'), index=var('%i')))])]
        else:
            body = [differ(Node('field', at, base=var('%a'), name=n), Node('field', at, base=var('%b'), name=n)) for n in self.fields(a.type)]
            if not ASIDE.match(a.type):
                body = missing + body
        body.append(Node('ret', at, value=Node('bool', at, value=True)))
        return self.call_made([('%a', a.type), ('%b', a.type)], 'bool', body, [a, b], at, 'same', ('same', a.type))

    def order(self, op, a, b, at):
        """(1, "b") < (2, "a"): the first values that differ decide."""
        from checker import clone
        var = lambda name: Node('var', at, name=name)
        body = []
        if a.type[-2:] == '[]':
            size = lambda name: Node('call', at, name='len', args=[var(name)])
            x, y = (Node('index', at, base=var(name), index=var('%i')) for name in ('%a', '%b'))
            body.append(Node('for', at, name='%i', second=None, more=[], start=Node('call', at, name='min', args=[size('%a'), size('%b')]), stop=None, body=[
                Node('if', at, cond=Node('bin', at, op='!=', left=x, right=y, augmented=False), then=[
                    Node('ret', at, value=Node('bin', at, op=op[0], left=clone(x), right=clone(y), augmented=False))], other=[])]))
            body.append(Node('ret', at, value=Node('bin', at, op=op, left=size('%a'), right=size('%b'), augmented=False)))
            return self.call_made([('%a', a.type), ('%b', a.type)], 'bool', body, [a, b], at, 'order', ('order' + op, a.type))
        for name in self.fields(a.type):
            x, y = Node('field', at, base=var('%a'), name=name), Node('field', at, base=var('%b'), name=name)
            body.append(Node('if', at, cond=Node('bin', at, op='!=', left=x, right=y, augmented=False),
                             then=[Node('ret', at, value=Node('bin', at, op=op[0], left=x, right=y, augmented=False))], other=[]))
        body.append(Node('ret', at, value=Node('bool', at, value=op[1:] == '=')))
        return self.call_made([('%a', a.type), ('%b', a.type)], 'bool', body, [a, b], at, 'order', ('order' + op, a.type))

    # --- statements ---
    def stmt_scope(self, s):
        return self.block(s.body)

    def stmt_share(self, s):
        """global count, inside of a function"""
        for name in s.names:
            d = self.lookup(name)
            if name in self.scopes[0]:
                self.fail('E009', f"'{name}' is already a variable here", s, f"put this line first")
            if not d or d.kind != 'global':
                self.share(name)
                self.fail('E010', f"There is no global '{name}'", s, f"write global {name} = 0 above the functions")
            self.fn.__dict__.setdefault('takes', set()).add(name)
        return []

    def wanted(self, name):
        """Nobody knows this name: does a module of std that belongs to everyday work have it? Then everything begins again with that."""
        extra = getattr(self.find, 'extra', None)
        extra and extra(name)

    def share(self, name):
        """Make a variable of the main program a global, if there is one with that name."""
        if self.fn.name != 'main' and name in getattr(self.find, 'main_names', ()):
            raise Share(name)

    def stmt_multi(self, s):
        """a, b = b, a   a, b = f()   a = b = 0"""
        from checker import clone
        out, values, targets = [], s.values, s.targets
        give = lambda target, value: Node('assign', target, target=target, value=value)
        if len(values) == 1 and len(targets) == 2 and values[0].kind == 'index' and not s.same and self.expr(clone(values[0].base)).type[:4] == 'Map<':       # v, ok := m["a"]
            m, key = values[0].base, values[0].index
            inside = lambda: Node('has', s, item=clone(key), within=clone(m))
            of = self.expr(clone(values[0])).type
            empty = Node('num', s, value=0) if of in NUMBERS and of != 'bool' else Node('bool', s, value=False) if of == 'bool' else Node('str', s, value='') if of == 'str' else Node('var', s, name='null')
            values = [Node('pick', s, cond=inside(), left=values[0], right=empty), inside()]
        if len(values) == 1 and not s.same:
            value = self.typed(self.expr(values[0]), s)
            let, whole = self.hidden(value, s)
            out.append(let)
            if ASIDE.match(value.type):
                names = list(self.fields(value.type))
                if len(names) != len(targets):
                    self.fail('E008', f"{len(targets)} variables for {len(names)} values", s, "one for each")
                parts = [Node('field', s, base=ready(whole), name=n) for n in names]
            elif value.type[-2:] == '[]' or value.type == 'str':
                parts = [Node('index', s, base=ready(whole), index=Node('num', s, value=i)) for i in range(len(targets))]
            elif value.type == 'any':
                return []
            else:
                self.fail('E008', f"{len(targets)} variables get one value", s, "a function gives several with ret a, b and the type (i32, str)")
            statements = [give(t, p) for t, p in zip(targets, parts)]
        elif s.same:
            if values[0].kind not in ('num', 'bool', 'str'):
                let, whole = self.hidden(self.typed(self.expr(values[0]), s), s)
                out.append(let)
                values = [ready(whole)]
            from checker import clone
            statements = [give(t, clone(values[0])) for t in reversed(targets)]
        else:
            read = {}
            names_in(values, read, [])
            names_in([t for t in targets if t.kind != 'var'], read, [])
            if any(t.kind != 'var' or t.name in read for t in targets):         # all values first, then all variables
                ready_ = []
                for t, v in zip(targets, values):
                    v = self.typed(self.expr(v), s)
                    if v.kind not in ('num', 'bool', 'str'):
                        let, v = self.hidden(v, s)
                        out.append(let)
                    ready_.append(ready(v))
                values = ready_
            statements = [give(t, v) for t, v in zip(targets, values)]
        for x in statements:
            result = self.guard(self.stmt_assign, x)
            out += result if isinstance(result, list) else [result or x]
        return out

    def stmt_match(self, s):
        """match x: a chain of comparisons."""
        subject, out = self.expr(s.subject), []
        if subject.kind not in SIMPLE or subject.kind == 'var' and not subject.sym.name:
            let, subject = self.hidden(self.typed(subject, s), s)
            out.append(let)
        whole = s.other
        for case in reversed(s.cases):
            condition = None
            for value in case.values:
                same = Node('bin', value, op='==', left=ready(subject), right=value, augmented=False)
                condition = Node('bin', value, op='or', left=condition, right=same, augmented=False) if condition else same
            whole = [Node('if', case, cond=condition, then=case.body, other=whole)]
        if not s.cases:
            return out + self.block(whole)
        self.stmt_if(whole[0])
        return out + whole


def ready(node):
    return Node('ready', node, node=node)


def has_call(node):
    from checker import has_call
    return has_call(node)


def type_is_letter(e):
    return e.kind == 'num' and type(e.value) is Char


def is_byte(e):
    """One byte of a text, as s[i] and `for c in s` give it."""
    return e.kind == 'index' and e.base.type == 'str' or e.kind == 'var' and e.sym.letter and e.type == 'i32'
