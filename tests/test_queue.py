"""A machine's own scheduler (portkit.systemd_ssh, `queue` and `unqueue`): which steps wait for its
room, and that a stop cancels the ones still waiting."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from portkit.systemd_ssh import SystemdSsh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run  # noqa: E402


class Queue(unittest.TestCase):
    def runner(self, **kw):
        r = SystemdSsh(machines={'vm': {'machine': 'vm', 'ssh': [], 'roles': ['build', 'timing']}}, default='vm',
                       home='/h', user='cinch', cinch={}, slots_file='/h/slots', window_file='/h/window', **kw)
        self.lines = []
        r.ssh = lambda t, line, **k: self.lines.append(line) or subprocess.CompletedProcess('', 0, '', '')
        return r

    def queued(self):
        self.asked = []

        def queue(command, unit, job, timing):
            self.asked.append((command, unit, job, timing))
            return f'room {command}'
        return self.runner(queue=queue, unqueue=lambda glob: f"cancel '{glob}'")

    def test_a_build_asks_for_room_after_its_window(self):
        r = self.queued()
        r.run('vm', 'p', '-lane', 'build', 'true', {}, run='7')
        r.run('vm', 'p', '-lane', 'build', 'true', {}, timing=True, window='w', run='8')
        self.assertEqual([a[1:] for a in self.asked], [('cinch-ports-p-lane-7', 'p-lane', False),
                                                       ('cinch-ports-p-lane-8', 'p-lane', True)])
        for (command, *_), line in zip(self.asked, self.lines):
            self.assertTrue(command.startswith('sudo systemd-run '))
            self.assertTrue(line.endswith(f'&& room {command}'))
            self.assertLess(line.index('/h/window'), line.index('room '))

    def test_a_fetch_does_not(self):
        r = self.queued()
        r.run('vm', 'p', '', 'fetch', 'true', {}, run='7')
        self.assertEqual(self.asked, [])

    def test_a_stop_cancels_waiting_jobs_before_it_lists_units(self):
        r = self.queued()
        r.stop('vm', 'p', '-lane', '7')
        r.stop('vm', 'p', '-lane')
        for line, glob in zip(self.lines, ('cinch-ports-p-lane-7', 'cinch-ports-p-lane-*')):
            self.assertIn(f"{{ cancel '{glob}' ; }} ;", line)
            self.assertLess(line.index('pkill'), line.index('cancel'))
            self.assertLess(line.index('cancel'), line.index('list-units'))
            self.assertEqual(subprocess.run(['bash', '-n', '-c', line], check=False).returncode, 0)

    def test_one_without_the_other_is_refused(self):
        with self.assertRaises(ValueError):
            self.runner(queue=lambda *a: a[0])

    def test_a_held_run_is_followed_by_its_unit(self):
        r = self.runner(queue=lambda *a: a[0], unqueue=str, follow=lambda unit: f'follow {unit}')
        self.assertFalse(r.holds('vm', 'build'))
        with self.assertRaises(NotImplementedError):
            r.attach('vm', 'p', '-lane', '7')
        r.machines['vm']['holds'] = True
        self.assertFalse(r.holds('vm', 'fetch'))
        self.assertEqual((r.attach('vm', 'p', '-lane', '7'), self.lines), (0, ['follow cinch-ports-p-lane-7']))

    def test_what_a_cut_client_leaves_and_an_attached_one_collects(self):
        done = []
        r = SimpleNamespace(machine=str, places=lambda *a: {'PORT_TREE': 't', 'PORT_OUT': 'o'}, holds=lambda *a: self.held,
                            take=lambda t, path: done.append(path) or b'x', clean=lambda *a: done.append('clean'))
        with tempfile.TemporaryDirectory() as d:
            port = SimpleNamespace(name='p', root=Path(d), lane=lambda: '-lane')
            step = {'sandbox': 'build', 'script': 's', 'bring_back': [{'from': 'r', 'to': 'r'}]}

            def end(code, held, step=step):
                self.held = held
                done.clear()

                def follow():
                    if code is run.Left:
                        raise run.Left
                    return code
                return run.collect(r, 'vm', port, step, '7', False, follow), list(done)

            self.assertEqual(end(0, True), (0, ['o/r', 'clean']))
            self.assertEqual(end(1, True), (1, ['clean']))
            self.assertEqual(end(run.runners.UNHELD, True), (3, ['o/r', 'clean']))
            self.assertEqual(end(255, True), (75, []))
            self.assertEqual(end(run.Left, True), (75, []))
            self.assertEqual(end(0, True, {'sandbox': 'build', 'script': None}), (0, ['clean']))
            with self.assertRaises(SystemExit):
                end(255, False)
            self.assertEqual(done, ['clean'])

    def test_without_a_scheduler_nothing_changes(self):
        r = self.runner()
        r.run('vm', 'p', '', 'build', 'true', {}, run='7')
        r.stop('vm', 'p', '', '7')
        self.assertIn('&& sudo systemd-run ', self.lines[0])
        self.assertIn(' ; for u in ', self.lines[1])



class Unanswered(unittest.TestCase):
    """`run.py --stop` when a machine does not answer."""

    def stop(self, answers, *args, which=('all',)):
        r = SystemdSsh(machines={t: {'machine': t, 'ssh': [t]} for t in answers}, default=next(iter(answers)),
                       home='/h', user='u', cinch={'CINCH': '/c'})
        self.asked = []
        r.stop = lambda target, *a: self.asked.append(a[-1]) or answers[target]
        r.holds = lambda *_: False
        said = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stderr(said), \
                mock.patch.object(run.runners, 'load', return_value=r), \
                mock.patch.object(run, 'Port', return_value=mock.Mock()), \
                mock.patch.object(sys, 'argv', ['run.py', '-C', tmp, '--stop', *which, *args]):
            return run.main(), said.getvalue()

    def test_a_machine_named_must_answer(self):
        code, said = self.stop({'a': (255, '')}, '--target', 'a')
        self.assertEqual(code, 255)
        self.assertIn('a: does not answer', said)
        self.assertNotIn('nothing of this checkout', said)

    def test_with_none_named_one_that_does_not_is_passed_over_aloud(self):
        code, said = self.stop({'a': (255, ''), 'b': (0, 'stopped x')})
        self.assertEqual(code, 0)
        self.assertIn('a: does not answer', said)
        self.assertIn('stopped x', said)

    def test_none_answering_is_a_failure(self):
        self.assertEqual(self.stop({'a': (255, ''), 'b': (255, '')})[0], 255)

    def test_one_run_by_its_id_every_run_only_by_all_and_nothing_without_either(self):
        self.stop({'a': (0, 'stopped x')}, which=('80157',))
        self.assertEqual(self.asked, ['80157'])
        self.stop({'a': (0, 'stopped x')})
        self.assertEqual(self.asked, [None])
        with self.assertRaisesRegex(SystemExit, 'or `all`'):
            self.stop({'a': (0, 'stopped x')}, '--target', 'a', which=())
        self.assertEqual(self.asked, [])


if __name__ == '__main__':
    unittest.main()
