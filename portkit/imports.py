#!/usr/bin/env python3
"""Hold a port's imports to the kit's rule: a module's exports never enter a port's scope unasked.

    python3 portkit/imports.py --stdlib scratch/stdlib [--source DIR]... [PATH...]   # PATH: default .

Every `import` in a .cinch file under PATH (`git ls-files`) must be one of

    import data/bytes (len-i64, get)      -- a selection: those names bare (and data/bytes/len-i64)
    import data/bytes as bytes            -- qualified only: bytes/len-i64
    import ordered (int-ord) as int-ordered  -- a parameterized module's instance, and only that

A selection and an alias of an ordinary module go on two lines, `import data/bytes (len-i64)`
then `import data/bytes as bytes`: on one line both compilers read the selection as a
module's arguments and refuse it.

and four things are reported:

- a whole-module import, `import M` alone, which brings every name M exports into scope bare,
  as Python's `from M import *` does. Each is printed with the names the file uses bare from it,
  so the fix is a selection of exactly those, or `as` and qualified names:

      FILE:LINE: import M: N names in scope bare; used bare: a, b, c

- `import M hiding (...)` without a comment on its line or the line above saying why. Hiding
  is the last resort, for a collision a selection or an alias cannot settle.

- `import M (names) as m` where M's source is found and takes no parameters (its file has no
  `module (...)` header), which both compilers refuse:

      FILE:LINE: import M (...) as ALIAS: M takes no parameters; write the selection and the alias on two lines

- an alias that a selection's module also claims. `import n/x (f)` binds `x/f` as well as `f`, by
  n/x's last segment, so beside `import m/x as x`, where m/x exports an `f` of its own, Stage 3
  refuses the program ("ambiguous qualified import: x/f") though nothing in it writes `x/f`:

      FILE:LINE: import M as ALIAS: ALIAS/f is also bound by `import S (f)`; give M another alias

The prelude, which every module sees without an import, is the language's and is not reported.
Exit 0 when nothing is reported, 1 otherwise, 2 for a bad command line.

What M exports is read from source: the checkout's own modules (`a/b` is a/b.cinch under PATH),
those of other repositories it ships (`--source DIR`, repeated: the directory `a/b.cinch` is
under, such as ../cinch-arrow or ../cinch-bindings/project/route/cinch) and the standard library's, under --stdlib, the stdlib package of the Stage 3 tree at the pin,
which the kit fetches with

    python3 run.py --sh 'tar -C "$CINCH_STAGE3_TREE"/packages/stdlib -cz .' > scratch/stdlib.tgz

An export list is its `export` statements, each with its indented continuation lines (`T (..)` adds the constructors of T's data declaration,
`export x/name` that name, and `export module X` the names of X its own import of X brought into
scope: all of them, a selection's, or all but those it hides, as both compilers do); a module
without one exports every top-level declaration. Each name is traced to the module that declares
it, so two modules that pass on one declaration count as one source of it. A use is a name in
code (outside strings and comments) not written behind a `/`. Of the names a file uses bare, a
whole-module import is credited with those no other import of the file supplies:

    FILE:LINE: import M: N names in scope bare; used bare: a, b; from the prelude too: c;
        not the prelude's: d; also from M2: e

`from the prelude too` names M exports with the declaration the prelude already gives (Bool's
`not` through data/bool), so they need no import. `not the prelude's` names M exports in place of
a prelude name (algebra/bits' `not`), which the selection must name only if that one is meant.
`also from M2` names another whole-module import exporting a different declaration under the
same name, which only a qualifier settles. A name a selection imports is credited to the
selection. A local binding that shares an exported name is counted as a use too, so the used list
can be longer than the selection needs; the compiler settles it. A field projection is not
traced: `b.columns` needs its record type (arrow/array's `Batch`) in scope though the file never
names it, and the checker does not know the type of `b`. So the used list can also be shorter than
the selection needs, and a clean report still needs a compile to say the selection is whole.
A module whose source is in neither place is reported with its count unknown. An explicit constructor list, `export T (A,
B)`, is not read: the checker counts T alone and says so on stderr, once for each module it
reads (`note: MODULE: export T (A, B): ...`), without changing the exit status.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

NAME = r'[A-Za-z][\w-]*[?!]?'
IMPORT = re.compile(r'^import\s+([\w/-]+)\s*(.*?)\s*(?:--.*)?$')
EXPORT = re.compile(r'^export\s+(.*?)\s*(?:--.*)?$')
TOP = re.compile(rf'^(?:({NAME})\s*:(?!:)|(?:data|type|class|codata)\s+([A-Z]\w*))')
DATA = re.compile(r'^data\s+([A-Z]\w*)')
WORD = re.compile(rf'(?<![\w/-])({NAME})(?![\w/-])')


def code_of(line):
    """A Cinch line without its string literals and comment."""
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', line).split('--', 1)[0]


def constructors(lines):
    """{data type: its constructors}, from `data T ... = C ... | D ...`, continued on indented lines."""
    found, current = {}, None
    for line in lines:
        code = code_of(line)
        if m := DATA.match(code):
            current = m.group(1)
            found[current] = []
            code = code.split('=', 1)[1] if '=' in code else ''
        elif current and not (code.startswith((' ', '\t')) and code.strip()):
            current = None
        if current:
            for alt in re.split(r'[=|]', code):
                if c := re.match(r'\s*([A-Z]\w*)', alt):
                    found[current].append(c.group(1))
    return found


def imports_of(lines):
    """[(line number, module, form, names)] for each import: form is 'whole', 'select', 'alias',
    'hiding' or 'instance' (`M (args) as m`), and names the selected or hidden names (operators as
    `(&&)`) or an instance's arguments. A list left open continues on the following lines."""
    found = []
    for n, line in enumerate(lines, 1):
        m = IMPORT.match(line)
        if not m:
            continue
        module, rest = m.groups()
        text, more = code_of(rest), n
        while text.count('(') > text.count(')') and more < len(lines):
            text += ' ' + code_of(lines[more])
            more += 1
        head = text.split('(', 1)[0].strip()
        inner = text[text.find('(') + 1:text.rfind(')')] if '(' in text else ''
        names = {w.strip() for w in inner.split(',') if w.strip()}
        after = text[text.rfind(')') + 1:].strip() if '(' in text else ''
        form = 'hiding' if head == 'hiding' else 'instance' if '(' in text and not head and after.startswith('as') \
            else 'select' if '(' in text and not head else 'alias' if head.startswith('as') else 'whole'
        found.append((n, module, form, names))
    return found


def export_lists(lines):
    """The text of each `export` statement with its continuation joined to it: the indented
    lines after it (comment lines among them add nothing), and any line up to the `)` closing a
    list left open. A blank line or a line at column 0 with no list open ends it."""
    found = []
    for n, line in enumerate(lines):
        if not EXPORT.match(line):
            continue
        text, more = code_of(line).removeprefix('export').strip(), n + 1
        while more < len(lines) and lines[more].strip() and (
                lines[more][:1] in (' ', '\t') or text.count('(') > text.count(')')):
            text += ' ' + code_of(lines[more]).strip()
            more += 1
        found.append(text.strip())
    return found


class Library:
    """Export lists of modules, read from the checkout's and the standard library's sources, as
    {name: the module that declares it}."""

    def __init__(self, roots):
        self.roots = roots
        self.memo = {}
        # What the reading could not follow, said once per module (the checker's gaps, not the port's).
        self.notes = []

    def source(self, module):
        for root in self.roots:
            path = root / f'{module}.cinch'
            if path.is_file():
                return path
        return None

    def reexported(self, module, forms, seen):
        """What `export module X` passes on: X's exports as this module imported them."""
        got = self.exports(module, seen) or {}
        form, names = forms.get(module, ('whole', set()))
        if form == 'select':
            return {k: v for k, v in got.items() if k in names}
        if form == 'hiding':
            return {k: v for k, v in got.items() if k not in names}
        return got

    def home(self, name, here, own, forms, seen):
        """The module declaring `name` as `here` sees it: here when declared there, else the first
        import that brings it in, else here."""
        if name in own:
            return here
        for module in forms:
            got = self.reexported(module, forms, seen)
            if name in got:
                return got[name]
        return here

    def item(self, item, here, own, forms, seen):
        """The names one item of an export list exports, with their declaring modules."""
        if item.startswith('module '):
            return self.reexported(item.split()[1], forms, seen)
        if t := re.match(r'([A-Z]\w*)\s*\(\s*\.\.\s*\)', item):
            home = self.home(t.group(1), here, own, forms, seen)
            return dict.fromkeys({t.group(1), *self.constructors(home).get(t.group(1), [])}, home)
        if t := re.match(r'([A-Z]\w*)\s*\(', item):
            self.notes.append(f'{here}: export {" ".join(item.split())}: a constructor list is not read; '
                              f'counted as {t.group(1)} alone')
            return {t.group(1): self.home(t.group(1), here, own, forms, seen)}
        if not item:
            return {}
        word = item.split()[0]
        name = word.split('/')[-1]
        if '/' in word:
            home = word.rsplit('/', 1)[0]
            return {name: (self.exports(home, seen) or {}).get(name, home)}
        return {name: self.home(name, here, own, forms, seen)}

    def constructors(self, module):
        """{data type: its constructors} as `module` declares them."""
        path = self.source(module)
        return constructors(path.read_text(errors='replace').splitlines()) if path else {}

    def exports(self, module, seen=()):
        """{name: declaring module} for what `module` exports, or None when its source is not found."""
        if module in self.memo:
            return self.memo[module]
        path = self.source(module)
        if path is None or module in seen:
            return None
        lines = path.read_text(errors='replace').splitlines()
        ctors = constructors(lines)
        own = defined(lines) | {c for cs in ctors.values() for c in cs}
        forms = {mod: (form, names) for _, mod, form, names in imports_of(lines) if form != 'alias'}
        listed, names = False, {}
        for text in export_lists(lines):
            listed = True
            for item in re.split(r',\s*(?![^()]*\))', text):
                names.update(self.item(item.strip(), module, own, forms, (*seen, module)))
        if not listed:
            for line in lines:
                if m := TOP.match(line):
                    names[m.group(1) or m.group(2)] = module
            for cs in ctors.values():
                names.update(dict.fromkeys(cs, module))
        self.memo[module] = names
        return names


def defined(lines):
    """The names a file declares at top level."""
    return {m.group(1) or m.group(2) for line in lines if (m := TOP.match(line))}


def credited(module, whole, names, prelude):
    """The used-bare part of a whole-module import's line: of NAMES, used bare and exported by
    `module`, those the import supplies, then those the prelude or another import also does."""
    bare, too, unlike, others = [], [], [], []
    for name in names:
        home = whole[module][name]
        rivals = sorted(m for m, got in whole.items() if m != module and got and name in got and got[name] != home)
        first = next(m for m, got in whole.items() if got and got.get(name) == home)
        if rivals:
            others.append(f'{name} ({", ".join(rivals)})')
        elif prelude.get(name) == home:
            too.append(name)
        elif name in prelude:
            unlike.append(name)
        elif first == module:
            bare.append(name)
    text = ', '.join(bare) or 'none'
    for label, got in (('from the prelude too', too), ("not the prelude's", unlike), ('also from', others)):
        if got:
            text += f'; {label}: {", ".join(got)}'
    return text


def parameterized(path):
    """Whether the module in `path` takes parameters: a `module (...)` header at column 0."""
    return any(re.match(r'module\s*\(', line) for line in path.read_text(errors='replace').splitlines())


def last_segment_clashes(imports, lines, library):
    """{line number of `import M as a`: (a, {name: selecting module})} for each name M exports that a
    selection from another module whose last segment is `a` binds as `a/name` too. A selection from
    a module not found counts by name alone."""
    selections = [(module, names) for _, module, form, names in imports if form == 'select']
    found = {}
    for n, module, form, _ in imports:
        alias = re.search(r'^import\s+\S+\s+as\s+([\w-]+)', code_of(lines[n - 1])) if form == 'alias' else None
        if not alias:
            continue
        ours, clash = library.exports(module) or {}, {}
        for other, names in selections:
            if other == module or other.split('/')[-1] != alias.group(1):
                continue
            theirs = library.exports(other) or {}
            clash.update({name: other for name in names if name in ours and ours[name] != theirs.get(name)})
        if clash:
            found[n] = (alias.group(1), clash)
    return found


def check(path, library):
    """The report's lines for one .cinch file."""
    lines = path.read_text(errors='replace').splitlines()
    own = defined(lines)
    used = {w for line in lines if not IMPORT.match(line) for w in WORD.findall(code_of(line))} - own
    imports = imports_of(lines)
    selected = set().union(*(names for _, _, form, names in imports if form == 'select'))
    prelude = library.exports('prelude') or {}
    whole = {module: library.exports(module) for _, module, form, _ in imports if form == 'whole'}
    clashes = last_segment_clashes(imports, lines, library)
    out = []
    for n, module, form, _ in imports:
        if n in clashes:
            alias, names = clashes[n]
            for other in sorted(set(names.values())):
                shared = sorted(name for name, m in names.items() if m == other)
                bound = ', '.join(f'{alias}/{name}' for name in shared)
                out.append(f'{path}:{n}: import {module} as {alias}: {bound} is also bound by '
                           f'`import {other} ({", ".join(shared)})`; give {module} another alias')
        if form == 'hiding':
            said = '--' in lines[n - 1] or (n > 1 and lines[n - 2].lstrip().startswith('--'))
            if not said:
                out.append(f'{path}:{n}: import {module} hiding: say why in a comment, or select or alias instead')
            continue
        if form == 'instance':
            source = library.source(module)
            if source is not None and not parameterized(source):
                alias = re.search(r'\)\s*as\s+(\S+)', ' '.join(lines[n - 1:n + 3]))
                out.append(f'{path}:{n}: import {module} (...) as {alias.group(1) if alias else "m"}: {module} takes no '
                           'parameters; write the selection and the alias on two lines')
            continue
        if form != 'whole':
            continue
        names = whole[module]
        if names is None:
            out.append(f'{path}:{n}: import {module}: whole module in scope bare (its exports not found)')
            continue
        line = f'{path}:{n}: import {module}: {len(names)} names in scope bare; used bare: '
        out.append(line + credited(module, whole, sorted(set(names) & used - selected), prelude))
    return out


def tracked(root):
    """The .cinch files git tracks under `root`, or every one there when git tracks none (not a
    checkout, or a copy left untracked inside one)."""
    got = subprocess.run(['git', '-C', str(root), 'ls-files', '*.cinch'],  # noqa: S603, S607
                         capture_output=True, text=True, check=False)
    if got.returncode or not got.stdout.strip():
        return sorted(root.rglob('*.cinch'))
    return [root / f for f in got.stdout.split()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('paths', nargs='*', default=[Path('.')], type=Path, help='checkouts or directories (default .)')
    ap.add_argument('--stdlib', type=Path, help="the standard library's sources (its stdlib package)")
    ap.add_argument('--source', type=Path, action='append', default=[], metavar='DIR',
                    help="another repository's modules the checkout is built with (may repeat)")
    args = ap.parse_args()
    report, notes = [], []
    for root in args.paths:
        roots = [root, *args.source, *([args.stdlib] if args.stdlib else [])]
        library = Library(roots)
        for path in tracked(root):
            report += check(path, library)
        notes += [n for n in library.notes if n not in notes]
    print('\n'.join(report)) if report else None
    for note in notes:
        print(f'note: {note}', file=sys.stderr)
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())
