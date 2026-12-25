"""A proof's restated copies held to the module they restate (README, "Copies").

    python3 -m portkit.copies PORT --stdlib CINCH/packages/stdlib     # check, nothing built

A proof about a function its module does not export is a proof about a copy. A claim names its
copies, and the prove step fails the claim where one no longer matches:

    "copies": {
     "proofs/ranges.cinch": {
      "of": "crypto/ml-dsa.cinch",
      "same": ["add-q", "ntt-vec-inplace"],
      "stubbed": ["poly-ntt-at"],
      "read": {"fqmul-pack-x4": "0f3a9c2b11de"}
     }
    }

`of` is a file of the port where there is one, else of the compiler's packages/stdlib.

- `same`: the copy has the module's own definition: the same clauses, whole comment lines and
  blank lines apart, and the same attributes and type. Two differences are allowed, since a proof needs
  them and neither changes what the function computes: `#[decreases(m)]` where the module
  says `#[diverges]`, and in the type a leading `(facts) =>` and names for arguments. Names must mean the
  same too: what a copied definition uses of its module's own top level is itself `same` or
  `stubbed`; the copy's file defines nothing else it uses; and that file's imports are the
  module's, or bring in no name it uses.
- `stubbed`: the copy's file defines it with the module's type and any body. The proof holds
  whatever that function returns only as far as it does not look into the stub: the claim says so.
- `read`: a model of the function was written by reading it. The hash is of the text it was read
  against (`digest`), so a change fails the claim until somebody reads it again. This shows
  nothing about the model being right, and the claim says what tests that.

What this does not see: instances and literals resolved differently by two modules with the same
imports. It works on text; the standard library only, since the step runs it as shipped.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*")
VALUE = re.compile(r'(?:prim |proof )?([a-z][A-Za-z0-9-]*)\s*:')
TYPE = re.compile(r'(?:data|type|record|newtype|prop|class)\s+([A-Z][A-Za-z0-9-]*)')
CONSTRUCTOR = re.compile(r'^\s*\|\s*([A-Z][A-Za-z0-9-]*)', re.M)
KEYS = {'of', 'same', 'stubbed', 'read'}


def module(text):
    """(definitions, imports) of a module: {name: its text}, attributes first, whole comment
    lines and blank lines dropped; and its imports, each on one line. A definition runs from its column
    0 line, attributes included, to the next one that is not a clause of it."""
    defs, imports, attrs, name, block = {}, [], [], None, None
    for line in text.splitlines():
        line = line.rstrip()
        if not line or line.lstrip().startswith('--'):
            continue
        if line[0].isspace():
            if block is not None:
                block.append(line)
            continue
        if line.startswith('#['):
            attrs.append(line)
            name = block = None
            continue
        if line[0] in ')}]' and block is not None:
            block.append(line)
            continue
        if name and re.match(re.escape(name) + r'(?![A-Za-z0-9_-])(?!\s*:)', line):
            block.append(line)
            continue
        found = TYPE.match(line) or VALUE.match(line)
        name = found[1] if found else None
        block = [*attrs, line]
        attrs = []
        if line.startswith('import '):
            imports.append(block)
        elif name and name in defs:
            defs[name] += block   # a second definition of one name never compares equal
        elif name:
            defs[name] = block
    return {n: '\n'.join(b) for n, b in defs.items()}, [' '.join(' '.join(b).split()) for b in imports]


def digest(definition):
    return hashlib.sha256(definition.encode()).hexdigest()[:12]


def closing(text, start):
    """The index just past the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] in '([{') - (text[i] in ')]}')
        if not depth:
            return i + 1
    return len(text)


def split(definition, name):
    """(attributes, type, clauses) of a value's definition; the clauses None where it has no type
    line of its own form (a data type, say), which then compares whole."""
    lines = definition.splitlines()
    attrs = [x for x in lines if x.startswith('#[')]
    rest = lines[len(attrs):]
    if not VALUE.match(rest[0]):
        return attrs, '\n'.join(rest), None
    end = 1
    while end < len(rest) and rest[end][0].isspace() and rest[end].strip() not in ('llvm {', 'unsafe llvm {'):
        end += 1
    return attrs, ' '.join(' '.join(rest[:end]).split()), rest[end:]


def bare(sig):
    """A type without a leading `(facts) =>` and without argument names: `(i: Nat) -> T` is `Nat -> T`."""
    head, _, body = sig.partition(':')
    body = body.strip()
    if body.startswith('('):
        end = closing(body, 0)
        if body[end:].lstrip().startswith('=>'):
            body = body[end:].lstrip()[2:].lstrip()
    out, i = '', 0
    while i < len(body):
        named = re.compile(r'\([a-z][A-Za-z0-9-]*: ').match(body, i)
        if named and (not out.strip() or out.rstrip().endswith('->')):
            end = closing(body, i)
            if body[end:].lstrip().startswith('->'):
                out += body[named.end():end - 1]
                i = end
                continue
        out += body[i]
        i += 1
    return f'{head.strip()}: {" ".join(out.split())}'


def differences(name, copy, original):
    """How a copied definition differs from the module's, as sentences."""
    (ca, cs, cb), (oa, os_, ob) = split(copy, name), split(original, name)
    out = []
    if '#[diverges]' in oa:
        measured = [a for a in ca if a.startswith('#[decreases(')]
        if measured:
            ca, oa = [a for a in ca if a not in measured], [a for a in oa if a != '#[diverges]']
    if ca != oa:
        out.append(f'{name}: attributes {ca} here, {oa} in the module')
    if (cs != os_) and (cb is None or bare(cs) != bare(os_)):
        out.append(f'{name}: the type differs: `{cs}` here, `{os_}` in the module')
    if cb != ob:
        at = next((i for i, (x, y) in enumerate(zip(cb or [], ob or [])) if x != y), min(len(cb or []), len(ob or [])))
        here, there = ((b or [])[at] if at < len(b or []) else '(nothing)' for b in (cb, ob))
        out.append(f'{name}: the body differs: `{here.strip()}` here, `{there.strip()}` in the module')
    return out


def brings(imp):
    """What an import adds unqualified: a set of names, None for "everything", and its alias."""
    alias = re.search(r'\bas ([a-z][A-Za-z0-9-]*)$', imp)
    if alias:
        return set(), alias[1]
    listed = re.fullmatch(r'import \S+ \((.*)\)', imp)
    return (set(WORD.findall(listed[1])) if listed else None), None


def compare(path, spec, text, source):
    """What is wrong with one file's copies, as sentences; [] when each holds."""
    here, here_imports = module(text)
    there, there_imports = module(source)
    same, stubbed, read = spec.get('same', []), spec.get('stubbed', []), spec.get('read', {})
    out = [f'{n}: not defined in {spec["of"]}' for n in [*same, *stubbed, *read] if n not in there]
    out += [f'{n}: not defined in {path}' for n in [*same, *stubbed] if n not in here]
    if out:
        return out
    for n, want in read.items():
        if digest(there[n]) != want:
            out.append(f'{n}: {spec["of"]} has {digest(there[n])}, read against {want}: read it again')
    for n in stubbed:
        cs, os_ = split(here[n], n)[1], split(there[n], n)[1]
        if bare(cs) != bare(os_.removeprefix('prim ')):
            out.append(f'{n}: the stub\'s type `{cs}` is not the module\'s `{os_}`')
    owner = {c: t for t, d in there.items() if d.startswith('data ') for c in CONSTRUCTOR.findall(d)}
    listed, used = {*same, *stubbed}, set()
    for n in same:
        out += differences(n, here[n], there[n])
        words = set(WORD.findall(there[n]))
        used |= words
        out += [f'{n} uses {w} of {spec["of"]}, which is neither same nor stubbed'
                for w in sorted({owner.get(w, w) for w in words} & set(there) - listed)]
    out += [f'{w}: {path} defines it, and the module means another by it' for w in sorted(used & set(here) - listed)]
    if same:
        for imp in here_imports:
            names, alias = brings(imp)
            if imp not in there_imports and (names is None or names & used or alias in used):
                out.append(f'`{imp}` is not an import of {spec["of"]}, and may change what a copied name means')
    return out


def faults(where, copies, claim):
    """What is wrong with the form of a claim's `copies`, as sentences."""
    if not (isinstance(copies, dict) and copies):
        return [f'{where}: copies is a non-empty object keyed by a file of the proof']
    out = []
    names = lambda x: isinstance(x, list) and all(isinstance(n, str) and n for n in x)
    for path, spec in copies.items():
        if path != claim.get('check') and path not in (claim.get('proved') or []):
            out.append(f'{where}: copies names {path!r}, which is neither the check nor a proved file')
        if not (isinstance(spec, dict) and set(spec) <= KEYS and isinstance(spec.get('of'), str)
                and re.fullmatch(r'[a-z0-9][A-Za-z0-9/-]*\.cinch', spec['of'])
                and names(spec.get('same', [])) and names(spec.get('stubbed', []))
                and isinstance(spec.get('read', {}), dict)
                and all(isinstance(h, str) for h in spec.get('read', {}).values())
                and (spec.get('same') or spec.get('read'))):
            out.append(f'{where}: copies[{path!r}] is {{of, same, stubbed, read}}: `of` a module\'s file, `same` and '
                       '`stubbed` lists of names, `read` a hash per name, with `same` or `read` present')
    return out


def check(copies, root, stdlib):
    """Every copy a claim names: ({path: {of, source, faults}}, whether all hold). `source` is the
    sha256 of the module compared with."""
    out = {}
    for path, spec in copies.items():
        source = next((p for p in (Path(root) / spec['of'], Path(stdlib) / spec['of']) if p.is_file()), None)
        if source is None:
            out[path] = {'of': spec['of'], 'source': None, 'faults': [f'{spec["of"]}: no such module']}
            continue
        text = source.read_text()
        out[path] = {'of': spec['of'], 'source': hashlib.sha256(text.encode()).hexdigest(),
                     'faults': compare(path, spec, (Path(root) / path).read_text(), text)}
    return out, not any(r['faults'] for r in out.values())


def main(argv):
    if len(argv) != 3 or argv[1] != '--stdlib':
        sys.exit(__doc__.split('\n\n')[1])
    port, bad = Path(argv[0]), 0
    for name, claim in json.loads((port / 'port.json').read_text()).get('proofs', {}).items():
        if 'copies' not in claim:
            continue
        got, _ = check(claim['copies'], port, argv[2])
        for path, r in got.items():
            spec = claim['copies'][path]
            print(f"{name}: {path} of {spec['of']}: {len(spec.get('same', []))} same, {len(spec.get('stubbed', []))} "
                  f"stubbed, {len(spec.get('read', {}))} read: {'holds' if not r['faults'] else 'FAILS'}")
            for f in r['faults']:
                print(f'  {f}')
            bad += len(r['faults'])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
