"""A port's port.json: what it ships to the runner, the other repositories it ships with, and
its steps (README, "port.json").

The port's own code and configuration stay in the port: port.json names its step scripts,
which are files of the port, and nothing here writes any of them."""
import hashlib
import io
import re
import subprocess
import sys
import tarfile
from pathlib import Path, PurePosixPath

from portkit import strictjson

SANDBOXES = ('build', 'fetch')
KINDS = ('record', 'file', 'tar')
TOP = {'port', 'ship', 'sources', 'results', 'steps', 'benches'}
STEP = {'help', 'sandbox', 'script', 'args', 'timing', 'bring_back'}
BACK = {'from', 'to', 'as'}
SOURCE = {'ship', 'ship_file'}
NAME = re.compile(r'[a-z][a-z0-9-]*')
# Paths whose changes do not make a run's commit `-dirty`: what a bench run itself writes.
RESULTS = ['bench/results/', 'bench/report/']
# Never shipped, wherever they sit: build output, caches, git, editor swap files and backups.
LITTER = {'target', '__pycache__', '.cargo', '.git', 'scratch'}


def _litter(rel):
    name = rel.name
    return bool(LITTER & set(rel.parts)) or name.endswith('~') or (name.startswith('.') and '.sw' in name)


class Port:
    """One port's checkout and its port.json, checked."""

    def __init__(self, root, source_paths=None):
        self.root = Path(root).resolve()
        self.path = self.root / 'port.json'
        if not self.path.is_file():
            sys.exit(f'{self.root}: no port.json (README, "port.json")')
        self.doc = strictjson.load(self.path)
        faults = self.faults()
        if faults:
            sys.exit(f'{self.path}:\n  ' + '\n  '.join(faults))
        self.name = self.doc['port']
        self.steps = self.doc['steps']
        self.results = self.doc.get('results', RESULTS)
        self.source_paths = {n: Path(p).resolve() for n, p in (source_paths or {}).items()}

    def faults(self):
        """What is wrong with port.json, as sentences; none when it is sound."""
        d = self.doc
        if not isinstance(d, dict):
            return ['the top level must be an object']
        out = [f'unknown key {k!r}' for k in sorted(set(d) - TOP)]
        out += [f'missing {k!r}' for k in ('port', 'ship', 'steps') if k not in d]
        if not NAME.fullmatch(str(d.get('port', ''))):
            out.append('port must be a lower-case name, such as cinch-flatbuffers')
        if not _paths(d.get('ship')):
            out.append('ship must be a non-empty list of paths in the port')
        for name, src in (d.get('sources') or {}).items():
            if not isinstance(src, dict) or len(set(src) & SOURCE) != 1 or set(src) - SOURCE:
                out.append(f"sources[{name!r}] must hold exactly one of 'ship' (a list) or 'ship_file' (its list's file)")
        for name, b in (d.get('benches') or {}).items():
            if (not isinstance(b, dict) or set(b) - {'subject', 'cases'} or not isinstance(b.get('subject', ''), str)
                    or not all(isinstance(v, str) for v in (b.get('cases') or {}).values())):
                out.append(f"benches[{name!r}] must hold 'subject' (a line) and 'cases' (a line per case name)")
        steps = d.get('steps')
        if not isinstance(steps, dict) or not steps:
            return [*out, 'steps must be an object of one or more steps']
        shipped = [PurePosixPath(p) for p in d.get('ship') or []]
        for name, s in steps.items():
            where = f'steps[{name!r}]'
            if not NAME.fullmatch(name):
                out.append(f'{where}: a step name is lower-case letters, digits and hyphens')
            if not isinstance(s, dict):
                out.append(f'{where} must be an object')
                continue
            out += [f'{where}: unknown key {k!r}' for k in sorted(set(s) - STEP)]
            out += [f'{where}: missing {k!r}' for k in ('help', 'sandbox', 'script') if k not in s]
            if s.get('sandbox') not in SANDBOXES:
                out.append(f'{where}: sandbox must be one of {SANDBOXES}')
            if not isinstance(s.get('args', []), list) or not all(isinstance(a, str) for a in s.get('args', [])):
                out.append(f'{where}: args must be a list of strings')
            if not isinstance(s.get('timing', False), bool):
                out.append(f'{where}: timing must be true or false')
            script = PurePosixPath(str(s.get('script', '')))
            if not any(script == p or p in script.parents for p in shipped):
                out.append(f'{where}: its script {script} is not under anything ship names')
            for b in s.get('bring_back', []):
                if not isinstance(b, dict) or set(b) - BACK or not {'from', 'to'} <= set(b):
                    out.append(f"{where}: each bring_back is {{'from', 'to', 'as'}}")
                elif b.get('as', 'file') not in KINDS:
                    out.append(f'{where}: bring_back as must be one of {KINDS}')
        return out

    def source(self, name):
        """Where source `name` is checked out: as given (--source NAME=PATH), else beside the port."""
        return self.source_paths.get(name, self.root.parent / name)

    def _listed(self, top, entries):
        out = []
        for entry in entries:
            path = top / entry
            if not path.exists():
                sys.exit(f'{path}: named to ship, and not there')
            for f in [path] if path.is_file() else sorted(p for p in path.rglob('*') if p.is_file()):
                rel = f.relative_to(top)
                if not _litter(rel):
                    out.append(rel)
        return out

    def overlay(self):
        """Every shipped file, {path in the tree: workstation path}: the port's, then each
        source's laid at the tree's root. A path two repositories ship is refused."""
        tree, owner = {}, {}
        layers = [(self.name, self.root, self.doc['ship'])]
        for name, src in (self.doc.get('sources') or {}).items():
            top = self.source(name)
            if not top.is_dir():
                sys.exit(f'source {name}: no checkout at {top} (give --source {name}=PATH)')
            entries = src.get('ship') or strictjson.load(top / src['ship_file'])
            layers.append((name, top, entries))
        for name, top, entries in layers:
            for rel in self._listed(top, entries):
                key = PurePosixPath(rel.as_posix())
                if key in tree:
                    sys.exit(f'{key} is shipped by both {owner[key]} and {name}: a path in the tree belongs to one')
                tree[key], owner[key] = top / rel, name
        return tree

    def pack(self):
        """The overlay as a gzipped tar."""
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w:gz') as tar:
            for key, path in sorted(self.overlay().items()):
                tar.add(path, str(key))
        return out.getvalue()

    def lane(self):
        """This checkout's lane on the runner's machines: `-BRANCH-HASH`, the branch (or
        `detached`) made safe for a path, and six hex digits of the checkout's absolute path, so
        two checkouts never share one, even on the same branch name."""
        branch = subprocess.run(['git', '-C', str(self.root), 'branch', '--show-current'], capture_output=True,
                                text=True, check=False).stdout.strip() or 'detached'
        slug = re.sub(r'[^a-z0-9]+', '-', branch.lower()).strip('-')[:24] or 'branch'
        return f'-{slug}-{hashlib.sha1(str(self.root).encode()).hexdigest()[:6]}'

    def commit(self):
        """The port's short commit, `-dirty` when its tree differs from it (results aside)."""
        return commit(self.root, self.results)

    def source_commits(self):
        """{source name: its commit}, read the same way, for the record."""
        return {name: commit(self.source(name)) for name in self.doc.get('sources') or {}}


def _paths(v):
    return isinstance(v, list) and v and all(isinstance(p, str) and p and not p.startswith('/') for p in v)


def commit(top, ignore=()):
    """`top`'s short commit, `-dirty` appended when its tree differs from it, paths starting
    with any of `ignore` aside."""
    def git(*a):
        return subprocess.run(['git', '-C', str(top), *a], capture_output=True, text=True, check=False).stdout
    head = git('rev-parse', '--short=9', 'HEAD').strip() or 'unknown'
    changed = [line for line in git('status', '--porcelain').splitlines() if not line[3:].startswith(tuple(ignore))]
    return head + ('-dirty' if changed else '')
