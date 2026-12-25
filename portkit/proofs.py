"""A port's proofs: the claims its port.json states against the proof-set templates
(portbench/proof-sets.json), the `prove` step that checks them on the runner's machine, and
the standing the tally computes from that step's result (README, "Proofs").

    python3 -I .portkit/proofs.py run [--opt N]     # the prove step, in the port's tree

A claim is keyed by a template key and is either a proof or an exclusion:

    "proofs": {
     "parser/verify-implies-safe-read": {
      "claim": "one line: what is proved, of which code",
      "status": "partial",
      "tested": "what is tested rather than proved (status partial only)",
      "check": "tests/verify.cinch",
      "proved": ["flatbuffers/verify.cinch", "flatbuffers/view.cinch"],
      "false": "proofs/false/verify-implies-safe-read"
     },
     "parser/bounds": {
      "claim": "...", "check": "...", "proved": ["..."], "false": "...",
      "cites": ["cinch-flatbuffers:parser/verify-implies-safe-read"]
     },
     "parser/single-fetch": {"excluded": "the buffer is the reader's own, never shared"}
    }

`check` is an entry program whose checked build discharges the proof; `proved` the files the
proof is about; `false` a directory of entry programs, each a deliberately false version of
the claim, every one of which Stage 3 must refuse with a proof refusal. The step builds each,
records a git blob hash of every file it read and the compiler that checked them
(compiler_facts), and writes PORT_OUT/proofs-result.json, which run.py brings back to
proofs/result.json. Its last line counts the claims that
fail and the false programs that were not refused; with any, it exits 3, and the result comes back all the same.

`cites` names claims of the port's dependencies its proof rests on, each REPOSITORY:NAME with
NAME as that repository's port.json writes it (PART:KEY for a part). The step records, per
cite, the dependency's commit it was built against: the one the tree's .cinchlock pins, else
the shipped source's (PORT_SOURCES). A citing claim keeps its own check: no proved fact crosses
a module until Cinch patch 0056 (friction 15), so the port proves what it can of its own code,
and the tally gives the claim the weaker of its own state and its cites' at the pinned commit.

`copies` names the definitions a proof restates because their module does not export them
(copies.py); a claim fails where a copy no longer matches.

The standard library only: this file runs on the machine as it is shipped, and the tally and
the kit import it, so the refusal pattern and the claim states live here once.
"""
import hashlib
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

# What Stage 3 prints when it refuses a proof, as opposed to any other failed build (a typo,
# a missing import). A false program counts as refused only on one of these.
# A refusal is reported by the checker phase (`bootstrap.check:`) in the words of an obligation
# it could not establish or found false; a type error in the same phase, and anything the
# resolver reports (`bootstrap.resolve:`, a misspelt name or a dependent handle used across
# modules), is not one, so a false program cannot pass by failing to resolve.
REFUSALS = (
    # An unmet precondition, a loose bound included (reported at the call the loose bound
    # cannot establish): "function precondition is not established at this call because the
    # obligation `(q + 4) <= ...` needs `Dec` evidence or a branch fact at this use".
    re.compile(r'^bootstrap\.check:\d+:\d+: function precondition is not established\b', re.M),
    # A measure not shown to decrease: "could not prove `#[decreases(n)]` decreases on every
    # recursive call in `spin`".
    re.compile(r'^bootstrap\.check:\d+:\d+: could not prove `#\[decreases', re.M),
    # No measure given and none found: "`spin` is not proved terminating: supply structural/size-change
    # descent, `#[decreases(...)]`, or mark `#[diverges]`".
    re.compile(r'^bootstrap\.check:\d+:\d+: `[^`]+` is not proved terminating:', re.M),
    # A refinement not established: "refinement predicate is not established for this value
    # (undischarged refinement obligation) because the obligation `k < 5` ...".
    re.compile(r'^bootstrap\.check:\d+:\d+: refinement predicate is not established\b', re.M),
    # The same, where the value already carries a refinement that does not imply the one wanted:
    # "the source refinement does not flow to the target (undischarged refinement obligation)
    # because the obligation `len b <= most` ...". It counts only with its obligation named.
    re.compile(r'^bootstrap\.check:\d+:\d+: the source refinement does not flow to the target '
               r'\(undischarged refinement obligation\) because the obligation `', re.M),
    # An obligation the kernel disproves (a Fin bound): "kernel refl requires definitionally
    # equal operands; obligation disproved: 7 < 3".
    re.compile(r'^bootstrap\.check:\d+:\d+: kernel refl requires .*obligation disproved', re.M),
    # A lemma a tactic cannot prove: "tactic plan `omega` could not prove `(n + 1) <= n`;
    # counterexample: n = 0", "tactic `bv_decide` could not prove ...: disproved".
    re.compile(r'^bootstrap\.check:\d+:\d+: tactic (plan )?`[^`]+` could not prove\b', re.M),
    # A call that may never end, in a module that opens with `#![deny(undeclared-diverges)]`: "`f` in
    # `m` may diverge through `g` but is not marked `#[diverges]` (denied by ...)". A measure says
    # nothing of what a loop calls, so a termination claim rests on that line; the false program
    # speaks for the claim only where the modules it proves carry the line too.
    re.compile(r'^bootstrap\.check:\d+:\d+: `[^`]+` in `[^`]+` may diverge through .* but is not marked '
               r'`#\[diverges\]` \(denied by `deny\(undeclared-diverges\)`\)', re.M),
)
# A foreign import's unchecked return guarantee ("has a refined return type, but external C return
# guarantees are not checked automatically") is a refusal to trust, not a proof refusal: a false
# program refused for it says nothing of the claim.

CLAIM = {'claim', 'check', 'proved', 'false'}
CLAIM_OPTIONAL = {'status', 'tested', 'cites', 'copies'}
EXCLUSION = {'excluded'}
# A checked claim is proved, or partial: its check builds, and part of the property is tested
# rather than proved, which `tested` says.
STATES = ('proved', 'partial', 'failing', 'stale', 'unchecked', 'unanswered')
# A claim that cites takes the worst of its own state and its cites', in this order.
WORST = ('proved', 'partial', 'unanswered', 'unchecked', 'stale', 'failing')
REPO = re.compile(r'[a-z0-9][a-z0-9-]*')
RESULT_NAME = 'proofs-result.json'
TAIL = 12   # lines of a failed build kept in the result


UNHELD = 3  # portkit.runner's, which this file, shipped alone, cannot import


def blob(data):
    """The git blob hash of `data`, as `git rev-parse REF:PATH` gives it."""
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


def classify(code, output):
    """A false program's build: 'refused' (failed with a proof refusal), 'accepted' (it
    built: the claim's false version was not caught), or 'not a proof refusal' (it failed
    for some other reason, which proves nothing)."""
    if code == 0:
        return 'accepted'
    return 'refused' if any(p.search(output) for p in REFUSALS) else 'not a proof refusal'


def live_keys(sets, kinds):
    """The template keys of `kinds` not retired, in template order."""
    return [k for kind in kinds for k, v in sets['kinds'].get(kind, {}).items() if not v['retired']]


def split(name):
    """A claim's name in port.json: KEY, or PART:KEY for one part of a repository that holds
    several (`deflate:parser/bounds`); (part or None, key)."""
    part, _, key = name.rpartition(':')
    return part or None, key


def cite_split(cite):
    """A cite, REPOSITORY:NAME; (repository, NAME), NAME possibly PART:KEY."""
    repo, _, name = cite.partition(':')
    return repo, name


def lock_pin(lock_text, repo):
    """The commit a .cinchlock pins the git package of `repo` at, matched by package name or by
    the last segment of its url; None where it names none."""
    try:
        packages = json.loads(lock_text)['packages']
    except (ValueError, KeyError, TypeError):
        return None
    for pkg in packages:
        src = pkg.get('source') or {}
        url = (src.get('url') or '').rstrip('/')
        last = url.rsplit('/', 1)[-1].removesuffix('.git')
        if src.get('kind') == 'git' and repo in (pkg.get('name'), last):
            return src.get('rev')
    return None


# An effects claim the kit checks from the port's interface (README, "Effects"): no check
# program; `entry` is the program built to produce the interfaces, `surface` the modules the key
# is about, `foreign` the allowlist (effects/foreign-listed only), `trusts` what the other keys'
# source scan found, each with the reason it is there (optional). effects/bounded-writes takes
# an ordinary claim with a check, since the interface cannot answer it (friction 83).
EFFECTS_CLAIM = {'claim', 'entry', 'surface', 'false'}


def effects_faults(where, key, c):
    if key == 'effects/bounded-writes':
        return [f'{where}: the interface cannot answer bounded-writes (friction 83); claim it with a check program']
    if key == 'effects/stable-input':
        return [f'{where}: the interface says nothing of who else holds the input; claim it with a check program']
    want = EFFECTS_CLAIM | ({'foreign'} if key == 'effects/foreign-listed' else set())
    if set(c) - ({'trusts'} if key != 'effects/foreign-listed' else set()) != want:
        return [f'{where} is {{{", ".join(sorted(want))}}}, checked from the interface']
    out = []
    if not all(isinstance(c[k], str) and c[k] and not c[k].startswith('/') for k in ('claim', 'entry', 'false')):
        out.append(f'{where}: claim, entry and false are non-empty strings, entry and false paths in the port')
    if not (isinstance(c['surface'], list) and c['surface']
            and all(isinstance(p, str) and p.endswith('.cinch') and not p.startswith('/') for p in c['surface'])):
        out.append(f'{where}: surface is a non-empty list of .cinch files in the port')
    if 'trusts' in c and not (isinstance(c['trusts'], dict) and c['trusts']
                              and all(isinstance(x, str) and x.strip() for x in c['trusts'].values())):
        out.append(f'{where}: trusts gives each prim, axiom and raw module it rests on its reason, '
                   '{"MODULE.NAME": "why"}')
    if 'foreign' in c and not (isinstance(c['foreign'], list) and all(isinstance(x, str) and x for x in c['foreign'])):
        out.append(f'{where}: foreign is a list of symbols, empty when the port calls none')
    return out


def faults(proofs, sets, kinds=None):
    """What is wrong with port.json's `proofs`, as sentences."""
    if not isinstance(proofs, dict):
        return ['proofs must be an object keyed by template key']
    known = {k: v for kind in sets['kinds'].values() for k, v in kind.items()}
    out = []
    for name, c in proofs.items():
        where = f'proofs[{name!r}]'
        part, key = split(name)
        if part is not None and not re.fullmatch(r'[a-z0-9-]+', part):
            out.append(f'{where}: a part is lower-case letters, digits and hyphens')
        if key not in known:
            out.append(f'{where}: not a key of portbench/proof-sets.json')
        elif known[key]['retired']:
            out.append(f'{where}: the key is retired; claim its successor')
        elif kinds is not None and key.split('/')[0] not in kinds:
            out.append(f"{where}: not a key of this port's kinds {kinds}")
        if isinstance(c, dict) and key.startswith('effects/') and 'check' not in c and 'excluded' not in c:
            out += effects_faults(where, key, c)
            continue
        if isinstance(c, dict) and 'cites' in c and 'check' not in c:
            out.append(f'{where}: a claim keeps its own check, proved files and false programs while it cites, '
                       'because no proved fact crosses a module until Cinch patch 0056 (friction 15)')
            continue
        if not isinstance(c, dict) or not (set(c) == EXCLUSION or CLAIM <= set(c) <= CLAIM | CLAIM_OPTIONAL):
            out.append(f"{where} is either {{claim, check, proved, false}} (with status and tested) or {{excluded}}")
            continue
        if 'excluded' in c:
            if not isinstance(c['excluded'], str) or not c['excluded'].strip():
                out.append(f'{where}: excluded gives the reason, a line')
            continue
        if not all(isinstance(c[k], str) and c[k] and not c[k].startswith('/') for k in ('claim', 'check', 'false')):
            out.append(f'{where}: claim, check and false are non-empty strings, check and false paths in the port')
        if c.get('status', 'proved') not in ('proved', 'partial'):
            out.append(f'{where}: status is proved or partial')
        if (c.get('status') == 'partial') != bool(c.get('tested')):
            out.append(f'{where}: a partial claim says in `tested` what is tested rather than proved, and only it does')
        if not (isinstance(c['proved'], list) and c['proved']
                and all(isinstance(p, str) and p and not p.startswith('/') for p in c['proved'])):
            out.append(f'{where}: proved is a non-empty list of paths in the port')
        if 'copies' in c:
            out += kit_module('portkit', 'copies').faults(where, c['copies'], c)
        if 'cites' in c:
            cites = c['cites']
            if not (isinstance(cites, list) and cites and all(isinstance(x, str) for x in cites)):
                out.append(f'{where}: cites is a non-empty list of REPOSITORY:NAME')
                continue
            for cite in cites:
                repo, name = cite_split(cite)
                ckey = split(name)[1]
                if not REPO.fullmatch(repo) or not name:
                    out.append(f'{where}: cite {cite!r} is REPOSITORY:NAME, NAME as that port.json writes it')
                elif ckey not in known:
                    out.append(f'{where}: cite {cite!r} names no key of portbench/proof-sets.json')
                elif known[ckey]['retired']:
                    out.append(f'{where}: cite {cite!r} names a retired key')
    return out


def files_of(claim, root):
    """Every file a claim's check reads by name: its proved files, its check and each false
    program, as paths relative to `root` (the tree or the checkout)."""
    false = sorted(p.relative_to(root).as_posix() for p in (root / claim['false']).glob('*.cinch'))
    return sorted({*claim['proved'], claim['check'], *false}), false


def standing(proofs, result, blob_at, sets, kinds, part=None, cite=None, env=None):
    """The port's proofs at its ref, from port.json's `proofs`, the committed result (or None)
    and `blob_at(path)`, the blob hash of a path at the ref (None where it is absent); for a
    registry part, the claims named PART:KEY, else those named KEY alone. `cite(cite, recorded)`
    gives a cite's (state, commit, pinned) from the commit the result recorded for it; without
    it every cite is unchecked. With `env`, port.json's `environment`, a claim whose build assumed
    a lemma the part's trusted base does not name is failing. A claim proved that cites is counted in `via`, not `proved`:
    {compiler (what checked them, None where the result does not say), template, proved, via, via_repos, partial, excluded, failing, stale, unchecked, false,
    refused, claims, tested, cites, problems, unrecorded (claims whose result does not say what they assumed)}."""
    keys = live_keys(sets, kinds)
    done = (result or {}).get('claims', {})
    s = {'compiler': (result or {}).get('compiler'), 'template': len(keys), 'via': 0, 'via_repos': [], 'excluded': 0, 'false': 0, 'refused': 0, 'claims': {},
         'tested': {}, 'cites': {}, 'reasons': {}, 'problems': [], 'unrecorded': [], **{st: 0 for st in STATES}}
    for name, c in (proofs or {}).items():
        claim_part, key = split(name)
        if claim_part != part:
            continue
        if key not in keys:
            s['problems'].append(f'{key}: not a live key of {kinds}')
            continue
        if 'excluded' in c:
            s['excluded'] += 1
            s['claims'][key] = 'excluded'
            continue
        r = done.get(name)
        if 'check' not in c:   # an effects claim, checked from the interface (effects_faults)
            asked = {k: c.get(k) for k in ('claim', 'entry', 'surface', 'foreign', 'trusts')}
            if r is None or {k: r.get(k) for k in asked} != asked:
                state = 'unchecked'
            elif any(blob_at(p) != h for p, h in r['files'].items()):
                state = 'stale'
            else:
                state = r['outcome']
                s['reasons'][key] = r.get('reasons') or []
            if r is not None:
                s['false'] += len(r['false'])
                s['refused'] += sum(v == 'refused' for v in r['false'].values())
            s[state] += 1
            s['claims'][key] = state
            continue
        if (r is None or r.get('check') != c['check'] or r.get('claim') != c['claim']
                or r.get('copies_asked') != c.get('copies')):
            state = 'unchecked'
        elif any(blob_at(p) != h for p, h in r['files'].items()) or set(c['proved']) - set(r['files']):
            state = 'stale'
        elif not r['built'] or any(x['faults'] for x in r.get('copies', {}).values()):
            state = 'failing'
        else:
            state = 'partial' if c.get('status') == 'partial' else 'proved'
        if r is not None:
            s['false'] += len(r['false'])
            s['refused'] += sum(v == 'refused' for v in r['false'].values())
        refused = environment_module().undeclared(env, part, (r or {}).get('assumed') or [])
        if refused and state in ('proved', 'partial'):
            state = 'failing'
            s['reasons'][key] = [f'{x}: assumed without proof, and no row of the trusted base names it' for x in refused]
        if state not in ('unchecked', 'stale') and r['built'] and r.get('assumed') is None:
            s['unrecorded'].append(key)
        if c.get('cites'):
            recorded = (r or {}).get('cites', {})
            seen = [(x, *(cite(x, recorded.get(x)) if cite else ('unchecked', recorded.get(x), False)))
                    for x in c['cites']]
            s['cites'][key] = seen
            state = max([state, *(st for _, st, _, _ in seen)], key=WORST.index)
            if state == 'proved':
                s['via'] += 1
                s['via_repos'] += [cite_split(x)[0] for x in c['cites'] if cite_split(x)[0] not in s['via_repos']]
                s['claims'][key] = state
                continue
        s[state] += 1
        s['claims'][key] = state
        if c.get('status') == 'partial':
            s['tested'][key] = c['tested']
    return s


def sentence(name, kinds, s):
    """The row's summary, reading alone."""
    via = f", {s['via']} via {', '.join(s['via_repos'])}" if s.get('via') else ''
    return (f"{name} ({', '.join(kinds) or 'no kind'}): {s['proved']} of {s['template']} keys proved{via}, "
            f"{s['partial']} partial, {s['excluded']} excluded, {s['failing']} failing, {s['stale']} stale, {s['unchecked']} unchecked"
            f"{', ' + str(s['unanswered']) + ' unanswered' if s.get('unanswered') else ''}; "
            f"{s['refused']} of {s['false']} false programs refused")


def build(entry, out, opt):
    """Build one entry with the lane's Stage 3, as a port's own stage3 step does; (exit, output).

    cinch-project prints the last 3000 characters of the entry's diagnostics, and a refusal is
    known by its first line, so a failed entry's output here holds the whole file. Builds share
    OUT, so the file goes first: one left from an earlier entry says nothing of this one."""
    env = dict(os.environ, CINCH_SHARED_CACHE=os.environ['CINCH_STAGE3_CACHE'])
    diagnostics = Path(out) / 'pass' / 'modules' / 'Main' / 'main.ll.diagnostics'
    diagnostics.unlink(missing_ok=True)
    got = subprocess.run([os.environ['CINCH_PROJECT'], '--stage', os.environ['CINCH_STAGE3'], '--root', '.',
                          '--out', str(out), '--opt', str(opt), entry],
                         capture_output=True, text=True, env=env, check=False)
    output = got.stdout + got.stderr
    if got.returncode and diagnostics.is_file():
        whole = diagnostics.read_text(errors='replace')
        if whole.strip() not in output:
            output += '\n' + whole
    return got.returncode, output


def kit_module(package, name):
    """PACKAGE/NAME.py: the kit's package where it imports, else the copy shipped beside this
    file under .portkit/, since the prove step runs this file with `python3 -I`, which puts no
    directory on sys.path."""
    import importlib
    try:
        return importlib.import_module(f'{package}.{name}')
    except ImportError:
        import importlib.util
        spec = importlib.util.spec_from_file_location(f'{package}_{name}', Path(__file__).with_name(f'{name}.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


def effects_module():
    return kit_module('portkit', 'effects')


def environment_module():
    return kit_module('portkit', 'environment')


def lemmas_of(entry, out, root=Path('.'), read=None):
    """[FILE.cinch:NAME] of every lemma the build of `entry` into `out` took without proof: the
    entry's from its source, since it leaves no interface, and each module's from its interface,
    or from its source where that cannot be read. None where the build left no modules directory,
    so nothing says what it assumed."""
    env, modules = environment_module(), Path(out) / 'pass' / 'modules'
    if not modules.is_dir():
        return None
    found = env.assumed(entry, (root / entry).read_text())
    for d in sorted(modules.iterdir()):
        module = d.name.replace('__', '/')
        path = f'{module}.cinch'
        if module == 'Main':
            continue
        doc, why = (read or read_interface)(d / 'layer.cpk', module)
        if doc is not None:
            found += env.declared(module, doc)
        elif (root / path).is_file():
            found += env.assumed(path, (root / path).read_text())
        else:
            print(f'  {module}: its interface was not read, so what it assumes is not known: {why}')
            return None
    return sorted(set(found))


def said(*argv):
    """The first line a command prints, or None where it cannot be run."""
    try:
        got = subprocess.run(argv, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return (got.stdout.splitlines() or [None])[0] if got.returncode == 0 else None


def compiler_facts(env=os.environ):
    """What checked the claims, for the result: record.compiler's account of the lane's compiler tree
    (its upstream commit, each patch with its hash, the hash of its whole diff), the hashes of Stage 3
    and of the driver, the key of the driver's sources where its path holds one (`X.driver/KEY/`; two
    builds of one source may differ in their bytes), and the target, LLVM and system it built for. `patches` is None where nothing
    says whether there were any: the runner names a directory that is not there, and no CINCH_BASE,
    the upstream commit the runner made the tree from. A tree on another commit than that is refused."""
    patches = env.get('CINCH_PATCHES')
    base = env.get('CINCH_BASE')
    c = kit_module('portbench', 'record').compiler(env['CINCH_STAGE3_TREE'], patches)
    if base and c['upstream_rev'] != base:
        sys.exit(f"the compiler's tree stands on {c['upstream_rev']}, not on the runner's CINCH_BASE {base}: "
                 'its patches are not the ones CINCH_PATCHES holds')
    if not base and not (patches and Path(patches).is_dir()):
        c['patches'] = None
    clang = env.get('CINCH_CLANG') or 'clang'
    driver = re.search(r'\.driver/([^/]+)/', env['CINCH_PROJECT'])
    try:
        system = platform.freedesktop_os_release().get('PRETTY_NAME')
    except OSError:
        system = platform.system()
    return {**c, 'stage3_sha256': hashlib.sha256((Path(env['CINCH_STAGE3']) / 'cinch').read_bytes()).hexdigest(),
            'driver_sha256': hashlib.sha256(Path(env['CINCH_PROJECT']).read_bytes()).hexdigest(),
            'driver_key': driver and driver[1],
            'target': said(clang, '-dumpmachine'), 'llvm': said(clang, '--version'), 'os': system}


def intrinsics_fixed():
    """Whether the lane's Stage 3 carries Cinch patch 0066, which checks a redeclared runtime
    intrinsic's contract (friction 81): a patch named 0066-* among CINCH_PATCHES."""
    patches = Path(os.environ.get('CINCH_PATCHES') or '/nonexistent')
    return patches.is_dir() and any(p.name.startswith('0066-') for p in patches.rglob('*.patch'))


def reader():
    """The runner's CINCH_IFACE command as arguments, to which `FILE module NAME` is added: it
    prints one module's checked interface as JSON. By default the lane's own cinch-bootstrap."""
    return shlex.split(os.environ.get('CINCH_IFACE') or '') or [
        os.environ['CINCH_STAGE3_TREE'] + '/tools/cinch-bootstrap/target/release/cinch-bootstrap', 'inspect-package']


def read_interface(cpk, module):
    """One module's interface from a package of them, (document, None) or (None, why not)."""
    got = subprocess.run([*reader(), str(cpk), 'module', module], capture_output=True, text=True, check=False)
    if got.returncode:
        return None, (got.stderr.strip().splitlines() or [''])[-1][:200]
    return json.loads(got.stdout), None


def types_only(doc):
    """What a standard-library interface contributes: its types, which say what is a capability.
    Its foreign symbols are the compiler's own, not the port's."""
    return {'exports': {'types': (doc.get('exports') or {}).get('types') or []}}


def read_interfaces(out, entry, root=Path('.')):
    """What the build of `entry` into `out` left for the effects keys: ({module: interface}, {path:
    text}, {path: blob}, whether every interface was read), over the modules of the tree the
    entry reaches, the port's own and its dependencies'. A standard-library module is there for
    its types alone, read from the build, or from the stage's base.cpk where a scheme names it.

    cinch-project leaves a module's interface at OUT/pass/modules/NAME/layer.cpk, NAME the module
    with `__` for `/`. The entry, built as `Main`, has none: it is no module's surface. A blob is
    recorded only for a file the port ships itself, since the tally looks each up in the port's
    repository; `.cinchlock`'s, where shipped, stands for the dependencies it pins."""
    root = Path(root)
    ship = json.loads((root / 'port.json').read_text()).get('ship') or []
    docs, sources, files, complete = {}, {entry: (root / entry).read_text()}, {}, True
    for d in sorted((Path(out) / 'pass' / 'modules').iterdir()):
        module = d.name.replace('__', '/')
        if module == 'Main':
            continue
        path = f'{module}.cinch'
        in_tree = (root / path).is_file()
        if in_tree:
            sources[path] = (root / path).read_text()
            own = any(path == s or path.startswith(s.rstrip('/') + '/') for s in ship)
            recorded = path if own else '.cinchlock'
            if own or recorded in ship:
                files[recorded] = blob((root / recorded).read_bytes())
        doc, why = read_interface(d / 'layer.cpk', module)
        if doc is None:
            print(f'  {module}: its interface was not read: {why}')
            complete = complete and not in_tree
        else:
            docs[module] = doc if in_tree else types_only(doc)
    schemes = [v.get('scheme') or '' for doc in docs.values() for v in (doc['exports'].get('values') or [])]
    for module in sorted({t.rpartition('.')[0] for s in schemes for t in effects_module().capabilities(s)}):
        if module and module not in docs:
            doc, _ = read_interface(Path(os.environ['CINCH_STAGE3']) / 'base.cpk', module)
            if doc is not None:
                docs[module] = types_only(doc)
    return docs, sources, files, complete


def effects_outcome(key, claim, entry, surface, out, opt, build, read, fixed):
    """One effects key evaluated over the interfaces of `entry`'s build; (outcome, reasons, {path:
    blob} of the port's files the build read), the outcome None where the entry did not build.
    `surface` is the module files the key is about, or a directory, for those the build reached
    under it."""
    code, output = build(entry, out, opt)
    if code:
        return None, output.strip().splitlines()[-TAIL:], {}
    docs, sources, files, complete = read(out, entry)
    exact = not isinstance(surface, str)
    if not exact:
        surface = [f'{m}.cinch' for m in sorted(docs) if m.startswith(surface + '/')]
        if not surface:
            return 'unanswered', [f'{entry} imports no module of its own directory'], files
    outcome, reasons = effects_module().evaluate(key, {**claim, 'surface': surface}, docs, sources, complete, fixed, exact)
    return outcome, reasons, files


def prove_effects(name, c, root, work, opt, build, read, fixed):
    """An effects claim (README, "Effects"): its key evaluated over the interfaces of the entry's
    build, and each false program the same way. A false program is an entry X.cinch whose surface
    is the modules it imports from the directory X beside it: refused when the key fails them,
    accepted when it holds, and not a proof refusal when it does not build or cannot be answered."""
    key = split(name)[1]
    stem = name.replace('/', '-').replace(':', '-')
    outcome, reasons, files = effects_outcome(key, c, c['entry'], c['surface'], work / stem, opt, build, read, fixed)
    if outcome is None:
        outcome, reasons = 'failing', ['the entry did not build', *reasons]
    lines = [f"{name}: {outcome.upper() if outcome != 'proved' else outcome} ({c['entry']})",
             *(f'  {x}' for x in reasons)]
    verdicts = {}
    false = sorted(p.relative_to(root).as_posix() for p in (root / c['false']).glob('*.cinch'))
    for f in false:
        got, why, reached = effects_outcome(key, c, f, f.removesuffix('.cinch'), work / (stem + '-false'),
                                            opt, build, read, fixed)
        files = {**files, **reached}
        verdicts[f] = verdict = {'failing': 'refused', 'proved': 'accepted'}.get(got, 'not a proof refusal')
        lines.append(f'  {f}: {verdict}: ' + (why or ['the key holds'])[0 if got else -1][:200])
    for n in (c['entry'], *c['surface'], *false):
        if (root / n).is_file():
            files[n] = blob((root / n).read_bytes())
    return {'claim': c['claim'], 'entry': c['entry'], 'surface': c['surface'], 'foreign': c.get('foreign'),
            'trusts': c.get('trusts'),
            'outcome': outcome, 'reasons': reasons, 'files': dict(sorted(files.items())), 'false': verdicts}, lines


def prove_check(name, c, root, work, opt, build, lock, sources, env=None, lemmas=lemmas_of, stdlib=None):
    """A claim with a check program: the check built, its copies compared with the modules they
    restate, each false program required to be refused. What the build took without proof is
    recorded, and where the claim's part states a trusted base (`env`, port.json's `environment`),
    each lemma no row of it names is printed as refused."""
    names, false = files_of(c, root)
    code, output = build(c['check'], work / name.replace('/', '-'), opt)
    r = {'claim': c['claim'], 'check': c['check'], 'built': code == 0, 'obligations': None,
         'files': {n: blob((root / n).read_bytes()) for n in names}, 'false': {}}
    if code:
        r['tail'] = output.strip().splitlines()[-TAIL:]
    else:
        r['assumed'] = lemmas(c['check'], work / name.replace('/', '-'), root)
    refused = environment_module().undeclared(env, split(name)[0], r.get('assumed') or [])
    if c.get('cites'):
        r['cites'] = {x: lock_pin(lock, cite_split(x)[0]) or sources.get(cite_split(x)[0]) for x in c['cites']}
    held = True
    if c.get('copies'):
        r['copies_asked'] = c['copies']
        r['copies'], held = kit_module('portkit', 'copies').check(
            c['copies'], root, stdlib or Path(os.environ['CINCH_STAGE3_TREE']) / 'packages' / 'stdlib')
        r['files'].update({s['of']: blob((root / s['of']).read_bytes()) for s in c['copies'].values()
                           if (root / s['of']).is_file()})
    lines = [f"{name}: {'proved' if code == 0 and held and not refused else 'FAILING'} ({c['check']})",
             *(f'  {x}: assumed without proof, and no row of the trusted base names it' for x in refused)]
    for path, got in r.get('copies', {}).items():
        lines += [f"  {path}: copies of {got['of']}: {'hold' if not got['faults'] else 'DIFFER'}",
                  *(f'    {x}' for x in got['faults'])]
    for f in false:
        fcode, foutput = build(f, work / (name.replace('/', '-') + '-false'), opt)
        r['false'][f] = verdict = classify(fcode, foutput)
        line = f"  {f}: {verdict}"
        if verdict == 'not a proof refusal':
            line += ': ' + (foutput.strip().splitlines() or [''])[-1][:200]
        lines.append(line)
    return r, lines


def prove(doc, root, work, opt, build=build, read=None, lock='', sources=None, fixed=False,
          lemmas=lemmas_of, stdlib=None):
    """Every claim of port.json's `proofs` checked: an effects claim (no check) from the
    interfaces of its entry's build, any other by building its check; {name: result}, printing
    a line for each claim and false program as it goes."""
    claims = {}
    for name, c in (doc.get('proofs') or {}).items():
        if 'excluded' in c:
            continue
        if split(name)[1].startswith('effects/') and 'check' not in c:
            r, lines = prove_effects(name, c, root, work, opt, build, read or read_interfaces, fixed)
        else:
            r, lines = prove_check(name, c, root, work, opt, build, lock, sources or {},
                                   doc.get('environment'), lemmas, stdlib)
        print('\n'.join(lines), flush=True)
        claims[name] = r
    return claims


def unheld(claims, env):
    """(the claims of a prove result that fail, the false programs Stage 3 did not refuse), as names: the state
    standing() would give each, on the tree the step ran in."""
    def failing(name, r):
        if 'outcome' in r:
            return r['outcome'] == 'failing'
        return (not r['built'] or any(x['faults'] for x in r.get('copies', {}).values())
                or bool(environment_module().undeclared(env, split(name)[0], r.get('assumed') or [])))
    return ([n for n, r in claims.items() if failing(n, r)],
            [f for r in claims.values() for f, got in r['false'].items() if got != 'refused'])


def run(argv):
    opt = argv[argv.index('--opt') + 1] if '--opt' in argv else '2'
    root = Path('.')
    doc = json.loads((root / 'port.json').read_text())
    lock = (root / '.cinchlock').read_text() if (root / '.cinchlock').exists() else ''
    sources = json.loads(os.environ.get('PORT_SOURCES') or '{}')
    compiler = compiler_facts()
    claims = prove(doc, root, Path(os.environ['PORT_CACHE']) / 'prove', opt, lock=lock, sources=sources,
                   fixed=intrinsics_fixed())
    result = {'date': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'port_commit': os.environ.get('PORT_COMMIT'),
              'machine': os.environ.get('PORT_MACHINE'),
              'opt': int(opt), 'compiler': compiler, 'claims': claims}
    out = Path(os.environ['PORT_OUT']) / RESULT_NAME
    out.write_text(json.dumps(result, indent=1) + '\n')
    print(f'wrote {out}')
    failing, accepted = unheld(claims, doc.get('environment'))
    print(f"{len(claims)} claims run: {len(failing)} failing{': ' + ', '.join(failing) if failing else ''}; {sum(len(r['false']) for r in claims.values())} "
          f"false programs: {len(accepted)} not refused{': ' + ', '.join(accepted) if accepted else ''}")
    return UNHELD if failing or accepted else 0


if __name__ == '__main__':
    if sys.argv[1:2] != ['run']:
        sys.exit(__doc__.split('\n\n')[1])
    sys.exit(run(sys.argv[2:]))
