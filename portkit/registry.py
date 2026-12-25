"""The ports registry, ports.json: every Cinch Port by name, what it ports, and how far it has got
(README, "The registry"). Identity and status only: every figure (conformance passed and total,
speed ratios, upstream dispositions pending) is computed when the tally runs, from each port's
committed files at its ref, never written here by hand. Where each port is checked out is the
tally user's own, in a local file the tally is given (`{name: {"checkout", "ref"}}`).

    python3 -m portkit.registry ports.json        # check it (reads)
"""
import re
import sys

from portkit import strictjson

STATUS = ('planned', 'started', 'conformant', 'complete')
KEYS = {'name', 'repo', 'part', 'cases', 'library', 'competitors', 'url', 'status', 'proof_kinds'}
# The proof-set kinds a port's proofs are counted against (portbench/proof-sets.json).
PROOF_KINDS = ('parser', 'crypto', 'kernel', 'effects')
# Optional: how a competitor is reached or what it lacks, or what the port leaves out, where the
# names alone mislead.
# `lists`: the parts one library is counted in, `[{"name", "part", "proof_kinds"}]`, a line each under its
# row; the part is null for the port's own coverage.json and claims, else as an entry's.
OPTIONAL = {'note', 'lists'}
# A port's conformance/result.json (README, "The registry"); `sections` is the suite's own
# breakdown, and `port_commit` the $PORT_COMMIT the cases ran on.
CONFORMANCE = {'suite', 'passed', 'total', 'date'}
NAME = re.compile(r'[a-z][a-z0-9-]*(/[a-z0-9-]+)?')


def owns(name, prefix, others=()):
    """Whether a case or file named `name` counts for an entry whose `cases` is `prefix`: a part's are those
    under its prefix; with None, those under none of `others`, the prefixes of the repository's parts."""
    return name.startswith(prefix) if prefix is not None else not name.startswith(tuple(others))


def lines(port):
    """The parts entry `port` is counted in, each as an entry of its own; none where its library is one list."""
    own = {k: v for k, v in port.items() if k != 'lists'}
    return [{**own, 'name': f"{port['name']}: {x['name']}", 'part': x['part'], 'cases': x['part'] and f"{x['part']}/", 'proof_kinds': x['proof_kinds']}
            for x in port.get('lists', [])]


def faults(doc):
    """What is wrong with the registry, as sentences."""
    if not isinstance(doc, dict) or set(doc) != {'ports'} or not isinstance(doc['ports'], list):
        return ['the top level is one key, "ports", a list']
    out, seen = [], set()
    for i, e in enumerate(doc['ports']):
        where = f'ports[{i}]'
        if not isinstance(e, dict):
            out.append(f'{where} must be an object')
            continue
        where = e.get('name', where)
        out += [f'{where}: unknown key {k!r}' for k in sorted(set(e) - KEYS - OPTIONAL)]
        out += [f'{where}: missing {k!r}' for k in sorted(KEYS - set(e))]
        if not NAME.fullmatch(str(e.get('name', ''))):
            out.append(f'{where}: name is REPO or REPO/PART, lower case')
        if e.get('name') in seen:
            out.append(f'{where}: listed twice')
        seen.add(e.get('name'))
        if (e.get('part') is None) != (e.get('cases') is None):
            out.append(f'{where}: a part names the case prefix it owns (cases), and only a part does')
        if 'lists' in e:
            x = e['lists']
            if (e.get('part') is not None or not isinstance(x, list) or len(x) < 2 or any(not isinstance(i, dict) or set(i) != {'name', 'part', 'proof_kinds'} for i in x)
                    or len({i['part'] for i in x}) != len(x) or {k for i in x for k in i['proof_kinds']} != set(e.get('proof_kinds') or [])):
                out.append(f'{where}: lists is two or more of {{"name", "part", "proof_kinds"}}, each part once, of an entry that is no part, '
                           'their kinds together the entry\'s')
        if e.get('status') not in STATUS:
            out.append(f'{where}: status must be one of {STATUS}')
        c = e.get('competitors')
        if not isinstance(c, dict) or set(c) - {'rust', 'python'}:
            out.append(f'{where}: competitors is {{"rust": crate, "python": package}}')
        k = e.get('proof_kinds')
        if not isinstance(k, list) or set(k) - set(PROOF_KINDS) or len(set(k)) != len(k):
            out.append(f'{where}: proof_kinds is a list of {PROOF_KINDS}, each once, or empty')
        if e.get('url') is not None and not str(e['url']).startswith('https://'):
            out.append(f'{where}: url is https, or null while the port is private')
    return out


def conformance_fault(doc):
    """What is wrong with a conformance result, or None."""
    if not isinstance(doc, dict) or set(doc) - {'sections', 'port_commit'} != CONFORMANCE:
        return 'is not {suite, passed, total, date}, with or without sections and port_commit'
    commit = doc.get('port_commit', '0000000')
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{7,40}(-dirty)?', commit):
        return 'has a port_commit that is not a commit, `-dirty` or not'
    passed, total = doc['passed'], doc['total']
    if type(passed) is not int or type(total) is not int or not 0 <= passed <= total or not total:
        return 'must count cases: passed no more than total, total above 0'
    return None



def skipped(doc):
    """The cases of its test set a conformance result says it skipped: the `skipped` of its sections."""
    return sum(s.get('skipped', 0) for s in (doc.get('sections') or {}).values())


def load(path):
    doc = strictjson.load(path)
    bad = faults(doc)
    if bad:
        sys.exit(f'{path}:\n  ' + '\n  '.join(bad))
    return doc['ports']


if __name__ == '__main__':
    ports = load(sys.argv[1] if len(sys.argv) > 1 else 'ports.json')
    print(f'{len(ports)} ports, registry sound')
