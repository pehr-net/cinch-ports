"""The effects proof set: what a port's built interface says about its exports' effects, its
foreign symbols and its capabilities, as the four effects keys (README, "Proofs", "Effects").

The interface is Stage 3's checked `.cpk`, read as one JSON document per module (the runner's
CINCH_IFACE command, `cinch-bootstrap inspect-package FILE module NAME` today). From it:

- effects/pure-core: no export of the claim's `surface` modules carries an effect: no `[...]`
  row and no `->{...}` arrow in its scheme. While Cinch patch 0066 is not in the lane, it also
  fails when any module of the port or its dependencies redeclares a runtime intrinsic, a
  foreign symbol `cinch.runtime.*` or `cinch.prim.*` (friction 81). And the source must hide
  nothing from the types: see "What a type does not say" below.
- effects/capability-only: every export of the surface whose scheme carries an I/O effect
  takes a capability: a constraint `(name: T) =>` or `T =>` whose type T an interface marks
  `capability`. A type no interface read describes leaves the key unanswered. The source must
  hide nothing here either.
- effects/foreign-listed: the foreign symbols every module relies on (`assumptions.foreign`)
  are exactly the claim's `foreign` list: an unlisted symbol fails, and so does a listed one
  no module uses, since an allowlist wider than the code admits a future call silently. A
  symbol a `prim` calls through `uses` counts too.
- effects/bounded-writes: unanswered. An interface does not record which `Bytes` a function
  writes into (friction 83); a port claims it the ordinary way, with a check the prover
  discharges.

What a type does not say. Cinch trusts the effect row of an `unsafe` prim body, asks for no
effect on a `uses` entry, and lets a pure body load any address, freeze an undefined value or,
on the seed, copy memory and read the cycle counter (cinch-patch-series
held/effects-soundness.md, c3, c9 and c11; frictions 87, 102 and 103). So "no effect in the type" excludes none of
these, and `escapes` reads the source of every module the surface reaches, the port's and its
dependencies', for them:

- a `prim`, whatever its body: listed in the claim's `trusts` as MODULE.NAME, or the key fails;
- an `axiom`, which can discharge a false bound, and an import of the standard library's raw
  layer (`prim/...`, `foreign/...`): listed the same way, as MODULE.NAME and as the module;
- a `prim` with a `uses` clause and no effect in its own type, and a redeclared runtime
  intrinsic: the key fails, and no list admits them;
- a line that has one of these words and that the scan cannot read, or a block comment, a
  triple-quoted string or a heredoc, which could hide one: the key fails.

`trusts` gives each its reason, {"MODULE.NAME": "why"}, and is exact, as `foreign` is. For a
false program (`exact` false) an entry of either list that it does not use is no reason to refuse
it: that reason would refuse any program. The standard library is the compiler's, and is trusted;
portkit/library.py lists what of it a port reaches.

    python3 -m portkit.effects PORT --stdlib DIR [--source DIR]...

reads a port's effects claims from source alone, building nothing, false programs included. It
rests on Stage 3 accepting the same files: a checked module that performs an effect says so in
some type, so a surface that reaches no effect row, no foreign import and no escape has none to
perform. Where a row does appear and no export's own signature shows it, the answer is
unanswered, and the prove step's interfaces settle it.

Each key's outcome is ('proved' | 'failing' | 'unanswered', [reasons]), a reason naming the
export and its scheme, or the symbol, or what the interface lacks. Nothing is guessed.

Our own code, because no package reads a Cinch scheme or interface: the scheme reader below
is the one piece of parsing, a small one, and the tests hold it to Stage 3's printed forms.
The standard library only: this file runs on the machine as it is shipped, beside proofs.py.
"""
import argparse
import json
import re
import sys
from pathlib import Path

KEYS = ('effects/pure-core', 'effects/capability-only', 'effects/foreign-listed', 'effects/bounded-writes')
# Effect labels that reach outside the program; an export carrying one needs a capability.
IO = {'IO', 'Fs', 'Net', 'Clock', 'Foreign', 'Env', 'Random', 'Process'}
INTRINSIC = re.compile(r'^cinch\.(runtime|prim)\.')
ROW = re.compile(r'\[([^\]]*)\]|->\s*\{([^}]*)\}')
CONSTRAINT = re.compile(r'\(\s*[\w-]+\s*:\s*([\w./-]+)[^()]*\)\s*=>|([\w./-]+)\s*=>')


# The scan's words, as whole names: `prim/wide` and `prim-of` are neither.
WORD = r'(?<![\w/-]){}(?![\w/-])'
IMPORT = re.compile(r'^import\s+([\w/-]+)')
PRIM = re.compile(r'^(\s*)(?:unsafe\s+)?prim\s+(\([^)]*\)|[^\s:]+)\s*::?(?=\s|$)')
FOREIGN = re.compile(r'^(\s*)foreign\s+import\s+\w+\s+(?:(?:safe|unsafe)\s+)?"([^"]*)"')
AXIOM = re.compile(r'^\s*axiom\s+([^\s:]+)')
FAMILY = re.compile(r'(?:unsafe\s+)?\b(?:llvm|asm|wasm|clr|jvm)\s*\{')
# Operations of a body worth naming beside the prim, for whoever reads the list.
OPS = re.compile(r'(?<![\w.%@-])(load|store|inttoptr|ptrtoint|atomicrmw|cmpxchg|freeze|undef|poison|asm)(?![\w-])|(@[\w.]+)')
# A block comment, a triple-quoted string and a heredoc.
MULTILINE = re.compile(r'\{-|"""|<<~')
RAW_LAYER = ('prim/', 'foreign/')
# An effect row in a type: `[IO] T`, `[Fail E, IO] T`, or on an arrow `->{Foreign Lib}`. A list
# value `[A, B]` has no type after it.
TYPE_ROW = re.compile(r'\[\s*[A-Z][^\]\[]*\]\s*[A-Za-z({]|->\s*\{\s*[A-Z][^}:|]*\}')


def code_of(line):
    """A Cinch line without its comment, its string literals kept: portkit/imports.py's rule,
    copied because this file ships alone."""
    line = line.replace("'\"'", "' '")   # a character literal, no string's start
    out = re.match(r'(?:"(?:\\.|[^"\\])*"|(?!--)[^"]|")*', line)
    return out[0]


def bare(line):
    """`code_of` with its string literals emptied, for a search by word."""
    return re.sub(r'"(?:\\.|[^"\\])*"', '""', code_of(line))


def statement(lines, n):
    """Lines n.. of the declaration that starts at index n: those after it that are blank, or
    indented past it, or inside a brace it opened."""
    indent, text, depth, last = len(lines[n]) - len(lines[n].lstrip()), [], 0, n
    for m in range(n, len(lines)):
        code = bare(lines[m])
        if m > n and depth == 0 and code.strip() and len(code) - len(code.lstrip()) <= indent:
            break
        text.append(code_of(lines[m]))
        depth += code.count('{') - code.count('}')
        if code.strip():
            last = m
    return '\n'.join(text), last


def scan(text):
    """What one module's source says that its types may not: {'imports': [module], 'foreign':
    [(line, symbol)], 'found': [(line, name, what, whether a list may admit it)], 'uses':
    [(line, symbol)], 'rows': [(line, code)]}, in the order of the file."""
    lines = text.splitlines()
    got = {'imports': [], 'foreign': [], 'found': [], 'uses': [], 'rows': []}
    n = 0
    while n < len(lines):
        code, at = bare(lines[n]), n + 1
        if m := IMPORT.match(code):
            got['imports'].append(m[1])
        elif m := PRIM.match(code):
            body, last = statement(lines, n)
            sig, *_ = FAMILY.split(body, maxsplit=1)
            ops = sorted({a or b for a, b in OPS.findall(body[len(sig):])})
            used = re.findall(r'(?:\(|,)\s*"?([\w.$]+)"?\s*::?', ' '.join(re.findall(r'\buses\s*(\(.*)', body, re.DOTALL)))
            got['uses'] += [(at, u) for u in used]
            what = 'is a prim' + (f' ({", ".join(ops)})' if ops else '')
            if re.search(WORD.format('uses'), body) and not TYPE_ROW.search(sig):
                what = (f'calls {", ".join(used) or "a symbol"} through `uses` with no effect in its own type, '
                        'which the checker trusts (frictions 87, 103)')
                got['found'].append((at, m[2], what, False))
            else:
                got['found'].append((at, m[2], what, True))
            n = last
        elif m := FOREIGN.match(code_of(lines[n])):
            got['foreign'].append((at, m[2]))
            if INTRINSIC.match(m[2]):
                what = 'redeclares the runtime intrinsic under a contract the checker trusts (friction 81)'
                got['found'].append((at, m[2], what, False))
        elif m := AXIOM.match(code):
            got['found'].append((at, m[1], 'is an axiom', True))
        elif re.match(r'\s*foreign\s+export\b', code):
            pass
        else:
            for word in ('prim', 'foreign', 'axiom', 'import'):
                if re.search(WORD.format(word), code):
                    got['found'].append((at, word, 'is on a line the scan cannot read', False))
        if MULTILINE.search(lines[at - 1]) and not lines[at - 1].lstrip().startswith('--'):
            got['found'].append((at, 'text over several lines', 'may hide code from the scan, which reads line by line', False))
        if TYPE_ROW.search(code):
            got['rows'].append((at, code.strip()))
        n += 1
    return got


def reach(surface, sources):
    """({path: scan} of the modules the surface reaches among `sources`, the modules it imports
    that are not there). A surface module not among them leaves every source counted."""
    todo = [p for p in surface if p in sources]
    if not todo or len(todo) < len(surface):
        todo = sorted(sources)
    seen, outside = {}, set()
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen[path] = scan(sources[path])
        for m in seen[path]['imports']:
            if f'{m}.cinch' in sources:
                todo.append(f'{m}.cinch')
            else:
                outside.add(m)
    return dict(sorted(seen.items())), outside


def escapes(surface, sources, trusts=(), intrinsics_fixed=False, exact=True):
    """Why a type may say less than the code does, for the modules the surface reaches: each thing
    found that `trusts` does not name or may not, and, when `exact`, each name of `trusts` nothing
    answers to."""
    seen, _ = reach(surface, sources)
    bad, named = [], set()
    for path, got in seen.items():
        for line, name, what, admit in got['found']:
            if intrinsics_fixed and INTRINSIC.match(name):
                continue
            full = f'{module_of(path)}.{name}'
            if admit and full in trusts:
                named.add(full)
            else:
                bad.append(f'{path}:{line} {name} {what}' + (', not among the claim\'s trusts' if admit else ''))
        for m in sorted(set(got['imports'])):
            if m.startswith(RAW_LAYER) and f'{m}.cinch' not in sources:
                if m in trusts:
                    named.add(m)
                else:
                    bad.append(f"{path} imports {m}, the standard library's raw layer, not among the claim's trusts")
    return bad + [f'{t}: trusted and found in no module' for t in sorted(set(trusts) - named) if exact]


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


def evaluate(key, claim, docs, sources=None, closure_complete=True, intrinsics_fixed=False, exact=True):
    """One effects key's outcome for a claim, over `docs` ({module: interface document}, the
    port's modules and its dependencies'), and `sources` ({path: text} of the shipped .cinch
    files, for `escapes`). `closure_complete` says whether every dependency's
    interface was read; where it was not, a key that needs them is unanswered. `exact` false is for
    a false program, which need not use all the claim lists."""
    surface = [module_of(p) for p in claim.get('surface') or []]
    missing = [m for m in surface if m not in docs]
    if key == 'effects/bounded-writes':
        return 'unanswered', ['an interface does not record which Bytes a function writes into (friction 83)']
    if missing and key != 'effects/foreign-listed':
        return 'unanswered', [f'no interface for surface module {m}' for m in missing]
    hidden = escapes(claim.get('surface') or [], sources or {}, claim.get('trusts') or [], intrinsics_fixed, exact)
    if key == 'effects/pure-core':
        bad = [f'{m}.{n}: {s}' for m, n, s in surface_exports(docs, surface) if labels(s)] + hidden
        if not intrinsics_fixed:
            bad += [f'{m} relies on {sym}, a runtime intrinsic redeclared under a trusted contract (friction 81)'
                    for m, d in docs.items() for sym in (d.get('assumptions') or {}).get('foreign') or []
                    if INTRINSIC.match(sym)]
        if bad:
            return 'failing', bad
        return ('proved', []) if closure_complete or intrinsics_fixed else (
            'unanswered', ["a dependency's interface was not read, so a redeclared intrinsic there is not ruled out"])
    if key == 'effects/capability-only':
        caps = capability_types(docs)
        bad, unknown = list(hidden), []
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
        used |= {sym for got in reach(claim.get('surface') or [], sources or {})[0].values() for _, sym in got['uses']}
        listed = set(claim.get('foreign') or [])
        bad = [f'{sym}: used and not listed' for sym in sorted(used - listed)]
        bad += [f'{sym}: listed and used by no module' for sym in sorted(listed - used) if exact]
        if bad and (used - listed or closure_complete):
            return 'failing', bad
        if not closure_complete:
            return 'unanswered', ["a dependency's interface was not read, so its foreign symbols are not known"]
        return 'proved', []
    raise ValueError(f'not an effects key: {key}')


def exported(text):
    """The names a module's `export` statements list, or None for a module without one, which
    exports every declaration."""
    lines, names, open_ = text.splitlines(), set(), False
    seen = False
    for line in lines:
        code = bare(line)
        if code.startswith('export'):
            open_ = seen = True
        elif not (open_ and code[:1] in (' ', '\t') and code.strip()):
            open_ = False
        if open_:
            names |= {w.split('/')[-1] for w in re.findall(r"[A-Za-z][\w/-]*[?!]?", code)}
    return names if seen else None


def from_source(key, claim, sources, stdlib=(), exact=True):
    """One key's outcome read from source alone, no interface: the module docstring says what
    that rests on. `stdlib` is the standard library's modules; any other import not among
    `sources` leaves the key unanswered."""
    surface = claim.get('surface') or []
    if missing := [p for p in surface if p not in sources]:
        return 'unanswered', [f'no source for surface module {p}' for p in missing]
    if key not in KEYS or key == 'effects/bounded-writes':
        return 'unanswered', ['this key is not read from source']
    seen, outside = reach(surface, sources)
    unknown = [f'{m}: imported, and neither shipped nor in the standard library' for m in sorted(outside - set(stdlib))]
    if key == 'effects/foreign-listed':
        used = {sym for got in seen.values() for _, sym in got['foreign'] + got['uses']}
        listed = set(claim.get('foreign') or [])
        bad = [f'{sym}: used and not listed' for sym in sorted(used - listed)]
        bad += [f'{sym}: listed and used by no module' for sym in sorted(listed - used) if exact]
        bad += [f'{path}:{line} {name} {what}' for path, got in seen.items()
                for line, name, what, admit in got['found'] if not admit and ('cannot read' in what or 'may hide' in what)]
        return ('failing', bad) if bad else ('unanswered', unknown) if unknown else ('proved', [])
    bad = escapes(surface, sources, claim.get('trusts') or [], exact=exact)
    for path in surface:
        names = exported(sources[path])
        for line, code in seen[path]['rows']:
            m = re.match(r'([a-z][\w-]*[?!]?)\s*:', code)
            if m and (names is None or m[1] in names) and (
                    key == 'effects/pure-core' or (labels(code) & IO and not capabilities(code))):
                bad.append(f'{path}:{line} {code}')
    if bad:
        return 'failing', bad
    rows = [f'{path}:{line} has an effect row, so the interfaces must say whether an export carries it: {code}'
            for path, got in seen.items() for line, code in got['rows']]
    rows += [f'{path}:{line} imports {sym}, so the interfaces must say who carries its effect'
             for path, got in seen.items() for line, sym in got['foreign']]
    return ('unanswered', unknown + rows) if unknown or rows else ('proved', [])


def port_sources(root, extra=()):
    """{path: text} of the .cinch files of a port's checkout and of the checkouts beside it that
    its port.json `sources` names (or that `extra` gives instead). A dependency's false programs
    are left out: they would be read as this port's own."""
    doc = json.loads((root / 'port.json').read_text())
    tops = [root, *(extra or [root.parent / name for name in doc.get('sources') or {}])]
    out = {}
    for top in reversed(tops):
        for p in sorted(top.rglob('*.cinch')):
            rel = p.relative_to(top)
            theirs = top != root and rel.parts[:2] == ('proofs', 'false')
            if not theirs and not {'scratch', '.git', 'target'} & set(rel.parts):
                out[rel.as_posix()] = p.read_text(errors='replace')
    return doc, out


def main(argv=None):
    ap = argparse.ArgumentParser(prog='portkit.effects', formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description="Read only: a port's effects claims and their false programs, from source.")
    ap.add_argument('port', type=Path, help="the port's checkout")
    ap.add_argument('--stdlib', type=Path, required=True, help="the standard library's source, the pin's packages/stdlib")
    ap.add_argument('--source', type=Path, action='append', default=[], metavar='DIR',
                    help="a dependency's checkout, instead of those beside the port")
    args = ap.parse_args(argv)
    stdlib = {p.relative_to(args.stdlib).as_posix().removesuffix('.cinch') for p in args.stdlib.rglob('*.cinch')}
    if 'data/bytes' not in stdlib:
        ap.error(f'{args.stdlib} holds no data/bytes.cinch: not the standard library')
    root = args.port.resolve()
    doc, sources = port_sources(root, args.source)
    good = True
    claims = {k: c for k, c in (doc.get('proofs') or {}).items() if k.rpartition(':')[2] in KEYS and 'surface' in c}
    for name, claim in claims.items():
        key = name.rpartition(':')[2]
        outcome, why = from_source(key, claim, sources, stdlib)
        modules, _ = reach(claim['surface'], sources)
        print(f'{name}: {outcome} ({len(modules)} modules read)', *(f'  {w}' for w in why), sep='\n')
        good = good and outcome == 'proved'
        false = [p for p in sorted(sources) if Path(p).parent.as_posix() == claim['false']]
        if not false:
            print(f"  {claim['false']}: no false program")
            good = False
        for f in false:
            under = [p for p in sorted(sources) if p.startswith(f.removesuffix('.cinch') + '/')]
            got, why = from_source(key, {**claim, 'surface': under}, sources, stdlib, exact=False)
            refused = got == 'failing' and bool(under)
            good = good and refused
            print(f"  {f}: {'refused' if refused else 'NOT REFUSED'}: {(why or ['the key holds'])[0]}")
    if not claims:
        print(f'{root.name}: no effects claim')
    return 0 if good and claims else 1


if __name__ == '__main__':
    sys.exit(main())
