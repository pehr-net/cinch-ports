"""The timing window on a real machine, through your runner: a window opened is reported by
status and admits its own timing step, as the runner's user sees the file. It uses a window
file of its own beside the runner's (`-test` appended), so the machine's builds are not held,
and it drains no build slot. Skipped unless both are set:

    CINCH_PORTS_RUNNER=PATH CINCH_PORTS_LIVE_TARGET=NAME python3 -m unittest tests.test_windows_live

The target need not have the timing role: the test gives it one for its own runs.
"""
import copy
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit import runner as runners  # noqa: E402

TARGET = os.environ.get('CINCH_PORTS_LIVE_TARGET')
NAME = 'cinch-ports-window-test'


@unittest.skipUnless(TARGET and os.environ.get('CINCH_PORTS_RUNNER'), 'needs CINCH_PORTS_RUNNER and CINCH_PORTS_LIVE_TARGET')
class LiveWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = copy.copy(runners.load(None))
        if not getattr(r, 'window_file', None):
            raise unittest.SkipTest('this runner keeps no timing windows')
        r.window_file += '-test'
        r.slots_file = r.slot = None
        r.machines = copy.deepcopy(r.machines)
        r.machines[TARGET]['roles'] = ['build', 'timing']
        cls.r = r

    def tearDown(self):
        self.r.window(TARGET, 'close', NAME)

    def test_open_window_is_reported_and_admits_its_own_timing_step(self):
        r = self.r
        self.assertEqual(r.window(TARGET, 'status'), 1, 'a test window was already open')
        self.assertEqual(r.window(TARGET, 'open', NAME), 0)
        self.assertEqual(r.window(TARGET, 'status'), 0, 'status does not see the window just opened')
        code, out = r.run(TARGET, NAME, '', 'build', 'echo admitted', {}, timing=True, window=NAME, capture=True)
        self.assertEqual((code, out.strip()), (0, 'admitted'))
        self.assertEqual(r.window(TARGET, 'close', NAME), 0)
        code, _ = r.run(TARGET, NAME, '', 'build', 'true', {}, timing=True, window=NAME, capture=True)
        self.assertEqual(code, 75, 'a timing step ran with no window open')


if __name__ == '__main__':
    unittest.main()
