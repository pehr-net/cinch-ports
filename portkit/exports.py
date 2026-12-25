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
under the runtime's leak check, on a stack of 2 MiB. Then boundary.py calls each export as a C program would,
with null pointers, false lengths, too little room, overlapping buffers and memory rewritten by a thread.
It fails when an answer is wrong, the two languages disagree, either leaks or a boundary check
does not hold, and otherwise writes PORT_OUT/exports-result.json, which run.py brings back to
CASES/result.json: a product, committed, that the tally's callable column is computed from.

Last, every export is given one large input for each argument that is bytes: 16 MiB, or what port.json's
`large` says for it, on a 2 MiB stack, from each language in a process of its own. The bytes are those of the
export's first accepted case, repeated, its other arguments unchanged. Any answer or refusal will do, the same
from both; a crash, a leak or no answer in LARGE_SECONDS fails the step. It shows that the length alone does
not end a caller's process, and not that every input of that length is handled: most formats refuse the
repetition after its first copy. That is for a long route case that succeeds (`without_long`), which
the port writes, and without which the tally does not count the export as callable.

Standard library only: this runs with `python3 -I`.
"""
import hashlib
import json
import os
import resource
import shutil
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
LARGE = 16 << 20         # bytes, one large input
LARGE_LEAST = 1 << 20    # the smallest size port.json may state for a slow export
LARGE_SECONDS = 120
LONG = 500_000           # bytes, in or out, of a long route case: at 4 bytes an item, a frame each fills CASE_STACK
# The harness's own crates (project/cases/check.rs), which a machine's crate cache must hold:
# the build sandbox has no network.
HARNESS = {'serde_json': '1.0.157', 'sha2': '0.11.3'}


def faults(entry, shipped):
    """What is wrong with port.json's `exports`, as sentences; `shipped(path)` says whether `ship`
    covers a path."""
    if (not isinstance(entry, dict) or set(entry) - {'large', 'bounded'} != {'module', 'cases'}
            or not all(isinstance(entry[k], str) and entry[k] for k in ('module', 'cases'))):
        return ["exports must hold 'module' (the exports module, a .cinch file) and 'cases' (its route cases' directory), and may hold 'large' and 'bounded'"]
    bounded = entry.get('bounded', {})
    if not isinstance(bounded, dict) or not all(isinstance(why, str) and why for why in bounded.values()):
        return ['exports: bounded is {export: why no input it accepts can be long}']
    large = entry.get('large', {})
    if not isinstance(large, dict) or not all(type(n) is int and LARGE_LEAST <= n < LARGE for n in large.values()):
        return [f"exports: large is {{export: bytes}}, a size from {LARGE_LEAST} to under {LARGE} for an export too slow for {LARGE}"]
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


def without_long(entry, listed, answers, size_of):
    """The exports among the cases `listed` that take bytes and have no long case that succeeded: one of
    LONG bytes, an argument's or the answer's, not a refusal, and among `answers`, {case: answer}. An export
    port.json calls `bounded` needs none. `size_of(name)` is the bytes of a file beside the cases."""
    longest = {}
    for case in listed:
        sizes = [size_of(a['file']) if 'file' in a else len(a['hex']) // 2 for a in case['args'] if isinstance(a, dict)]
        if not sizes or case['export'] in entry.get('bounded', {}):
            continue
        said = answers.get(case['name'], 'refused').split()
        if said[0] == 'bytes':
            sizes.append(int(said[1]))
        longest[case['export']] = max(longest.get(case['export'], 0), 0 if said[0] == 'refused' or 'error' in case else max(sizes))
    return sorted(e for e, n in longest.items() if n < LONG)


def standing(entry, result, blob_at, prefix=None, others=(), listed=(), size_of=None):
    """{'state', 'cases', 'date'} of the port's exports at a ref, for the tally: port.json's
    `exports`, the committed result (or None) and `blob_at(path)`; for a registry part, the
    cases whose names start with `prefix`, and for a whole repository those under none of `others`,
    its parts' prefixes. None where the port, or the part, exports nothing.
    `large` says whether every export was also given its large inputs, and `short` names those without
    a long case that succeeded (`without_long`), by the cases `listed` at the ref.
    `unchecked` without a result, `stale` when a file it was made from has changed since."""
    from portkit import registry    # the tally's side only: the step's own runs stand alone
    if not entry:
        return None
    if not result:
        return {'state': 'unchecked', 'cases': 0, 'date': None, 'large': False, 'short': []} if prefix is None else None
    mine = [c for c in result['cases'] if registry.owns(c, prefix, others)]
    if not mine:
        return None
    stale = result['module'] != entry['module'] or any(blob_at(p) != h for p, h in result['files'].items())
    return {'state': 'stale' if stale else 'passed', 'cases': len(mine), 'date': result['date'][:10],
            'large': 'large' in result,
            'short': without_long(entry, [c for c in listed if registry.owns(c['name'], prefix, others)], result['cases'], size_of)}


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


def check(entry, out):
    """Every module of the exports compiled to an object, and no more: linking the library, whose
    first build in a lane compiles the whole standard library again, takes over 2 GB."""
    env = os.environ
    print(f'== {entry["module"]}: compiled, not linked', flush=True)
    if subprocess.run([env['CINCH_PROJECT'], '--stage', env['CINCH_STAGE3'], '--root', '.', '--out', str(out / 'check'),
                       '--opt', '0', '--lib', 'shared', '--compile-only', entry['module']], check=False,
                      env={**env, 'CINCH_SHARED_CACHE': env['CINCH_STAGE3_CACHE']}).returncode:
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


def large_cases(listed, sizes, given):
    """[(name, case, argument's place, bytes)]: for each export, its first accepted case, or its first, once for each
    argument that is bytes, that argument's own bytes repeated to the export's size; `given(arg)` reads them."""
    chosen = {}
    for case in sorted(listed, key=lambda c: 'error' in c):   # stable: accepted ones first
        chosen.setdefault(case['export'], case)
    if unknown := sorted(set(sizes) - set(chosen)):
        fail(f'large names {", ".join(unknown)}, which no route case calls')
    for export, case in sorted(chosen.items()):
        for i, arg in enumerate(case['args']):
            if isinstance(arg, dict):
                size, part = sizes.get(export, LARGE), given(arg) or b'\0'
                yield f'{export}/{i + 1}', case, i, (part * (size // len(part) + 1))[:size]


def one_large(name, argv, out):
    """(the answer to the one case, or None; what went wrong, or None) in a process of its own."""
    try:
        r = subprocess.run([str(a) for a in argv], cwd=out, env=user_env(CINCH_LEAK_CHECK='1'), capture_output=True, text=True,
                           check=False, preexec_fn=small_stack, timeout=LARGE_SECONDS)
    except subprocess.TimeoutExpired:
        return None, f"no answer in {LARGE_SECONDS} s: make it faster, or state a smaller size in port.json's exports.large"
    got = next((line.removeprefix(f'{name} ') for line in r.stdout.splitlines() if line.startswith(f'{name} ')), None)
    if got is None or r.returncode not in (0, 1):   # 1: not the small case's answer, which nobody asked for
        why = f'ended by signal {-r.returncode}' if r.returncode < 0 else f'exit {r.returncode}'
        return None, '\n  '.join([why, *r.stderr.splitlines()[-8:]])
    leak = [line for line in r.stderr.splitlines() if line.startswith('cinch-leak:')]
    if len(leak) != 1 or 'leaked=0' not in leak[0].split():
        return got, leak[0] if leak else 'no cinch-leak line'
    return got, None


def run_large(entry, listed, cases, sides, out):
    """Every large input through each of `sides`, {language: argv before the case directory}: {NAME: bytes}, the
    sizes given, or the step fails."""
    print(f'== one large input for every argument that is bytes, on a {CASE_STACK >> 20} MiB stack', flush=True)
    sizes, bad = {}, False
    for name, case, i, data in large_cases(listed, entry.get('large', {}),
                                           lambda a: (cases / a['file']).read_bytes() if 'file' in a else bytes.fromhex(a['hex'])):
        where = fresh(out / 'large')
        (where / 'large.bin').write_bytes(data)
        args = [{'file': str((cases / a['file']).resolve())} if isinstance(a, dict) and 'file' in a else a for a in case['args']]
        args[i] = {'file': 'large.bin'}
        (where / 'cases.json').write_text(json.dumps({'cases': [{**case, 'name': name, 'args': args}]}))
        said = {}
        for side, argv in sides.items():
            start = time.monotonic()
            said[side], wrong = one_large(name, [*argv, where], out)
            took = time.monotonic() - start
            print(f'{side}: {name}, {len(data):,} bytes, {took:.1f} s: {said[side]}{f"; {wrong}" if wrong else ""}', flush=True)
            bad |= wrong is not None
        bad |= len(set(said.values())) != 1
        sizes[name] = len(data)
    shutil.rmtree(out / 'large', ignore_errors=True)
    if bad:
        fail('a large input crashed, leaked, took too long or was answered differently')
    return sizes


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
    by_check = [python, '-I', Path('project/cases/check.py').resolve(), imported]
    by_python, py = run_cases('python', [*by_check, cases], away, len(listed))
    differ = [n for n in {**by_rust, **by_python} if program and by_rust.get(n) != by_python.get(n)]
    for n in differ:
        print(f'{n}: rust {by_rust.get(n)}, python {by_python.get(n)}')
    if differ or not rust or not py:
        fail('not every case holds from both languages')
    if unknown := sorted(set(entry.get('bounded', {})) - {c['export'] for c in listed}):
        fail(f'bounded names {", ".join(unknown)}, which no route case calls')
    if short := without_long(entry, listed, by_rust, lambda name: (cases / name).stat().st_size):
        print(f'exports: not yet callable by the kit\'s measure, no route case of {LONG:,} bytes that succeeds: {", ".join(short)}')
    large = run_large(entry, listed, cases, {'rust': [program], 'python': by_check}, away)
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
              'cases': by_rust, 'large': large,
              'stack': CASE_STACK,
              'boundary': edges,
              'files': {p: blob(Path(p).read_bytes()) for p in own}}
    (Path(os.environ['PORT_OUT']) / RESULT_NAME).write_text(json.dumps(result, indent=1) + '\n')
    print(f'exports: {len(listed)} cases, the same right answers from Rust and Python, nothing leaked; '
          f'{len(large)} large inputs, no crash')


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
