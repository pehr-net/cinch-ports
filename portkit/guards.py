"""Does the compiler ask for every proof a program needs? One guard at a time is removed from a
proved file, and both compilers must refuse what is left (README, "Proofs").

    python3 -I .portkit/guards.py list FILE.cinch...            # the edits, nothing built
    python3 -I .portkit/guards.py run --claim NAME [--limit N] [--match REGEX]  # in the port's tree, on the runner's machine

A proved claim is only as good as the list of proofs the compiler asked for: a proof it never
asked for is missing in silence. The two compilers work that list out with code of their own, the
Rust seed (CINCH) and Stage 3, so `run` puts the same programs to both:

- the claim's own check program, unedited, which both should build;
- its hand-written false programs;
- each proved file with one guard removed.

A guard is a comparison the checker can rely on: a conjunct of an `if` or of a case alternative's
guard, a disjunct (relied on in the `else`), a precondition before `=>`, a conjunct of a refinement
`{ x: T | p }`. The condition of an `if` or of a case guard may have any form, a name or a call that
returns Bool included. A precondition or a refinement is removed when it holds a comparison, an
operator (`i < n`) or a call (`lt-i64 i n`); one of any other form (a class constraint) is counted as
not seen, and the result lists it. Not every guard is needed by a proof (`if n == 0 then` may only be
a shortcut), so an edit both accept is a question for a reader, never a pass and never by itself a fault.

What a pair of answers means (`verdict`):

    caught          both refuse it, with a proof refusal
    stage3-gap      the seed refuses it and Stage 3 builds it: Stage 3 did not ask
    seed-gap        the reverse
    both-accept     read it: the guard was not needed, or neither compiler asked
    seed-cannot-say the seed does not build the unedited program, so its answer means nothing
    unclear         a build failed for some other reason than a proof refusal

Limit: the two share a design and authors, so agreement is evidence and not proof.

Upstream's `cinch mutate --verify` swaps operators and branches inside one compiler. It removes no
guard and compares no second compiler, so the edits here are ours; they are made in the source
text, since that is the only form both compilers read. The standard library only, as proofs.py.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOKEN = re.compile(r"""
    (?P<space>\s+)
  | (?P<comment>--[^\n]*)
  | (?P<string>"(?:\\.|[^"\\])*")
  | (?P<char>'(?:\\.[^']*|[^'\\])')
  | (?P<word>[A-Za-z_#][A-Za-z0-9_'?!]*(?:[-/.][A-Za-z0-9_'?!]+)*)
  | (?P<number>[0-9][0-9_.a-zA-Z]*)
  | (?P<op>[!$%&*+./<=>?@\\^|~:-]+)
  | (?P<punct>.)
""", re.VERBOSE | re.DOTALL)
COMPARE = {'<', '<=', '>', '>=', '==', '/='}
# A comparison written as a call, `lt-i64 a b`, by itself or under the module's name.
COMPARE_CALL = re.compile(r'(?:[a-z0-9-]+/)*(?:lt|le|gt|ge|eq|ne)-(?:[iuf](?:8|16|32|64|128)|usize|isize|nat|int|char)')
OPEN, CLOSE = {'(', '[', '{'}, {')', ']', '}'}


def tokens(text):
    """[(text, start, end)] of the source, comments and space left out. A block comment `{- -}`
    nests."""
    out, i = [], 0
    while i < len(text):
        if text.startswith('{-', i):
            depth, i = 1, i + 2
            while depth and i < len(text):
                step = 1 if text.startswith('{-', i) else -1 if text.startswith('-}', i) else 0
                depth, i = depth + step, i + (2 if step else 1)
            continue
        m = TOKEN.match(text, i)
        if m.lastgroup not in ('space', 'comment'):
            out.append((m[0], m.start(), m.end()))
        i = m.end()
    return out


def upto(toks, i, stops):
    """The index of the first token from `i` in `stops` at this depth, or None where the group
    around it closes or the source ends first. A nested `if` keeps its own `then`."""
    depth = nested = 0
    for j in range(i, len(toks)):
        t = toks[j][0]
        if depth == 0 and nested == 0 and t in stops:
            return j
        if t in OPEN:
            depth += 1
        elif t in CLOSE:
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and t == 'if':
            nested += 1
        elif depth == 0 and t == 'then' and nested:
            nested -= 1
    return None


def split(toks, i, j, sep):
    """toks[i:j] cut at `sep` at this depth, as (start, end) token ranges."""
    parts, depth, start = [], 0, i
    for k in range(i, j):
        t = toks[k][0]
        depth += (t in OPEN) - (t in CLOSE)
        if depth == 0 and t == sep:
            parts.append((start, k))
            start = k + 1
    return [*parts, (start, j)]


def compares(toks, a, b):
    return any(t[0] in COMPARE or COMPARE_CALL.fullmatch(t[0]) for t in toks[a:b])


def edits(text):
    """Every guard removal in `text`: [{line, kind, guard, at: [start, end], put}], where the edit
    replaces text[start:end] by `put`."""
    return scan(text)[0]


def unseen(text):
    """[(line, condition)] of what `edits` leaves alone: a precondition or a refinement with no
    comparison it knows (a class constraint, a named predicate), and a case guard that binds a name.
    A result says how many, since a proof may rely on one."""
    return scan(text)[1]


def scan(text):  # noqa: C901 -- one pass over the tokens, a case per form of guard
    """(edits, unseen) of `text`."""
    toks, out, missed = tokens(text), [], []

    def miss(a, b):
        if a < b:
            missed.append((text.count('\n', 0, toks[a][1]) + 1, ' '.join(text[toks[a][1]:toks[b - 1][2]].split())))
        return False

    def seen(a, b):
        return compares(toks, a, b) or miss(a, b)

    def boolean(a, b):
        """Whether toks[a:b] is an expression of type Bool; `pat <- e` binds a name instead."""
        return a < b and (all(t[0] != '<-' for t in toks[a:b]) or miss(a, b))

    def add(kind, a, b, put, whole=None):
        start, end = whole or (toks[a][1], toks[b - 1][2])
        out.append({'line': text.count('\n', 0, toks[a][1]) + 1, 'kind': kind,
                    'guard': ' '.join(text[toks[a][1]:toks[b - 1][2]].split()), 'at': [start, end], 'put': put})

    def condition(kind, a, b):
        ors = split(toks, a, b, '||')
        if len(ors) > 1:
            for x, y in ors:
                if boolean(x, y):
                    add(f'{kind} disjunct', x, y, 'False')
            return
        ands = split(toks, a, b, '&&')
        for x, y in ands:
            if boolean(x, y):
                add(f'{kind} conjunct' if len(ands) > 1 else kind, x, y, 'True')
        if len(ands) == 1 and kind == 'if' and boolean(a, b):
            add('if, else side', a, b, 'False')

    def before(k):
        """The index of the bracket that opens the group closed at `k`."""
        depth = 0
        for j in range(k, -1, -1):
            depth += (toks[j][0] in CLOSE) - (toks[j][0] in OPEN)
            if depth == 0:
                return j
        return None

    braces = []
    for k, (t, _, _) in enumerate(toks):
        if t == '{':
            braces.append(k)
        elif t == '}' and braces:
            o = braces.pop()
            bar = upto(toks, o + 1, {'|'})
            # `{ x: T | p }` and not a record, a record update or a block.
            if o + 2 < k and toks[o + 2][0] == ':' and bar and bar < k:
                parts = split(toks, bar + 1, k, '&&')
                for n, (x, y) in enumerate(parts):
                    if not seen(x, y):
                        continue
                    if len(parts) == 1:
                        add('refinement', x, y, text[toks[o + 3][1]:toks[bar - 1][2]], (toks[o][1], toks[k][2]))
                    else:
                        add('refinement conjunct', x, y, '', drop(toks, parts, n))
        elif t == 'if':
            end = upto(toks, k + 1, {'then'})
            if end:
                condition('if', k + 1, end)
        elif t == '|' and not braces and toks[k + 2:k + 3] and toks[k + 2][0] != ':':   # not `| Ctor: T -> U`
            end = upto(toks, k + 1, {'->', '=', '|'})
            if end and toks[end][0] == '->':
                condition('case guard', k + 1, end)
        elif t == '=>' and k and toks[k - 1][0] == ')':
            o = before(k - 1)
            parts = split(toks, o + 1, k - 1, ',')
            for n, (x, y) in enumerate(parts):
                if not seen(x, y):
                    continue
                add('precondition', x, y, '', (toks[o][1], toks[k][2]) if len(parts) == 1 else drop(toks, parts, n))
    return sorted(out, key=lambda e: (e['at'], e['put'])), sorted(missed)


def drop(toks, parts, n):
    """The span that removes part `n` with one separator beside it."""
    x, y = parts[n]
    return (toks[x][1], toks[parts[n + 1][0]][1]) if n + 1 < len(parts) else (toks[parts[n - 1][1] - 1][2], toks[y - 1][2])


def edited(text, e):
    start, end = e['at']
    return text[:start] + e['put'] + text[end:]


# What the seed prints when it refuses a proof, as opposed to any other failed check (Stage 3's
# are proofs.REFUSALS). Matched on its messages in seed/src; anything else is `unclear`.
SEED_REFUSALS = re.compile(
    r'needs `Dec` evidence or a branch fact|\bobligation disproved:|of this call is false: its arguments'
    r'|cannot prove `FixedArray` index bounds|is not proved terminating|termination proof failed for|must terminate:'
    r'|tactic (plan )?`[^`]+` (could not prove|disproved)\b|obligation status: (unsupported|timeout)')


def seed_answer(code, output):
    if code == 0:
        return 'accepted'
    return 'refused' if SEED_REFUSALS.search(output) else 'not a proof refusal'


def verdict(seed_builds, seed, stage3):
    """One program's reading, from whether the seed builds the unedited program and each
    compiler's answer."""
    if stage3 == 'not a proof refusal':
        return 'unclear'
    if not seed_builds:
        return 'seed-cannot-say'
    if seed == 'not a proof refusal':
        return 'unclear'
    return {('refused', 'refused'): 'caught', ('refused', 'accepted'): 'stage3-gap',
            ('accepted', 'refused'): 'seed-gap', ('accepted', 'accepted'): 'both-accept'}[seed, stage3]


def proofs_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location('portkit_proofs', Path(__file__).with_name('proofs.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ask(entry, out, limit, seed_too=True):
    """Both compilers on `entry` in the current directory: {seed: (answer, first line), stage3: ...}.
    A build stopped by `limit` seconds is no proof refusal. Without `seed_too` the seed is not
    run: it does not build the unedited program, so its answer to an edit says nothing."""
    proofs = proofs_module()

    def said(name, argv, env, read):
        try:
            got = subprocess.run(argv, capture_output=True, text=True, env=env, check=False, timeout=limit)  # noqa: S603 -- the runner names both compilers
            code, text = got.returncode, got.stdout + got.stderr
        except subprocess.TimeoutExpired:
            code, text = 124, f'stopped after {limit} s'
        lines = [x for x in text.splitlines() if x.strip()]
        hit = next((x for x in lines if read(1, x) == 'refused'), lines[-1] if lines else '')
        return {'compiler': name, 'answer': read(code, text), 'exit': code, 'said': '' if code == 0 else hit[:300]}
    # The seed looks for a module beside its entry, Stage 3 under --root: the seed gets a copy at the root.
    seed = {'compiler': 'seed', 'answer': 'not asked', 'exit': None, 'said': ''}
    if seed_too:
        beside = Path(f'guards-{Path(entry).name}')
        beside.write_bytes(Path(entry).read_bytes())
        try:
            seed = said('seed', [os.environ['CINCH'], 'check', beside.name], dict(os.environ), seed_answer)
        finally:
            beside.unlink()
    return {'seed': seed,
            'stage3': said('stage3', [os.environ['CINCH_PROJECT'], '--stage', os.environ['CINCH_STAGE3'], '--root', '.',
                                      '--out', str(out), '--opt', '0', entry],
                           dict(os.environ, CINCH_SHARED_CACHE=os.environ['CINCH_STAGE3_CACHE']), proofs.classify)}


def run(name, limit, wait, match=None):
    root = Path.cwd()
    claim = json.loads((root / 'port.json').read_text())['proofs'][name]
    if 'check' not in claim:
        sys.exit(f'{name}: only a claim with a check program has guards to remove')
    out = Path(os.environ['PORT_CACHE']) / 'guards'
    result = {'claim': name, 'check': claim['check'], 'match': match, 'files': {}, 'unseen': [], 'programs': []}
    original = ask(claim['check'], out, wait)
    result['original'] = original
    if original['stage3']['answer'] != 'accepted':
        sys.exit(f"{claim['check']}: Stage 3 does not build the unedited program: {original['stage3']['said']}")
    seed_builds = original['seed']['answer'] == 'accepted'
    print(f"{claim['check']}: Stage 3 builds it; the seed {'builds it' if seed_builds else 'does not: ' + original['seed']['said']}")

    def note(row, answers):
        row |= {'seed': answers['seed'], 'stage3': answers['stage3'],
                'verdict': verdict(row.pop('seed_builds'), answers['seed']['answer'], answers['stage3']['answer'])}
        result['programs'].append(row)
        print(f"{row['verdict']:16} stage3 {row['stage3']['answer']:8} {row['file']}:{row.get('line', '')} {row.get('kind', 'false program')} {row.get('guard', '')}", flush=True)

    for f in sorted(p.relative_to(root).as_posix() for p in (root / claim['false']).glob('*.cinch')):
        # A hand-written false program has no unedited twin, so the seed's refusal stands by itself.
        note({'file': f, 'seed_builds': True}, ask(f, out, wait))
    left = limit
    for path in claim['proved']:
        file = root / path
        data = file.read_bytes()
        result['files'][path] = hashlib.sha256(data).hexdigest()
        text = data.decode()
        found, missed = scan(text)
        found = [e for e in found if re.search(match or '', e['guard'])]
        result['unseen'] += [{'file': path, 'line': n, 'condition': c} for n, c in missed]
        try:
            for e in found[:left]:
                file.write_text(edited(text, e))
                note({'file': path, **e, 'seed_builds': seed_builds}, ask(claim['check'], out, wait, seed_too=seed_builds))
        finally:
            file.write_bytes(data)
        if left is not None:
            result.setdefault('not_tried', {})[path] = max(0, len(found) - left)
            left = max(0, left - len(found))
    shutil.rmtree(out, ignore_errors=True)
    counts = {}
    for row in result['programs']:
        counts[row['verdict']] = counts.get(row['verdict'], 0) + 1
    result['counts'] = counts
    alone = [row['stage3']['answer'] for row in result['programs'] if row['verdict'] == 'seed-cannot-say']
    result['stage3_alone'] = {a: alone.count(a) for a in sorted(set(alone))}
    (Path(os.environ['PORT_OUT']) / 'guards-result.json').write_text(json.dumps(result, indent=1) + '\n')
    print(', '.join(f'{v} {k}' for k, v in sorted(counts.items())) + f"; {len(result['unseen'])} conditions not seen")
    if alone:
        print('of the programs the seed cannot judge, Stage 3 alone:', ', '.join(f'{v} {k}' for k, v in result['stage3_alone'].items()))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n', 1)[0])
    sub = ap.add_subparsers(dest='verb', required=True)
    ls = sub.add_parser('list', help='print the guard removals of each file; reads only')
    ls.add_argument('files', nargs='+')
    go = sub.add_parser('run', help="put a claim's programs and its guard removals to both compilers; "
                        'edits the shipped tree in place and restores each file')
    go.add_argument('--claim', required=True, help='the claim as port.json names it')
    go.add_argument('--limit', type=int, help='stop after this many guard removals; the result says how many are left')
    go.add_argument('--match', metavar='REGEX', help='only the guards whose text REGEX is found in; the result names it')
    go.add_argument('--wait', type=int, default=600, help='seconds one build may take (600)')
    a = ap.parse_args()
    if a.verb == 'run':
        return run(a.claim, a.limit, a.wait, a.match)
    for f in a.files:
        found, missed = scan(Path(f).read_text())
        for e in found:
            print(f"{f}:{e['line']}: {e['kind']}: {e['guard']}  =>  {e['put'] or '(removed)'}")
        for n, c in missed:
            print(f'{f}:{n}: not seen: {c}')
        print(f'{f}: {len(found)} guards, {len(missed)} conditions not seen')
    return None


if __name__ == '__main__':
    main()
