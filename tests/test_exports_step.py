"""A port with `exports` in port.json: the kit offers its `package` and `exports` steps, ships their
files under .portkit/, refuses an `exports` entry of the wrong shape or one whose files do not
ship, and gives the tally the standing of the committed result. What the steps do on a machine
(a wheel and a crate, the route cases from Rust and Python) only a machine shows.

    python3 -m unittest discover -s tests
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
                    {'module': 'demo.cinch', 'cases': 'elsewhere'}, {'module': 'demo.cinch', 'cases': 'cases', 'bounded': {'f': ''}}):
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


class Large(unittest.TestCase):
    """One large input for every argument that is bytes, through a stand-in for the harness."""

    LISTED = [  # noqa: RUF012 - never written to
        {'name': 'bad', 'export': 'f', 'args': [{'hex': 'ff'}, 3], 'error': 1},
        {'name': 'good', 'export': 'f', 'args': [{'file': 'in'}, 7], 'accepted': True},
        {'name': 'two', 'export': 'g', 'args': [{'hex': ''}, {'hex': '0102'}], 'returns': 1}]
    HARNESS = '''
import json, os, pathlib, resource, signal, sys
how, where = sys.argv[1], pathlib.Path(sys.argv[2])
case, = json.loads((where / 'cases.json').read_text())['cases']
assert resource.getrlimit(resource.RLIMIT_STACK)[0] == 2 << 20
sizes = [(where / a['file']).stat().st_size if 'file' in a else a for a in case['args'] if isinstance(a, dict)]
if how == 'dies':
    os.kill(os.getpid(), signal.SIGSEGV)
print(case['name'], 'refused', 2 if how == 'differs' else 1)
print('cinch-leak: leaked=%d' % (how == 'leaks'), file=sys.stderr)
sys.exit(1)
'''

    def run_large(self, rust, python='fine', large=None):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp).resolve()
            (tmp / 'in').write_bytes(b'abc')
            (tmp / 'h.py').write_text(self.HARNESS)
            sides = {s: [sys.executable, '-I', tmp / 'h.py', how] for s, how in (('rust', rust), ('python', python))}
            with mock.patch.object(exports, 'LARGE', 5 << 20), contextlib.redirect_stdout(io.StringIO()) as said:
                try:
                    return exports.run_large({'large': large or {}}, self.LISTED, tmp, sides, tmp), said.getvalue()
                except SystemExit as e:
                    return str(e), said.getvalue()

    def test_each_bytes_argument_of_each_export_gets_one(self):
        got, _ = self.run_large('fine', large={'g': 1 << 20})
        self.assertEqual(got, {'f/1': 5 << 20, 'g/1': 1 << 20, 'g/2': 1 << 20})

    def test_the_accepted_case_is_repeated(self):
        read = {'in': b'abc'}
        name, case, i, data = next(iter(exports.large_cases(self.LISTED, {'f': 7}, lambda a: read[a['file']] if 'file' in a else b'')))
        self.assertEqual((name, case['name'], i, data), ('f/1', 'good', 0, b'abcabca'))

    def test_a_crash_a_leak_or_two_answers_fail(self):
        for how, said in (('dies', 'ended by signal 11'), ('leaks', 'leaked=1'), ('differs', 'refused 2')):
            got, printed = self.run_large(how)
            self.assertIn('a large input crashed', got)
            self.assertIn(said, printed)

    def test_a_smaller_size_is_stated_within_bounds(self):
        entry = {'module': 'm.cinch', 'cases': 'c'}
        for large, right in (({'f': 1 << 20}, True), ({'f': 1000}, False), ({'f': 16 << 20}, False), ({'f': True}, False), ([], False)):
            self.assertEqual(not exports.faults({**entry, 'large': large}, lambda _: True), right, large)
        with self.assertRaises(SystemExit):
            list(exports.large_cases(self.LISTED, {'h': 1 << 20}, lambda _: b'x'))


class Stack(unittest.TestCase):
    def test_a_case_runs_on_a_small_stack(self):
        code = ("import resource, sys; print('case', resource.getrlimit(resource.RLIMIT_STACK)[0]); "
                "print('cinch-leak: live=0 leaked=0', file=sys.stderr)")
        with contextlib.redirect_stdout(io.StringIO()):
            got, well = exports.run_cases('python', [sys.executable, '-I', '-c', code], None, 1)
        self.assertEqual((got, well), ({'case': str(2 << 20)}, True))


class Standing(unittest.TestCase):
    """What the tally's callable column reads."""

    ENTRY = {'module': 'demo.cinch', 'cases': 'cases'}  # noqa: RUF012 - never written to
    RESULT = {'module': 'demo.cinch', 'date': '2026-12-24T10:00:00+0000',  # noqa: RUF012 - the same
              'cases': {'a/one': 'bytes 0 e3', 'a/two': 'refused 1', 'b/one': 'returns 1'}, 'files': {'demo.cinch': 'h1'}}

    def standing(self, blob='h1', prefix=None):
        return exports.standing(self.ENTRY, self.RESULT, {'demo.cinch': blob}.get, prefix)

    def test_counts_whole_port_and_part(self):
        self.assertEqual(self.standing(), {'state': 'passed', 'cases': 3, 'date': '2026-12-24', 'large': False, 'short': []})
        self.assertTrue(exports.standing(self.ENTRY, {**self.RESULT, 'large': {'f/1': 2}}, {}.get)['large'])
        self.assertEqual(self.standing(prefix='a/')['cases'], 2)
        self.assertIsNone(self.standing(prefix='c/'))

    def test_a_changed_file_is_stale(self):
        self.assertEqual(self.standing(blob='h2')['state'], 'stale')

    def test_without_exports_or_result(self):
        self.assertIsNone(exports.standing(None, None, {}.get))
        self.assertEqual(exports.standing(self.ENTRY, None, {}.get)['state'], 'unchecked')


class Long(unittest.TestCase):
    """An export counts as callable only with a long route case that succeeded."""

    SIZES = {'long.bin': exports.LONG, 'small.bin': 9}  # noqa: RUF012 - never written to

    def short(self, *cases, answers=None, **entry):
        listed = [{'name': str(i), 'export': 'f', **c} for i, c in enumerate(cases)]
        said = {c['name']: 'accepted' for c in listed} if answers is None else answers
        return exports.without_long({**Standing.ENTRY, **entry}, listed, said, self.SIZES.get)

    def test_a_long_argument_or_answer_that_succeeded(self):
        long, small = {'args': [{'file': 'long.bin'}, 3]}, {'args': [{'file': 'small.bin'}, {'hex': '00ff'}]}
        self.assertEqual(self.short(small, long), [])
        self.assertEqual(self.short(small, answers={'0': f'bytes {exports.LONG} e3'}), [])
        self.assertEqual(self.short(small), ['f'])

    def test_a_refusal_or_a_case_not_run_is_not_one(self):
        long = {'args': [{'file': 'long.bin'}]}
        self.assertEqual(self.short({**long, 'error': 1}, answers={'0': 'refused 1'}), ['f'])
        self.assertEqual(self.short(long, answers={}), ['f'])

    def test_an_export_without_bytes_or_bounded_needs_none(self):
        self.assertEqual(self.short({'args': [3]}), [])
        self.assertEqual(self.short({'args': [{'hex': '00'}]}, bounded={'f': 'a tag of 8 bytes'}), [])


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
