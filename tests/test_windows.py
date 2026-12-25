"""The reference runner's timing windows, checked on this machine with its shell lines run
locally: `sudo` dropped, `systemd-run` replaced by an echo, the window file in a temporary
directory. Whether the file is read as the runner's user, whose home it is in, only a real
machine shows: tests/test_windows_live.py.

    python3 -m unittest discover -s tests
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit.systemd_ssh import SystemdSsh  # noqa: E402


class Local(SystemdSsh):
    """SystemdSsh whose ssh runs the line here, privileges stripped, the unit an echo."""

    def ssh(self, target, line, **kw):
        line = re.sub(r'sudo install -d -o \S+ -g \S+', 'install -d', line)
        line = line.replace(f'sudo -u {self.user} ', '').replace('sudo rm', 'rm')
        line = re.sub(r'sudo systemd-run .*', 'echo admitted', line, flags=re.S)
        return subprocess.run(['bash', '-c', line], capture_output=True, text=True,
                              timeout=kw.get('timeout', 5), check=False)


class Windows(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        h = self.home.name
        self.r = Local(machines={'vm': {'machine': 'vm', 'ssh': [], 'roles': ['build', 'timing']}},
                       default='vm', home=h, user='cinch', cinch={}, window_file=f'{h}/timing-window')

    def tearDown(self):
        self.home.cleanup()

    def status(self):
        got = self.r.ssh('vm', self._line('status'))
        return got.returncode, got.stdout.strip()

    def _line(self, action, owner=None):
        lines = []
        self.r.ssh, keep = (lambda t, line, **k: lines.append(line) or subprocess.CompletedProcess('', 0)), self.r.ssh
        try:
            self.r.window('vm', action, owner)
        finally:
            self.r.ssh = keep
        return lines[0]

    def window(self, action, owner=None):
        return self.r.ssh('vm', self._line(action, owner))

    def step(self, timing, window=None, sandbox='build'):
        """Run a step's prep and unit; the CompletedProcess, or None when it waited past 2 s."""
        lines = []
        keep = self.r.ssh
        self.r.ssh = lambda t, line, **k: lines.append(line) or subprocess.CompletedProcess('', 0)
        try:
            self.r.run('vm', 'p', '', sandbox, 'true', {}, timing=timing, window=window)
        finally:
            self.r.ssh = keep
        try:
            return self.r.ssh('vm', lines[0], timeout=2)
        except subprocess.TimeoutExpired:
            return None

    def test_open_window_is_reported_and_admits_its_own_timing_step(self):
        self.assertEqual(self.status(), (1, 'closed'))
        self.assertEqual(self.window('open', 'review').returncode, 0)
        code, out = self.status()
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('open review '), out)
        got = self.step(timing=True, window='review')
        self.assertIsNotNone(got, 'its own timing step waited')
        self.assertEqual((got.returncode, got.stdout.strip()), (0, 'admitted'))

    def test_timing_step_of_another_window_waits(self):
        self.window('open', 'review')
        self.assertIsNone(self.step(timing=True, window='other'))

    def test_timing_step_without_a_window_refuses(self):
        got = self.step(timing=True, window='review')
        self.assertEqual(got.returncode, 75)

    def test_build_waits_while_a_window_is_open(self):
        self.window('open', 'review')
        self.assertIsNone(self.step(timing=False))
        self.window('close', 'review')
        self.assertEqual(self.step(timing=False).stdout.strip(), 'admitted')

    def test_a_fetch_waits_too_but_for_the_window_it_is_part_of(self):
        self.window('open', 'review')
        self.assertEqual(self.step(timing=False, window='review', sandbox='fetch').stdout.strip(), 'admitted')
        for window in (None, 'other'):
            self.assertIsNone(self.step(timing=False, window=window, sandbox='fetch'), window)
        self.window('close', 'review')
        self.assertEqual(self.step(timing=False, sandbox='fetch').stdout.strip(), 'admitted')

    def test_open_and_close_refuse_another_owner(self):
        self.window('open', 'review')
        self.assertEqual(self.window('open', 'other').returncode, 75)
        self.assertEqual(self.window('close', 'other').returncode, 75)
        self.assertEqual(self.window('close', 'review').returncode, 0)
        self.assertEqual(self.status(), (1, 'closed'))


if __name__ == '__main__':
    unittest.main()
