"""SystemdSsh.place: which machine a step goes to when none is named (README, "Runners")."""
import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit.systemd_ssh import SystemdSsh, slice_dir  # noqa: E402


class Seen(SystemdSsh):
    """A runner whose machines report the given loads: (slot free, units, window open, lacks),
    or None for a machine that does not answer."""

    def __init__(self, loads, default='b'):
        super().__init__(machines={t: {'machine': t, 'ssh': [t]} for t in loads}, default=default,
                         home='/h', user='u', cinch={'CINCH': '/c'})
        self.loads = loads

    def load(self, target, timing):
        return self.loads[target]


def chosen(loads, **kw):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        t = Seen(loads, **kw).pick(None, place=True)
    return t, err.getvalue()


class Place(unittest.TestCase):
    def test_a_free_slot_wins_over_a_shorter_queue(self):
        self.assertEqual(chosen({'a': (False, 1, False, []), 'b': (True, 9, False, [])})[0], 'b')

    def test_with_every_slot_busy_the_shortest_queue_wins(self):
        self.assertEqual(chosen({'a': (False, 14, False, []), 'b': (False, 3, False, [])})[0], 'b')

    def test_a_tie_goes_to_the_default(self):
        self.assertEqual(chosen({'a': (True, 0, False, []), 'b': (True, 0, False, [])})[0], 'b')
        self.assertEqual(chosen({'a': (True, 0, False, []), 'b': (True, 0, False, [])}, default='a')[0], 'a')

    def test_a_machine_in_a_timing_window_gets_no_build(self):
        self.assertEqual(chosen({'a': (False, 9, False, []), 'b': (True, 0, True, [])})[0], 'a')

    def test_a_lane_one_machine_has_goes_there_and_says_so(self):
        t, why = chosen({'a': (False, 14, False, []), 'b': (True, 0, False, ['/c'])})
        self.assertEqual(t, 'a')
        self.assertIn('the only one with the lane', why)

    def test_a_lane_no_machine_has_is_refused_by_name(self):
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stderr(io.StringIO()):
            Seen({'a': (True, 0, False, ['/c']), 'b': (True, 0, False, ['/c'])}).pick(None, place=True)
        self.assertIn('lacks /c', str(e.exception))

    def test_a_machine_that_does_not_answer_is_skipped(self):
        t, why = chosen({'a': None, 'b': (False, 5, False, [])})
        self.assertEqual(t, 'b')
        self.assertIn('a: does not answer', why)

    def test_a_named_target_is_not_placed(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(Seen({'a': (False, 99, False, []), 'b': (True, 0, False, [])}).pick('a', place=True), 'a')


class Load(unittest.TestCase):
    """What a machine is asked, the line run here: no slots file, so one slot, held or not."""

    def load(self, room, held=False):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'target').mkdir()
            r = SystemdSsh(machines={'vm': {'machine': 'vm', 'ssh': []}}, default='vm', home=d, user='u', cinch={},
                           slots_file=f'{d}/slots', unit_slice='none.slice', room=room and (lambda: room))
            r.ssh = lambda t, line, **k: subprocess.run(['bash', '-c', line.replace('sudo -u u ', '')], check=False, **k)
            cmd = ['flock', '-x', f'{d}/target/build.lock', 'sh', '-c', 'echo up; read _']
            holder = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) if held else None
            if holder:
                holder.stdout.readline()
            try:
                return r.load('vm', False)
            finally:
                if holder:
                    holder.communicate(b'\n')

    def test_a_scheduler_answers_for_its_machine_and_its_waiting_jobs_count(self):
        self.assertEqual(self.load("echo 'free 0'", held=True), (True, 0, False, []))
        self.assertEqual(self.load("if true; then echo 'busy 4'; fi"), (False, 4, False, []))

    def test_a_dash_in_a_slices_name_nests_it(self):
        self.assertEqual(slice_dir('system.slice'), '/sys/fs/cgroup/system.slice')
        self.assertEqual(slice_dir('a-b-c.slice'), '/sys/fs/cgroup/a.slice/a-b.slice/a-b-c.slice')

    def test_a_machine_without_one_is_asked_for_its_slots(self):
        for room in (None, 'true', 'if false; then echo free 0; fi'):
            self.assertEqual(self.load(room), (True, 0, False, []))
            self.assertEqual(self.load(room, held=True), (False, 0, False, []))


if __name__ == '__main__':
    unittest.main()
