"""A port's environment: what its proofs rest on and what its program can touch, as port.json's
`environment` states them (README, "Proofs", "Environment").

Two sets, peers, each complete or not by itself and scored apart:

- trusted-base: every assumption under the proofs. The rows every port shares, the checker, the
  compilers, the runtime, are written once in portbench/trusted-base.json and answered by name;
  a port's own rows sit beside them, and name each lemma the port states without proof and each
  prim it relies on whose body nothing proves.
- isolation: every route by which the program can touch the world or the world its input, from
  portbench/isolation.json, each answered as excluded by a claim, used, or open.

A row nothing backs says so: `"tested": "nothing"`, or an `open` route. It counts as answered, and
is counted.

`assumed` finds the lemmas a source file states without proof, and `declared` those a checked
interface records: `axiom NAME:` is Cinch's shorthand for `Proof.todo`, and the tactic `todo` is the
same hole, so all three are looked for. An entry program leaves no interface, so its source is read.

The standard library only: this file runs on the machine as it is shipped, beside proofs.py.
"""
import re

SETS = ('trusted-base', 'isolation')
TITLES = {'trusted-base': 'Trusted base', 'isolation': 'Isolation'}
NOTHING = 'nothing'
EVERY = 'every claim'
ROW_NAME = re.compile(r'[a-z0-9][a-z0-9-]*')
# PATH:NAME, a lemma as a row names it: the module's file, then the definition holding the hole.
LEMMA = re.compile(r'[\w./-]+\.cinch:\S+')
# What holds no code: a triple-quoted string, a string, a character, a comment to the line's end. A
# block comment is left in, so a hole written in one is reported rather than one missed.
SKIP = re.compile(r'"""[\s\S]*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])\'|--[^\n]*')
TOP = re.compile(r'^(?:(?:theorem|lemma|prop)\s+)?([A-Za-z][\w-]*[?!]?)', re.M)
# The three spellings, read as the compiler reads them, by token and not by line. `proof/todo` is the
# reference's name for `Proof.todo`; any other PATH/todo is a module.
HOLE = re.compile(r'(?<![\w/-])axiom\s+([\w-]+[?!]?)\s*:|(?<![\w/-])(?:proof/)?todo(?![\w/-])')
# A prim whose body nothing proves, as an interface gives it, `prim:MODULE.NAME#HASH`, or as `declared`
# writes it, `prim:NAME`, after the module's file. The hash is of the body's text and differs between
# compilers and architectures, so no row holds it.
PRIM = re.compile(r'(?P<module>.+)\.cinch:prim:(?:(?P=module)\.)?(?P<name>[^.:#\s]+)(?:#\d+)?')
PRIM_AT = re.compile(r'^prim\s+([A-Za-z][\w-]*[?!]?)\s*:', re.M)
# The shared row that answers for the standard library's prims, and its modules that declare one, read
# at trusted-base.json's `read_at`. A module not listed here is a port's, whose rows name its prims.
FOREIGN = 'foreign-code'
LIBRARY = frozenset('''
    crypto/chacha20-poly1305 crypto/ml-dsa crypto/ml-kem crypto/p384 data/ad data/bytes data/char data/machine
    data/string data/wide effect/stm net/tls/fast prim/atomic prim/machine prim/simd-ext prim/sys/bsd
    prim/sys/darwin prim/sys/io/darwin prim/sys/io/linux prim/sys/io/posix prim/sys/linux prim/sys/posix
    prim/sys/windows prim/wide store/lsm/bloom text/crc64 text/json text/lex text/sha3'''.split())
# The route a claim excludes only while it trusts no source the types do not cover (its `trusts`).
RAW = 'raw-memory'


def split(name):
    """(part or None, set) of an `environment` key: `deflate:isolation`, or `isolation` alone."""
    part, _, which = name.rpartition(':')
    return part or None, which


def assumed(path, text):
    """[PATH:NAME] of each lemma the source `text` states without proof, in order."""
    code = SKIP.sub(lambda m: '\n' * m[0].count('\n') + ('' if m[0][:2] == '--' else ' "" '), text)
    tops = [(m.start(), m[1]) for m in TOP.finditer(code)]
    names = [m[1] or next((n for at, n in reversed(tops) if at <= m.start()), '') for m in HOLE.finditer(code)]
    return list(dict.fromkeys(f'{path}:{n}' for n in names))


def declared(module, doc):
    """[PATH:NAME] of what one module's checked interface records as assumed: a `proof-todo
    MODULE.NAME: PROPOSITION` entry's definition, and any other entry by what stands before its
    colon, so a kind of assumption this does not know is still one a row must name. A prim is
    PATH:prim:NAME, once however many bodies it has."""
    out = []
    for entry in (doc.get('assumptions') or {}).get('declared') or []:
        name = entry.removeprefix('proof-todo ').split(': ', 1)[0].removeprefix(f'{module}.')
        entry = f'{module}.cinch:{name}'
        prim = PRIM.fullmatch(entry)
        out.append(f"{module}.cinch:prim:{prim['name']}" if prim else entry)
    return list(dict.fromkeys(out))


def _line(v):
    return isinstance(v, str) and bool(v.strip())


def _says_nothing(v):
    """A line that opens with "nothing" and goes on: the answer is the bare word, its reason a note."""
    return v != NOTHING and v.strip().lower().startswith(NOTHING)


def _tested(where, row):
    if not _line(row.get('tested')):
        return [f'{where}: tested says what tests it today, or "nothing"']
    out = []
    if _says_nothing(row['tested']):
        out.append(f'{where}: tested is exactly "nothing", and the rest goes in `note`')
    if row['tested'] == NOTHING and not _line(row.get('note')):
        out.append(f'{where}: a row nothing tests says why in `note`')
    return out


def template_faults(shared, routes, sets):
    """What is wrong with the two shared files, as sentences."""
    known = {k for kind in sets['kinds'].values() for k in kind}
    out = []
    if not re.fullmatch(r'[0-9a-f]{40}', str(shared.get('read_at'))):
        out.append('trusted-base.json: read_at is the full upstream commit its rows were read at')
    for name, row in shared['rows'].items():
        where = f'trusted-base.json: {name}'
        if (not ROW_NAME.fullmatch(name) or set(row) - {'assumed', 'relied_on_when', 'tested', 'note'}
                or not _line(row.get('assumed')) or not _line(row.get('relied_on_when'))):
            out.append(f'{where}: a row is {{assumed, relied_on_when, tested, note}} under a lower-case name')
        out += _tested(where, row)
    for name, r in routes['routes'].items():
        where = f'isolation.json: {name}'
        if (not ROW_NAME.fullmatch(name) or set(r) != {'way', 'line', 'excluded_by'} or not _line(r.get('line'))
                or r.get('way') not in ('outward', 'inward') or not isinstance(r.get('excluded_by'), list)):
            out.append(f'{where}: a route is {{way: outward or inward, line, excluded_by}} under a lower-case name')
        else:
            out += [f'{where}: {k} is not a key of proof-sets.json' for k in r['excluded_by'] if k not in known]
    out += [f'isolation.json: beneath: {k} is a line under a key of proof-sets.json'
            for k, line in routes.get('beneath', {}).items() if k not in known or not _line(line)]
    return out


def _beneath(row, routes):
    """Whether what a route's answer does not show is said for all such routes at once: every key
    that excludes it has a line in isolation.json's `beneath`."""
    by = row.get('excluded_by')
    return bool(isinstance(by, list) and by and all(k in routes.get('beneath', {}) for k in by))


def _claims(proofs, part):
    """{key: claim} of the part's claims that are not exclusions."""
    return {split(n)[1]: c for n, c in (proofs or {}).items() if split(n)[0] == part and 'excluded' not in c}


def _trusted_faults(where, rows, claims, shared):
    out = []
    for name, row in rows.items():
        at = f'{where}[{name!r}]'
        if not isinstance(row, dict) or not ROW_NAME.fullmatch(name):
            out.append(f'{at}: a row is an object under a lower-case name')
            continue
        if name in shared['rows']:
            if set(row) not in ({'relied_on_by'}, {'not_relied_on'}):
                out.append(f'{at}: a shared row is answered by relied_on_by or not_relied_on alone; '
                           'its text is in portbench/trusted-base.json')
                continue
            if 'not_relied_on' in row and shared['rows'][name]['relied_on_when'] == EVERY:
                out.append(f'{at}: every claim relies on it, so a port cannot leave it out')
        else:
            if set(row) - {'assumed', 'relied_on_by', 'tested', 'note', 'lemmas', 'prims'} or not _line(row.get('assumed')):
                out.append(f"{at}: the port's own row is {{assumed, relied_on_by, tested}}, with note, lemmas and prims")
            out += _tested(at, row)
            for k in ('lemmas', 'prims'):
                names = row.get(k, [])
                if not isinstance(names, list) or not all(isinstance(x, str) and LEMMA.fullmatch(x) for x in names):
                    out.append(f'{at}: {k} is a list of FILE.cinch:NAME')
                elif k == 'prims':
                    out += [f"{at}: {x} is the standard library's, which the row {FOREIGN} answers for"
                            for x in names if x.split('.cinch:')[0] in LIBRARY]
        if 'not_relied_on' in row:
            if not _line(row['not_relied_on']):
                out.append(f'{at}: not_relied_on says why')
            continue
        by = row.get('relied_on_by')
        if by != EVERY and not (isinstance(by, list) and by):
            out.append(f'{at}: relied_on_by is "{EVERY}" or a list of claim keys')
        elif by != EVERY:
            out += [f'{at}: {k} is no claim of this port' for k in by if k not in claims]
    return out


def _isolation_faults(where, rows, claims, routes):
    out = []
    for name, row in rows.items():
        at = f'{where}[{name!r}]'
        if name not in routes['routes']:
            out.append(f'{at}: not a route of portbench/isolation.json')
            continue
        answers = isinstance(row, dict) and set(row) & {'excluded_by', 'used', 'open'}
        if not answers or len(answers) != 1 or set(row) - answers - {'not_shown'}:
            out.append(f'{at}: a route is answered by one of excluded_by, used or open, with not_shown')
            continue
        if not ('not_shown' not in row and _beneath(row, routes)) and (
                not _line(row.get('not_shown')) or _says_nothing(row['not_shown'])):
            out.append(f'{at}: not_shown says what the answer does not show, or exactly "nothing"')
        for k in ('used', 'open'):
            if k in row and not _line(row[k]):
                out.append(f'{at}: {k} is a line')
        if 'excluded_by' in row:
            by = row['excluded_by']
            if not (isinstance(by, list) and by):
                out.append(f'{at}: excluded_by is a list of the claim keys whose check excludes it')
                continue
            for k in by:
                if k not in routes['routes'][name]['excluded_by']:
                    out.append(f'{at}: {k} cannot exclude this route (portbench/isolation.json)')
                elif k not in claims:
                    out.append(f'{at}: {k} is no claim of this port')
                elif name == RAW and claims[k].get('trusts'):
                    out.append(f'{at}: {k} trusts {", ".join(claims[k]["trusts"])}, so the route is used: say what for')
    return out


def faults(env, proofs, shared, routes):
    """What is wrong with the form of port.json's `environment`, as sentences. A row or a route
    left out is no fault of form: it makes its set incomplete, which `standing` says."""
    if not isinstance(env, dict):
        return ['environment must be an object keyed by trusted-base and isolation, PART: before each for a part']
    out = []
    for name, rows in env.items():
        part, which = split(name)
        where = f'environment[{name!r}]'
        if which not in SETS or not isinstance(rows, dict):
            out.append(f'{where}: a set is an object named {" or ".join(SETS)}, with PART: before it for a part')
            continue
        claims = _claims(proofs, part)
        out += (_trusted_faults(where, rows, claims, shared) if which == 'trusted-base'
                else _isolation_faults(where, rows, claims, routes))
    return out


def _rows(env, part):
    return (env or {}).get(f'{part}:trusted-base' if part else 'trusted-base')


def named(env, part, kind='lemmas'):
    """The lemmas (or `prims`) the part's trusted-base rows name, or None where it states no trusted base."""
    rows = _rows(env, part)
    return None if rows is None else {x for r in rows.values() for x in r.get(kind, [])}


def undeclared(env, part, assumed):
    """Those of `assumed`, as `declared` or an interface names them, that no row of the part answers
    for; none where it states no trusted base. A lemma is named in a row's `lemmas`, a port's prim in
    its `prims`, and the standard library's prims by the shared row foreign-code, relied on."""
    lemmas, prims = named(env, part), named(env, part, 'prims')
    if lemmas is None:
        return []
    library = 'relied_on_by' in _rows(env, part).get(FOREIGN, {})
    out = []
    for x in assumed:
        prim = PRIM.fullmatch(x)
        if prim is None:
            known = x in lemmas
        else:
            x = f"{prim['module']}.cinch:prim:{prim['name']}"
            known = library if prim['module'] in LIBRARY else f"{prim['module']}.cinch:{prim['name']}" in prims
        if not known:
            out.append(x)
    return list(dict.fromkeys(out))


def files_of(claim):
    """The source files a claim names, its false programs aside."""
    return sorted({*claim.get('proved', []), *claim.get('surface', []),
                   *(claim[k] for k in ('check', 'entry') if k in claim)})


def lemma_faults(env, proofs, text_at):
    """The unproved lemmas in the files each part's claims name that no row of its trusted base
    names, and the lemmas and prims a row names that are not there; `text_at(path)` a file's text or
    None. Which prims are unproved only a build says, so an unnamed one is found by the prove step."""
    out = []
    for name in env:
        part, which = split(name)
        if which != 'trusted-base':
            continue
        files = sorted({f for c in _claims(proofs, part).values() for f in files_of(c)})
        there = [x for f in files if (t := text_at(f)) is not None for x in assumed(f, t)]
        out += [f'environment[{name!r}]: {x} is stated without proof, and no row names it'
                for x in undeclared(env, part, there)]
        out += [f'environment[{name!r}]: {x} is named by a row, and {x.split(":")[0]} states no such lemma without proof'
                for x in sorted(named(env, part)) if x.split(':')[0] in files and x not in there]
        for x in sorted(named(env, part, 'prims')):
            path, _, prim = x.partition(':')
            if path in files and (t := text_at(path)) is not None and prim not in PRIM_AT.findall(SKIP.sub(' ', t)):
                out.append(f'environment[{name!r}]: {x} is named by a row, and {path} declares no such prim')
    return out


def standing(env, proofs, part, states, recorded, shared, routes, text_at):
    """The part's two sets as the tally shows them, or None where it states neither. `states` is
    each claim's state now ({key: state}), `recorded` whether the prove result lists what each
    claim's build assumed. {set: {stated, missing, problems, complete, ...its figures}, answered,
    closed}: answered when both sets are complete, closed when besides that something tests every
    row a claim relies on and no route is open."""
    prefix = f'{part}:' if part else ''
    have = {w: (env or {}).get(prefix + w) for w in SETS}
    if have['trusted-base'] is None and have['isolation'] is None:
        return None
    out = {}
    rows = have['trusted-base']
    if rows is not None:
        full = {n: {**shared['rows'].get(n, {}), **r} for n, r in rows.items()}
        relied = [r for r in full.values() if 'not_relied_on' not in r]
        missing = [n for n in shared['rows'] if n not in rows]
        problems = lemma_faults({prefix + 'trusted-base': rows}, proofs, text_at)
        if not recorded:
            problems.append("the committed prove result does not record what each claim's build assumed")
        out['trusted-base'] = {
            'stated': len(relied), 'tested': sum(r['tested'] != NOTHING for r in relied),
            'nothing': sum(r['tested'] == NOTHING for r in relied), 'not_relied_on': len(full) - len(relied),
            'untested': [n for n, r in full.items() if 'not_relied_on' not in r and r['tested'] == NOTHING],
            'missing': missing, 'problems': problems, 'complete': not missing and not problems}
    rows = have['isolation']
    if rows is not None:
        missing = [n for n in routes['routes'] if n not in rows]
        excluded = {n: r['excluded_by'] for n, r in rows.items() if 'excluded_by' in r}
        failed = {n: [k for k in by if states.get(k) != 'proved'] for n, by in excluded.items()}
        problems = [f'{n}: rests on {k}, which is {states.get(k, "no claim")}' for n, ks in failed.items() for k in ks]
        out['isolation'] = {
            'stated': len(rows), 'excluded': sum(not ks for ks in failed.values()),
            'used': sum('used' in r for r in rows.values()), 'open': sum('open' in r for r in rows.values()),
            'open_routes': [n for n, r in rows.items() if 'open' in r],
            'missing': missing, 'problems': problems, 'complete': not missing and not problems}
    answered = all(out.get(w, {}).get('complete') for w in SETS)
    return {**out, 'answered': answered,
            'closed': answered and not out['trusted-base']['nothing'] and not out['isolation']['open']}


def _n(count, one, many):
    return f'{count} {one if count == 1 else many}'


def sentences(name, s):
    """An entry's lines in the tally: one per set, then whether the environment is answered and whether it is closed."""
    def ends(x):
        return ''.join([f"; not answered: {', '.join(x['missing'])}" if x['missing'] else '',
                        *(f'; {p}' for p in x['problems'])])
    out = []
    t, i = s.get('trusted-base'), s.get('isolation')
    if t:
        nothing = f" ({', '.join(t['untested'])})" if t['untested'] else ''
        out.append(f"{name}, Trusted base: {_n(t['stated'], 'row', 'rows')} stated, {t['tested']} tested, {t['nothing']} with nothing "
                   f"testing them{nothing}, {t['not_relied_on']} not relied on{ends(t)}")
    if i:
        routes = f" ({', '.join(i['open_routes'])})" if i['open_routes'] else ''
        out.append(f"{name}, Isolation: {_n(i['excluded'], 'route', 'routes')} excluded by a check, {i['used']} used, {i['open']} that "
                   f"cannot be excluded today{routes}{ends(i)}")
    lacking = [TITLES[w] for w in SETS if not s.get(w, {}).get('complete')]
    if not s['answered']:
        out.append(f"{name}, environment: not answered ({' and '.join(lacking)} not complete), so not closed")
    else:
        figures = (f"{t['tested']} of {t['stated']} rows tested, {i['excluded']} of {i['stated']} routes excluded"
                   + (f", {i['used']} used" if i['used'] else ''))
        out.append(f"{name}, environment: answered, {'and closed' if s['closed'] else 'not closed'}: {figures}")
    return out


def page(env, shared, routes):
    """The stated environment as Markdown, a table per set, each answer beside what it does not show."""
    out = []

    def table(title, head, rows, above=''):
        cells = [[str(c).replace('|', '\\|') for c in r] for r in (head, ['---'] * len(head), *rows)]
        out.append(f'## {title}\n\n{above}' + '\n'.join('| ' + ' | '.join(r) + ' |' for r in cells) + '\n')
    for name, rows in env.items():
        part, which = split(name)
        title = f'{part}: {TITLES[which]}' if part else TITLES[which]
        if which == 'trusted-base':
            full = [(n, {**shared['rows'].get(n, {}), **r}) for n, r in rows.items()]
            table(title, ['Row', 'What is assumed', 'Which claims rely on it', 'What tests it today'], [
                [n, r['assumed'],
                 f"none: {r['not_relied_on']}" if 'not_relied_on' in r else
                 EVERY if r['relied_on_by'] == EVERY else ', '.join(r['relied_on_by']),
                 r['tested'] + (f": {r['note']}" if r.get('note') else '')] for n, r in full])
            left = [n for n in shared['rows'] if n not in rows]
        else:
            keys = dict.fromkeys(k for r in rows.values() if _beneath(r, routes) for k in r['excluded_by'])
            above = ''.join(f"Not shown by {k}, for any route it excludes: {routes['beneath'][k]}.\n\n" for k in keys)
            table(title, ['Route', 'Way', 'Answer', 'What the answer does not show'], [
                [routes['routes'][n]['line'], routes['routes'][n]['way'],
                 f"excluded by {', '.join(r['excluded_by'])}" if 'excluded_by' in r else
                 f"used: {r['used']}" if 'used' in r else f"cannot be excluded today: {r['open']}",
                 r.get('not_shown', 'as said above')] for n, r in rows.items()], above)
            left = [n for n in routes['routes'] if n not in rows]
        if left:
            out.append(f"Not answered: {', '.join(left)}.\n")
    return '\n'.join(out)


if __name__ == '__main__':
    import sys
    from pathlib import Path

    from portkit import port
    if len(sys.argv) != 2:
        sys.exit('usage: python3 -m portkit.environment PORT_CHECKOUT, its stated environment as Markdown')
    doc = port.Port(Path(sys.argv[1])).doc
    if 'environment' not in doc:
        sys.exit(f'{sys.argv[1]}: port.json states no environment (README, "Environment")')
    print(page(doc['environment'], port.strictjson.load(port.TRUSTED_BASE), port.strictjson.load(port.ISOLATION)))
