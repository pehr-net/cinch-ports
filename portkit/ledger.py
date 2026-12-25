"""upstream-ledger.json: a disposition for every upstream commit that touches a path a port
follows, and for every gap at the pin (README, "upstream-ledger.json").

    python3 -m portkit.ledger PORT        # check PORT/upstream-ledger.json against its upstream.json (reads)

watch.py appends to it and the tally reads its figures; nothing else writes it but a person, or
an agent deciding on a person's behalf. The rules here are the format's whole definition:
`faults` is the check, `figures` what the tally shows, `dumps` the one byte form the file is
kept in, so a hand edit and a watch run differ only where they mean to.
"""
import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

from portkit import registry, strictjson

NAME = 'upstream-ledger.json'
# The order work is taken in: a security or correctness fix never waits behind a feature.
CLASSES = ('security', 'correctness', 'speed', 'feature', 'maintenance')
DISPOSITIONS = ('adopted', 'not-applicable', 'pending')
COMMON = {'paths', 'ours', 'class', 'hint', 'disposition', 'ours_commit', 'why', 'recorded', 'decided', 'note'}
COMMIT_KEYS = COMMON | {'commit', 'subject', 'date'}
ARCHIVE_COMMIT_KEYS = COMMON | {'id', 'subject', 'date'}
AT_PIN_KEYS = COMMON | {'id', 'what'}
ENTRY_KEYS = {'since', 'pin_checked', 'commits', 'at_pin'}
HEX40 = re.compile(r'[0-9a-f]{40}')
HEX64 = re.compile(r'[0-9a-f]{64}')
OURS_COMMIT = re.compile(r'[0-9a-f]{9,40}')
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')

# Class hints, by rule only: a hint names the rule that matched and never sets `class`.
HINTS = (
    ('security', re.compile(r'\b(CVE-\d{4}-\d+|GHSA-[\w-]+|security|vulnerab\w*)\b', re.IGNORECASE)),
    ('correctness', re.compile(r'\b(fix(es|ed)?|bug|crash\w*|overflow\w*|out-of-bounds|undefined behaviou?r)\b',
                               re.IGNORECASE)),
    ('speed', re.compile(r'\b(perf|performance|speed\w*|faster|optimi[sz]\w*|simd|avx\w*|neon|fast ?path)\b',
                         re.IGNORECASE)),
)
# What git's --grep searches the whole message for, the body included, for the security hint.
SECURITY_GREP = r'CVE-[0-9]{4}-[0-9]+|GHSA-|security|vulnerab'


def hint(subject, body_security=False):
    """A class hint from the subject, or from a body git found mentioning security; None if no rule matches."""
    for cls, pat in HINTS:
        m = pat.search(subject)
        if m:
            return f'{cls}: subject says {m[0]!r}'
    return 'security: message body mentions CVE, GHSA or security' if body_security else None


def ours_file(item):
    """The file part of an `ours` item, "FILE" or "FILE: functions"."""
    return item.split(':', 1)[0].strip()


def strings(v):
    return isinstance(v, list) and all(isinstance(x, str) and x for x in v)


# Each rule: a test an entry fails, and the sentence that says so. Together they are the format.
ENTRY_RULES = (
    (lambda e: e.get('disposition') not in DISPOSITIONS, f'disposition must be one of {DISPOSITIONS}'),
    (lambda e: e.get('class') is not None and e['class'] not in CLASSES,
     f'class must be one of {CLASSES}, or null while untriaged'),
    (lambda e: e.get('class') is None and e.get('disposition') != 'pending', 'a decided entry has a class'),
    (lambda e: not strings(e.get('paths')) or not e['paths'], 'paths is a list of the upstream paths it touches'),
    (lambda e: not strings(e.get('ours')), 'ours is a list of "FILE" or "FILE: functions"'),
    (lambda e: any(k in e and not DATE.fullmatch(str(e[k])) for k in ('recorded', 'decided', 'date')),
     'recorded, decided and date are YYYY-MM-DD'),
    (lambda e: 'recorded' not in e, 'missing recorded'),
    (lambda e: (e.get('disposition') == 'pending') == ('decided' in e),
     'decided is set exactly when the disposition is no longer pending'),
    (lambda e: e.get('disposition') == 'adopted' and not OURS_COMMIT.fullmatch(str(e.get('ours_commit') or '')),
     'adopted names the port commit that took it, ours_commit'),
    (lambda e: e.get('disposition') != 'adopted' and e.get('ours_commit') is not None,
     'ours_commit is for adopted only'),
    (lambda e: e.get('disposition') == 'not-applicable' and not e.get('why'), 'not-applicable says why'),
    (lambda e: e.get('disposition') == 'pending' and e.get('class') is not None and not e.get('why'),
     'a triaged pending entry says in why what it waits for'),
    (lambda e: e.get('hint') is not None and not isinstance(e['hint'], str), 'hint is a string'),
)


def entry_faults(e, where, keys, port):
    """What is wrong with one commit or at_pin entry."""
    if not isinstance(e, dict):
        return [f'{where}: not an object']
    out = [f'{where}: unknown key {k!r}' for k in sorted(set(e) - keys)]
    out += [f'{where}: {said}' for fails, said in ENTRY_RULES if fails(e)]
    if port is not None and strings(e.get('ours')):
        out += [f'{where}: ours names {ours_file(o)}, not a file of the port' for o in e['ours']
                if not (port / ours_file(o)).exists()]
    return out


def commit_exists(port, rev):
    r = subprocess.run(['git', '-C', str(port), 'cat-file', '-e', f'{rev}^{{commit}}'],  # noqa: S603, S607
                       capture_output=True, check=False)
    return r.returncode == 0


def pin_faults(name, e, u):
    """`since` and `pin_checked` against the upstream's pin."""
    archive = 'url' in u
    out = []
    if not (HEX64 if archive else HEX40).fullmatch(str(e.get('since', ''))):
        out.append(f"{name}: since is the first pin's full {'sha256' if archive else 'commit'}")
    if archive:
        return out + ([f'{name}: an archive has no pin_checked; watch does not read it'] if 'pin_checked' in e else [])
    if e.get('pin_checked', '') is None:
        out.append(f'{name}: the pin is unconfirmed: watch found pending commits it already contains; decide '
                   f'them and run watch.py')
    elif not HEX40.fullmatch(str(e.get('pin_checked', ''))):
        out.append(f'{name}: pin_checked is the full commit watch last confirmed (run watch.py)')
    elif e['pin_checked'] != u['commit']:
        out.append(f"{name}: the pin moved to {u['commit'][:9]} since watch confirmed "
                   f"{e['pin_checked'][:9]}: run watch.py, which confirms no pending commit is behind the pin")
    return out


def list_faults(name, kind, items, keys, ident, needs, port):
    """Each entry of `commits` or `at_pin`: its own faults, the keys it needs, and its identity once."""
    if not isinstance(items, list):
        return [f'{name}: {kind} must be a list']
    out, seen = [], set()
    for i, x in enumerate(items):
        where = f'{name}.{kind}[{i}]'
        out += entry_faults(x, where, keys, port)
        if not isinstance(x, dict):
            continue
        out += [f'{where}: missing {k!r}' for k in needs if not x.get(k)]
        said = ident(x) if ident else None
        if said:
            out.append(f'{where}: {said}')
        key = x.get('commit', x.get('id'))
        if key in seen:
            out.append(f'{where}: {key} listed twice')
        seen.add(key)
    return out


def upstream_faults(name, e, u, port, pins=True):
    """What is wrong with one upstream's ledger entry, given its upstream.json entry `u`."""
    if not isinstance(e, dict):
        return [f'{name}: not an object']
    archive = 'url' in u
    out = [f'{name}: unknown key {k!r}' for k in sorted(set(e) - ENTRY_KEYS)]
    out += [f'{name}: missing {k!r}' for k in ('since', 'commits', 'at_pin') if k not in e]
    out += pin_faults(name, e, u) if pins else []
    if archive:
        ident = lambda x: None if x.get('id') else 'an archive version is named by id'  # noqa: E731
    else:
        ident = lambda x: None if HEX40.fullmatch(str(x.get('commit'))) else 'commit is the full 40-character hash'  # noqa: E731
    out += list_faults(name, 'commits', e.get('commits', []), ARCHIVE_COMMIT_KEYS if archive else COMMIT_KEYS,
                       ident, ('subject', 'date'), port)
    out += list_faults(name, 'at_pin', e.get('at_pin', []), AT_PIN_KEYS, None, ('id', 'what'), port)
    return out


def followed(ups):
    """The upstreams a ledger must hold: every repository whose content a port maps."""
    return [n for n, u in ups.items() if 'url' not in u and (u.get('modules') or u.get('copies') or u.get('reads'))]


def faults(doc, ups, port=None, pins=True):
    """What is wrong with a ledger, as sentences; `port` adds the checks against its files and git.
    `pins=False` leaves out what a watch run itself mends: a pin not yet confirmed, an upstream
    not yet started."""
    if not isinstance(doc, dict) or set(doc) != {'upstreams'} or not isinstance(doc['upstreams'], dict):
        return ['the top level is one key, "upstreams", an object']
    led = doc['upstreams']
    out = [f'{n}: not in upstream.json' for n in led if n not in ups]
    out += [f'{n}: followed in upstream.json and missing here (watch.py starts it)' for n in followed(ups)
            if n not in led and pins]
    for n, e in led.items():
        if n in ups:
            out += upstream_faults(n, e, ups[n], port, pins)
    if port is not None and (port / '.git').exists():
        for n, e in led.items():
            for k in ('commits', 'at_pin'):
                for i, x in enumerate((e.get(k) or []) if isinstance(e, dict) else []):
                    oc = x.get('ours_commit') if isinstance(x, dict) else None
                    if oc and OURS_COMMIT.fullmatch(str(oc)) and not commit_exists(port, oc):
                        out.append(f'{n}.{k}[{i}]: ours_commit {oc} is not a commit of this repository')
    return out


def pending(doc):
    """Every pending entry, as (upstream, entry)."""
    return [(n, x) for n, e in doc['upstreams'].items() for k in ('commits', 'at_pin') for x in e.get(k, [])
            if x.get('disposition') == 'pending']


def figures(doc, today=None, prefix=None, others=()):
    """What the tally shows for a port: pending entries, the untriaged among them (class null),
    and the oldest pending's age in days from `recorded`. With `prefix` (a part's `cases`, such as
    "deflate/"), only entries whose `ours` names a file under it, or names none, count;
    without one, `others` are the prefixes of the repository's parts, whose files do not count."""
    today = today or dt.datetime.now(tz=dt.UTC).date()
    rows = [x for _, x in pending(doc)
            if not x.get('ours') or any(registry.owns(ours_file(o), prefix, others) for o in x['ours'])]
    ages = [(today - dt.date.fromisoformat(x['recorded'])).days for x in rows]
    return {'pending': len(rows), 'untriaged': sum(1 for x in rows if x.get('class') is None),
            'oldest_pending_days': max(ages) if ages else None}


def dumps(doc):
    """The ledger's one byte form: one-space indent, a list of strings on one line."""
    def emit(v, depth):
        pad, inner = ' ' * depth, ' ' * (depth + 1)
        if isinstance(v, dict):
            if not v:
                return '{}'
            items = [f'{inner}{json.dumps(k)}: {emit(x, depth + 1)}' for k, x in v.items()]
            return '{\n' + ',\n'.join(items) + f'\n{pad}}}'
        if isinstance(v, list):
            if not v:
                return '[]'
            if all(not isinstance(x, (dict, list)) for x in v):
                return '[' + ', '.join(json.dumps(x, ensure_ascii=False) for x in v) + ']'
            return '[\n' + ',\n'.join(f'{inner}{emit(x, depth + 1)}' for x in v) + f'\n{pad}]'
        return json.dumps(v, ensure_ascii=False)
    return emit(doc, 0) + '\n'


def check(port):
    """Check PORT's ledger against its upstream.json; the faults, as sentences."""
    port = Path(port)
    ups = strictjson.load(port / 'upstream.json').get('upstreams', {})
    if not (port / NAME).is_file():
        return [f'no {NAME}: watch.py . starts it'] if followed(ups) else []
    return faults(strictjson.load(port / NAME), ups, port)


if __name__ == '__main__':
    target = Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    bad = check(target)
    print('\n'.join(bad) or f'{target.resolve().name}: {NAME} sound')
    sys.exit(1 if bad else 0)
