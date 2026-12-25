#!/usr/bin/env python3
"""Run a port's steps through the user's runner (README, "port.json" and "Runners").

    python3 ../cinch-ports/run.py --list                  # the port's steps, from port.json
    python3 ../cinch-ports/run.py test                    # one step
    python3 ../cinch-ports/run.py compare --target vm1    # on that machine; with no target, placed by load
    python3 ../cinch-ports/run.py entry -- probe.cinch    # arguments after -- go to the step's script
    python3 ../cinch-ports/run.py --sh 'ls bench'         # any shell line in the shipped tree (a probe)
    python3 ../cinch-ports/run.py compare --attach RUN --target vm1   # takes up a run whose client went away

Run in a port's checkout (or name it with -C). Each run ships the files port.json names, and
those of its sources, as one tree to the runner's machine, runs the step's script there in the
step's sandbox, and brings back what the step's `bring_back` lists: a record into
bench/results/ named by its date and machine (a product: commit it), a file into the
directory given. The workstation runs nothing it shipped.
"""
import argparse
import io
import json
import os
import re
import secrets
import shlex
import signal
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I leaves this directory off the path
from portkit import runner as runners
from portkit.port import DEPS, Port


def bring_back(r, target, port, step, places):
    """Take each of the step's `bring_back` files from PORT_OUT into the port; a status."""
    status = 0
    for b in step.get('bring_back', []):
        remote = f"{places['PORT_OUT']}/{b['from']}"
        got = r.take(target, remote)  # PORT_OUT is this checkout's lane's alone
        if got is None:
            print(f'{port.name}: nothing to bring back at {remote}', file=sys.stderr)
            status = status or 1
            continue
        dest = port.root / b['to']
        if b.get('as') == 'tar':  # a .tar.gz the step made, unpacked into the directory `to`
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(fileobj=io.BytesIO(got), mode='r:gz') as tar:
                tar.extractall(dest, filter='data')
            print(f'brought back: {dest.relative_to(port.root)}/')
            continue
        if b.get('as', 'file') == 'record':
            ctx = json.loads(got)['context']
            dest = dest / f"{ctx['date'][:16].replace(':', '')}-{ctx['machine']}.json"
        elif b['to'].endswith('/'):
            dest = dest / Path(b['from']).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(got)
        print(f'brought back: {dest.relative_to(port.root)}')
    return status


class Left(BaseException):
    """This client is told to end (SIGTERM, SIGHUP) while the machine holds its run."""


def left(*_):
    raise Left


def collect(r, target, port, step, run_id, keep, follow):
    """follow() for the step's status, then what it brings back; a status. The run's tree and output go, unless
    `keep`, or the machine goes on with the run without this client."""
    machine, places = r.machine(target), r.places(target, port.name, port.lane(), run_id)
    goes_on = False
    try:
        try:
            code = follow()
            goes_on = code == runners.SSH_LOST and r.holds(target, step['sandbox'])
        except Left:
            goes_on = True
        if goes_on:
            print(f'{machine}: this client was cut off; run {run_id} goes on there, unless it was stopped', file=sys.stderr)
            return 75
        if code == runners.SSH_LOST:
            sys.exit(f'{machine}: the connection was lost')
        if code in (0, runners.UNHELD) and step['script']:
            code = bring_back(r, target, port, step, places) or code
        return code
    finally:
        if keep:
            print(f"kept on {machine}: {places['PORT_TREE']} {places['PORT_OUT']}", file=sys.stderr)
        elif not goes_on:
            r.clean(target, port.name, port.lane(), run_id)


def uses_compiler(line):
    """Whether a run needs the lane's compilers: a step does, and so does a --sh LINE that names one of
    their places ($CINCH...) or a step's script. Any other line is a look at a machine and always goes."""
    return not line or bool(re.search(r'CINCH|\bsteps/', line))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('step', nargs='?', help="a step port.json names")
    ap.add_argument('args', nargs='*', help="after --, arguments to the step's script")
    ap.add_argument('-C', dest='port', type=Path, default=Path('.'), help='the port checkout (default: here)')
    ap.add_argument('--list', action='store_true', help="list the port's steps and exit (reads)")
    ap.add_argument('--names', nargs='?', const='', metavar='RENAMES',
                    help="report the port's old standard-library names, .cinch files included (reads): "
                         "portkit/oldnames.py with the lane's Stage 3 tree's tooling/codemod/renames.json, "
                         "or the file RENAMES (README, n9)")
    ap.add_argument('--sh', metavar='LINE', help='run LINE in the shipped tree, in the build sandbox (a probe)')
    ap.add_argument('--fetch-sandbox', action='store_true', help='with --sh: the fetch sandbox instead')
    ap.add_argument('--root', metavar='NAME',
                    help="run the step, or --sh's LINE, with the directory NAME of this checkout's PORT_CACHE as its whole file "
                         "system, read-only: a test on a system that never had Cinch (README, h7)")
    ap.add_argument('--window', choices=['open', 'close', 'status'],
                    help="open or close (with --for) the target's timing window, holding or freeing its builds "
                         "(writes), or report it: 'open OWNER SINCE' and exit 0, or 'closed' and exit 1 (reads)")
    ap.add_argument('--for', dest='window_for', metavar='NAME', help='with --window open|close: the window\'s owner')
    ap.add_argument('--window-id', metavar='NAME', default=os.environ.get('CINCH_PORTS_WINDOW'),
                    help='the window a timing step runs in, for a record that may be reviewed (default: $CINCH_PORTS_WINDOW); '
                         'without one a timing step runs as a build on any machine, its record Preliminary')
    ap.add_argument('--stop', nargs='?', const='', metavar='RUN|all',
                    help="stop the run RUN of this checkout (its id, printed when it starts), or with `all` every run of it, "
                         "whoever started them: the step, running or queued, and nothing of another checkout's (writes)")
    ap.add_argument('--attach', metavar='RUN',
                    help="take up this checkout's run RUN, whose client went away, on --target: its output from the start, and "
                         "with its step named, what the step brings back. For a machine that holds its jobs, which the run said")
    ap.add_argument('--keep', action='store_true',
                    help="leave this run's tree and output on the machine, and print where (removed after a day)")
    ap.add_argument('--unpinned', action='append', default=[], metavar='SOURCE',
                    help='compile SOURCE from its checkout though it does not stand at the rev its git package '
                         'pins, clean; the record says which commit was compiled (repeatable)')
    ap.add_argument('--source', action='append', default=[], metavar='NAME=PATH',
                    help='where a source port.json names is checked out (default: beside the port)')
    runners.add_arguments(ap)
    args = ap.parse_args()
    if args.window:
        r = runners.load(args.runner)
        return r.window(r.pick(args.target, timing=True), args.window, args.window_for)
    sources = dict(s.split('=', 1) for s in args.source)
    port = Port(args.port, sources)
    if args.stop is not None:
        if not args.stop:
            sys.exit("--stop needs the run's id, printed when it started, or `all`: every run of this checkout, another "
                     "session's too")
        one = None if args.stop == 'all' else args.stop
        r = runners.load(args.runner)
        # A run may be on any machine placement chose, so with no target every machine is asked.
        code = lost = 0
        targets = [r.pick(args.target)] if args.target else list(r.targets())
        for target in targets:
            try:
                got, out = r.stop(target, port.name, port.lane(), one)
            except NotImplementedError:
                sys.exit(f'{r.machine(target)}: this runner cannot stop a run (README, "Runners", h3)')
            if one and out.strip() and got == 0 and r.holds(target, 'build'):
                r.clean(target, port.name, port.lane(), one)   # its client may have left it there
            if got == runners.SSH_LOST:
                print(f'{r.machine(target)}: does not answer, so whether a run of this checkout is there is unknown', file=sys.stderr)
                lost += 1
                continue
            print(out.strip() or f'{r.machine(target)}: nothing of this checkout was running', file=sys.stderr)
            code = code or got
        # A machine named must answer; with none named, one that does not is passed over.
        return code or (runners.SSH_LOST if lost and (args.target or lost == len(targets)) else 0)
    if args.names is not None:
        return old_names(args, port)
    if args.list:
        for name, s in port.steps.items():
            print(f"{name:14} {s['sandbox']:6}{' timing' if s.get('timing') else ''} {s['help']}")
        return 0
    if args.attach:
        if not args.target or (args.step and args.step not in port.steps):
            ap.error('--attach takes the --target the run is on, and the step it runs, by its name in port.json')
        r = runners.load(args.runner)
        target = r.pick(args.target)
        if not r.holds(target, 'build'):
            sys.exit(f'{r.machine(target)}: holds no run whose client went away')
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, left)
        step = port.steps[args.step] if args.step else {'sandbox': 'build', 'script': None}
        return collect(r, target, port, step, args.attach, args.keep,
                       lambda: r.attach(target, port.name, port.lane(), args.attach))
    if args.sh:
        step = {'sandbox': 'fetch' if args.fetch_sandbox else 'build', 'script': None}
    elif args.step in port.steps:
        step = port.steps[args.step]
    else:
        ap.error(f"give a step ({', '.join(port.steps)}) or --sh")
    if args.step in ('exports-check', 'package', 'exports') and 'exports' in port.doc:
        port.lint_exports()
    # Read before any machine is picked: a source off its pin refuses the run here.
    sources = json.dumps(port.source_commits(args.unpinned), separators=(',', ':'))
    r = runners.load(args.runner)
    # A timing step runs as timing only when it names a window: then it goes to a machine with
    # the timing role, inside that window, and its record may be reviewed. Named none, it runs
    # as a build on any machine, and its record is directional (Preliminary).
    timing = bool(step.get('timing')) and bool(args.window_id)
    target = r.pick(args.target, timing=timing, place=True)
    # Placement asks this of every machine; a named one is asked here, before anything ships or waits.
    if args.target not in (None, 'any') and step['sandbox'] == 'build' and uses_compiler(args.sh) and (why := r.refusal(target, timing)):
        sys.exit(f'refused before queueing: {why}')
    machine, lane = r.machine(target), port.lane()
    # Each run ships to a tree and an output of its own, so runs of one checkout overlap safely;
    # what a build reuses stays in the lane's PORT_CACHE.
    run_id = f'{os.getpid()}{secrets.token_hex(2)}'
    places = r.places(target, port.name, lane, run_id)
    print(f'{machine}: run {run_id} (run.py --stop {run_id} stops it)', file=sys.stderr)
    # SIGTERM and SIGHUP end a run as Ctrl-C does: the runner stops what it started. Where the machine holds the
    # run they end this client alone, once the tree is there.
    holds = r.holds(target, step['sandbox'])
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.default_int_handler)
    # The commit is read before the tree is packed, from the same checkout, and the tree goes to
    # this checkout's lane only: the record names the commit that was built.
    env = {'PORT_NAME': port.name, 'PORT_COMMIT': port.commit(), 'PORT_COMMIT_TIME': port.commit_time(), 'PORT_MACHINE': machine, 'PORT_LANE': lane,
           'PORT_SOURCES': sources,
           'PORT_TIMING': '1' if timing else '0'}
    if (code := r.ship(target, port.name, lane, port.pack(), run=run_id)) != 0:
        sys.exit(f'{machine}: shipping the tree failed ({code})')
    script = args.sh or shlex.join(['bash', step['script'], *step.get('args', []), *args.args])
    if args.root is None and step['sandbox'] == 'build' and port.git_deps():
        script = f'bash {DEPS}/git-deps.sh && {script}'  # the store holds the git packages package.toml and .cinchlock name (README, "Git dependencies")
    if holds:
        named = f'{args.step} ' if step['script'] else ''
        print(f'{machine}: the run goes on if this client goes away; then: run.py {named}--attach {run_id} --target {target}', file=sys.stderr)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, left)
    return collect(r, target, port, step, run_id, args.keep,
                   lambda: r.run(target, port.name, lane, step['sandbox'], script, env, timing=timing,
                                 window=args.window_id, run=run_id, **({'root': args.root} if args.root is not None else {}))[0])


def old_names(args, port):
    """run.py --names: portkit/oldnames.py over the port, .cinch files included, against the
    renames table given, else the one in the Stage 3 tree on the machine, read through the
    runner's fetch sandbox, which takes no build slot."""
    check = [sys.executable, str(Path(__file__).resolve().parent / 'portkit' / 'oldnames.py'), '--code']
    if args.names:
        return subprocess.run([*check, '--renames', args.names, str(port.root)]).returncode
    r = runners.load(args.runner)
    target = r.pick(args.target)
    lane, run_id = port.lane(), f'{os.getpid()}{secrets.token_hex(2)}'
    if (code := r.ship(target, port.name, lane, port.pack(), run=run_id)) != 0:
        sys.exit(f'{r.machine(target)}: shipping the tree failed ({code})')
    try:
        code, table = r.run(target, port.name, lane, 'fetch', 'cat "$CINCH_STAGE3_TREE/tooling/codemod/renames.json"',
                            {}, capture=True, run=run_id)
    finally:
        r.clean(target, port.name, lane, run_id)
    if code != 0 or not table:
        sys.exit(f'{r.machine(target)}: no tooling/codemod/renames.json in its Stage 3 tree ({code})')
    with tempfile.NamedTemporaryFile('w', suffix='.json') as f:
        f.write(table)
        f.flush()
        return subprocess.run([*check, '--renames', f.name, str(port.root)]).returncode


if __name__ == '__main__':
    sys.exit(main())
