#!/usr/bin/env python3
"""Hold a port's imports to the kit's rule: a module's exports never enter a port's scope unasked.

    python3 portkit/imports.py --stdlib scratch/stdlib [PATH...]   # PATH: default .

Every `import` in a .cinch file under PATH (`git ls-files`) must be one of

    import data/bytes (len-i64, get)      -- a selection: those names bare (and data/bytes/len-i64)
    import data/bytes as bytes            -- qualified only: bytes/len-i64
    import data/bytes (len-i64) as bytes  -- a parameterized module's instance, or both at once

and two forms are reported:

- a whole-module import, `import M` alone, which brings every name M exports into scope bare,
  as Python's `from M import *` does. Each is printed with the names the file uses bare from it,
  so the fix is a selection of exactly those, or `as` and qualified names:

      FILE:LINE: import M: N names in scope bare; used bare: a, b, c

- `import M hiding (...)` without a comment on its line or the line above saying why. Hiding
  is the last resort, for a collision a selection or an alias cannot settle.

The prelude, which every module sees without an import, is the language's and is not reported.
Exit 0 when nothing is reported, 1 otherwise, 2 for a bad command line.

What M exports is read from source: the checkout's own modules (`a/b` is a/b.cinch under PATH)
and the standard library's, under --stdlib, the stdlib package of the Stage 3 tree at the pin,
which the kit fetches with

    python3 run.py --sh 'tar -C "$CINCH_STAGE3_TREE"/packages/stdlib -cz .' > scratch/stdlib.tgz

An export list is its `export` lines (`T (..)` adds the constructors of T's data declaration,
`export module X` all of X's exports, `export x/name` that name); a module without one exports
every top-level declaration. A use is a name in code (outside strings and comments) not written
behind a `/`. A local binding that shares an exported name is counted as a use too, so the used
list can be longer than the selection needs; the compiler settles it. A module whose source is
in neither place is reported with its count unknown.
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


class Library:
    """Export lists of modules, read from the checkout's and the standard library's sources."""

    def __init__(self, roots):
        self.roots = roots
        self.memo = {}

    def source(self, module):
        for root in self.roots:
            path = root / f'{module}.cinch'
            if path.is_file():
                return path
        return None

    def item(self, item, ctors, seen):
        """The names one item of an export list exports."""
        if item.startswith('module '):
            return self.exports(item.split()[1], seen) or set()
        if t := re.match(r'([A-Z]\w*)\s*\(\.\.\)', item):
            return {t.group(1), *ctors.get(t.group(1), [])}
        return {item.split('/')[-1].split()[0]} if item else set()

    def exports(self, module, seen=()):
        """The names `module` exports, or None when its source is not found."""
        if module in self.memo:
            return self.memo[module]
        path = self.source(module)
        if path is None or module in seen:
            return None
        lines = path.read_text(errors='replace').splitlines()
        ctors = constructors(lines)
        listed, names = False, set()
        for line in lines:
            if m := EXPORT.match(line):
                listed = True
                for item in re.split(r',\s*(?![^()]*\))', m.group(1)):
                    names |= self.item(item.strip(), ctors, (*seen, module))
        if not listed:
            for line in lines:
                if m := TOP.match(line):
                    names.add(m.group(1) or m.group(2))
            for cs in ctors.values():
                names |= set(cs)
        self.memo[module] = names
        return names


def defined(lines):
    """The names a file declares at top level."""
    return {m.group(1) or m.group(2) for line in lines if (m := TOP.match(line))}


def check(path, library):
    """The report's lines for one .cinch file."""
    lines = path.read_text(errors='replace').splitlines()
    own = defined(lines)
    used = {w for line in lines if not IMPORT.match(line) for w in WORD.findall(code_of(line))} - own
    out = []
    for n, line in enumerate(lines, 1):
        m = IMPORT.match(line)
        if not m:
            continue
        module, rest = m.groups()
        if rest.startswith('hiding'):
            said = '--' in line or (n > 1 and lines[n - 2].lstrip().startswith('--'))
            if not said:
                out.append(f'{path}:{n}: import {module} hiding: say why in a comment, or select or alias instead')
        elif not rest:
            names = library.exports(module)
            if names is None:
                out.append(f'{path}:{n}: import {module}: whole module in scope bare (its exports not found)')
            else:
                bare = sorted(names & used)
                out.append(f'{path}:{n}: import {module}: {len(names)} names in scope bare; '
                           f'used bare: {", ".join(bare) or "none"}')
    return out


def tracked(root):
    got = subprocess.run(['git', '-C', str(root), 'ls-files', '*.cinch'],  # noqa: S603, S607
                         capture_output=True, text=True, check=False)
    if got.returncode:
        return sorted(root.rglob('*.cinch'))
    return [root / f for f in got.stdout.split()]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('paths', nargs='*', default=[Path('.')], type=Path, help='checkouts or directories (default .)')
    ap.add_argument('--stdlib', type=Path, help="the standard library's sources (its stdlib package)")
    args = ap.parse_args()
    report = []
    for root in args.paths:
        roots = [root, *([args.stdlib] if args.stdlib else [])]
        library = Library(roots)
        for path in tracked(root):
            report += check(path, library)
    print('\n'.join(report)) if report else None
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())
