"""Leftover trees on a real machine, through your runner: a run's tree that nothing cleaned up
is removed by a later ship once older than `stale_minutes`, which the test sets to 1, while
the later run's tree stays. It uses a port name of its own and drains no build slot. Skipped
unless both are set (it takes about two minutes):

    CINCH_PORTS_RUNNER=PATH CINCH_PORTS_LIVE_TARGET=NAME python3 -m unittest tests.test_runs_live
"""
import copy
import os
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from portkit import runner as runners  # noqa: E402
from test_runs import tar_of  # noqa: E402

TARGET = os.environ.get('CINCH_PORTS_LIVE_TARGET')
NAME = 'cinch-ports-sweep-test'


@unittest.skipUnless(TARGET and os.environ.get('CINCH_PORTS_RUNNER'), 'needs CINCH_PORTS_RUNNER and CINCH_PORTS_LIVE_TARGET')
class LiveSweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = copy.copy(runners.load(None))
        if not hasattr(r, 'stale_minutes'):
            raise unittest.SkipTest('this runner keeps no stale-tree sweep')
        r.stale_minutes, r.slots_file, r.slot = 1, None, None
        cls.r = r

    def exists(self, run):
        tree = self.r.places(TARGET, NAME, '-lane', run)['PORT_TREE']
        code, _ = self.r.run(TARGET, NAME, '-lane', 'build', f'test -d {tree} && echo present || echo absent',
                             {}, capture=True, run='probe')
        return _.strip().splitlines()[-1] if _ else None

    def tearDown(self):
        for run in ('left', 'next', 'probe'):
            self.r.clean(TARGET, NAME, '-lane', run)

    def test_leftover_tree_is_removed_by_a_later_ship(self):
        r = self.r
        self.assertEqual(r.ship(TARGET, NAME, '-lane', tar_of('f', 'x'), run='left'), 0)
        self.assertEqual(r.ship(TARGET, NAME, '-lane', tar_of('f', 'x'), run='probe'), 0)
        self.assertEqual(self.exists('left'), 'present')
        time.sleep(125)
        self.assertEqual(r.ship(TARGET, NAME, '-lane', tar_of('f', 'x'), run='next'), 0)
        r.ship(TARGET, NAME, '-lane', tar_of('f', 'x'), run='probe')
        self.assertEqual(self.exists('left'), 'absent')
        self.assertEqual(self.exists('next'), 'present')


if __name__ == '__main__':
    unittest.main()
