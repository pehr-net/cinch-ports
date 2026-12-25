"""A port with `exports` in port.json: the kit offers its `package` and `exports` steps, ships their
files under .portkit/, refuses an `exports` entry of the wrong shape or one whose files do not
ship, and gives the tally the standing of the committed result. What the steps do on a machine
(a wheel and a crate, the route cases from Rust and Python) only a machine shows.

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
from portkit import exports  # noqa: E402
from portkit.port import Port  # noqa: E402


class ExportsStep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'demo'
        (self.root / 'steps').mkdir(parents=True)
        (self.root / 'steps' / 'check.sh').write_text('true\n')
        (self.root / 'demo.cinch').write_text('-- exports\n')
        (self.root / 'package.toml').write_text('schema = 2\n')
        (self.root / 'cases').mkdir()
        (self.root / 'cases' / 'cases.json').write_text('{"cases": []}\n')
        subprocess.run(['git', 'init', '-q'], cwd=self.root, check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def port(self, **extra):
        doc = {'port': 'demo', 'ship': ['port.json', 'steps', 'demo.cinch', 'package.toml', 'cases'],
               'steps': {'check': {'help': 'checks', 'sandbox': 'build', 'script': 'steps/check.sh'}}, **extra}
        (self.root / 'port.json').write_text(json.dumps(doc))
        return Port(self.root)

    def test_offered_and_shipped(self):
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'cases'})
        self.assertEqual(port.steps['package']['args'], ['package'])
        self.assertEqual(port.steps['exports-check']['args'], ['check'])
        self.assertEqual(port.steps['exports']['bring_back'],
                         [{'from': exports.RESULT_NAME, 'to': 'cases/result.json', 'as': 'file'}])
        self.assertIn('cases/result.json', port.results)
        with tarfile.open(fileobj=io.BytesIO(port.pack())) as tar:
            self.assertLessEqual({'.portkit/exports.sh', '.portkit/exports.py', '.portkit/proofs.py', '.portkit/record.py'},
                                 set(tar.getnames()))

    def test_packs_the_credits_of_a_source(self):
        dep = self.root.parent / 'dep'
        (dep / 'lib').mkdir(parents=True)
        (dep / 'lib' / 'x.cinch').write_text('-- x\n')
        (dep / 'NOTICE').write_text('Copyright Somebody\n')
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'cases'}, sources={'dep': {'ship': ['lib']}})
        with self.assertRaises(SystemExit) as e:   # no licence file yet
            port.pack()
        self.assertIn('no licence file', str(e.exception))
        (dep / 'LICENSE').write_text('terms\n')
        with tarfile.open(fileobj=io.BytesIO(port.pack())) as tar:
            self.assertEqual(tar.extractfile('.portkit/credits/dep/NOTICE').read(), b'Copyright Somebody\n')
            self.assertIn('.portkit/credits/dep/LICENSE', tar.getnames())

    def test_not_offered_without_exports(self):
        port = self.port()
        self.assertFalse({'exports-check', 'package', 'exports'} & set(port.steps))
        with tarfile.open(fileobj=io.BytesIO(port.pack())) as tar:
            self.assertNotIn('.portkit/exports.sh', tar.getnames())

    def test_a_port_of_its_own_exports_step_keeps_it(self):
        own = {'help': 'its own', 'sandbox': 'build', 'script': 'steps/check.sh'}
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'cases'},
                         steps={'exports': own})
        self.assertEqual(port.steps['exports'], own)

    def test_wrong_shape_refused(self):
        for bad in ({'module': 'demo.cinch'}, {'module': 'demo', 'cases': 'cases'}, ['demo.cinch'],
                    {'module': 'demo.cinch', 'cases': 'elsewhere'}):
            with self.subTest(bad=bad), self.assertRaises(SystemExit) as e:
                self.port(exports=bad)
            self.assertIn('exports', str(e.exception))


class Check(unittest.TestCase):
    """`exports-check` with a stand-in for lint.py and for the driver: it runs both, whatever the
    first says, and passes only when both do."""

    def step(self, lint, build):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'project/cases').mkdir(parents=True)
            (root / 'project/cases/lint.py').write_text(f'import sys; print("lint", *sys.argv[1:]); sys.exit({lint})\n')
            driver = root / 'driver'
            driver.write_text(f'#!/bin/sh\necho "driver $*"; exit {build}\n')
            driver.chmod(0o755)
            (root / 'port.json').write_text(json.dumps({'exports': {'module': 'demo.cinch', 'cases': 'cases'}}))
            return subprocess.run([sys.executable, '-I', str(Path(exports.__file__).resolve()), 'check'], cwd=root, capture_output=True, text=True, check=False,
                                  env={'PORT_CACHE': tmp, 'CINCH_PROJECT': str(driver), 'CINCH_STAGE3': 's3', 'CINCH_STAGE3_CACHE': 'c'})

    def test_both_run_and_both_must_pass(self):
        for lint, build, said in ((0, 0, None), (1, 0, 'lint.py found faults'), (0, 1, 'the module does not compile'),
                                  (1, 1, 'lint.py found faults and the module does not compile')):
            with self.subTest(lint=lint, build=build):
                done = self.step(lint, build)
                self.assertIn('lint demo.cinch cases', done.stdout)
                self.assertRegex(done.stdout, 'driver .*--opt 0 --lib shared demo.cinch')
                self.assertEqual(done.returncode, 1 if said else 0)
                if said:
                    self.assertEqual(done.stderr.strip(), f'exports: {said}')


class Standing(unittest.TestCase):
    """What the tally's callable column reads."""

    ENTRY = {'module': 'demo.cinch', 'cases': 'cases'}  # noqa: RUF012 - never written to
    RESULT = {'module': 'demo.cinch', 'date': '2026-12-24T10:00:00+0000',  # noqa: RUF012 - the same
              'cases': {'a/one': 'bytes 0 e3', 'a/two': 'refused 1', 'b/one': 'returns 1'}, 'files': {'demo.cinch': 'h1'}}

    def standing(self, blob='h1', prefix=None):
        return exports.standing(self.ENTRY, self.RESULT, {'demo.cinch': blob}.get, prefix)

    def test_counts_whole_port_and_part(self):
        self.assertEqual(self.standing(), {'state': 'passed', 'cases': 3, 'date': '2026-12-24'})
        self.assertEqual(self.standing(prefix='a/')['cases'], 2)
        self.assertIsNone(self.standing(prefix='c/'))

    def test_a_changed_file_is_stale(self):
        self.assertEqual(self.standing(blob='h2')['state'], 'stale')

    def test_without_exports_or_result(self):
        self.assertIsNone(exports.standing(None, None, {}.get))
        self.assertEqual(exports.standing(self.ENTRY, None, {}.get)['state'], 'unchecked')


if __name__ == '__main__':
    unittest.main()
