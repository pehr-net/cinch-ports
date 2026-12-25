"""The build-slot line (portkit.systemd_ssh.slot_script), run here with bash and flock: a queued
job takes whichever slot frees first, a new one passes none already waiting, and no more jobs
run at once than there are slots."""
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from portkit.systemd_ssh import slot_script


@unittest.skipUnless(shutil.which('flock'), 'needs flock (util-linux)')
class TestSlots(unittest.TestCase):
    def setUp(self):
        self.dir = TemporaryDirectory()
        self.d = Path(self.dir.name)
        (self.d / 'slots').write_text('2\n')
        (self.d / 'logger').write_text(f'#!/bin/sh\necho "$*" >> {self.d}/said\n')
        (self.d / 'logger').chmod(0o755)
        self.line = f'PATH={self.d}:$PATH; ' + slot_script(self.d / 'slots', self.d, poll=0.1)

    def tearDown(self):
        self.dir.cleanup()

    def job(self, name, seconds):
        """Starts a job that notes when it began and ended, holding a slot for `seconds`."""
        log = self.d / 'log'
        body = f'echo "start {name} $(date +%s.%N)" >>{log}; sleep {seconds}; echo "end {name} $(date +%s.%N)" >>{log}'
        return subprocess.Popen(['bash', '-c', self.line, 'slot', 'bash', '-c', body])

    def events(self):
        out = []
        for line in (self.d / 'log').read_text().split('\n'):
            if line:
                what, name, at = line.split()
                out.append((float(at), what, name))
        return sorted(out)

    def test_a_queued_job_takes_the_slot_that_frees_first(self):
        t0 = time.time()
        long = self.job('long', 3)
        time.sleep(0.2)
        short = self.job('short', 0.5)
        time.sleep(0.2)
        queued = self.job('queued', 0.1)
        for p in (short, queued):
            p.wait(timeout=10)
        started = {name: at for at, what, name in self.events() if what == 'start'}
        self.assertLess(started['queued'] - t0, 2, 'the queued job waited for slot 0 while slot 1 stood free')
        long.wait(timeout=10)
        self.assertRegex((self.d / 'said').read_text(), r'^(-t cinch-slot waited \d+ s\n){3}$')

    def test_no_more_jobs_run_at_once_than_there_are_slots(self):
        jobs = [self.job(f'j{i}', 0.3) for i in range(6)]
        for p in jobs:
            p.wait(timeout=30)
        running = peak = 0
        for _, what, _ in self.events():
            running += 1 if what == 'start' else -1
            peak = max(peak, running)
        self.assertEqual(peak, 2)

    def test_a_new_job_waits_behind_the_queue_though_a_slot_is_free(self):
        head = subprocess.Popen(['flock', '-x', str(self.d / 'build.queue'), 'sh', '-c', 'echo up; read _'],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        head.stdout.readline()
        new = self.job('new', 0)
        time.sleep(0.5)
        self.assertFalse((self.d / 'log').exists(), 'the new job took the slot the head of the queue was due')
        head.communicate(b'\n')
        self.assertEqual(new.wait(timeout=10), 0)
        self.assertEqual([what for _, what, _ in self.events()], ['start', 'end'])

    def test_a_job_given_room_by_a_scheduler_takes_no_slot(self):
        (self.d / 'slots').write_text('0\n')
        got = subprocess.run(['bash', '-c', self.line, 'slot', 'echo', 'ran'], env={**os.environ, 'CINCH_ROOM': 'given'},
                             capture_output=True, text=True, timeout=5, check=False)
        self.assertEqual((got.returncode, got.stdout), (0, 'ran\n'))

    def test_with_no_arguments_it_says_whether_a_slot_is_free(self):
        probe = ['bash', '-c', self.line, 'slot']
        self.assertEqual(subprocess.run(probe, check=False).returncode, 0)
        a, b = self.job('a', 2), self.job('b', 2)
        time.sleep(0.3)
        self.assertEqual(subprocess.run(probe, check=False).returncode, 1)
        a.wait(timeout=10)
        b.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
