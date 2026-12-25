"""A port called from Rust and Python (README, m11; docs/callable.md): the kit's `package` and
`exports` steps, the same for every port whose port.json has an `exports` entry, and what the
tally reads of them. Shipped as .portkit/exports.py and run in the build sandbox:

    exports.py check      the exports module and all it imports compiled to objects, unoptimised:
                          every module's first error. Nothing is linked, packed or run, and
                          nothing comes back.
    exports.py package    the exports module as a wheel and a crate, laid out for PyPI and
                          crates.io by cinch-bindings' driver from the port's package.toml;
                          they come back into scratch/packages/. Publishes nothing.
    exports.py exports    the same packages, each installed offline as its user would install
                          it, and the port's route cases run through both

`exports` installs the wheel into a new virtual environment that sees no other package, and
builds a crate of its own that depends on the packed .crate files, with nothing of Cinch in its
environment. Each side runs every case with cinch-bindings' fixed harness (project/cases/),
under the runtime's leak check, on a stack of 2 MiB. Then boundary.py calls each export as a C program would, with null
pointers, false lengths, too little room, overlapping buffers,
memory rewritten by a thread and a large input.
It fails when an answer is wrong, the two languages disagree, either leaks or a boundary check
does not hold, and otherwise writes PORT_OUT/exports-result.json, which run.py brings back to
CASES/result.json: a product, committed, that the tally's callable column is computed from.

Standard library only: this runs with `python3 -I`.
"""
import hashlib
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import tomllib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Where the packed tree holds the licence and NOTICE of each other repository compiled in
# (port.py, credits), a directory each, which cinch-bindings' publish.py puts in both packages.
CREDITS = '.portkit/credits'
CASE_STACK = 1 << 21   # bytes: what a Rust thread has, a quarter of a main thread's usual 8 MiB
RESULT_NAME = 'exports-result.json'
PACKAGES_NAME = 'packages.tar.gz'
CRATE_LIMIT = 10 << 20   # bytes, what crates.io takes
# The harness's own crates (project/cases/check.rs), which a machine's crate cache must hold:
# the build sandbox has no network.
HARNESS = {'serde_json': '1.0.157', 'sha2': '0.11.3'}


def faults(entry, shipped):
    """What is wrong with port.json's `exports`, as sentences; `shipped(path)` says whether `ship`
    covers a path."""
    if (not isinstance(entry, dict) or set(entry) != {'module', 'cases'}
            or not all(isinstance(v, str) and v for v in entry.values())):
        return ["exports must hold 'module' (the exports module, a .cinch file) and 'cases' (its route cases' directory)"]
    if not entry['module'].endswith('.cinch') or '/' in entry['module']:
        return ["exports: module must be a .cinch file at the tree's root"]
    return [f'exports: {p} is not under anything ship names'
            for p in (entry['module'], entry['cases'], 'package.toml') if not shipped(p)]


def names(module):
    """(the package's name, the name it is imported by) for an exports module."""
    stem = Path(module).stem
    return stem, stem.replace('-', '_')


def blob(data):
    """The git blob hash of `data`, as `git rev-parse REF:PATH` gives it."""
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def standing(entry, result, blob_at, prefix=None):
    """{'state', 'cases', 'date'} of the port's exports at a ref, for the tally: port.json's
    `exports`, the committed result (or None) and `blob_at(path)`; for a registry part, the
    cases whose names start with `prefix`. None where the port, or the part, exports nothing.
    `unchecked` without a result, `stale` when a file it was made from has changed since."""
    if not entry:
        return None
    if not result:
        return {'state': 'unchecked', 'cases': 0, 'date': None} if prefix is None else None
    mine = [c for c in result['cases'] if prefix is None or c.startswith(prefix)]
    if not mine:
        return None
    stale = result['module'] != entry['module'] or any(blob_at(p) != h for p, h in result['files'].items())
    return {'state': 'stale' if stale else 'passed', 'cases': len(mine), 'date': result['date'][:10]}


def fail(message):
    sys.exit(f'exports: {message}')


def run(*argv, **kw):
    r = subprocess.run([str(a) for a in argv], check=False, **kw)
    if r.returncode != 0:
        for stream in (r.stdout, r.stderr):   # captured, so nobody has seen it
            if stream:
                sys.stderr.write(stream[-6000:])
        fail(f'{Path(argv[0]).name} exited {r.returncode}')
    return r


def fresh(path):
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    return path


# The driver's line once every module is an object, before it makes a library of them.
COMPILED = 'entry: built (link skipped)'


def check(entry, out):
    """Every module of the exports compiled to an object, and no more: the driver is stopped where
    it would go on to the library, whose first build in a lane compiles the whole standard library
    again, position-independent, in over 2 GB."""
    env = os.environ
    print(f'== {entry["module"]}: compiled, not linked', flush=True)
    built = False
    with subprocess.Popen([env['CINCH_PROJECT'], '--stage', env['CINCH_STAGE3'], '--root', '.', '--out', str(out / 'check'),
                           '--opt', '0', '--lib', 'shared', entry['module']], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors='replace', start_new_session=True,
                          env={**env, 'CINCH_SHARED_CACHE': env['CINCH_STAGE3_CACHE']}) as driver:
        for line in driver.stdout:
            print(line, end='', flush=True)
            if line.startswith(COMPILED):
                built = True
                os.killpg(driver.pid, signal.SIGKILL)
                break
    if not built:
        fail(f'{entry["module"]} does not compile, or the run was stopped before it had')
    print(f'exports: {entry["module"]} compiles; nothing was linked, and no case was run')


def package(entry, out):
    """The wheel and the crates of the exports module, in out/packages; their paths."""
    env = os.environ
    for need in ('project/cases/check.py', 'project/cases/check.rs', 'project/publish/publish.py'):
        if not Path(need).is_file():
            fail(f"no {need} in the tree: ship cinch-bindings' project (port.json, sources)")
    stem, _ = names(entry['module'])
    dated = {**env, 'CINCH_SHARED_CACHE': env['CINCH_STAGE3_CACHE'],
             'CINCH_PACKAGE_CREDITS': str(Path(CREDITS).resolve())}
    if env.get('PORT_COMMIT_TIME'):
        dated['SOURCE_DATE_EPOCH'] = env['PORT_COMMIT_TIME']
    print(f'== {stem}: the wheel and the crate', flush=True)
    run(env['CINCH_PROJECT'], '--stage', env['CINCH_STAGE3'], '--root', '.', '--out', out / 'programs', '--opt', '2',
        '--make-pypi', out / 'pypi', '--make-cargo', out / 'cargo', entry['module'],
        env=dated, capture_output=True, text=True)
    # --no-verify: cargo verifies a crate whose dependency is another of its workspace through a
    # temporary registry, which fails offline; `exports` builds the packed files instead.
    target = out / 'cargo-target'
    shutil.rmtree(target / 'package', ignore_errors=True)
    run('cargo', 'package', '--workspace', '--offline', '--no-verify', '--quiet', cwd=out / 'cargo',
        env={**dated, 'CARGO_TARGET_DIR': str(target)}, capture_output=True, text=True)
    packages = fresh(out / 'packages')
    made = [shutil.copy2(p, packages) for p in [*sorted((out / 'pypi' / 'dist').glob('*.whl')),
                                                *sorted((target / 'package').glob('*.crate'))]]
    made = [Path(p) for p in made]
    if sum(p.suffix == '.whl' for p in made) != 1 or sum(p.suffix == '.crate' for p in made) != 2:
        fail(f'expected one wheel and two crates (the library and its macro), got {[p.name for p in made]}')
    credited = [f'\n## {d.name}, compiled into this library\n' for d in sorted(Path(CREDITS).iterdir())]
    for p in made:
        if not p.name.startswith('cinch-exports-') and not all(c in notices(p) for c in credited):
            fail(f'{p.name} does not carry the notices of every package under {CREDITS}')
        size = p.stat().st_size
        print(f'  {p.name}: {size:,} bytes')
        if p.suffix == '.crate' and size > CRATE_LIMIT:
            fail(f'{p.name} is over the {CRATE_LIMIT:,} bytes crates.io takes')
    return made


def notices(path):
    """The text of a wheel's or a crate's THIRD-PARTY-NOTICES.md."""
    name = 'THIRD-PARTY-NOTICES.md'
    if path.suffix == '.whl':
        with zipfile.ZipFile(path) as z:
            return next((z.read(n).decode() for n in z.namelist() if n.endswith('/' + name)), '')
    with tarfile.open(path) as tar:
        return next((tar.extractfile(m).read().decode() for m in tar.getmembers() if m.name.endswith('/' + name)), '')


def user_env(**extra):
    """The environment of someone who has Rust and Python and no Cinch."""
    return {**{k: v for k, v in os.environ.items() if not k.startswith(('CINCH', 'PORT_', 'PYTHON'))}, **extra}


def install_wheel(stem, made, out):
    """A new virtual environment holding the wheel and nothing else; its python."""
    venv = out / 'venv'
    shutil.rmtree(venv, ignore_errors=True)
    run(sys.executable, '-m', 'venv', venv)
    python = venv / 'bin' / 'python'
    run(python, '-m', 'pip', 'install', '--quiet', '--no-index', '--no-cache-dir', '--find-links', made[0].parent, stem,
        env=user_env(), capture_output=True, text=True)
    return python


def build_consumer(stem, made, out):
    """A crate depending on the packed crates and nothing else of ours, built; its program."""
    consumer = fresh(out / 'consumer')
    for crate in (p for p in made if p.suffix == '.crate'):
        with tarfile.open(crate) as tar:
            tar.extractall(consumer / 'crates', filter='data')
    # cargo package gives every file one fixed date, and cargo tells a changed crate by its files'
    # dates: with today's, the crates just packed are compiled, never what the target kept.
    for path in (consumer / 'crates').rglob('*'):
        os.utime(path)
    tops = {tomllib.loads((d / 'Cargo.toml').read_text())['package']['name']: d for d in (consumer / 'crates').iterdir()}
    shutil.copy2('project/cases/check.rs', consumer / 'main.rs')
    lines = ['[package]', 'name = "route-cases"', 'version = "0.0.0"', 'edition = "2024"', 'publish = false',
             '[workspace]', '[[bin]]', 'name = "route-cases"', 'path = "main.rs"', '[dependencies]',
             f'library = {{ package = "{stem}", version = "*" }}',
             *(f'{n} = "={v}"' for n, v in HARNESS.items()),
             '[patch.crates-io]', *(f'{n} = {{ path = "{d}" }}' for n, d in sorted(tops.items())),
             '[profile.release]', 'panic = "abort"']
    (consumer / 'Cargo.toml').write_text('\n'.join(lines) + '\n')
    target = out / 'consumer-target'
    run('cargo', 'build', '--offline', '--release', '--quiet', cwd=consumer,
        env=user_env(CARGO_TARGET_DIR=str(target)), capture_output=True, text=True)
    return target / 'release' / 'route-cases'


def small_stack():
    """In the child, before the harness starts: the stack an export may use, since it runs on its
    caller's, and a thread of a Rust or Python program has less than the main one."""
    resource.setrlimit(resource.RLIMIT_STACK, (CASE_STACK, resource.getrlimit(resource.RLIMIT_STACK)[1]))


def run_cases(side, argv, out, count):
    """The cases through one language: ({case: its answer}, whether all is well)."""
    r = subprocess.run([str(a) for a in argv], cwd=out, env=user_env(CINCH_LEAK_CHECK='1'), capture_output=True,
                       text=True, check=False, preexec_fn=small_stack)
    got = dict(line.split(' ', 1) for line in r.stdout.splitlines())
    leak = [line for line in r.stderr.splitlines() if line.startswith('cinch-leak:')]
    clean = len(leak) == 1 and 'leaked=0' in leak[0].split()
    well = r.returncode == 0 and len(got) == count and clean
    print(f"{side}: {len(got)} of {count} cases answered; {leak[0] if leak else 'no cinch-leak line'}")
    if not well:
        rest = [line for line in r.stderr.splitlines() if not line.startswith('cinch-leak:')]
        print(f'{side}: exit {r.returncode}', *rest[-20:], sep='\n  ')
    return got, well


def boundary(python, imported, cases, away):
    """boundary.py on the installed wheel: its line for each export, or a failure."""
    print('== the memory lent, at its edges', flush=True)
    r = subprocess.run([str(python), '-I', str(HERE / 'boundary.py'), imported, str(cases)], cwd=away,
                       env=user_env(CINCH_LEAK_CHECK='1'), capture_output=True, text=True, check=False)
    print(r.stdout, end='', flush=True)
    leak = [line for line in r.stderr.splitlines() if line.startswith('cinch-leak:')]
    if r.returncode != 0 or len(leak) != 1 or 'leaked=0' not in leak[0].split():
        print(*r.stderr.splitlines()[-30:], sep='\n')
        fail(f'the memory a caller lends: exit {r.returncode}; {leak[0] if leak else "no cinch-leak line"}')
    return dict(line.split(': ', 1) for line in r.stdout.splitlines() if not line.startswith((' ', 'boundary:')))


def reached(module):
    """The port's own modules that `module` imports, itself first, by path."""
    seen, todo = [], [module]
    while todo:
        path = todo.pop()
        if path in seen or not Path(path).is_file():
            continue
        seen.append(path)
        for line in Path(path).read_text().splitlines():
            words = line.split()
            if words[:1] == ['import'] and len(words) > 1:
                todo.append(words[1].partition('(')[0] + '.cinch')
    return seen


def compiler():
    """The compiler the packages were built by, as the proofs' result names it."""
    sys.path.insert(0, str(HERE))
    import proofs
    return proofs.compiler_facts()


def test(entry, out, made):
    stem, imported = names(entry['module'])
    cases = Path(entry['cases']).resolve()
    listed = json.loads((cases / 'cases.json').read_text())['cases']
    if not listed or len({c['name'] for c in listed}) != len(listed) or any(' ' in c['name'] for c in listed):
        fail(f"{entry['cases']}/cases.json must list cases, each with a name of its own and no space in it")
    print('== each installed offline, as its user installs it', flush=True)
    python = install_wheel(stem, made, out)
    try:
        program = build_consumer(stem, made, out)
    except SystemExit as e:   # Python's cases still run, so one run reports what is wrong with both
        print(e, flush=True)
        program = None
    print('== the route cases', flush=True)
    away = fresh(out / 'away')   # neither side runs where the tree's own files could be found
    by_rust, rust = run_cases('rust', [program, cases], away, len(listed)) if program else ({}, False)
    by_python, py = run_cases('python', [python, '-I', Path('project/cases/check.py').resolve(), imported, cases], away, len(listed))
    differ = [n for n in {**by_rust, **by_python} if program and by_rust.get(n) != by_python.get(n)]
    for n in differ:
        print(f'{n}: rust {by_rust.get(n)}, python {by_python.get(n)}')
    if differ or not rust or not py:
        fail('not every case holds from both languages')
    edges = boundary(python, imported, cases, away)
    inputs = [*reached(entry['module']), 'package.toml',
              *(f'{entry["cases"]}/{p.name}' for p in sorted(cases.iterdir()) if p.is_file() and p.name != 'result.json')]
    # A source's file (route/lent) is pinned by that source's commit, in `sources`.
    shipped = [Path(p) for p in json.loads(Path('port.json').read_text())['ship']]
    own = [p for p in inputs if any(s == Path(p) or s in Path(p).parents for s in shipped)]
    manifest = json.loads((out / 'programs' / f'lib{imported}.exports.json').read_text())
    result = {'_': f"DO NOT CHANGE - Autogenerated by run.py exports. Edit {entry['module']} or {entry['cases']}/cases.json instead.",
              'date': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'port_commit': os.environ.get('PORT_COMMIT'),
              'sources': json.loads(os.environ.get('PORT_SOURCES') or '{}'),
              'machine': os.environ.get('PORT_MACHINE'), 'compiler': compiler(), 'module': entry['module'],
              'exports': {e['name']: e['type'] for e in manifest['exports']},
              'packages': {p.name: {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in made},
              'stack': CASE_STACK,
              'cases': by_rust,
              'boundary': edges,
              'files': {p: blob(Path(p).read_bytes()) for p in own}}
    (Path(os.environ['PORT_OUT']) / RESULT_NAME).write_text(json.dumps(result, indent=1) + '\n')
    print(f'exports: {len(listed)} cases, the same right answers from Rust and Python, nothing leaked')


def main():
    if sys.argv[1:] not in (['check'], ['package'], ['exports']):
        sys.exit(__doc__.split('\n\n')[0])
    entry = json.loads(Path('port.json').read_text())['exports']
    out = Path(os.environ['PORT_CACHE']).resolve() / 'exports'
    out.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == 'check':
        return check(entry, out)
    made = package(entry, out)
    if sys.argv[1] == 'exports':
        return test(entry, out, made)
    with tarfile.open(Path(os.environ['PORT_OUT']) / PACKAGES_NAME, 'w:gz') as tar:
        for p in made:
            tar.add(p, p.name)
    return None


if __name__ == '__main__':
    main()
