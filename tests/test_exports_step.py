"""A port with `exports` in port.json: the kit offers its `exports` step, ships the step's script
under .portkit/, refuses a port that ships that path itself, and refuses an `exports` entry of
the wrong shape. What the step does on a machine (a crate and a wheel, the route cases from Rust
and Python) only a machine shows.

    python3 -m unittest discover -s tests
"""
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit.port import EXPORTS, Port  # noqa: E402


class ExportsStep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'demo'
        (self.root / 'steps').mkdir(parents=True)
        (self.root / 'steps' / 'check.sh').write_text('true\n')
        (self.root / 'demo.cinch').write_text('-- exports\n')
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def port(self, **extra):
        doc = {'port': 'demo', 'ship': ['port.json', 'steps', 'demo.cinch'],
               'steps': {'check': {'help': 'checks', 'sandbox': 'build', 'script': 'steps/check.sh'}}, **extra}
        (self.root / 'port.json').write_text(json.dumps(doc))
        return Port(self.root)

    def test_offered_and_shipped(self):
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'conformance/routes'})
        self.assertIs(port.steps['exports'], EXPORTS)
        with tarfile.open(fileobj=io.BytesIO(port.pack())) as tar:
            self.assertIn('.portkit/exports.sh', tar.getnames())

    def test_not_offered_without_exports(self):
        port = self.port()
        self.assertNotIn('exports', port.steps)
        with tarfile.open(fileobj=io.BytesIO(port.pack())) as tar:
            self.assertNotIn('.portkit/exports.sh', tar.getnames())

    def test_a_port_of_its_own_exports_step_keeps_it(self):
        own = {'help': 'its own', 'sandbox': 'build', 'script': 'steps/check.sh'}
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'cases'},
                         steps={'exports': own})
        self.assertEqual(port.steps['exports'], own)

    def test_wrong_shape_refused(self):
        for bad in ({'module': 'demo.cinch'}, {'module': 'demo', 'cases': 'c'}, ['demo.cinch']):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as e:
                self.port(exports=bad)
            self.assertIn('exports', str(e.exception))


if __name__ == '__main__':
    unittest.main()
