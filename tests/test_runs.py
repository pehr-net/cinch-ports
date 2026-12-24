"""Two runs of one checkout at once, checked on this machine with the reference runner's shell
lines run locally (tests/test_windows.py's Local): each run ships to a tree and an output of its
own, a second ship leaves the first run's tree alone, clean removes only its own run's, and a
ship removes its port's trees and outputs a day old, in any lane. On a machine, two overlapping `run.py --sh`
runs of one port show it: the first, sleeping, still finds its tree after the second ships.

    python3 -m unittest discover -s tests
"""
import io
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_windows import Local  # noqa: E402


class FindLocal(Local):
    """Local, with `sudo find` stripped too and a ship's tar handed to the line."""

    def ssh(self, target, line, **kw):
        line = re.sub(r'sudo install -d -o \S+ -g \S+', 'install -d', line.replace('sudo find', 'find'))
        line = line.replace(f'sudo -u {self.user} ', '').replace('sudo rm', 'rm')
        return subprocess.run(['bash', '-c', line], input=kw.get('input'), capture_output=True,
                              timeout=5, check=False)


def tar_of(name, text):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w:gz') as tar:
        data = text.encode()
        info = tarfile.TarInfo(name)
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class Runs(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        h = self.home.name
        os.mkdir(f'{h}/work')
        self.r = FindLocal(machines={'vm': {'machine': 'vm', 'ssh': [], 'roles': ['build']}},
                           default='vm', home=h, user='cinch', cinch={})

    def tearDown(self):
        self.home.cleanup()

    def test_runs_have_their_own_tree_and_output(self):
        a, b = (self.r.places('vm', 'p', '-lane', run) for run in ('1a', '2b'))
        self.assertNotEqual(a['PORT_TREE'], b['PORT_TREE'])
        self.assertNotEqual(a['PORT_OUT'], b['PORT_OUT'])
        self.assertEqual(a['PORT_CACHE'], b['PORT_CACHE'])

    def test_second_ship_leaves_the_first_tree(self):
        self.assertEqual(self.r.ship('vm', 'p', '-lane', tar_of('f', 'first'), run='1a'), 0)
        self.assertEqual(self.r.ship('vm', 'p', '-lane', tar_of('f', 'second'), run='2b'), 0)
        a, b = (Path(self.r.places('vm', 'p', '-lane', run)['PORT_TREE']) for run in ('1a', '2b'))
        self.assertEqual((a / 'f').read_text(), 'first')
        self.assertEqual((b / 'f').read_text(), 'second')
        self.r.clean('vm', 'p', '-lane', '1a')
        self.assertFalse(a.exists())
        self.assertEqual((b / 'f').read_text(), 'second')

    def test_ship_removes_day_old_trees_and_outputs_of_its_port(self):
        w = Path(self.home.name) / 'work'
        old = [w / n for n in ('p-tree-lane-old', 'p-out-other-old', 'p-tree-lane', 'p-out', 'p-tree')]
        keep = [w / 'p-tree-lane-recent', w / 'q-tree-lane-old', w / 'tree-kit']
        for d in old + keep:
            d.mkdir()
        past = time.time() - 2 * 86400
        for d in old + keep[1:]:
            os.utime(d, (past, past))
        self.r.ship('vm', 'p', '-lane', tar_of('f', 'x'), run='new')
        self.assertEqual([d.name for d in old if d.exists()], [])
        self.assertEqual([d.name for d in keep if not d.exists()], [])


if __name__ == '__main__':
    unittest.main()
