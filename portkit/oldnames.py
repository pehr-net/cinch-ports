#!/usr/bin/env python3
"""Find old standard-library names still written in a repository's text, after Cinch's
qualified library naming (upstream #349 and #352, on the pin since 078988572).

    python3 portkit/oldnames.py --renames scratch/renames.json [PATH...]   # PATH: default .
    python3 portkit/oldnames.py --renames scratch/renames.json --code      # .cinch files too

RENAMES is upstream's tooling/codemod/renames.json, read as data: each `rename` operation names
a module, a kind (value, constructor, type, field, class) and a name `from` and `to`. Every old
name is matched as a whole token (not inside a longer kebab-case name, nor as a path segment such
as `data/big-decimal.cinch`), in
every tracked text file under PATH (`git ls-files`), and each hit is printed as

    FILE:LINE: OLD -> QUALIFIED (MODULE, KIND)

QUALIFIED being the new name as upstream's docs now write it, behind the module's last segment
(`process/args`, `bytes/len-i64`, the form `import effect/process` brings into scope), with every
module that gave the name its new one when two did. Exit 0 when nothing is found, 1
otherwise, 2 for a bad command line.

Upstream's codemod (`cinch codemod tooling/codemod/renames.json`) checks every rename against the
library's declarations before the rename, so it migrates only upstream's own tree; a port's code
is migrated by hand from this check's list. .cinch files are read with --code, and there a name
counts only where the file imports the module that renamed it, outside comments and strings,
and never when the checkout defines that name itself (a top-level `name:` signature, or a data,
type or class declaration). Other text is read whole: READMEs, guides, comments in other
languages, port.json's text, patch hunks. History stays as written, so files
named CHANGES* and the .git directory are never read. A hit is a name to look at, not always one
to change: a word that is also an old name (a constructor `Bytes` spelt in prose) is reported too,
and --ignore NAME (repeatable) leaves one out. --exclude GLOB leaves out paths that are records
rather than current text (a patch series' superseded/ or merged/).

Fetching RENAMES needs no checkout of Cinch here: the runner's Stage 3 tree holds it, at the pin,
    python3 run.py -C PORT --sh 'cat "$CINCH_STAGE3_TREE"/tooling/codemod/renames.json' > scratch/renames.json
"""
import argparse
import fnmatch
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

TOKEN = r'[A-Za-z0-9_-]'      # a character that continues a Cinch name
# A name is not matched as a segment of a path: not after a `/`, not before a `/` or `.cinch`.
BEFORE = rf'(?<!{TOKEN})(?<!/)'
AFTER = rf'(?!{TOKEN})(?!/)(?!\.cinch)'


IMPORT = re.compile(r'^import\s+([\w/-]+)')
# What a checkout defines at top level: a signature `name:`, or a data, type or class declaration.
DEFINES = re.compile(r'^(?:([a-z][\w-]*[?!]?)\s*:(?!:)|(?:data|type|class)\s+([A-Z]\w*))')


def code_of(line):
    """A Cinch line without its string literals and comment, where a name is mentioned, not used."""
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', line).split('--', 1)[0]


def defined(found):
    """Every name the checkout's .cinch files define at top level."""
    out = set()
    for f in found:
        if f.suffix == '.cinch':
            for line in f.read_text(errors='replace').splitlines():
                if m := DEFINES.match(line):
                    out.add(m.group(1) or m.group(2))
    return out


def load(path):
    """Each old name, mapped to the (module, new name, kind) it became."""
    ops = json.loads(Path(path).read_text())['operations']
    names = defaultdict(set)
    for o in ops:
        if o.get('op') == 'rename' and o['from'] != o['to']:
            names[o['from']].add((o['module'], o['to'], o['kind']))
    return names


def files(paths, code, exclude=()):
    out = []
    for p in paths:
        listed = subprocess.run(['git', '-C', str(p), 'ls-files', '-z'], capture_output=True, check=False)
        if listed.returncode:
            sys.exit(f'{p}: not in a git checkout')
        for name in listed.stdout.decode().split('\0'):
            f = Path(p) / name
            if not name or any(fnmatch.fnmatch(name, g) for g in exclude) or f.name.startswith('CHANGES') or (f.suffix == '.cinch' and not code) or not f.is_file():
                continue
            out.append(f)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('paths', nargs='*', default=['.'], help='checkouts or directories in one (default: .)')
    ap.add_argument('--renames', required=True, help="upstream's tooling/codemod/renames.json")
    ap.add_argument('--code', action='store_true', help='read .cinch files too')
    ap.add_argument('--exclude', action='append', default=[], metavar='GLOB',
                    help="paths not to read, relative to each PATH, such as 'superseded/*' (repeatable)")
    ap.add_argument('--ignore', action='append', default=[], metavar='NAME', help='an old name not to report')
    args = ap.parse_args()
    names = load(args.renames)
    for n in args.ignore:
        names.pop(n, None)
    # One alternation, longest names first, so a name never matches inside a longer one.
    pattern = re.compile(BEFORE + '(' + '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))
                         + ')' + AFTER)
    found = 0
    listed = files(args.paths, args.code, args.exclude)
    own = defined(listed)
    for f in listed:
        try:
            text = f.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        cinch = f.suffix == '.cinch'
        imported = {m.group(1) for line in text.splitlines() if (m := IMPORT.match(line.strip()))} if cinch else None
        for i, line in enumerate(text.splitlines(), 1):
            for m in pattern.finditer(code_of(line) if cinch else line):
                renames = sorted(names[m.group(1)])
                if cinch:
                    # Code: only a module the file imports can have renamed it, and the
                    # checkout's own definitions are its own.
                    renames = [r for r in renames if r[0] in imported]
                    if not renames or m.group(1) in own:
                        continue
                new = ', '.join(f"{mod.rsplit('/', 1)[-1]}/{to} ({mod}, {kind})" for mod, to, kind in renames)
                print(f'{f}:{i}: {m.group(1)} -> {new}')
                found += 1
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
