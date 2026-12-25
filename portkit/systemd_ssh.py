"""A runner for Linux machines reached over ssh, each step a transient systemd unit run as a
user of its own (README, "Runners"). Configured, never edited: a user's runner file builds one
`SystemdSsh` from its own settings and names it `runner`.

    from portkit.systemd_ssh import SystemdSsh
    runner = SystemdSsh(
        machines={'vm1': {'machine': 'vm1', 'ssh': ['vm1.example'], 'resolvers': ['192.0.2.1']}},
        default='vm1', home='/var/lib/cinch-ports', user='cinch',
        cinch={'CINCH': ..., 'CINCH_STAGE3': ..., ...})

What it needs on the machine: systemd 255 or newer (PrivatePIDs), passwordless sudo for the
ssh login, a system user `user` owning `home`, git, and whatever the ports' steps call (cargo,
clang, python3). The sandboxes are the module README's two, as systemd properties:

- every unit: no new privileges, the file system read-only but for what it may write, home
  directories hidden, private /tmp and devices, kernel tunables, modules and cgroups
  protected, no namespaces, no capabilities, `Slice=` the user's slice;
- fetch: `IPAddressDeny=` every private and link-local range, `IPAddressAllow=` the machine's
  resolvers (the one private address a download needs: the machine's own firewall should hold
  that to port 53); writes PORT_SRC, PORT_TREE and `fetch_writable`;
- build: `PrivateNetwork=yes`; writes PORT_TREE, PORT_OUT, PORT_CACHE and `build_writable`;
  holds one of the machine's build slots while it runs, when `slots_file` is given (a file
  holding how many builds may run at once), so a wait for one is normal.

A build step may instead run with another system's files as its root (`run.py --root NAME`; README,
h7): `rooted` gives the properties it adds to the build sandbox's, all of which stay.

Where things live, under `home`: work/PORT-tree-LANE and work/PORT-out-LANE (working state,
replaced each run), target/PORT-LANE (the port's cache) and src/PORT (its fetched sources, keyed
by their pins, shared by every checkout). The lane, which the driver derives from the port's
checkout (README, "Lanes"), keeps two checkouts sharing a machine apart.

Roles: each machine does builds, timing, or both (`roles`). A step port.json marks `timing`
goes only to a machine with the timing role, and with `window_file` given, only inside a timing
window opened for it: a window has an owner, a label given when it is opened (`run.py --window
open --for NAME`), and admits only timing steps that name it (`--window-id NAME`, or
CINCH_PORTS_WINDOW); a timing step naming another waits for that window to close. While one is
open, every other step for
that machine, a fetch among them, waits before it starts, and opening one waits for the builds already running to
finish, though not for a fetch. So the machine is quiet for the timing and for nothing else, and which machine does what
is the user's configuration, never the kit's.

A machine whose jobs another scheduler admits (Slurm, for one) gives the runner that scheduler's
two shell lines, `queue` and `unqueue`: a build step then waits for its room there, after any
timing window. The scheduler starts the unit with CINCH_ROOM set, and such a step takes no
build slot. A step that was never given room, or was stopped at a limit it had asked for, exits
75: no verdict on the port.

Each step's unit is named `cinch-ports-PORT-LANE-PID`, so one whose driver was killed is found
with `systemctl list-units 'cinch-ports-*'`; the driver stops its own unit when interrupted.
"""
import os
import re
import shlex
import subprocess
import sys

from portkit.runner import SSH_LOST, Runner

PRIVATE = ('10.0.0.0/8', '100.64.0.0/10', '169.254.0.0/16', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7', 'fe80::/10')
WINDOW_ID = re.compile(r'[A-Za-z0-9._-]{1,64}')
ROOT_NAME = re.compile(r'(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
# A step in a root of its own runs in room its scheduler gave, or not at all: it sees no build slot to take.
ROOM_ONLY = ('[ -n "${CINCH_ROOM:-}" ] || { echo "--root: this machine\'s scheduler gave no room" >&2; exit 75; }; exec "$@"')
# Where a step that runs in a root of its own finds its tree and its output, the two places it may write.
ROOT_PLACES = {'PORT_TREE': '/work/tree', 'PORT_OUT': '/work/out'}
COMMON = (
    'NoNewPrivileges=yes', 'ProtectSystem=strict', 'ProtectHome=yes', 'PrivateTmp=yes', 'PrivateDevices=yes',
    'PrivatePIDs=yes', 'ProtectKernelTunables=yes', 'ProtectKernelModules=yes', 'ProtectControlGroups=yes',
    'RestrictNamespaces=yes', 'RestrictSUIDSGID=yes', 'LockPersonality=yes', 'CapabilityBoundingSet=',
    'OOMScoreAdjust=800',
    # A step is PID 1 of its own namespace (PrivatePIDs), where SIGTERM without a handler is
    # ignored; a stop sends SIGTERM to the whole unit and SIGKILL 10 s later.
    'TimeoutStopSec=10s',
)


def slice_dir(name):
    """Where systemd keeps the slice `name` in the cgroup tree: each dash nests it in the slice before
    the dash, so a-b.slice is a.slice/a-b.slice."""
    parts = name.removesuffix('.slice').split('-')
    return '/sys/fs/cgroup/' + '/'.join('-'.join(parts[:i + 1]) + '.slice' for i in range(len(parts)))


def slot_script(slots_file, target_dir, poll=5):
    """A bash line that joins one queue (build.queue) and runs its arguments holding a build slot
    (build.lock, build.lock.1, ... up to the count in `slots_file`): the head of the queue takes
    any free slot, polling them all every `poll` seconds while none is, so a queued job never
    waits on one slot while another stands empty. Every job joins, a slot free or not, so none
    passes those already waiting. With no
    arguments it only says whether a slot is free (exit 0) or not (exit 1). A job with CINCH_ROOM
    set has its room from the machine's scheduler and takes no slot. How long a job waited goes to
    the machine's journal under its unit, tagged cinch-slot."""
    t = target_dir
    return ('[ -z "${CINCH_ROOM:-}" ] || [ $# = 0 ] || exec "$@"; '
            f'n=$(cat {slots_file} 2>/dev/null || echo 1); '
            f'take() {{ for s in $(seq 0 $((n - 1))); do f={t}/build.lock; [ "$s" = 0 ] || f="$f.$s"; '
            'exec 9>>"$f"; flock -n 9 && return 0; done; exec 9>&-; return 1; }; '
            'if [ $# = 0 ]; then take; exit; fi; '
            f'w=$(date +%s); exec 8>>{t}/build.queue; flock 8; until take; do sleep {poll}; done; exec 8>&-; '
            'logger -t cinch-slot "waited $(($(date +%s) - w)) s" 2>/dev/null; exec "$@"')


class SystemdSsh(Runner):
    """`machines`: {target: {'machine': its name in records, 'ssh': ssh's arguments up to and
    including the destination, 'resolvers': addresses a fetch may reach, 'roles': a list from
    'build' and 'timing', default ['build'], 'env': what every step on that machine gets besides,
    such as PORT_HOST}}. `default`: the target a build goes to when none
    is named; a timing step goes to the first machine with the timing role. `cinch`: the Cinch
    places (runner.PLACES from CINCH on) as paths on every machine. `env`: environment every
    step gets (a toolchain's homes, the compilers' caches, PATH). `window_file`: where a timing
    window is marked on a machine, a path the ssh login and `user` can both write.
    `stale_minutes`: how old a tree or output with no run to clean it up must be before a ship
    removes it (a day). `queue`: a function (command, unit, job, timing) giving the shell command
    that has `command`, a `sudo systemd-run` line starting `unit`, wait for the scheduler's room
    under the name `job`; with `timing` it should ask for the whole machine. `unqueue`: a function
    (glob) giving the shell line that cancels the jobs still waiting for units of that name.
    `follow`: a function (unit) giving the shell line that follows the scheduler's job of that unit to
    its end, printing its output from the start and exiting with its status, 255 when it is cut
    off; for the machines marked `'holds': True`, whose scheduler keeps a job when the client goes.
    `room`: a function giving a read-only shell line by which placement asks a machine's
    scheduler: it prints `free N` when a build would start now, else `busy N`, N the jobs
    waiting for room, and nothing on a machine without one, whose build slots are asked instead.
    `root_tools`: what a step in a root of its own is lent from the machine, read-only: {a name in
    `env` holding a directory: the path it is seen at there}, Rust's two homes for one; `root_path`:
    the directories of programs among them, ahead of the root's own on PATH.
    `absent`, an attribute a site may set: a function (target, paths lacking) giving what more a
    refusal says, such as what is there and the command that makes the rest."""

    def __init__(self, machines, default, home, user, cinch, env=None, unit_slice=None, slots_file=None,
                 window_file=None, fetch_writable=(), build_writable=(), stale_minutes=1440,
                 needs=('CINCH', 'CINCH_STAGE3', 'CINCH_PROJECT'), queue=None, unqueue=None,
                 room=None, follow=None, root_tools=None, root_path=()):
        if (queue is None) != (unqueue is None):
            raise ValueError('queue and unqueue go together: a queued step must be stoppable')
        self.queue, self.unqueue, self.room, self.follow = queue, unqueue, room, follow
        self.machines, self.default, self.home, self.user = machines, default, home, user
        self.cinch, self.env = cinch, env or {}
        self.unit_slice, self.slots_file, self.window_file = unit_slice, slots_file, window_file
        self.needs, self.root_tools, self.root_path = needs, root_tools or {}, tuple(root_path)
        self.fetch_writable, self.build_writable = tuple(fetch_writable), tuple(build_writable)
        self.target_dir, self.stale_minutes = f'{home}/target', stale_minutes
        self.absent = None
        self.slot = None
        if slots_file:
            self.slot = slot_script(slots_file, self.target_dir)

    def targets(self):
        return list(self.machines)

    def roles(self, target):
        return self.machines[target].get('roles', ['build'])

    def ssh(self, target, line, **kw):
        """Run `line` on the target's machine; ssh's own status 255 when it cannot be reached."""
        return subprocess.run(['ssh', '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes',
                               *self.machines[target]['ssh'], line], check=False, **kw)

    def pick(self, target, timing=False, place=False):
        """The machine for `target`: named, or with `place` (a step's run, no target named) or
        `any`, the one placement chooses; otherwise the default."""
        role = 'timing' if timing else 'build'
        able = [t for t in self.machines if role in self.roles(t)]
        if not able:
            sys.exit(f'no machine has the {role} role')
        if target is None and place:
            return self.place(able, timing)
        if target is None:
            target = self.default if self.default in able else able[0]
        if target != 'any':
            if target not in self.machines:
                sys.exit(f'target {target}: not one of {", ".join(self.machines)} or any')
            if target not in able:
                sys.exit(f'target {target} does not have the {role} role (its roles: {", ".join(self.roles(target))})')
            return target
        return self.place(able, timing)

    def load(self, target, timing):
        """One read-only look at a machine: (room for a build now, units in the slice and jobs
        waiting for the scheduler's room, a timing window open, the lane's compilers it lacks); None when it does not answer."""
        u = self.user
        slot = f'sudo -u {u} bash -c {shlex.quote(self.slot)}' if self.slot else 'true'
        units = slice_dir(self.unit_slice or 'system.slice')
        window = (f'sudo -u {u} test -e {shlex.quote(self.window_file)} && echo window || echo none'
                  if self.window_file and not timing else 'echo none')
        lacks = ' '.join(f'sudo -u {u} test -e {shlex.quote(self.cinch[k])} || echo lacks {shlex.quote(self.cinch[k])};'
                         for k in self.needs if k in self.cinch)
        ask = f'if {slot} >/dev/null 2>&1; then echo free; else echo busy; fi'
        if self.room:
            ask = f'r=$({self.room()}); case "$r" in "free "*|"busy "*) echo "$r";; *) {ask};; esac'
        line = (f'{ask}; '
                f'ls -d {units}/*.service 2>/dev/null | wc -l; {window}; {lacks} true')
        got = self.ssh(target, line, capture_output=True, text=True)
        if got.returncode == SSH_LOST:
            return None
        out = got.stdout.split('\n')
        room, _, waiting = out[0].partition(' ')
        return room == 'free', int(out[1] or 0) + int(waiting or 0), out[2] == 'window', [x[6:] for x in out[3:] if x.startswith('lacks ')]

    def place(self, able, timing):
        """The machine a step runs on when none is named: of those that answer, have the lane's
        compilers and (for a build) no timing window open, one with room for a build now, else the
        one with the fewest units and waiting jobs; the default breaks a tie. It says what it chose and
        why. A machine that does not answer is skipped, so no machine's run needs another up."""
        seen = {}
        for t in able:
            got = self.load(t, timing)
            if got is None:
                print(f'target {t}: does not answer, skipped', file=sys.stderr)
            else:
                seen[t] = got
        if not seen:
            sys.exit(f'no machine answers: {", ".join(able)}')
        ok = {t: v for t, v in seen.items() if not v[3] and not v[2]}
        if not ok:
            lacking = {t: v[3] for t, v in seen.items() if v[3]}
            if len(lacking) == len(seen):
                t = self.default if self.default in lacking else next(iter(lacking))
                more = self.absent(t, lacking[t]) if self.absent else ''
                sys.exit('no machine has the lane this run needs: ' + '; '.join(
                    f'{t} lacks {", ".join(v)}' for t, v in lacking.items()) + (f'\n{more}' if more else ''))
            ok = {t: v for t, v in seen.items() if not v[3]}   # every window open: wait in the shortest queue
        best = min(ok, key=lambda t: (not ok[t][0], ok[t][1], t != self.default))
        why = '; '.join(f"{t}: {'room now' if v[0] else 'no room now'}, {v[1]} running or waiting"
                        + (', a timing window open' if v[2] else '') + (f", lacks {', '.join(v[3])}" if v[3] else '')
                        for t, v in seen.items())
        only = ' (the only one with the lane)' if len([v for v in seen.values() if not v[3]]) == 1 < len(seen) else ''
        print(f'target {best}{only}, chosen: {why}', file=sys.stderr)
        return best

    def refusal(self, target, timing=False):
        got = self.load(target, timing)
        if got is None:
            return f'{target} does not answer'
        if not got[3]:
            return ''
        more = self.absent(target, got[3]) if self.absent else ''
        return f'{target} lacks {", ".join(got[3])}' + (f'\n{more}' if more else '')

    def machine(self, target):
        return self.machines[target]['machine']

    def places(self, target, port, lane='', run=''):
        h, r = self.home, f'-{run}' if run else ''
        return {'PORT_TREE': f'{h}/work/{port}-tree{lane}{r}', 'PORT_OUT': f'{h}/work/{port}-out{lane}{r}',
                'PORT_CACHE': f'{self.target_dir}/{port}{lane}', 'PORT_SRC': f'{h}/src/{port}', **self.cinch}

    def ship(self, target, port, lane, tar_gz, run=''):
        tree = self.places(target, port, lane, run)['PORT_TREE']
        u, w = self.user, shlex.quote(f'{self.home}/work')
        # A run's tree and output go when its step ends (clean). What a killed run leaves, and the
        # one tree and output per lane (or per port) that drivers wrote before runs had their own,
        # has no writer to remove it, so a ship removes every tree and output of this port, in any
        # lane, `stale_minutes` old. A single step running longer than that would lose its tree.
        names = ' -o '.join(f'-name {shlex.quote(n)}' for n in
                            (f'{port}-tree', f'{port}-tree-*', f'{port}-out', f'{port}-out-*'))
        stale = (f'sudo find {w} -maxdepth 1 -mindepth 1 -type d -mmin +{int(self.stale_minutes)} \\( {names} \\) '
                 f'-exec rm -rf {{}} + ; ')
        put = (f'{stale}sudo rm -rf {tree} && sudo install -d -o {u} -g {u} {tree} && '
               f'sudo -u {u} tar -xz --no-same-owner -C {tree}')
        return self.ssh(target, put, input=tar_gz).returncode

    def clean(self, target, port, lane, run):
        if not run:
            return 0
        p = self.places(target, port, lane, run)
        return self.ssh(target, f"sudo rm -rf {shlex.quote(p['PORT_TREE'])} {shlex.quote(p['PORT_OUT'])}").returncode

    def properties(self, target, port, lane, sandbox, run=''):
        p = self.places(target, port, lane, run)
        props = [*COMMON, *([f'Slice={self.unit_slice}'] if self.unit_slice else [])]
        if sandbox == 'fetch':
            rw = [p['PORT_SRC'], p['PORT_TREE'], *self.fetch_writable]
            return [*props, 'ReadWritePaths=' + ' '.join(rw), 'IPAddressDeny=' + ' '.join(PRIVATE),
                    'IPAddressAllow=' + ' '.join(self.machines[target].get('resolvers', ()))]
        rw = [p['PORT_TREE'], p['PORT_OUT'], p['PORT_CACHE'], *self.build_writable]
        return [*props, 'ReadWritePaths=' + ' '.join(rw), 'PrivateNetwork=yes']

    def root_dir(self, target, port, lane, root):
        """Where the root NAME is: a directory of that name in the lane's cache, nowhere else."""
        if not ROOT_NAME.fullmatch(root):
            sys.exit(f'--root {root}: a root is named by a directory in this checkout\'s PORT_CACHE: letters, digits, . _ and -, no path')
        return f"{self.places(target, port, lane)['PORT_CACHE']}/{root}"

    def rooted(self, target, port, lane, root, run=''):
        """(properties, environment) of a build step whose whole file system is `root`: added to the
        build sandbox's, never in place of any. ProtectSystem=strict makes that root read-only; the
        step's tree and output are bound into it to be written, and `root_tools` read-only. The
        build sandbox's own ReadWritePaths names the machine's paths, which are not in it. The
        environment is this one alone: no path of the machine's is worth telling it."""
        p = self.places(target, port, lane, run)
        at = self.root_dir(target, port, lane, root)
        props = [f'RootDirectory={at}',
                 'BindPaths=' + ' '.join(f'{p[k]}:{v}' for k, v in ROOT_PLACES.items()),
                 'ReadWritePaths=' + ' '.join(f'+{v}' for v in ROOT_PLACES.values())]
        tools = {k: v for k, v in self.root_tools.items() if k in self.env}
        if tools:
            props.append('BindReadOnlyPaths=' + ' '.join(f'{self.env[k]}:{v}' for k, v in tools.items()))
        path = ':'.join([*self.root_path, '/usr/local/bin', '/usr/bin', '/bin'])
        return props, {**ROOT_PLACES, **tools, 'HOME': '/tmp', 'PATH': path}

    def unit_name(self, port, lane, run=''):
        return f'cinch-ports-{port}{lane}-{run or os.getpid()}'

    def stop(self, target, port, lane, run=None):
        # A run is its unit, running or queued for a slot inside it, and before that the login
        # shell waiting on a timing window, which carries the unit's name as a marker and is the
        # ssh user's own. Both go; the unit by the route that started it. A job waiting in the
        # machine's scheduler goes between them, so it cannot start the unit once units are listed.
        name = self.unit_name(port, lane, run) if run else f'cinch-ports-{port}{lane}-'
        pat = shlex.quote(f'[:] cinch-ports-unit={name}')  # [:] keeps pkill off this line's own shell
        units = shlex.quote(f'{name}*' if not run else f'{name}.service')
        waiting = f'{{ {self.unqueue(name if run else name + "*")} ; }} ; ' if self.unqueue else ''
        line = (f'pkill -f -- {pat} ; {waiting}'
                f"for u in $(systemctl list-units --plain --no-legend --all {units} | awk '{{print $1}}'); do "
                f'sudo systemctl stop "$u" && echo "stopped $u"; done')
        got = self.ssh(target, line, capture_output=True, text=True)
        return got.returncode, got.stdout

    def run(self, target, port, lane, sandbox, script, env, timing=False, capture=False, window=None, run='', root=None):
        if root is not None and (sandbox != 'build' or timing):
            sys.exit('--root is for a build step, and not for a timing one')
        if root is not None and not self.holds(target, sandbox):
            sys.exit(f'--root needs a machine whose scheduler gives builds their room, and {self.machine(target)} is not marked as one: '
                     'a build slot is a file of the machine\'s, not seen from there')
        p = self.places(target, port, lane, run)
        u, unit = self.user, self.unit_name(port, lane, run)
        dirs = ' '.join(shlex.quote(p[k]) for k in ('PORT_TREE', 'PORT_OUT', 'PORT_CACHE', 'PORT_SRC'))
        # The marker names the unit in the login shell's command line, so stop() finds a run
        # still waiting for its window, before its unit exists.
        prep = f': cinch-ports-unit={unit} ; sudo install -d -o {u} -g {u} {dirs} && '
        if self.window_file:
            w = shlex.quote(self.window_file)
            if timing:
                if not window or not WINDOW_ID.fullmatch(window):
                    sys.exit('a timing step names the window it runs in: --window-id NAME or CINCH_PORTS_WINDOW')
                mine = shlex.quote(window)
                prep += (f'{{ while sudo -u {u} test -e {w} && [ "$(sudo -u {u} head -1 {w})" != {mine} ]; do '
                         f'echo "the timing window is open for $(sudo -u {u} head -1 {w}), not {window}: waiting" >&2; sleep 30; done; '
                         f'sudo -u {u} test -e {w} || {{ echo "no timing window {window} is open on this machine '
                         f'(run.py --window open --for {window})" >&2; exit 75; }}; }} && ')
            else:
                # A fetch for the window's own timing goes ahead; any other step, a fetch too, is work beside the timing.
                mine = shlex.quote(window) if window and sandbox != 'build' else "''"
                other = f'sudo -u {u} test -e {w} && {{ [ -z {mine} ] || [ "$(sudo -u {u} head -1 {w})" != {mine} ]; }}'
                prep += (f'{{ ! {{ {other}; }} || echo "a timing window is open: this step waits for it to close" >&2; '
                         f'while {other}; do sleep 20; done; }} && ')
        full = {**self.env, **self.machines[target].get('env', {}), **p, **env}
        props, cwd = self.properties(target, port, lane, sandbox, run), p['PORT_TREE']
        if root is not None:
            more, places = self.rooted(target, port, lane, root, run)
            props, cwd = [*props, *more], ROOT_PLACES['PORT_TREE']
            full = {**self.machines[target].get('env', {}), **env, **places}
            at = shlex.quote(self.root_dir(target, port, lane, root))
            prep += (f'{{ [ "$(sudo realpath -e -- {at})" = {at} ] && sudo test -d {at} || '
                     f'{{ echo {at}": no such directory, or reached through a symbolic link" >&2; exit 64; }}; }} && ')
        words = ['sudo', 'systemd-run', '--wait', '--pipe', '--collect', '--quiet', f'--uid={u}', f'--gid={u}',
                 f'--unit={unit}', f'--working-directory={cwd}']
        words += [f'--setenv={k}={v}' for k, v in full.items()]
        words += [f'--property={x}' for x in props]
        lock = ['bash', '-c', self.slot, 'slot'] if self.slot and sandbox == 'build' else []
        if root is not None:
            lock = ['bash', '-c', ROOM_ONLY, 'room']
        start = shlex.join([*words, *lock, 'bash', '-c', script])
        if self.queue and sandbox == 'build':
            start = self.queue(start, unit, f'{port}{lane}', timing)
        line = prep + start
        try:
            got = self.ssh(target, line, capture_output=capture, text=capture)
        except KeyboardInterrupt:
            self.stop(target, port, lane, run or str(os.getpid()))
            raise
        return got.returncode, (got.stdout if capture else None)

    def holds(self, target, sandbox):
        return bool(self.queue and self.follow and sandbox == 'build' and self.machines[target].get('holds'))

    def attach(self, target, port, lane, run):
        if not self.holds(target, 'build'):
            raise NotImplementedError
        return self.ssh(target, self.follow(self.unit_name(port, lane, run))).returncode

    def window(self, target, action, owner=None):
        """Open, close or report the machine's timing window. Opening names its owner and waits
        until every build slot is free, so the builds already running finish and no new one
        starts; it refuses while a window is open for another owner (an empty window file has none).
        Every read of the window file runs as `user`, whose home it is in. Closing names the owner
        too, and refuses another's. The status prints `open OWNER SINCE` or `closed`, and exits
        0 only when open, so a script outside the kit checks the window is its own."""
        if not self.window_file:
            sys.exit('this runner has no window_file: timing windows are not configured')
        w, u = shlex.quote(self.window_file), self.user
        if action in ('open', 'close') and (not owner or not WINDOW_ID.fullmatch(owner)):
            sys.exit(f'--window {action} names its owner: --for NAME (letters, digits, . _ -)')
        o = shlex.quote(owner or '')
        held = (f'! sudo -u {u} test -s {w} || [ "$(sudo -u {u} head -1 {w})" = {o} ] || '
                f'{{ echo "the timing window is open for $(sudo -u {u} head -1 {w})" >&2; exit 75; }}')
        if action == 'open':
            drain = ''
            if self.slots_file:
                t = self.target_dir
                drain = (f' && n=$(cat {self.slots_file} 2>/dev/null || echo 1); for s in $(seq 0 $((n - 1))); do '
                         f'f={t}/build.lock; [ "$s" = 0 ] || f="$f.$s"; sudo -u {u} flock "$f" true; done')
            line = (f'{held} && printf "%s\\n" {o} | sudo -u {u} tee {w} >/dev/null{drain} && '
                    f'echo "timing window open for {owner}"')
        elif action == 'close':
            line = f'{held} && sudo rm -f {w} && echo "timing window {owner} closed"'
        else:
            line = (f'if sudo -u {u} test -e {w}; then echo "open $(sudo -u {u} head -1 {w}) $(sudo -u {u} stat -c %y {w} | cut -d. -f1)"; '
                    f'else echo closed; exit 1; fi')
        return self.ssh(target, line).returncode

    def take(self, target, path):
        got = self.ssh(target, f'sudo -u {self.user} cat {shlex.quote(path)} && sudo rm -f {shlex.quote(path)}',
                       capture_output=True)
        return got.stdout if got.returncode == 0 else None
