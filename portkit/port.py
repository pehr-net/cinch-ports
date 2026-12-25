"""A port's port.json: what it ships to the runner, the other repositories it ships with, and
its steps (README, "port.json").

The port's own code and configuration stay in the port: port.json names its step scripts,
which are files of the port, and nothing here writes any of them."""
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path, PurePosixPath

from portkit import environment, exports, proofs, strictjson

SANDBOXES = ('build', 'fetch')
KINDS = ('record', 'file', 'tar')
CHECKS = 'bench/checks.json'   # what each side of a comparison checks of its input; ships wherever bench/record.py does
TOP = {'port', 'ship', 'sources', 'results', 'steps', 'benches', 'proofs', 'exports', 'environment'}
STEP = {'help', 'sandbox', 'script', 'args', 'timing', 'bring_back'}
BACK = {'from', 'to', 'as'}
SOURCE = {'ship', 'ship_file'}
NAME = re.compile(r'[a-z][a-z0-9-]*')
# Paths whose changes do not make a run's commit `-dirty`: what a bench run itself writes.
RESULTS = ['bench/results/', 'bench/report/']
# Never shipped, wherever they sit: build output, caches, git, editor swap files and backups.
LITTER = {'target', '__pycache__', '.cargo', '.git', 'scratch'}
# A repository's licence and notice files, at its root.
CREDIT = re.compile(r'(LICEN[CS]E|COPYING|NOTICE)([.-].*)?$', re.I)
# Where the packed tree holds the git packages its .cinchlock names (README, "Git dependencies").
DEPS = '.cinch-deps'
GIT_DEPS = Path(__file__).resolve().parent / 'git-deps.sh'
KIT = Path(__file__).resolve().parent.parent
PROOF_SETS = KIT / 'portbench' / 'proof-sets.json'
TRUSTED_BASE = KIT / 'portbench' / 'trusted-base.json'
ISOLATION = KIT / 'portbench' / 'isolation.json'
# The step a port with `proofs` is offered unless it names its own `prove`, and the kit's files
# it ships with, under .portkit/ in the tree (README, "Proofs").
PROVE = {'help': "check each claim of port.json's proofs: its check built, its false programs refused; "
                 "the result into proofs/result.json (README, \"Proofs\"); --opt N",
         'sandbox': 'build', 'script': '.portkit/prove.sh',
         'bring_back': [{'from': proofs.RESULT_NAME, 'to': 'proofs/result.json', 'as': 'file'}]}
PROVE_FILES = {'.portkit/prove.sh': KIT / 'portkit' / 'steps' / 'prove.sh',
               '.portkit/proofs.py': KIT / 'portkit' / 'proofs.py',
               '.portkit/effects.py': KIT / 'portkit' / 'effects.py',
               '.portkit/copies.py': KIT / 'portkit' / 'copies.py',
               '.portkit/environment.py': KIT / 'portkit' / 'environment.py',
               '.portkit/record.py': KIT / 'portbench' / 'record.py'}
# Offered beside it, and never part of it: a report on whether a claim's guards are load-bearing.
GUARDS = {'help': "one claim's guards removed one at a time, each edit and each false program put to both "
                  'compilers; writes a report into the scratch folder, no record; --claim NAME [--limit N]',
          'sandbox': 'build', 'script': '.portkit/guards.sh',
          'bring_back': [{'from': 'guards-result.json', 'to': 'scratch/guards/result.json', 'as': 'file'}]}
GUARDS_FILES = {'.portkit/guards.sh': KIT / 'portkit' / 'steps' / 'guards.sh',
                '.portkit/guards.py': KIT / 'portkit' / 'guards.py'}
# The steps a port with `exports` is offered unless it names its own (README, m11).
EXPORTS_CHECK = {'help': "port.json's exports module and all it imports compiled to objects and nothing more, in one short job: "
                         'run it before exports. Reads only',
                 'sandbox': 'build', 'script': '.portkit/exports.sh', 'args': ['check']}
PACKAGE = {'help': "port.json's exports module as a wheel and a crate, laid out for PyPI and crates.io, "
                   'into scratch/packages/; publishes nothing',
           'sandbox': 'build', 'script': '.portkit/exports.sh', 'args': ['package'],
           'bring_back': [{'from': exports.PACKAGES_NAME, 'to': 'scratch/packages/', 'as': 'tar'}]}
EXPORTS = {'help': "build the same packages, install each offline and run the route cases through both, from Rust "
                   "and Python, under the leak check; the result into the cases' directory",
           'sandbox': 'build', 'script': '.portkit/exports.sh', 'args': ['exports']}
EXPORTS_FILES = {'.portkit/exports.sh': KIT / 'portkit' / 'steps' / 'exports.sh',
                 '.portkit/exports.py': KIT / 'portkit' / 'exports.py',
                 '.portkit/boundary.py': KIT / 'portkit' / 'boundary.py',
                 '.portkit/proofs.py': KIT / 'portkit' / 'proofs.py',
                 '.portkit/record.py': KIT / 'portbench' / 'record.py'}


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
        if 'proofs' in self.doc and 'prove' not in self.steps:
            self.steps = {**self.steps, 'prove': PROVE}
        if 'proofs' in self.doc and 'guards' not in self.steps:
            self.steps = {**self.steps, 'guards': GUARDS}
        if 'exports' in self.doc:
            result = f"{self.doc['exports']['cases'].rstrip('/')}/result.json"
            self.steps = {'exports-check': EXPORTS_CHECK, 'package': PACKAGE,
                          'exports': {**EXPORTS, 'bring_back': [{'from': exports.RESULT_NAME, 'to': result, 'as': 'file'}]},
                          **self.steps}
        # What a step brings back as a result.json is a result too; any other file it brings back, a lock
        # file for one, is what the next run is made of, and changes the commit.
        back = [b for s in self.steps.values() if isinstance(s, dict) for b in s.get('bring_back') or [] if isinstance(b, dict)]
        places = [b['to'] + (b['from'] if b['to'].endswith('/') else '') for b in back
                  if isinstance(b.get('to'), str) and isinstance(b.get('from'), str)]
        self.results = [*self.doc.get('results', RESULTS), *sorted({p for p in places if p.endswith('/result.json')})]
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
        if 'proofs' in d:
            out += proofs.faults(d['proofs'], strictjson.load(PROOF_SETS))
        if 'exports' in d:
            covered = [PurePosixPath(p) for p in d.get('ship') or []]
            out += exports.faults(d['exports'], lambda p: any(c == PurePosixPath(p) or c in PurePosixPath(p).parents for c in covered))
        if 'environment' in d and not out:
            out += environment.faults(d['environment'], d.get('proofs'), strictjson.load(TRUSTED_BASE),
                                      strictjson.load(ISOLATION))
            out = out or environment.lemma_faults(d['environment'], d.get('proofs'), self.text_at)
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

    def text_at(self, path):
        """The text of the port's file at `path`, or None where there is none."""
        f = self.root / path
        return f.read_text() if f.is_file() else None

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
        # The record takes its copy from beside record.py, and one that isn't there passes for a port that states nothing.
        if PurePosixPath('bench/record.py') in tree and (self.root / CHECKS).is_file():
            tree.setdefault(PurePosixPath(CHECKS), self.root / CHECKS)
        kits = {}
        if 'proofs' in self.doc:
            kits = {**(PROVE_FILES if self.steps['prove'] is PROVE else {}),
                    **({**GUARDS_FILES, '.portkit/proofs.py': PROVE_FILES['.portkit/proofs.py']} if self.steps['guards'] is GUARDS else {})}
        if 'exports' in self.doc:
            kits |= EXPORTS_FILES
        for key, path in kits.items():
            if PurePosixPath(key) in tree:
                sys.exit(f"{key} is the kit's, for its own steps: a port does not ship it")
            tree[PurePosixPath(key)] = path
        return tree

    def git_deps(self, tree=None):
        """[(name, url, rev)] of the git packages the shipped package.toml and .cinchlock name,
        each once: the manifest's for a first `cinch pkg install`, the lock's for `--locked`
        (which refuses a lock and manifest that disagree, before it fetches anything)."""
        tree = tree if tree is not None else self.overlay()
        manifest, lock = tree.get(PurePosixPath('package.toml')), tree.get(PurePosixPath('.cinchlock'))
        out = [*(_manifest_git(manifest) if manifest else []), *(_lock_git(lock) if lock else [])]
        seen, deps = set(), []
        for name, url, rev, where in out:
            if not url or not rev:
                sys.exit(f'{where}: git package {name} needs a url and a rev')
            if (url, rev) not in seen:
                seen.add((url, rev))
                deps.append((name, url, rev))
        return deps

    def dep_checkout(self, url):
        """The workstation checkout of the git package at `url`: as given by --source REPO=PATH,
        else beside the port, REPO being the url's last part (`.../cinch-flatbuffers.git`)."""
        return self.source(url.rstrip('/').rsplit('/', 1)[-1].removesuffix('.git'))

    def lint_exports(self):
        """cinch-bindings' check for the known mistakes in an exports module and its cases, here on
        the workstation, before a job is queued. It reads text only. A fault ends the run; a
        warning is printed."""
        lint, entry = self.overlay().get(PurePosixPath('project/cases/lint.py')), self.doc['exports']
        if lint is None:
            print("exports: cinch-bindings' checkout has no project/cases/lint.py: known mistakes not looked for", file=sys.stderr)
            return
        r = subprocess.run([sys.executable, '-I', str(lint.resolve()), entry['module'], entry['cases']], cwd=self.root,
                           stdout=subprocess.PIPE, text=True, check=False)
        sys.stderr.write(r.stdout)
        if r.returncode != 0:
            sys.exit("exports: refused before queueing (cinch-bindings' docs/callable-lessons.md has each mistake and its fix)")

    def credits(self, tree=None):
        """{path under the tree: bytes}: the licence and NOTICE files of every other repository
        compiled into the port, a source's from its checkout and a git package's at its rev, for
        the packages of a port with `exports` to carry (README, m11). One with no licence file is
        refused: what it is redistributed under cannot be said."""
        found = {}
        for name in self.doc.get('sources') or {}:
            top = self.source(name)
            found[top.name] = {p.name: p.read_bytes() for p in sorted(top.iterdir()) if p.is_file() and CREDIT.match(p.name)}
        for _, url, rev in self.git_deps(tree):
            top = self.dep_checkout(url)

            def show(*a, top=top):
                return subprocess.run(['git', '-C', str(top), *a], capture_output=True, check=False).stdout
            files = [f for f in show('ls-tree', '--name-only', rev).decode().splitlines() if CREDIT.match(f)]
            found[top.name] = {f: show('show', f'{rev}:{f}') for f in files}
        for name, files in found.items():
            if not any(f.upper().startswith(('LICEN', 'COPYING')) for f in files):
                sys.exit(f'{name}: no licence file in its checkout or at its rev, and it is compiled into the packages')
        return {f'{exports.CREDITS}/{name}/{f}': data for name, files in sorted(found.items()) for f, data in files.items()}

    def pack(self):
        """The overlay as a gzipped tar, and under .cinch-deps/ a git bundle of each git
        package package.toml or .cinchlock names, at its rev, with the script that seeds the
        store from them."""
        tree = self.overlay()
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w:gz') as tar:
            for key, path in sorted(tree.items()):
                tar.add(path, str(key))
            if 'exports' in self.doc:
                for key, data in self.credits(tree).items():
                    _add(tar, key, data)
            deps = self.git_deps(tree)
            if deps:
                listing = ''
                for name, url, rev in deps:
                    k = store_key(url, rev)
                    _add(tar, f'{DEPS}/{k}.bundle', bundle(name, self.dep_checkout(url), rev))
                    listing += f'{k} {url} {rev}\n'
                _add(tar, f'{DEPS}/list', listing.encode())
                _add(tar, f'{DEPS}/git-deps.sh', GIT_DEPS.read_bytes())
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

    def commit_time(self):
        """When that commit was made, in seconds, for the dates inside a package; '' without one."""
        return subprocess.run(['git', '-C', str(self.root), 'log', '-1', '--format=%ct'], capture_output=True,
                              text=True, check=False).stdout.strip()

    def source_commits(self, unpinned=()):
        """{source name: its commit}, read the same way, for the record. A source that is also a
        git package of package.toml or .cinchlock ships from its working tree while the store
        gets the pinned rev, so its checkout must stand at that rev, clean: otherwise this exits
        naming both revs, unless `unpinned` names the source, whose entry then says what was
        compiled and what is pinned."""
        out = {name: commit(self.source(name)) for name in self.doc.get('sources') or {}}
        for name, compiled, pinned in self.unpinned_sources():
            if name not in unpinned:
                sys.exit(f'source {name}: its checkout {self.source(name)} is at {compiled}, and the git package '
                         f'pins {pinned}: the store would hold {pinned} while its shipped files come from '
                         f'{compiled}; check out {pinned} there, or give --unpinned {name} to compile it anyway '
                         'and say so in the record')
            out[name] = f'{compiled} (unpinned: the git package pins {pinned})'
            print(f'source {name}: compiling {compiled}, not the pinned {pinned} (--unpinned)', file=sys.stderr)
        return out

    def unpinned_sources(self):
        """[(name, compiled, pinned)] for each source whose checkout is a git package's and does
        not stand at that package's rev, clean: `compiled` its HEAD's commit (`-dirty` when its
        tree differs), `pinned` the rev, as the manifest or lock writes it, with its commit."""
        sources = {self.source(name).resolve(): name for name in self.doc.get('sources') or {}}
        out = []
        for _, url, rev in self.git_deps():
            name = sources.get(self.dep_checkout(url).resolve())
            if name is None:
                continue
            top = self.source(name)
            compiled = commit(top)

            def full(ref, top=top):
                return subprocess.run(['git', '-C', str(top), 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}'],
                                      capture_output=True, text=True, check=False).stdout.strip()
            want = full(rev)
            pinned = rev if not want or want.startswith(rev) else f'{rev} ({want[:9]})'
            if not want or want != full('HEAD') or compiled.endswith('-dirty'):
                out.append((name, compiled, pinned))
        return out


def _manifest_git(manifest):
    """(name, url, rev, manifest) for each git row of package.toml, either form."""
    try:
        deps = tomllib.loads(manifest.read_text()).get('dependencies', [])
    except tomllib.TOMLDecodeError as e:
        sys.exit(f'{manifest}: {e}')
    rows = deps if isinstance(deps, list) else [{'name': k, **(v if isinstance(v, dict) else {})}
                                                for k, v in deps.items()]
    return [(r.get('name'), r.get('url') if r.get('source') == 'git' else r.get('git'), r.get('rev'), manifest)
            for r in rows if r.get('source') == 'git' or r.get('git')]


def _lock_git(lock):
    """(name, url, rev, lock) for each git package of .cinchlock."""
    try:
        packages = json.loads(lock.read_text())['packages']
    except (ValueError, KeyError, TypeError) as e:
        sys.exit(f'{lock}: not a .cinchlock with a packages array ({e})')
    return [(p.get('name'), (p.get('source') or {}).get('url'), (p.get('source') or {}).get('rev'), lock)
            for p in packages if (p.get('source') or {}).get('kind') == 'git']


def store_key(url, rev):
    """The directory Cinch's `pkg install` looks for a git source in under
    $CINCH_STORE/git-packages/: sha256 of `url`, a newline and `rev`, its first 32 hex digits."""
    return hashlib.sha256(f'{url}\n{rev}'.encode()).hexdigest()[:32]


def bundle(name, repo, rev):
    """A git bundle of `rev` and its history from the checkout `repo`, as bytes; `repo` is
    not changed. Refuses when the checkout lacks the rev."""
    if not (repo / '.git').exists():
        sys.exit(f'git package {name}: no checkout at {repo} (give --source {repo.name}=PATH)')
    have = subprocess.run(['git', '-C', str(repo), 'cat-file', '-e', f'{rev}^{{commit}}'],
                          capture_output=True, check=False)
    if have.returncode:
        sys.exit(f'git package {name}: {repo} has no commit {rev}, which .cinchlock names; fetch it there')
    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / 'clone'

        def git(*a):
            subprocess.run(['git', *a], check=True, capture_output=True)
        git('clone', '--quiet', '--no-checkout', '--shared', str(repo), str(clone))
        git('-C', str(clone), 'branch', 'cinch-dep', rev)
        git('-C', str(clone), 'bundle', 'create', '--quiet', f'{tmp}/b', 'refs/heads/cinch-dep')
        return Path(f'{tmp}/b').read_bytes()


def _add(tar, name, data):
    info = tarfile.TarInfo(name)
    info.size, info.mode = len(data), 0o644
    tar.addfile(info, io.BytesIO(data))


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
