"""A port with `exports` in port.json: the kit offers its `package` and `exports` steps, ships their
files under .portkit/, refuses an `exports` entry of the wrong shape or one whose files do not
ship, and gives the tally the standing of the committed result. What the steps do on a machine
(a wheel and a crate, the route cases from Rust and Python) only a machine shows.

    python3 -m unittest discover -s tests
"""
import io
import json
import os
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

    def test_lint_faults_refuse_the_run(self):
        cases = self.root.parent / 'bindings' / 'project' / 'cases'
        cases.mkdir(parents=True)
        port = self.port(exports={'module': 'demo.cinch', 'cases': 'cases'}, sources={'bindings': {'ship': ['project']}})
        port.lint_exports()   # a checkout without the check: said, and the run goes on
        (cases / 'lint.py').write_text('import sys\nprint(*sys.argv[1:])\n')
        port.lint_exports()
        (cases / 'lint.py').write_text('import sys\nsys.exit(1)\n')
        with self.assertRaises(SystemExit) as e:
            port.lint_exports()
        self.assertIn('refused before queueing', str(e.exception))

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
    """`exports-check` with a stand-in for the driver."""

    def step(self, script):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            driver = root / 'driver'
            driver.write_text(f'#!/bin/sh\necho "driver $*"\n{script}\n')
            driver.chmod(0o755)
            (root / 'port.json').write_text(json.dumps({'exports': {'module': 'demo.cinch', 'cases': 'cases'}}))
            return subprocess.run([sys.executable, '-I', str(Path(exports.__file__).resolve()), 'check'], cwd=root, capture_output=True, text=True, check=False,
                                  timeout=30, env={'PATH': os.environ['PATH'], 'PORT_CACHE': tmp, 'CINCH_PROJECT': str(driver), 'CINCH_STAGE3': 's3', 'CINCH_STAGE3_CACHE': 'c'})

    def test_it_asks_the_driver_for_the_objects_alone(self):
        done = self.step('exit 0')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stdout, 'driver .*--opt 0 --lib shared --compile-only demo.cinch')
        self.assertIn('demo.cinch compiles; nothing was linked', done.stdout)

    def test_a_driver_that_fails_or_is_stopped_has_not_compiled_it(self):
        for script in ('echo "unknown name x" >&2; exit 1', 'kill -9 $$'):
            with self.subTest(script=script):
                done = self.step(script)
                self.assertEqual(done.returncode, 1)
                self.assertIn('demo.cinch does not compile', done.stderr)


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


class ResultsAside(unittest.TestCase):
    """What a step brought back does not make the next run's commit dirty, unless the run is made of it."""

    def test_a_result_is_set_aside_and_a_lock_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            step = {'help': 'x', 'sandbox': 'build', 'script': 's.sh', 'bring_back': [
                {'from': 'result.json', 'to': 'conformance/', 'as': 'file'}, {'from': 'x', 'to': 'conformance/zstd/result.json', 'as': 'file'},
                {'from': 'Cargo.lock', 'to': 'crates/Cargo.lock', 'as': 'file'}]}
            names = ('conformance/result.json', 'conformance/zstd/result.json', 'crates/Cargo.lock', 'conformance/judge.py')
            for name in names:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text('old')
            (root / 's.sh').write_text('true\n')
            (root / 'port.json').write_text(json.dumps({'port': 'x', 'ship': ['port.json', 's.sh'], 'steps': {'conformance': step}}))
            git = ['git', '-C', tmp, '-c', 'user.name=t', '-c', 'user.email=t@t']
            subprocess.run([*git, 'init', '-q'], check=True)
            subprocess.run([*git, 'add', '.'], check=True)
            subprocess.run([*git, 'commit', '-q', '-F', '-'], input='x', text=True, check=True)
            for name, dirty in zip(names, (False, False, True, True), strict=True):
                (root / name).write_text('new')
                self.assertEqual(Port(root).commit().endswith('-dirty'), dirty, name)
                (root / name).write_text('old')


if __name__ == '__main__':
    unittest.main()
