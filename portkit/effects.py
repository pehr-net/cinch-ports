"""The effects proof set: what a port's built interface says about its exports' effects, its
foreign symbols and its capabilities, as the four effects keys (README, "Proofs", "Effects").

The interface is Stage 3's checked `.cpk`, read as one JSON document per module (the runner's
CINCH_IFACE command, `cinch-bootstrap inspect-package FILE module NAME` today). From it:

- effects/pure-core: no export of the claim's `surface` modules carries an effect: no `[...]`
  row and no `->{...}` arrow in its scheme. While Cinch patch 0066 is not in the lane, it also
  fails when any module of the port or its dependencies redeclares a runtime intrinsic, a
  foreign symbol `cinch.runtime.*` or `cinch.prim.*` (friction 81), or the shipped source has
  an `unsafe prim` with a `uses` clause, whose declared row is trusted.
- effects/capability-only: every export of the surface whose scheme carries an I/O effect
  takes a capability: a constraint `(name: T) =>` or `T =>` whose type T an interface marks
  `capability`. A type no interface read describes leaves the key unanswered.
- effects/foreign-listed: the foreign symbols every module relies on (`assumptions.foreign`)
  are exactly the claim's `foreign` list: an unlisted symbol fails, and so does a listed one
  no module uses, since an allowlist wider than the code admits a future call silently.
- effects/bounded-writes: unanswered. An interface does not record which `Bytes` a function
  writes into (friction 83); a port claims it the ordinary way, with a check the prover
  discharges.

Each key's outcome is ('proved' | 'failing' | 'unanswered', [reasons]), a reason naming the
export and its scheme, or the symbol, or what the interface lacks. Nothing is guessed.

Our own code, because no package reads a Cinch scheme or interface: the scheme reader below
is the one piece of parsing, a small one, and the tests hold it to Stage 3's printed forms.
The standard library only: this file runs on the machine as it is shipped, beside proofs.py.
"""
import re

KEYS = ('effects/pure-core', 'effects/capability-only', 'effects/foreign-listed', 'effects/bounded-writes')
# Effect labels that reach outside the program; an export carrying one needs a capability.
IO = {'IO', 'Fs', 'Net', 'Clock', 'Foreign', 'Env', 'Random', 'Process'}
INTRINSIC = re.compile(r'^cinch\.(runtime|prim)\.')
# A redeclared intrinsic and a trusted `unsafe prim ... uses` row, as they appear in source.
SOURCE_ESCAPES = (
    (re.compile(r'foreign\s+import\s+\w+\s+"(cinch\.(?:runtime|prim)\.[^"]*)"'),
     'redeclares the runtime intrinsic {0} under a contract the checker trusts (friction 81)'),
    (re.compile(r'\bunsafe\s+prim\b[^\n]*\buses\b'),
     'has an `unsafe prim` with a `uses` clause, whose declared row is trusted rather than checked'),
)
ROW = re.compile(r'\[([^\]]*)\]|->\s*\{([^}]*)\}')
CONSTRAINT = re.compile(r'\(\s*[\w-]+\s*:\s*([\w./-]+)[^()]*\)\s*=>|([\w./-]+)\s*=>')


def labels(scheme):
    """The effect labels a printed scheme carries, in rows `[IO, STM]` and arrows `->{Foreign
    Lib}`: each label's first word ({'IO', 'Foreign'})."""
    out = set()
    for row, arrow in ROW.findall(scheme):
        for item in (row or arrow).split(','):
            item = item.strip()
            if item and not item.startswith('..'):
                out.add(item.split()[0])
    return out


def capabilities(scheme):
    """The types a scheme's constraints name, `(p: main.Printer) =>` and `Read Config =>`."""
    return [a or b for a, b in CONSTRAINT.findall(scheme)]


def capability_types(docs):
    """{type name as schemes print it: whether it is a capability} over every interface read."""
    out = {}
    for module, doc in docs.items():
        for t in (doc.get('exports') or {}).get('types') or []:
            name = t.get('name')
            if name:
                qualified = name if '.' in name else f'{module}.{name}'
                out[qualified] = bool(t.get('capability'))
    return out


def surface_exports(docs, surface):
    """[(module, name, scheme)] of the surface modules' exported values; a surface module with
    no interface is reported by the caller."""
    return [(m, v.get('name'), v.get('scheme') or '') for m in surface if m in docs
            for v in (docs[m].get('exports') or {}).get('values') or []]


def module_of(path):
    """The module a surface file holds: `flatbuffers/view.cinch` -> `flatbuffers/view`."""
    return path.removesuffix('.cinch')


def evaluate(key, claim, docs, sources=None, closure_complete=True, intrinsics_fixed=False):
    """One effects key's outcome for a claim, over `docs` ({module: interface document}, the
    port's modules and its dependencies'), and `sources` ({path: text} of the shipped .cinch
    files, for the source escapes). `closure_complete` says whether every dependency's
    interface was read; where it was not, a key that needs them is unanswered."""
    surface = [module_of(p) for p in claim.get('surface') or []]
    missing = [m for m in surface if m not in docs]
    if key == 'effects/bounded-writes':
        return 'unanswered', ['an interface does not record which Bytes a function writes into (friction 83)']
    if missing and key != 'effects/foreign-listed':
        return 'unanswered', [f'no interface for surface module {m}' for m in missing]
    if key == 'effects/pure-core':
        bad = [f'{m}.{n}: {s}' for m, n, s in surface_exports(docs, surface) if labels(s)]
        if not intrinsics_fixed:
            bad += [f'{m} relies on {sym}, a runtime intrinsic redeclared under a trusted contract (friction 81)'
                    for m, d in docs.items() for sym in (d.get('assumptions') or {}).get('foreign') or []
                    if INTRINSIC.match(sym)]
            for path, text in sorted((sources or {}).items()):
                for pattern, why in SOURCE_ESCAPES:
                    for found in pattern.finditer(text):
                        line = text.count('\n', 0, found.start()) + 1
                        bad.append(f'{path}:{line} ' + why.format(*found.groups()))
        if bad:
            return 'failing', bad
        return ('proved', []) if closure_complete or intrinsics_fixed else (
            'unanswered', ["a dependency's interface was not read, so a redeclared intrinsic there is not ruled out"])
    if key == 'effects/capability-only':
        caps = capability_types(docs)
        bad, unknown = [], []
        for m, n, s in surface_exports(docs, surface):
            if not labels(s) & IO:
                continue
            named = capabilities(s)
            if any(caps.get(t) for t in named):
                continue
            if any(t not in caps for t in named):
                unknown += [f'{m}.{n}: no interface read describes {t}' for t in named if t not in caps]
            else:
                bad.append(f'{m}.{n}: {s} does I/O with no capability in its type')
        if bad:
            return 'failing', bad
        return ('unanswered', unknown) if unknown else ('proved', [])
    if key == 'effects/foreign-listed':
        used = {sym for d in docs.values() for sym in (d.get('assumptions') or {}).get('foreign') or []}
        listed = set(claim.get('foreign') or [])
        bad = [f'{sym}: used and not listed' for sym in sorted(used - listed)]
        bad += [f'{sym}: listed and used by no module' for sym in sorted(listed - used)]
        if bad and (used - listed or closure_complete):
            return 'failing', bad
        if not closure_complete:
            return 'unanswered', ["a dependency's interface was not read, so its foreign symbols are not known"]
        return 'proved', []
    raise ValueError(f'not an effects key: {key}')
