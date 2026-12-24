"""The primitives beneath a port: every `prim`, foreign import and runtime intrinsic of the
standard library that a port's modules can reach, by function name, from source.

    python3 -m portkit.library PORT --stdlib DIR MODULE... [--source DIR]... [--json]

Read only, and nothing is built. portkit/effects.py trusts the standard library; this lists what
that trust covers, so a port can say "these N primitives" in its Isolation answers. MODULE is one
of the port's, such as deflate/inflate; every function of it is a start, exported or not.

A function reaches each name its text holds, resolved by its module's imports and the prelude's,
so a local that shares a function's name counts as that function and the list errs long. An
instance counts once its class is reached and so is every type its head names. Two things it does
not see: a name the compiler puts in for a piece of syntax (a numeral, a `do` block, a list
comprehension), and an instance of a type no reached text names. `proof` and `spec` declarations
are left out, as they are erased. What the compiler builds in with no declaration, such as `if`
or a constructor, is no primitive here.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from portkit import effects, imports

NAME = r'[A-Za-z][\w-]*[?!]?'
TOKEN = re.compile(rf'(?:[\w-]+/)*{NAME}|[-+*/%<>=&|^!:.@?]+')
HEAD = re.compile(rf'(?:unsafe\s+)?(?:prim\s+)?(\([^)]+\)|{NAME})')
CLASS = re.compile(r'(?:signature|class)\s+(?:.*=>\s*)?([A-Z]\w*)')
INSTANCE = re.compile(rf'instance\s+(?:({NAME})\s*:)?\s*(.*)')
TYPE = re.compile(r'(?:data|type|codata|newtype|effect)\s+(?:%\w+\s+)?([A-Z]\w*)')
ERASED = ('proof ', 'spec ', 'theorem ', 'meta ')
# Types a numeral or an index gives a value with no name written.
ALWAYS = {'Nat', 'Int', 'I64'}


class Module:
    """One module's declarations: {name: text}, its instances, and how its names resolve."""

    def __init__(self, name, text):
        self.name, self.decls, self.prims, self.instances = name, defaultdict(str), {}, []
        self.methods = {}
        lines = text.splitlines()
        self.imports = imports.imports_of(lines)
        starts = [n for n, line in enumerate(lines)
                  if (code := effects.bare(line)).strip() and code[0] not in ' \t})]' and not code.startswith('#[')]
        for n, end in zip(starts, [*starts[1:], len(lines)], strict=True):
            raw = '\n'.join(effects.code_of(x) for x in lines[n:end])
            self.declare(raw, '\n'.join(effects.bare(x) for x in lines[n:end]), n + 1)

    def declare(self, raw, code, line):
        """One declaration's text put under the name it declares."""
        if code.startswith(('import ', 'export ', 'infix', *ERASED)):
            return
        if m := effects.FOREIGN.match(raw):
            name = re.search(rf'"[^"]*"\s*(\([^)]+\)|{NAME})', raw)[1].strip('()')
            what = 'intrinsic' if effects.INTRINSIC.match(m[2]) else 'foreign import'
            self.prims[name] = (what, m[2], line)
        elif m := effects.PRIM.match(code):
            name = m[2].strip('()')
            body = effects.FAMILY.split(code, maxsplit=1)
            ops = sorted({a or b for a, b in effects.OPS.findall(code[len(body[0]):])})
            self.prims[name] = ('unsafe prim' if re.search(r'\bunsafe\b', code) else 'prim', ' '.join(ops), line)
            code = body[0]   # its body is another language's, whose words name nothing here
        elif m := CLASS.match(code):
            name = m[1]
            for x in re.finditer(rf'^\s+(\([^)]+\)|{NAME})\s*:', code, re.MULTILINE):
                self.methods[x[1].strip('()')] = name
        elif m := INSTANCE.match(code):
            head = m[2].split('=>')[-1].split('where')[0]
            words = re.findall(r'[A-Z]\w*', head)
            if words:
                self.instances.append((words[0], set(words[1:]), f'{self.name}:{line}', code))
            return
        elif m := TYPE.match(code):
            name = m[1]
            for c in re.findall(r'[=|]\s*([A-Z]\w*)', code):
                self.decls[c] += '\n' + code
        elif m := HEAD.match(code):
            name = m[1].strip('()')
        else:
            return
        self.decls[name] += '\n' + code


class Walk:
    """What a set of the port's modules reaches, function by function."""

    def __init__(self, roots):
        self.library = imports.Library(roots)
        self.modules, self.scopes = {}, {}

    def module(self, name):
        """The module read, or None when no root holds it."""
        if name not in self.modules:
            path = self.library.source(name)
            self.modules[name] = Module(name, path.read_text(errors='replace')) if path else None
        return self.modules[name]

    def scope(self, name):
        """({bare name: modules}, {qualifier: modules}) of a module's imports and the prelude's."""
        if name not in self.scopes:
            plain, qualified = defaultdict(set), defaultdict(set)
            for _, mod, form, names in [*self.module(name).imports, (0, 'prelude', 'whole', set())]:
                exports = self.library.exports(mod) or {}
                qualified[mod].add(mod)
                qualified[mod.rsplit('/', 1)[-1]].add(mod)
                if form in ('whole', 'hiding', 'select'):
                    for n, home in exports.items():
                        if form == 'whole' or (n in names) == (form == 'select'):
                            plain[n.strip('()')].add(home)
            for line in self.library.source(name).read_text(errors='replace').splitlines():
                if m := re.match(r'import\s+([\w/-]+)\s+.*\bas\s+([\w-]+)|import\s+([\w/-]+)\s+as\s+([\w-]+)', line):
                    qualified[m[2] or m[4]].add(m[1] or m[3])
            self.scopes[name] = plain, qualified
        return self.scopes[name]

    def resolve(self, name, token):
        """[(module, name)] a token of module `name` may mean."""
        own, (plain, qualified) = self.module(name), self.scope(name)
        if '/' in token and token[0].isalnum():
            qualifier, last = token.rsplit('/', 1)
            homes = {(self.library.exports(m) or {}).get(last, m) for m in qualified.get(qualifier, ())}
            return [(h, last) for h in homes]
        if token in own.decls or token in own.methods:
            return [(name, token)]
        return [(h, token) for h in plain.get(token, ())]

    def run(self, starts):
        """{(module, name): the one that first reached it} from every declaration of `starts`."""
        came = {}
        todo = [((m, n), None) for m in starts for n in self.module(m).decls]
        types, pending = set(ALWAYS), []
        classes, seen_modules = set(), set()
        while todo or pending:
            while todo:
                at, source = todo.pop()
                module = self.module(at[0])
                if at in came or module is None:
                    continue
                if at[1] in module.methods:
                    at = (at[0], module.methods[at[1]])
                    if at in came:
                        continue
                if at[1] not in module.decls:
                    continue
                came[at] = source
                if at[1][0].isupper():
                    (classes if any(c == at[1] for c in module.methods.values()) else types).add(at[1])
                todo += self.names(at[0], module.decls[at[1]], at)
                types |= set(re.findall(r'\b[A-Z]\w*', module.decls[at[1]]))
            for m in self.closure(starts) - seen_modules:
                seen_modules.add(m)
                pending += [(m, *i) for i in self.module(m).instances]
            ready = [i for i in pending if i[1] in classes and i[2] <= types]
            if not ready:
                break
            pending = [i for i in pending if i not in ready]
            for m, cls, _, where, text in ready:
                came[m, f'instance {cls} ({where})'] = None
                todo += self.names(m, text, (m, f'instance {cls} ({where})'))
        return came

    def names(self, module, text, source):
        """What the tokens of one text may mean, each with the declaration it was read in."""
        return [(at, source) for token in sorted(set(TOKEN.findall(text))) for at in self.resolve(module, token)]

    def closure(self, starts):
        """Every module `starts` import, the prelude's included: whose instances are in scope."""
        if not hasattr(self, '_closure'):
            seen, todo = set(), [*starts, 'prelude']
            while todo:
                m = todo.pop()
                if m not in seen and self.module(m):
                    seen.add(m)
                    todo += [i[1] for i in self.module(m).imports]
            self._closure = seen
        return self._closure


def primitives(roots, starts):
    """[{'module', 'name', 'kind', 'detail', 'line', 'via'}] that the modules `starts` reach."""
    walk = Walk(roots)
    if missing := [m for m in starts if walk.module(m) is None]:
        sys.exit(f'no source for {", ".join(missing)}')
    came = walk.run(starts)
    out = []
    for (m, n), source in sorted(came.items()):
        if n in walk.module(m).prims:
            kind, detail, line = walk.module(m).prims[n]
            out.append({'module': m, 'name': n, 'kind': kind, 'detail': detail, 'line': line,
                        'via': '.'.join(source) if source else ''})
    return out, len(came)


def main(argv=None):
    ap = argparse.ArgumentParser(prog='portkit.library', description="Read only: the standard library's primitives "
                                 "a port's modules reach, by function name.")
    ap.add_argument('port', type=Path, help="the port's checkout")
    ap.add_argument('module', nargs='+', help="a module of the port's to start from, such as deflate/inflate")
    ap.add_argument('--stdlib', type=Path, required=True, help="the standard library's source, the pin's packages/stdlib")
    ap.add_argument('--source', type=Path, action='append', default=[], metavar='DIR', help="a dependency's checkout")
    ap.add_argument('--json', action='store_true', help='the list as JSON')
    args = ap.parse_args(argv)
    found, functions = primitives([args.port, *args.source, args.stdlib], args.module)
    if args.json:
        print(json.dumps(found, indent=1))
        return 0
    kinds = Counter(f['kind'] for f in found)
    print(f'{len(found)} primitives, reached by {functions} declarations: '
          + ', '.join(f'{n} {k}' for k, n in sorted(kinds.items())))
    for f in found:
        print(f"{f['module']}:{f['line']} {f['name']}  {f['kind']}  {f['detail']}  (from {f['via'] or 'the port'})")
    return 0


if __name__ == '__main__':
    sys.exit(main())
