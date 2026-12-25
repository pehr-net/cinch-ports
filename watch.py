#!/usr/bin/env python3
"""What upstream has changed, since a port's pins, in the code that port follows.

    python3 ../cinch-ports/watch.py .                 # report and keep the ledger, on the runner's default machine
    python3 ../cinch-ports/watch.py . --target any    # on the first free machine
    python3 ../cinch-ports/watch.py . --to HEAD       # look past the newest stable release
    python3 ../cinch-ports/watch.py . --check         # the port's files only; runs nothing
    python3 ../cinch-ports/watch.py --prune --target NAME   # remove the clones from a machine

Named for Debian's `debian/watch` and the `uscan` that reads it: a file that says where
upstream is and how its releases are named, and a tool that reports what is newer. Here the
file is the port's upstream.json (README, "upstream.json"), and the report goes one step
past uscan's: for each of our modules, copies and in-place reads, the upstream commits between
the pin and the target that touch the upstream paths it follows, with each commit's subject.

The target is the newest stable release: the highest tag matching the upstream's `stable`
pattern, so pre-releases and release candidates never count ("latest means the newest
stable release"). An upstream with no releases names a `branch`, and its head is the target.
`--to REV` sets the target for every upstream instead (HEAD is the default branch's head), to
see what is coming; the report says so.

It keeps the port's upstream-ledger.json (README, "upstream-ledger.json"): every mapped commit
from the ledger's `since` to the stable target that the ledger lacks is appended as pending and
untriaged, with a class hint from a rule on its message, and nothing already there is changed.
It confirms in `pin_checked` that the pin contains no pending commit, or sets it null when it
does, which --check reports, so a pin cannot move past an undecided commit. --to never writes
the ledger.

It also says when a tag no longer names the pinned commit (a moved tag), when a mapped path
does not exist at the pin (a typo in upstream.json) or is gone at the target (renamed or
removed upstream), and, with a release target, how far the default branch has gone past it.

It does not catch:
- a change outside the mapped paths that alters what a mapped path means: a helper a ported
  function calls, a constant moved to another file, a dependency's behaviour;
- where a renamed or split file went: the report says the path is gone, and a person finds
  where its code moved and updates the mapping;
- a decision made outside the repository: a mailing-list vote, an issue that settles how the
  specification is read, a change to a separate documentation site;
- commits reachable from the target but not from the pin's side in a way `git log PIN..TARGET`
  shows: a release cut from a branch the pin is not an ancestor of lists the target's side only;
- whether a commit matters: a reformat touches a path as a fix does. The subject is the lead;
  `git show` on the runner's clone, or the commit on the upstream's site, is the reading. The
  ledger's hint is a word matched, not a judgement: "fix a typo" hints correctness, and a
  security fix described in other words gets no hint;
- a merge's own changes: git's path-limited history shows the commits a merge brought, not a
  conflict resolution made in the merge;
- a commit that leaves the upstream's history (a force-pushed branch): its ledger entry stays,
  and nothing says it is gone.

Where it runs: through the user's runner, in its fetch sandbox, as everything third-party does
(README, "Runners"). It fetches git history only and runs nothing it fetches, so the workstation
would be safe in practice; the runner is used so the rule stays one rule ("third-party content
lives where the runner puts it"), because the fetch sandbox grants exactly what this needs (the
internet, no private network, writes only its own PORT_SRC), and because whole histories of
apache/arrow and protobuf are gigabytes the workstation does not need. The workstation reads
upstream.json and the port's own files, and sends text.

Output: a whole bare clone per upstream repository in watch's PORT_SRC (its places keyed by
the name `watch`) on the runner's machine, and the report on stdout. That directory is a cache: shared by every port that names a
repository, fetched again on each run, rebuildable from upstream.json alone, and marked so
(CACHEDIR.TAG, and a .gitignore of `*`). It lives as long as watch.py runs on that machine;
--prune ends it, in the same sandbox that wrote it, and the next report clones again. --check
runs nothing and writes nothing.
"""
import argparse
import datetime as dt
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves this directory off the path
from portkit import ledger
from portkit import runner as runners
from portkit.strictjson import load as strict_load

# The runner keys its places by a port's name; watch's own are keyed by this one, so its clones
# are its PORT_SRC and it touches no port's directories.
NAME = 'watch'
ROLES = ('ported-from', 'format-spec', 'reference', 'conformance-suite', 'test-data', 'bench-data')
KEYS = {'repo', 'tag', 'commit', 'licence', 'licence_file', 'roles', 'stable', 'branch', 'note', 'modules', 'copies',
        'reads'}
# An upstream that is a file, not a repository (a corpus's zip): pinned by its SHA-256, read in
# place, never watched; a new version is found by hand.
ARCHIVE_KEYS = {'url', 'sha256', 'licence', 'licence_file', 'roles', 'note', 'reads'}
HEX64 = re.compile(r'[0-9a-f]{64}')
HEX40 = re.compile(r'[0-9a-f]{40}')
SHORT = 9


def is_archive(u):
    return 'url' in u


def archive_faults(u):
    """What is wrong with an archive's entry: a file pinned by its SHA-256."""
    faults = [f'unknown key {k!r} (an archive holds {sorted(ARCHIVE_KEYS)})' for k in sorted(set(u) - ARCHIVE_KEYS)]
    faults += [f'missing {k!r}' for k in ('url', 'sha256', 'licence', 'licence_file', 'roles') if k not in u]
    if not str(u.get('url', '')).startswith('https://'):
        faults.append('url must be https')
    if not HEX64.fullmatch(str(u.get('sha256', ''))):
        faults.append('sha256 must be the full 64-character hash')
    roles = u.get('roles', [])
    if not isinstance(roles, list) or not roles or any(r not in ('format-spec', 'test-data', 'bench-data', 'conformance-suite')
                                                       for r in roles):
        faults.append('an archive is read, not followed: roles from format-spec, test-data, bench-data, conformance-suite')
    return faults


def entry_faults(u):
    """What is wrong with one upstream's entry, as sentences; none when it is sound."""
    if not isinstance(u, dict):
        return ['not an object']
    if is_archive(u):
        return archive_faults(u)
    faults = [f'unknown key {k!r}' for k in sorted(set(u) - KEYS)]
    faults += [f'missing {k!r}' for k in ('repo', 'commit', 'licence', 'licence_file', 'roles') if k not in u]
    if not HEX40.fullmatch(str(u.get('commit', ''))):
        faults.append('commit must be the full 40-character hash')
    if 'tag' not in u:
        faults.append("missing 'tag' (null when the upstream has no releases)")
    roles = u.get('roles', [])
    if not isinstance(roles, list) or not roles or any(r not in ROLES for r in roles):
        faults.append(f'roles must be a non-empty list from {ROLES}')
    if ('stable' in u) == ('branch' in u):
        faults.append("exactly one of 'stable' (a release-tag pattern) or 'branch' (no releases)")
    faults += stable_faults(u)
    faults += [f'{k} must be an object' for k in ('modules', 'copies', 'reads') if k in u and not isinstance(u[k], dict)]
    faults += [f'modules[{ours!r}] must be a non-empty list of upstream paths'
               for ours, theirs in (u.get('modules') or {}).items()
               if not isinstance(theirs, list) or not theirs or not all(isinstance(t, str) for t in theirs)]
    return faults


def stable_faults(u):
    """What is wrong with the entry's `stable` pattern, if it has one."""
    if 'stable' not in u:
        return []
    try:
        pat = re.compile(u['stable'])
    except re.error as e:
        return [f'stable is not a regular expression: {e}']
    faults = [] if pat.groups else ['stable needs one group per version number, to order releases']
    if u.get('tag') is not None and not pat.fullmatch(u['tag']):
        faults.append(f"the tag {u['tag']!r} does not match stable")
    return faults


def validate(doc, path):
    """The upstreams, or exit naming every fault in the file."""
    ups = doc.get('upstreams') if isinstance(doc, dict) else None
    if set(doc) != {'upstreams'} or not isinstance(ups, dict) or not ups:
        sys.exit(f'{path}: the top level is one key, "upstreams", an object of one or more upstreams')
    faults = [f'{name}: {f}' for name, u in ups.items() for f in entry_faults(u)]
    if faults:
        sys.exit(f'{path}:\n  ' + '\n  '.join(faults))
    return ups


def check_port(port, ups):
    """Each mapped file of ours exists and names its source at the pin: the upstream's short
    commit in the file, or in its directory's README.md for a file that cannot carry a header."""
    bad = []
    for name, u in ups.items():
        if is_archive(u):
            continue
        short = u['commit'][:SHORT]
        for ours in [*u.get('modules', {}), *u.get('copies', {})]:
            f = port / ours
            if not f.is_file():
                bad.append(f'{ours}: no such file (named by {name})')
                continue
            text = f.read_bytes()
            readme = f.parent / 'README.md'
            if short.encode() not in text and not (readme.is_file() and short in readme.read_text()):
                bad.append(f'{ours}: names no source at {name} {short} (in its header, or its README.md)')
    return bad


# Terms that ask for no text of theirs beside ours: the port's own licence, and no copyright.
NO_TEXT = re.compile(r'(^|\bOR )Apache-2\.0($| OR\b)|public domain|not subject to copyright', re.I)


def uncredited(port, ups):
    """What the port owes an upstream whose content its files follow (`modules`, `copies`) and does not
    show (README, m9): OWNER/NAME in NOTICE, and LICENSE.KEY, in any directory, where we read its code and
    its licence asks for its text. Whether NOTICE gives the right copyright line is for a person."""
    notice = (port / 'NOTICE').read_text().lower() if (port / 'NOTICE').is_file() else ''
    bad = []
    for name, u in ups.items():
        if is_archive(u) or not (u.get('modules') or u.get('copies')):
            continue
        host, _, path = u['repo'].removeprefix('https://').removesuffix('.git').partition('/')
        known_as = path if host == 'github.com' else name
        if not re.search(rf'(?<![\w.-]){re.escape(known_as.lower())}(?![\w-])', notice):
            bad.append(f'NOTICE: does not name {known_as}, whose content our files follow')
        if set(u['roles']) & {'ported-from', 'reference'} and not NO_TEXT.search(u['licence']) \
                and not any(f.is_file() for f in port.rglob(f'LICENSE.{name}')):
            bad.append(f'LICENSE.{name}: missing; our files follow its code, under {u["licence"]}')
    return bad


def clone_dir(watch, repo):
    """The bare clone's path on the machine: PORT_SRC/HOST/OWNER/NAME.git, keyed by `watch`."""
    m = re.fullmatch(r'https://([\w.-]+)/([\w.-]+)/([\w.-]+?)(?:\.git)?', repo)
    if not m:
        sys.exit(f'{repo}: watch reads https://HOST/OWNER/NAME repositories only')
    return f'{watch}/{m[1]}/{m[2]}/{m[3]}.git'


GIT = "git -c safe.directory='*'"


def mark(watch):
    """Make the cache directory and its markers: the Cache Directory Tagging Specification's
    tag, which backups and sweeps read as rebuildable, and a .gitignore that keeps it out of any
    repository it lands in."""
    return (f"mkdir -p {watch}\n"
            f"[ -e {watch}/CACHEDIR.TAG ] || printf '%s\\n' 'Signature: 8a477f597d28d172789f06886806bc55' "
            f"'# cinch-ports watch.py: bare clones of upstream repositories, rebuilt by its next run; "
            f"watch.py --prune removes them.' > {watch}/CACHEDIR.TAG\n"
            f"[ -e {watch}/.gitignore ] || echo '*' > {watch}/.gitignore")


def prune_script(watch):
    """Remove the cache's contents; the next report fills it again."""
    return (f"set -e\n[ -d {watch} ] || {{ echo 'no {watch}'; exit 0; }}\ndu -sh {watch} 2>/dev/null || true\n"
            f"find {watch} -mindepth 1 -delete\necho 'pruned {watch}'")


def fetch_script(watch, ups):
    """Fetch every upstream into its bare clone, then print what selecting a target needs."""
    lines = ['set -e', mark(watch)]
    for name, u in ups.items():
        if is_archive(u):
            continue
        d, r = clone_dir(watch, u['repo']), shlex.quote(u['repo'])
        lines += [
            f'[ -d {d} ] || {{ mkdir -p {d} && {GIT} init -q --bare {d}; }}',
            f"{GIT} -C {d} fetch -q --prune --prune-tags --force {r} '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*'",
            f"h=$({GIT} -C {d} ls-remote --symref {r} HEAD | sed -n 's|^ref: refs/heads/\\([^\\t]*\\)\\tHEAD$|\\1|p')",
            f'printf "HEAD\\t%s\\t%s\\t%s\\n" {shlex.quote(name)} "$h" "$({GIT} -C {d} rev-parse "refs/heads/$h")"',
            (f"{GIT} -C {d} for-each-ref refs/tags --format='%(refname:short)%09%(*objectname)%09%(objectname)'"
             f" | sed 's|^|TAG\\t{name}\\t|'"),
        ]
    return '\n'.join(lines)


def query_script(queries):
    """One block per query: a marker line, then git's answer. A query is (key, clone, args)."""
    out = ['set +e', 'err=$(mktemp)']
    for key, d, args in queries:
        out.append(f'echo {shlex.quote("@@ " + key)}')
        out.append(f"{GIT} -C {d} {shlex.join(args)} 2>$err || sed 's/^/!! /' $err")
    return '\n'.join(out)


def run(r, target, script):
    """`script`'s output, run in the runner's fetch sandbox."""
    code, out = r.run(target, NAME, '', 'fetch', script, {}, capture=True)
    if code:
        sys.exit(f'{r.machine(target)}: watch failed ({code})\n{out or ""}')
    return out


def version(pattern, tag):
    """`tag`'s numbers, to order it by, or None where `pattern` does not match it; an optional group it lacks is 0."""
    m = re.fullmatch(pattern, tag)
    return tuple(int(g or 0) for g in m.groups()) if m else None


def blocks(text):
    """The query script's output, by marker."""
    got, key = {}, None
    for line in text.splitlines():
        if line.startswith('@@ '):
            key = line[3:]
            got[key] = []
        elif key is not None:
            got[key].append(line)
    return got


def mapped_paths(u):
    """Every upstream path the entry names, once each."""
    return sorted({p for ps in u.get('modules', {}).values() for p in ps}
                  | set(u.get('copies', {}).values()) | set(u.get('reads', {})))


def fetch_all(r, target, watch, ups):
    """Fetch every upstream; its default branch and head, and its tags with their commits."""
    heads, tags = {}, {}
    for line in run(r, target, fetch_script(watch, ups)).splitlines():
        kind, name, *rest = line.split('\t')
        if kind == 'HEAD':
            heads[name] = (rest[0], rest[1])
        elif kind == 'TAG':
            tag, peeled, obj = rest
            tags.setdefault(name, {})[tag] = peeled or obj
    return heads, tags


def target_of(name, u, head, tags, to):
    """The revision to compare the pin with, its label, and notes for the report."""
    branch, head_commit = head
    notes = []
    if u.get('tag') is not None:
        now = tags.get(u['tag'])
        if now != u['commit']:
            shown = now[:SHORT] if now else 'nothing'
            notes.append(f"tag {u['tag']} now names {shown}, not the pin: the commit stays the identity")
    if to:
        notes.append(f'target set by --to {to}, not a stable release')
        return (head_commit, f'{branch} head', notes) if to == 'HEAD' else (to, to, notes)
    if 'branch' in u:
        return head_commit, f'{branch} head', notes
    stable = [(version(u['stable'], t), t, c) for t, c in tags.items() if version(u['stable'], t)]
    if not stable:
        sys.exit(f'{name}: no tag matches its stable pattern')
    _, tag, commit = max(stable)
    return commit, f'newest stable {tag}', notes


def queries_for(watch, name, u, target, head_commit, past):
    """Every git question the report asks of one upstream, as (key, clone, args)."""
    d, pin = clone_dir(watch, u['repo']), u['commit']
    log = ['log', '--abbrev=9', '--format=%h %cs %s', f'{pin}..{target}', '--']
    qs = [('pin', ['log', '-1', '--abbrev=9', '--format=%h %cs', pin]),
          ('target', ['log', '-1', '--abbrev=9', '--format=%h %cs', target]),
          ('count', ['rev-list', '--count', f'{pin}..{target}'])]
    if past:
        qs.append(('past', ['rev-list', '--count', f'{target}..{head_commit}']))
    for p in mapped_paths(u):
        qs.append((f'at-pin {p}', ['ls-tree', '--name-only', pin, '--', p.rstrip('/')]))
        qs.append((f'at-target {p}', ['ls-tree', '--name-only', target, '--', p.rstrip('/')]))
    qs += [(f'log {ours}', [*log, *theirs]) for ours, theirs in u.get('modules', {}).items()]
    qs += [(f'log {ours}', [*log, theirs]) for ours, theirs in u.get('copies', {}).items()]
    qs += [(f'log {theirs}', [*log, theirs]) for theirs in u.get('reads', {})]
    return [(f'{name}\t{key}', d, args) for key, args in qs]


def report(name, u, branch, label, notes, ans):
    """One upstream's part of the report, from the answers `ans(key)` gives."""
    print(f"\n## {name} ({', '.join(u['roles'])}): {u['repo']}")
    first = {k: (ans(k) or ['?'])[0] for k in ('pin', 'target', 'count')}
    print(f"pin {u.get('tag') or '(no tag)'} {first['pin']}; {label} {first['target']}; "
          f"{first['count']} commits between")
    if ans('past'):
        print(f"{branch} is {ans('past')[0]} commits past {label.split()[-1]} (--to HEAD lists them)")
    for n in notes:
        print(f'! {n}')
    for p in mapped_paths(u):
        if not ans(f'at-pin {p}'):
            print(f'! {p}: not at the pin (fix upstream.json)')
        elif not ans(f'at-target {p}'):
            print(f'! {p}: gone at the target (renamed or removed: find where it went)')
    sections = [('module', ours, ', '.join(theirs)) for ours, theirs in u.get('modules', {}).items()]
    sections += [('copy', ours, theirs) for ours, theirs in u.get('copies', {}).items()]
    sections += [('read', theirs, reader) for theirs, reader in u.get('reads', {}).items()]
    quiet = []
    for kind, key, about in sections:
        commits = ans(f'log {key}')
        if not commits:
            quiet.append(key)
            continue
        arrow = f'({about})' if kind == 'read' else f' <- {about}'
        print(f'\n{kind} {key} {arrow}: {len(commits)} to consider')
        print('\n'.join(f'  {c}' for c in commits))
    if quiet:
        print(f"\nunchanged: {', '.join(quiet)}")


def under(f, p):
    """Whether the upstream file `f` lies at or under the mapped path `p`."""
    return f == p.rstrip('/') or f.startswith(p.rstrip('/') + '/')


def ours_for(port, u, files):
    """Our files a commit lands on: each module or copy whose upstream paths it touched, and for
    a read, the reader named first in its description, when that is a file of the port."""
    out = [ours for ours, theirs in u.get('modules', {}).items() if any(under(f, t) for f in files for t in theirs)]
    out += [ours for ours, theirs in u.get('copies', {}).items() if any(under(f, theirs) for f in files)]
    for theirs, reader in u.get('reads', {}).items():
        m = re.match(r'[\w./-]+', reader)
        if m and (port / m[0]).is_file() and any(under(f, theirs) for f in files):
            out.append(m[0])
    return list(dict.fromkeys(out))


def ledger_queries(watch, name, u, e, stable_rev):
    """The git questions that keep one upstream's ledger: the mapped commits from `since` to the
    stable target, with their files; those whose message mentions security; and the mapped
    commits the pin already contains, which may not stay pending."""
    d, paths = clone_dir(watch, u['repo']), [p.rstrip('/') for p in mapped_paths(u)]
    since = e['since'] if e else u['commit']
    qs = [('led-log', ['log', '--reverse', '--no-renames', '--format=@%H%x09%cs%x09%s', '--name-only',
                       f'{since}..{stable_rev}', '--', *paths]),
          ('led-sec', ['log', '--format=%H', '-i', '-E', f'--grep={ledger.SECURITY_GREP}',
                       f'{since}..{stable_rev}', '--', *paths]),
          ('led-pin', ['log', '--format=%H', f'{since}..{u["commit"]}', '--', *paths])]
    return [(f'{name}\t{key}', d, args) for key, args in qs]


def parse_log(lines):
    """`led-log`'s answer: (commit, date, subject, files) per commit, oldest first."""
    out = []
    for line in lines:
        if line.startswith('@') and len(line) > 41 and ledger.HEX40.fullmatch(line[1:41]):
            commit, date, subject = line[1:].split('\t', 2)
            out.append((commit, date, subject, []))
        elif line.strip() and out:
            out[-1][3].append(line.strip())
    return out


def fill(port, u, e, ans, today):
    """Append each mapped commit the ledger lacks, as pending and untriaged, and confirm the pin
    when nothing it contains is still pending. Returns (entry, appended, blocked commits)."""
    e = e or {'since': u['commit'], 'pin_checked': u['commit'], 'commits': [], 'at_pin': []}
    known = {c.get('commit') for c in e['commits']}
    security = set(ans('led-sec'))
    new = []
    for commit, date, subject, files in parse_log(ans('led-log')):
        if commit in known:
            continue
        paths = sorted({f for f in files if any(under(f, p) for p in mapped_paths(u))})
        entry = {'commit': commit, 'subject': subject, 'date': date, 'paths': paths,
                 'ours': ours_for(port, u, paths), 'class': None,
                 'hint': ledger.hint(subject, commit in security), 'disposition': 'pending', 'recorded': today}
        if entry['hint'] is None:
            del entry['hint']
        new.append(entry)
    e['commits'] = sorted(e['commits'] + new, key=lambda c: c.get('date', ''))
    in_pin = set(ans('led-pin'))
    blocked = [c for c in e['commits'] if c.get('commit') in in_pin and c.get('disposition') == 'pending']
    e['pin_checked'] = None if blocked else u['commit']
    return e, new, blocked


def ledger_report(name, e, new, blocked, today):
    """One upstream's ledger lines: what was appended, what blocks the pin, what waits."""
    pend = [x for k in ('commits', 'at_pin') for x in e[k] if x.get('disposition') == 'pending']
    untriaged = [x for x in pend if x.get('class') is None]
    oldest = min((x['recorded'] for x in pend), default=None)
    age = f', oldest recorded {oldest} ({(today - dt.date.fromisoformat(oldest)).days} days)' if oldest else ''
    print(f'\nledger {name}: {len(new)} appended; {len(pend)} pending, {len(untriaged)} untriaged{age}')
    held = {c['commit'] for c in blocked}
    if blocked:
        print(f"! {len(blocked)} pending commits are already in the pin (* below): decide each and run watch "
              f"again; until then the pin is unconfirmed and --check fails")
    order = {c: i for i, c in enumerate(ledger.CLASSES)}
    def rank(x):
        return (order.get(x.get('class') or (x.get('hint') or 'z').split(':')[0], 9), x['recorded'])
    for x in sorted(pend, key=rank):
        if x.get('class') is not None and x.get('commit') not in held:
            continue
        label = x['commit'][:SHORT] if 'commit' in x else x.get('id', '')
        state = 'untriaged' if x.get('class') is None else x['class']
        print(f"  {'*' if x.get('commit') in held else ' '} {state} {label} {x.get('date', '')} "
              f"{x.get('subject', x.get('what', ''))}{'  [' + x['hint'] + ']' if x.get('hint') else ''}")


def watch_dir(r, target):
    return r.places(target, NAME)['PORT_SRC']


def prune(args):
    """Empty watch's cache on the target's machine, in the sandbox that wrote it, and exit."""
    r = runners.load(args.runner)
    target = r.pick(args.target)
    code, _ = r.run(target, NAME, '', 'fetch', prune_script(watch_dir(r, target)), {})
    sys.exit(code)


def load_ledger(port, ups):
    """The port's ledger, or a new one; a ledger with faults watch would not mend stops the run."""
    path = port / ledger.NAME
    if not path.is_file():
        return {'upstreams': {}}
    doc = strict_load(path)
    bad = ledger.faults(doc, ups, port, pins=False)
    if bad:
        sys.exit(f'{path}: mend it first (watch only appends):\n  ' + '\n  '.join(bad))
    return doc


def write_ledger(port, led, today):
    """Write the ledger in its one byte form, if it changed, and print the port's figures."""
    path, text = port / ledger.NAME, ledger.dumps(led)
    if not path.is_file() or path.read_text() != text:
        path.write_text(text)
    f = ledger.figures(led, today)
    oldest = '-' if f['oldest_pending_days'] is None else f['oldest_pending_days']
    print(f"\n{ledger.NAME}: {f['pending']} pending, {f['untriaged']} untriaged, oldest pending {oldest} days")


def plan_queries(watch, ups, heads, tags, to, led, kept):
    """Each upstream's target and notes, and every git question the report and ledger ask."""
    plan, queries = {}, []
    for name, u in ups.items():
        rev, label, notes = target_of(name, u, heads[name], tags.get(name, {}), to)
        plan[name] = (label, notes)
        queries += queries_for(watch, name, u, rev, heads[name][1], past=not to and 'stable' in u)
        if name in kept:
            queries += ledger_queries(watch, name, u, led['upstreams'].get(name), rev)
    return plan, queries


def report_upstream(port, name, u, branch, plan, got, led, kept, today):
    """One upstream's report, and its ledger kept if it is followed."""
    def ans(key):
        return [x for x in got.get(f'{name}\t{key}', []) if not x.startswith('!! ')]
    report(name, u, branch, *plan, ans)
    if name in kept:
        e, new, blocked = fill(port, u, led['upstreams'].get(name), ans, today.isoformat())
        led['upstreams'][name] = e
        ledger_report(name, e, new, blocked, today)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('port', type=Path, nargs='?', help="a port's checkout, holding upstream.json")
    ap.add_argument('--to', metavar='REV',
                    help='compare every upstream with this revision of its clone instead of the newest stable '
                         'release; HEAD is the default branch (reads)')
    ap.add_argument('--check', action='store_true',
                    help='check upstream.json, that each mapped file names its source, and that NOTICE and LICENSE.* '
                         'credit it; runs nothing (reads)')
    ap.add_argument('--prune', action='store_true',
                    help="remove the clones from the target's machine, where watch.py no longer runs "
                         "(writes watch's PORT_SRC)")
    runners.add_arguments(ap)
    args = ap.parse_args()
    if args.prune:
        prune(args)
    if args.port is None:
        ap.error('a port is required, except with --prune')
    port = args.port.resolve()
    ups = validate(strict_load(port / 'upstream.json'), port / 'upstream.json')
    bad = check_port(port, ups) + [f'{ledger.NAME}: {f}' for f in ledger.check(port)]
    if args.check:
        bad += uncredited(port, ups)
        print('\n'.join(bad) or f'{port.name}: upstream.json and every mapped file agree, and each upstream they follow is credited')
        sys.exit(1 if bad else 0)

    archives = {n: u for n, u in ups.items() if is_archive(u)}
    ups = {n: u for n, u in ups.items() if not is_archive(u)}
    r = runners.load(args.runner)
    target = r.pick(args.target)
    watch = watch_dir(r, target)
    heads, tags = fetch_all(r, target, watch, ups) if ups else ({}, {})
    led = load_ledger(port, ups)
    kept = [n for n in ledger.followed(ups) if not args.to]
    plan, queries = plan_queries(watch, ups, heads, tags, args.to, led, kept)
    got = blocks(run(r, target, query_script(queries))) if queries else {}

    today = dt.datetime.now(tz=dt.UTC).date()
    print(f'# {port.name}: upstream changes since the pins in upstream.json')
    for line in bad:
        print(f'! {line}')
    for line in sorted({x[3:] for lines in got.values() for x in lines if x.startswith('!! ')}):
        print(f'! git: {line}')
    for name, u in ups.items():
        report_upstream(port, name, u, heads[name][0], plan[name], got, led, kept, today)
    for name, u in archives.items():
        print(f"\n## {name} ({', '.join(u['roles'])}): {u['url']}")
        print(f"archive pinned by SHA-256 {u['sha256'][:16]}...; not watched: a new version is found by hand")
    if args.to:
        print(f'\n{ledger.NAME} not written: --to looks past the stable target, and the ledger holds releases only')
    elif kept:
        write_ledger(port, led, today)


if __name__ == '__main__':
    main()
