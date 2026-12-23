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

Where things live, under `home`: work/PORT-tree and work/PORT-out (working state, replaced
each run), target/PORT (the port's cache) and src/PORT (its fetched sources).
`lane`, a suffix such as `-NAME`, keeps two checkouts sharing a machine apart: trees, outputs
and caches carry it; fetched sources, keyed by their pins, do not.
"""
import shlex
import subprocess
import sys

from portkit.runner import SSH_LOST, Runner

PRIVATE = ('10.0.0.0/8', '100.64.0.0/10', '169.254.0.0/16', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7', 'fe80::/10')
COMMON = (
    'NoNewPrivileges=yes', 'ProtectSystem=strict', 'ProtectHome=yes', 'PrivateTmp=yes', 'PrivateDevices=yes',
    'PrivatePIDs=yes', 'ProtectKernelTunables=yes', 'ProtectKernelModules=yes', 'ProtectControlGroups=yes',
    'RestrictNamespaces=yes', 'RestrictSUIDSGID=yes', 'LockPersonality=yes', 'CapabilityBoundingSet=',
    'OOMScoreAdjust=800',
)


class SystemdSsh(Runner):
    """`machines`: {target: {'machine': its name in records, 'ssh': ssh's arguments up to and
    including the destination, 'resolvers': addresses a fetch may reach}}. `cinch`: the Cinch
    places (runner.PLACES from CINCH on) as paths on every machine. `env`: environment every
    step gets (a toolchain's homes, the compilers' caches, PATH)."""

    def __init__(self, machines, default, home, user, cinch, env=None, unit_slice=None, slots_file=None,
                 lane='', fetch_writable=(), build_writable=()):
        self.machines, self.default, self.home, self.user = machines, default, home, user
        self.cinch, self.env = cinch, env or {}
        self.unit_slice, self.slots_file, self.lane = unit_slice, slots_file, lane
        self.fetch_writable, self.build_writable = tuple(fetch_writable), tuple(build_writable)
        self.target_dir = f'{home}/target'
        self.slot = None
        if slots_file:
            # Takes the first free slot (build.lock, build.lock.1, ...) and runs its arguments
            # holding it, or with every slot taken waits for slot 0. With no arguments it only
            # says whether one is free.
            t = self.target_dir
            self.slot = (f'n=$(cat {slots_file} 2>/dev/null || echo 1); '
                         f'for s in $(seq 0 $((n - 1))); do f={t}/build.lock; [ "$s" = 0 ] || f="$f.$s"; '
                         'exec 9>>"$f"; if flock -n 9; then [ $# -gt 0 ] || exit 0; exec "$@"; fi; done; '
                         f'[ $# -gt 0 ] || exit 1; exec 9>>{t}/build.lock; flock 9; exec "$@"')

    def targets(self):
        return list(self.machines)

    def ssh(self, target, line, **kw):
        """Run `line` on the target's machine; ssh's own status 255 when it cannot be reached."""
        return subprocess.run(['ssh', '-o', 'ConnectTimeout=10', '-o', 'BatchMode=yes',
                               *self.machines[target]['ssh'], line], check=False, **kw)

    def pick(self, target):
        target = target or self.default
        if target != 'any':
            if target not in self.machines:
                sys.exit(f'target {target}: not one of {", ".join(self.machines)} or any')
            return target
        answering = []
        for t in self.machines:
            probe = f'sudo -u {self.user} bash -c {shlex.quote(self.slot)}' if self.slot else 'true'
            got = self.ssh(t, probe, capture_output=True)
            if got.returncode == 0:
                print(f'target {t}: a build slot is free', file=sys.stderr)
                return t
            if got.returncode != SSH_LOST:
                answering.append(t)
        if not answering:
            sys.exit(f'no machine answers: {", ".join(self.machines)}')
        print(f'target {answering[0]}: every machine busy, waiting for a slot', file=sys.stderr)
        return answering[0]

    def machine(self, target):
        return self.machines[target]['machine']

    def places(self, target, port):
        h, lane = self.home, self.lane
        return {'PORT_TREE': f'{h}/work/{port}-tree{lane}', 'PORT_OUT': f'{h}/work/{port}-out{lane}',
                'PORT_CACHE': f'{self.target_dir}/{port}{lane}', 'PORT_SRC': f'{h}/src/{port}', **self.cinch}

    def ship(self, target, port, tar_gz):
        tree = self.places(target, port)['PORT_TREE']
        u = self.user
        put = (f'sudo rm -rf {tree} && sudo install -d -o {u} -g {u} {tree} && '
               f'sudo -u {u} tar -xz --no-same-owner -C {tree}')
        return self.ssh(target, put, input=tar_gz).returncode

    def properties(self, target, port, sandbox):
        p = self.places(target, port)
        props = [*COMMON, *([f'Slice={self.unit_slice}'] if self.unit_slice else [])]
        if sandbox == 'fetch':
            rw = [p['PORT_SRC'], p['PORT_TREE'], *self.fetch_writable]
            return [*props, 'ReadWritePaths=' + ' '.join(rw), 'IPAddressDeny=' + ' '.join(PRIVATE),
                    'IPAddressAllow=' + ' '.join(self.machines[target].get('resolvers', ()))]
        rw = [p['PORT_TREE'], p['PORT_OUT'], p['PORT_CACHE'], *self.build_writable]
        return [*props, 'ReadWritePaths=' + ' '.join(rw), 'PrivateNetwork=yes']

    def run(self, target, port, sandbox, script, env, capture=False):
        p = self.places(target, port)
        u = self.user
        dirs = ' '.join(shlex.quote(p[k]) for k in ('PORT_TREE', 'PORT_OUT', 'PORT_CACHE', 'PORT_SRC'))
        prep = f'sudo install -d -o {u} -g {u} {dirs} && '
        full = {**self.env, **p, **env}
        words = ['sudo', 'systemd-run', '--wait', '--pipe', '--collect', '--quiet', f'--uid={u}', f'--gid={u}',
                 f'--working-directory={p["PORT_TREE"]}']
        words += [f'--setenv={k}={v}' for k, v in full.items()]
        words += [f'--property={x}' for x in self.properties(target, port, sandbox)]
        lock = ['bash', '-c', self.slot, 'slot'] if self.slot and sandbox == 'build' else []
        line = prep + shlex.join([*words, *lock, 'bash', '-c', script])
        got = self.ssh(target, line, capture_output=capture, text=capture)
        return got.returncode, (got.stdout if capture else None)

    def take(self, target, path):
        got = self.ssh(target, f'sudo -u {self.user} cat {shlex.quote(path)} && sudo rm -f {shlex.quote(path)}',
                       capture_output=True)
        return got.stdout if got.returncode == 0 else None
