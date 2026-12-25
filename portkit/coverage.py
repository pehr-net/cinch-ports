"""How much of the reference library a port has: `coverage.json` at the port's root, or
`coverage/PART.json` for one part of a repository that holds several (README, "Feature coverage").

    {"reference": "the Rust crate semver 1.0.28; python-semver 3.2.2 where it has more",
     "counted_by": "function",
     "claims": ["parser/bounds"],
     "functions": {
      "Version::parse": {"ours": ["semver/version.cinch:parse"], "tests": ["conformance/Rust crate, versions"]},
      "Version::hash":  {},
      "bump_major (python-semver)": {"left_out": "the crate has none"}}}

A row is a public function of the reference (or a feature, where `counted_by` says so): `{}` is not
written yet; `left_out` gives the reason it will not be; `ours` names what we have, each
FILE.cinch:NAME as that module exports it (a library that lives upstream, as Cinch's own does: the upstream's path,
and a name one of the port's programs uses); `partly` says what is missing of it, and then it counts
as not written. `tests` names what compares its answers with the reference or an official test set:
conformance/SECTION, a section of the committed conformance result, or `conformance` where that has
no sections, and cases/EXPORT, the route cases of one export. `claims` names the claims in port.json
that cover it, by key, in place of the file's own `claims`, which hold for every row they reach.

    python3 portkit/coverage.py PORT [--part PART] [--write]

prints the port's figures and what is not sound (for a port with a list at its root and others under coverage/, one
library's together, the figures of them all first); --write puts the block in the README between
`<!-- coverage:begin -->` and `<!-- coverage:end -->` (a part's: `coverage:begin PART`), the first time at its end."""
import json
import re

TOP = {'reference', 'counted_by', 'functions'}
ROW = {'ours', 'tests', 'claims', 'left_out', 'partly'}
COUNTED = {'function': 'functions', 'feature': 'features'}
SAFETY = ('bounds', 'traps', 'ends')
COLUMNS = ('code', 'tests', *SAFETY, 'right')
SUMMARY = ('code', 'tests', 'safe', 'right')
HEADS = {'code': 'code', 'tests': 'tests', 'bounds': 'proved in bounds', 'traps': 'proved never to trap', 'ends': 'proved to end',
         'safe': 'proved safe in all three ways', 'right': 'proved right'}
BEGINS = ('Code: we have it, for a program in Cinch; what Rust and Python can call is said elsewhere on this page. Tests: its answers were '
          'compared with the reference or an official test set. ')
THREE = ('in bounds (every read and write by index stays inside its buffer), never to trap (running out of memory or stack is '
         'not counted as one), and always to end')
ENDS = ('Proved right: that it gives the right answer is proved. '
        'A proof is of the port\'s own code: what that calls in the standard library is outside it, unless the claim says otherwise. '
        'A function with no read by index, or nothing that can trap, is ticked '
        'only where a claim covers it, and a type or a constant has nothing to prove and is not. '
        'Computed from the committed list and results, never typed in.')


def path_of(part):
    return f'coverage/{part}.json' if part else 'coverage.json'


def exported(text):
    """The names a module's export lines give."""
    lines = re.findall(r'^export\b[^\n]*(?:\n[ \t]+[^\n]*)*', re.sub(r'--.*', '', text), re.M)
    return set(re.findall(r"[A-Za-z_][\w'-]*", ' '.join(x.removeprefix('export') for x in lines)))



def used(show, upstreams):
    """{a file of an upstream: the names of it that the port's programs use}, where the port reviews a library that
    lives upstream, as Cinch's own does: upstream.json maps each program to the file it follows, and what a program
    imports from that module, or writes as ALIAS/NAME, the compiler has found there."""
    out = {}
    for u in upstreams.values():
        for ours, theirs in (u.get('modules') or {}).items():
            text = re.sub(r'--.*', '', show(ours) or '') if ours.endswith('.cinch') else ''
            for path in theirs:
                module = next((m for m in re.findall(r'^import\s+([\w/-]+)', text, re.M) if path.endswith(f'/{m}.cinch')), None)
                if not module:
                    continue
                names = out.setdefault(path, set())
                for given in re.findall(rf'^import\s+{re.escape(module)}\s*\(([^)]*)\)', text, re.M):
                    names |= set(re.findall(r"[A-Za-z_][\w'-]*", given))
                for alias in re.findall(rf'^import\s+{re.escape(module)}\s+as\s+([\w-]+)', text, re.M):
                    names |= set(re.findall(rf"(?<![\w/-]){re.escape(alias)}/([A-Za-z_][\w'-]*)", text))
    return out


def computes(text, name):
    """Whether `name` of a module's source is a function: a type, or a value that takes nothing, has nothing to prove."""
    signature = re.search(rf'^{re.escape(name)}[ \t]*:((?:.*\n)(?:[ \t]+.*\n)*)', re.sub(r'--.*', '', text) + '\n', re.M)
    return bool(signature) and '->' in signature.group(1)


def standing(doc, show, claims, states, sets, part=None, conformance=None, exports=(), library=None):
    """The figures of coverage file `doc`: total, planned, and for each column the rows done; the rows
    missing, partly written and left out; and `faults`, with which nothing is counted. `show` reads a file of
    the port, `claims` is port.json's proofs, `states` each claim's state by its key, `conformance` the committed
    result, `exports` the exports whose committed route cases passed, `library` what used() gives."""
    out = {'faults': [], 'total': 0, 'planned': 0, 'missing': [], 'partly': {}, 'left_out': {}, **{c: 0 for c in (*COLUMNS, 'safe')}}
    if not isinstance(doc, dict) or set(doc) - {'claims'} != TOP or doc['counted_by'] not in COUNTED or not isinstance(doc['functions'], dict) or not doc['functions']:
        out['faults'].append(f'is not {{reference, counted_by ({" or ".join(COUNTED)}), functions}}, with or without claims')
        return out
    out.update(reference=doc['reference'], counted_by=doc['counted_by'], total=len(doc['functions']))
    named = {k: f'{part}:{k}' if part else k for keys in sets.values() for k in keys}
    sections = (conformance or {}).get('sections') or {}
    modules = {}

    def claim_fault(k):
        if k not in named:
            return f'claim {k} says nothing of a function: name one of {", ".join(named)}'
        return None if 'claim' in claims.get(named[k], {}) else f'port.json has no claim {named[k]}'

    def test_fault(t):
        kind, _, name = t.partition('/')
        if t == 'conformance':
            return ('name the section, conformance/SECTION' if sections else None) if conformance else 'no conformance result is committed'
        if kind == 'conformance':
            if name not in sections:
                return f'the conformance result has no section {name!r}'
            return None if counted(sections[name]) else f'section {name!r} of the conformance result lacks passed and total, as whole numbers'
        if kind == 'cases':
            return None if name in exports else f'no passing route case calls {name!r}'
        return f'{t!r} is neither conformance/SECTION nor cases/EXPORT'

    def ours_fault(x):
        file, _, name = x.partition(':')
        if file not in modules:
            text = show(file)
            modules[file] = (library or {}).get(file) if text is None else exported(text)
        if modules[file] is None:
            return f'{file} does not exist'
        return None if name in modules[file] else (f'{file} exports no {name!r}' if show(file) is not None else f'no program here uses {name!r} of {file}')

    out['faults'] += [f'claims: {f}' for k in doc.get('claims', []) if (f := claim_fault(k))]
    for fn, row in doc['functions'].items():
        if not isinstance(row, dict) or set(row) - ROW or ('left_out' in row and len(row) > 1) or (set(row) - {'left_out'} and not row.get('ours')):
            out['faults'].append(f'{fn}: a row is empty, or left_out with its reason, or ours with any of tests, claims and partly')
            continue
        if 'left_out' in row:
            out['left_out'][fn] = row['left_out']
            continue
        out['planned'] += 1
        if not row:
            out['missing'].append(fn)
            continue
        files = {x.partition(':')[0] for x in row['ours']}

        def reaches(k):
            c = claims.get(named[k], {})
            return 'proved' not in c or files & set(c['proved'])
        bad = [f for x in row['ours'] if (f := ours_fault(x))] + [f for t in row.get('tests', []) if (f := test_fault(t))]
        bad += [f for k in row.get('claims', []) if (f := claim_fault(k) or (None if reaches(k) else f'claim {k} covers none of {", ".join(sorted(files))}'))]
        out['faults'] += [f'{fn}: {f}' for f in bad]
        if bad or 'partly' in row:
            out['partly'][fn] = row.get('partly', '')
            continue
        out['code'] += 1
        passed = [t for t in row.get('tests', []) if t.startswith('cases/')
                  or all_pass(sections[t.partition('/')[2]] if '/' in t else conformance)]
        out['tests'] += bool(passed)
        # A row of several functions is proved where each file that holds one is: half of it would mislead.
        holding = {f for f, _, n in (x.partition(':') for x in row['ours']) if computes(show(f) or '', n)}
        proved = {k: set(claims.get(named[k], {}).get('proved', files)) for k in row.get('claims', doc.get('claims', [])) if k in named and states.get(k) == 'proved'}
        ticked = {c for c in (*SAFETY, 'right') if holding and holding <= set().union(*(proved[k] for k in sets[c] if k in proved))}
        for c in ticked:
            out[c] += 1
        out['safe'] += ticked >= set(SAFETY)
    return out


def together(lists):
    """The figures of one library counted in several lists: their sum, and `lists` themselves."""
    kinds = {s['counted_by'] for s in lists}
    out = {k: sum(s[k] for s in lists) for k in ('total', 'planned', 'safe', *COLUMNS)}
    return {**out, 'faults': [], 'counted_by': kinds.pop() if len(kinds) == 1 else 'feature', 'reference': '; '.join(s['reference'] for s in lists),
            'missing': [x for s in lists for x in s['missing']], 'lists': lists,
            **{k: {x: v for s in lists for x, v in s[k].items()} for k in ('partly', 'left_out')}}


def counted(section):
    """Whether a section says how many of its cases passed, or that it was skipped."""
    return isinstance(section, dict) and (bool(section.get('skipped')) or all(type(section.get(k)) is int for k in ('passed', 'total')))


def all_pass(section):
    """Whether every case of a section was run and passed; one that was skipped ticks nothing."""
    return not section.get('skipped') and bool(section.get('total')) and section['passed'] == section['total']


def percent(done, total):
    """Whole percent, rounded down, so that 100% means all of them."""
    return 100 * done // total if total else 0


def cell(done, total):
    return f'{percent(done, total)}% ({done} of {total})'


def whole(s):
    """What a port's README says first where its library is counted in several lists: the figures of all of them."""
    rows = COUNTED[s['counted_by']]
    return (f'**Of the whole library, {cell(s["code"], s["planned"])} of the planned {rows} are written** and {cell(s["tests"], s["planned"])} tested, '
            f'counted in {len(s["lists"])} lists. The figures below are one list\'s alone.')


def block(s, first=None):
    """The port's own page of it: the figures, and by name what is missing, partly written or left out; after `first`, where given."""
    rows = COUNTED[s['counted_by']]
    both = s['planned'] != s['total']
    out = [first, ''] if first else []
    out += [f'Counted by {s["counted_by"]}' + (', so roughly' if s['counted_by'] == 'feature' else '') + f', against {s["reference"]}: {s["total"]} public {rows}'
           + (f', of which {s["planned"]} are planned here' if both else '') + '.', '',
           f'| | of all {rows} |' + (' of the planned ones |' if both else ''), '|---|---|' + ('---|' if both else '')]
    out += [f'| {HEADS[c].capitalize()} | {cell(s[c], s["total"])} |' + (f' {cell(s[c], s["planned"])} |' if both else '') for c in COLUMNS]
    out += ['', f'{BEGINS}The three proofs of safety are counted apart: {THREE}. All three hold of {cell(s["safe"], s["total"])}, '
            f'which is the one figure the results page gives. {ENDS}']
    if s['missing']:
        out += ['', f'**Not written yet:** {", ".join(f"`{x}`" for x in s["missing"])}.']
    if s['partly']:
        out += ['', '**Partly written, and counted as not written:**', '', *(f'- `{k}`: {v}' for k, v in s['partly'].items())]
    if s['left_out']:
        reasons = {}
        for k, v in s['left_out'].items():
            reasons.setdefault(v, []).append(f'`{k}`')
        out += ['', '**Left out on purpose:**', '', *(f'- {", ".join(v)}: {k}' for k, v in reasons.items())]
    return '\n'.join(out)


def markers(part):
    return tuple(f'<!-- coverage:{x}{" " + part if part else ""} -->' for x in ('begin', 'end'))


def put(readme, text, part=None):
    """`readme` with the block between its part's markers, or at its end where it has none."""
    begin, end = markers(part)
    new = f'{begin}\n{text}\n{end}'
    if begin in readme and end in readme:
        return readme[:readme.index(begin)] + new + readme[readme.index(end) + len(end):]
    return readme.rstrip('\n') + f'\n\n## Feature coverage{": " + part if part else ""}\n\n{new}\n'


def passed_exports(asked, show):
    """The exports whose committed route cases passed: the kit commits a result only when every case passed."""
    if not asked:
        return set()
    where = asked['cases'].rstrip('/')
    result, cases = (json.loads(show(f'{where}/{n}.json') or '{}') for n in ('result', 'cases'))
    return {c['export'] for c in cases.get('cases', [])} if result else set()


def of_port(show, sets, states, part=None):
    """standing() of the port `show` reads, or None where it commits no list."""
    from portkit import strictjson
    text = show(path_of(part))
    if text is None:
        return None
    port = strictjson.loads(show('port.json') or '{}', 'port.json')
    result = show('conformance/' + (f'{part}/' if part else '') + 'result.json')
    try:
        doc = strictjson.loads(text, path_of(part))
    except ValueError as e:
        return {'faults': [str(e)]}
    return standing(doc, show, port.get('proofs') or {}, states, sets, part, strictjson.loads(result) if result else None,
                    passed_exports(port.get('exports'), show),
                    used(show, strictjson.loads(show('upstream.json') or '{}', 'upstream.json').get('upstreams') or {}))


def main():
    import argparse
    from pathlib import Path

    here = Path(__file__).resolve().parent.parent
    from portkit import proofs
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('port', type=Path)
    ap.add_argument('--part')
    ap.add_argument('--write', action='store_true', help='writes: the block in the port\'s README')
    a = ap.parse_args()

    def show(path):
        p = a.port / path
        return p.read_text() if p.is_file() else None

    sets = json.loads((here / 'portbench' / 'proof-sets.json').read_text())
    result = show('proofs/result.json')

    def figures(part):
        states = proofs.standing(json.loads(show('port.json')).get('proofs'), json.loads(result) if result else None,
                                 lambda x: proofs.blob((a.port / x).read_bytes()) if (a.port / x).is_file() else None,
                                 sets, tuple(sets['kinds']), part)['claims']
        s = of_port(show, sets['coverage'], states, part)
        if s is None:
            raise SystemExit(f'{a.port}: not counted: no {path_of(part)}')
        if s['faults']:
            raise SystemExit('\n'.join(f'{path_of(part)}: {f}' for f in s['faults']))
        return s
    # A list at the root and others beside it are one library's; a repository of several libraries has none at the root.
    more = sorted(p.stem for p in (a.port / 'coverage').glob('*.json')) if show(path_of(None)) and not a.part else []
    s = figures(a.part)
    text = block(s, whole(together([s, *map(figures, more)])) if more else None)
    print(text)
    if a.write:
        readme = a.port / 'README.md'
        readme.write_text(put(readme.read_text(), text, a.part))


if __name__ == '__main__':
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
