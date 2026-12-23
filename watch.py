#!/usr/bin/env python3
"""What upstream has changed, since a port's pins, in the code that port follows.

    python3 ../cinch-ports/watch.py .                 # report, on the runner's default machine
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
  `git show` on the runner's clone, or the commit on the upstream's site, is the reading.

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
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves this directory off the path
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
    if not isinstance(roles, list) or not roles or any(r not in ('test-data', 'bench-data', 'conformance-suite')
                                                       for r in roles):
        faults.append('an archive is read, not followed: roles from test-data, bench-data, conformance-suite')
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
    m = re.fullmatch(pattern, tag)
    return tuple(int(g) for g in m.groups()) if m else None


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


def watch_dir(r, target):
    return r.places(target, NAME)['PORT_SRC']


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('port', type=Path, nargs='?', help="a port's checkout, holding upstream.json")
    ap.add_argument('--to', metavar='REV',
                    help='compare every upstream with this revision of its clone instead of the newest stable '
                         'release; HEAD is the default branch (reads)')
    ap.add_argument('--check', action='store_true',
                    help='check upstream.json and that each mapped file names its source; runs nothing (reads)')
    ap.add_argument('--prune', action='store_true',
                    help="remove the clones from the target's machine, where watch.py no longer runs "
                         "(writes watch's PORT_SRC)")
    runners.add_arguments(ap)
    args = ap.parse_args()
    if args.prune:
        r = runners.load(args.runner)
        target = r.pick(args.target)
        code, _ = r.run(target, NAME, '', 'fetch', prune_script(watch_dir(r, target)), {})
        sys.exit(code)
    if args.port is None:
        ap.error('a port is required, except with --prune')
    port = args.port.resolve()
    ups = validate(strict_load(port / 'upstream.json'), port / 'upstream.json')
    bad = check_port(port, ups)
    if args.check:
        print('\n'.join(bad) or f'{port.name}: upstream.json and every mapped file agree')
        sys.exit(1 if bad else 0)

    archives = {n: u for n, u in ups.items() if is_archive(u)}
    ups = {n: u for n, u in ups.items() if not is_archive(u)}
    r = runners.load(args.runner)
    target = r.pick(args.target)
    watch = watch_dir(r, target)
    heads, tags = fetch_all(r, target, watch, ups) if ups else ({}, {})
    plan, queries = {}, []
    for name, u in ups.items():
        rev, label, notes = target_of(name, u, heads[name], tags.get(name, {}), args.to)
        plan[name] = (label, notes)
        queries += queries_for(watch, name, u, rev, heads[name][1], past=not args.to and 'stable' in u)
    got = blocks(run(r, target, query_script(queries))) if queries else {}

    print(f'# {port.name}: upstream changes since the pins in upstream.json')
    for line in bad:
        print(f'! {line}')
    for line in sorted({x[3:] for lines in got.values() for x in lines if x.startswith('!! ')}):
        print(f'! git: {line}')
    for name, u in ups.items():
        def ans(key, name=name):
            return [x for x in got.get(f'{name}\t{key}', []) if not x.startswith('!! ')]
        report(name, u, heads[name][0], *plan[name], ans)
    for name, u in archives.items():
        print(f"\n## {name} ({', '.join(u['roles'])}): {u['url']}")
        print(f"archive pinned by SHA-256 {u['sha256'][:16]}...; not watched: a new version is found by hand")


if __name__ == '__main__':
    main()
