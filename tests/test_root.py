"""A build step in a root of its own (`run.py --root`; portkit.systemd_ssh, rooted): asked for by name
or absent, and added to the build sandbox without taking anything from it."""
import shlex
import subprocess
import unittest

from portkit.systemd_ssh import ROOT_PLACES, SystemdSsh

# What a build step's unit is given, in full and in order. A change here changes every port's sandbox.
BUILD = [
    'NoNewPrivileges=yes', 'ProtectSystem=strict', 'ProtectHome=yes', 'PrivateTmp=yes', 'PrivateDevices=yes',
    'PrivatePIDs=yes', 'ProtectKernelTunables=yes', 'ProtectKernelModules=yes', 'ProtectControlGroups=yes',
    'RestrictNamespaces=yes', 'RestrictSUIDSGID=yes', 'LockPersonality=yes', 'CapabilityBoundingSet=',
    'OOMScoreAdjust=800', 'TimeoutStopSec=10s', 'Slice=cinch.slice',
    'ReadWritePaths=/h/work/p-tree-lane-7 /h/work/p-out-lane-7 /h/target/p-lane /h/target', 'PrivateNetwork=yes']
ENV = {'CARGO_HOME': '/h/.cargo', 'RUSTUP_HOME': '/h/.rustup', 'RUSTUP_TOOLCHAIN': '1.99', 'HOME': '/h',
       'PATH': '/h/.cargo/bin:/usr/bin', 'XDG_CACHE_HOME': '/h/target/cache'}


class Root(unittest.TestCase):
    def runner(self, **kw):
        r = SystemdSsh(machines={'vm': {'machine': 'vm', 'ssh': [], 'holds': True}, 'slots': {'machine': 'slots', 'ssh': []}}, default='vm', home='/h', user='cinch',
                       cinch={'CINCH_STAGE3': '/h/work/stage3'}, env=ENV, unit_slice='cinch.slice', build_writable=('/h/target',),
                       slots_file='/h/slots', root_tools={'CARGO_HOME': '/opt/cargo', 'RUSTUP_HOME': '/opt/rustup'}, root_path=['/opt/rustup/toolchains/1.99/bin'],
                       **{'queue': lambda command, *_: command, 'unqueue': lambda glob: glob, 'follow': lambda unit: unit, **kw})
        self.lines = []
        r.ssh = lambda t, line, **k: self.lines.append(line) or subprocess.CompletedProcess('', 0, '', '')
        return r

    def words(self, **kw):
        self.runner().run('vm', 'p', '-lane', 'build', 'true', {'PORT_NAME': 'p'}, run='7', **kw)
        return shlex.split(self.lines[-1])

    def told(self, words, option):
        return [w.removeprefix(f'--{option}=') for w in words if w.startswith(f'--{option}=')]

    def test_not_asked_for_nothing_changes(self):
        words = self.words()
        self.assertEqual(self.told(words, 'property'), BUILD)
        self.assertNotIn('realpath', words)
        self.assertIn('--working-directory=/h/work/p-tree-lane-7', words)

    def test_every_property_stays_and_four_are_added(self):
        given = self.told(self.words(root='old'), 'property')
        self.assertEqual(given[:len(BUILD)], BUILD)
        self.assertEqual(given[len(BUILD):], [
            'RootDirectory=/h/target/p-lane/old', 'BindPaths=/h/work/p-tree-lane-7:/work/tree /h/work/p-out-lane-7:/work/out',
            'ReadWritePaths=+/work/tree +/work/out', 'BindReadOnlyPaths=/h/.cargo:/opt/cargo /h/.rustup:/opt/rustup'])
        self.assertIn('--uid=cinch', self.words(root='old'))

    def test_its_environment_names_no_path_of_the_machine(self):
        words = self.words(root='old')
        env = dict(e.split('=', 1) for e in self.told(words, 'setenv'))
        self.assertEqual({k: env[k] for k in ROOT_PLACES}, ROOT_PLACES)
        self.assertEqual([k for k, v in env.items() if '/h' in v], [])
        self.assertEqual(env['PATH'], '/opt/rustup/toolchains/1.99/bin:/usr/local/bin:/usr/bin:/bin')
        self.assertIn('--working-directory=/work/tree', words)

    def test_a_name_and_never_a_path(self):
        for name in ('', '.', '..', 'a/b', '/etc', '../x', 'a..b', '-x', '.hidden', 'a b', 'a\n'):
            with self.subTest(name), self.assertRaises(SystemExit):
                self.words(root=name)
            self.assertEqual(self.lines, [])

    def test_a_symbolic_link_is_refused_before_the_unit(self):
        self.words(root='old')
        line = self.lines[-1]
        self.assertLess(line.index('[ "$(sudo realpath -e -- /h/target/p-lane/old)" = /h/target/p-lane/old ]'), line.index('systemd-run'))
        self.assertIn('exit 64', line)

    def test_only_a_build_that_a_scheduler_gives_room(self):
        for sandbox, timing in (('fetch', False), ('build', True)):
            with self.assertRaises(SystemExit):
                self.runner().run('vm', 'p', '', sandbox, 'true', {}, timing=timing, window='w', run='7', root='old')
        # A queue function serves every machine; only one marked `holds` has a scheduler behind it.
        for target, kw in (('slots', {}), ('vm', {'queue': None, 'unqueue': None})):
            with self.assertRaises(SystemExit):
                self.runner(**kw).run(target, 'p', '', 'build', 'true', {}, run='7', root='old')
            self.assertEqual(self.lines, [])

    def test_without_room_from_the_scheduler_it_does_not_run(self):
        words = self.words(root='old')
        inside = words[next(i for i, w in enumerate(words) if w.startswith('--property=BindReadOnlyPaths')) + 1:]
        self.assertNotIn('/h/slots', ' '.join(inside))
        for room, code, said in (('', 75, ''), ('slurm', 0, 'ran\n')):
            got = subprocess.run([*inside[:-1], 'echo ran'], env={'PATH': '/usr/bin:/bin', 'CINCH_ROOM': room}, capture_output=True, text=True, check=False)
            self.assertEqual((got.returncode, got.stdout), (code, said), got.stderr)


if __name__ == '__main__':
    unittest.main()
