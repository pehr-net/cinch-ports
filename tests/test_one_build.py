"""Two runs of one checkout never build in the same place at once: the kit's prove, exports and guards
steps, each run twice together on this machine over a stand-in that notes when it starts and ends."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

STEPS = Path(__file__).resolve().parent.parent / 'portkit' / 'steps'
STAND_IN = """import os, sys, time
with open(os.environ['PORT_CACHE'] + '/seen', 'a', buffering=1) as f:
    f.write('start\\n'); time.sleep(0.3); f.write('end\\n')
sys.exit(3)
"""


class OneBuild(unittest.TestCase):
    def test_a_second_run_waits_and_the_status_is_the_step_s(self):
        for step, script in (('prove', 'proofs'), ('exports', 'exports'), ('guards', 'guards')):
            with self.subTest(step), tempfile.TemporaryDirectory() as d:
                (Path(d) / '.portkit').mkdir()
                (Path(d) / '.portkit' / f'{script}.py').write_text(STAND_IN)
                runs = [subprocess.Popen(['bash', str(STEPS / f'{step}.sh')], cwd=d, env={**os.environ, 'PORT_CACHE': d},
                                         stdout=subprocess.PIPE, text=True) for _ in range(2)]
                said = [r.communicate(timeout=20)[0] for r in runs]
                self.assertEqual([r.returncode for r in runs], [3, 3])
                self.assertEqual((Path(d) / 'seen').read_text().split(), ['start', 'end'] * 2)
                self.assertLessEqual(sum('waiting: ' in s for s in said), 1)


if __name__ == '__main__':
    unittest.main()
