"""What compiler checked a port's claims: its upstream commit and patches read from its tree
(portbench/record.py), recorded by the prove step (portkit/proofs.py) and said by the tally."""
import json
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portbench import record  # noqa: E402
from portkit import port, proofs  # noqa: E402

try:
    import scipy  # noqa: F401 -- the tally's own dependency
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'portbench'))
    import tally
except ImportError:
    tally = None

HASH = '0123456789'


class Tree(unittest.TestCase):
    """A compiler's tree with two upstream commits, and two patches to apply to it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.tree, self.patches = self.d / 'tree', self.d / 'patches'
        stage = self.tree / 'build' / 'stage3'
        stage.mkdir(parents=True)
        self.patches.mkdir()
        (stage / 'cinch').write_text('stage 3')
        (self.d / 'driver').write_text('driver')
        (self.tree / '.gitignore').write_text('build/\n')
        self.git('init', '-q')
        self.commit('Upstream one')
        self.base = self.commit('Upstream two')
        for n, subject in (('0001', 'First fix'), ('0002', 'Second fix, with a title long enough\n that it wraps')):
            (self.patches / f'{n}-x.patch').write_text(f'From: a <a@b>\nSubject: [PATCH] {subject}\n---\n')
        self.env = {'CINCH_STAGE3_TREE': str(self.tree), 'CINCH_STAGE3': str(stage),
                    'CINCH_PROJECT': str(self.d / 'driver'), 'CINCH_CLANG': '/nonexistent/clang'}

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.tree), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def commit(self, subject):
        with (self.tree / 'a').open('a') as f:
            f.write(subject + '\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', subject)
        return self.git('rev-parse', 'HEAD')

    def commit_patches(self):
        self.commit('First fix')
        self.commit('Second fix, with a title long enough that it wraps')

    def facts(self, **env):
        return proofs.compiler_facts({**self.env, **env})

    def test_patches_the_tree_committed_are_not_taken_for_upstream(self):
        self.commit_patches()
        c = record.compiler(self.tree, self.patches)
        self.assertEqual((c['upstream_rev'], len(c['patches'])), (self.base, 2))
        self.assertIsNotNone(c['tree_diff_sha256'])

    def test_patches_left_uncommitted_stand_on_head(self):
        (self.tree / 'a').write_text('patched')
        c = record.compiler(self.tree, self.patches)
        self.assertEqual(c['upstream_rev'], self.base)
        self.assertIsNotNone(c['tree_diff_sha256'])

    def test_patches_the_tree_does_not_bear_out_name_no_upstream_commit(self):
        self.assertIsNone(record.compiler(self.tree, self.patches)['upstream_rev'])
        self.commit('Second fix, with a title long enough that it wraps')
        self.commit('First fix')
        self.assertIsNone(record.compiler(self.tree, self.patches)['upstream_rev'])

    def test_a_patch_commit_is_never_named_upstream_when_only_some_titles_match(self):
        self.commit('First fix')
        self.commit('Second fix, retitled')
        (self.tree / 'a').write_text('and an uncommitted change')
        self.assertIsNone(record.compiler(self.tree, self.patches)['upstream_rev'])

    def test_the_drivers_source_key_is_read_from_its_path(self):
        driver = self.d / 'base.driver' / 'abc123' / 'release' / 'cinch-project'
        driver.parent.mkdir(parents=True)
        driver.write_text('driver')
        self.assertEqual(self.facts(CINCH_PROJECT=str(driver))['driver_key'], 'abc123')
        self.assertIsNone(self.facts()['driver_key'])

    def test_a_plain_compiler_is_recorded_as_one(self):
        c = self.facts(CINCH_BASE=self.base, CINCH_PATCHES=str(self.d / 'none'))
        self.assertEqual((c['upstream_rev'], c['patches'], c['tree_diff_sha256']), (self.base, [], None))
        self.assertEqual((len(c['stage3_sha256']), len(c['driver_sha256']), c['llvm']), (64, 64, None))
        json.dumps(c)

    def test_missing_patches_are_unknown_never_plain_upstream(self):
        self.commit_patches()
        gone = str(self.d / 'none')
        self.assertIsNone(self.facts(CINCH_PATCHES=gone)['patches'])
        with self.assertRaises(SystemExit) as e:
            self.facts(CINCH_PATCHES=gone, CINCH_BASE=self.base)
        self.assertIn('CINCH_BASE', str(e.exception))


@unittest.skipIf(tally is None, "needs the results page's libraries: README, `tests/`")
class Said(unittest.TestCase):
    def said(self, compiler, state='proved'):
        return tally.checked_on({'claims': {'parser/bounds': state}, 'compiler': compiler})

    def test_the_tally_says_plain_only_of_a_compiler_known_to_be(self):
        plain = {'upstream_rev': HASH, 'patches': [], 'tree_diff_sha256': None}
        self.assertEqual(self.said(plain), '; checked with plain upstream `012345678`')
        patched = {**plain, 'patches': [{'file': '0001-a.patch'}, {'file': '0002-b.patch'}], 'tree_diff_sha256': 'x'}
        self.assertIn('patches 0001 to 0002, not with plain upstream', self.said(patched))
        for other in (None, {**plain, 'patches': None}, {**plain, 'upstream_rev': None}, {**plain, 'tree_diff_sha256': 'x'}):
            self.assertNotIn('plain', self.said(other))
            self.assertTrue(self.said(other))
        self.assertEqual(self.said(None, 'unchecked'), '')

    def test_an_even_ratio_reads_as_english(self):
        self.assertEqual([tally.render.against_words(r, 'it') for r in (1.04, 3.1)], ['about as fast as it', '3.1x slower than it'])

    def test_a_proof_made_with_a_held_patch_says_so(self):
        held = tally.PROOF_SETS['held_patches'][0]
        def note(*files):
            return tally.held({'compiler': {'patches': [{'file': f} for f in files]}})
        self.assertEqual(note(f'{held}-a.patch', '9998-b.patch'), f' with patches now held ({held})')
        self.assertEqual((note('9998-b.patch'), note(), tally.held({'compiler': None})), ('', '', ''))

    def test_a_port_with_no_list_of_functions_is_not_counted_rather_than_none(self):
        result = {'suite': 's', 'date': 'd', 'passed': 390, 'total': 390, 'sections': {'a': {'passed': 390, 'total': 390}, 'b': {'skipped': 945}}}
        listed = tally.Entry({'name': 'a'}, 'main', coverage={'counted_by': 'feature', 'total': 4, 'planned': 3, 'left_out': {'x': 'y'},
                                                              'code': 3, 'tests': 2, 'safe': 1, 'right': 0})
        rows = [x for x in tally.coverage_section([listed, tally.Entry({'name': 'b'}, 'main', conformance=result)]).splitlines() if x.startswith(('| a', '| b'))]
        self.assertEqual(rows, ['| a | 4 features, roughly | 75% (3 of 4) | 50% (2 of 4) | 25% (1 of 4) | 0% (0 of 4) | 100% (3 of 3) | 1 | - |',
                                '| b | not counted | | | | | | | 29% (390 of 1335) |'])

    def test_a_complete_port_has_every_planned_function(self):
        def entry(status, code):
            listed = code and {'counted_by': 'function', 'planned': 37, 'code': code}
            return tally.Entry({'name': 'a', 'status': status}, 'main', coverage=listed)
        self.assertEqual(tally.unfinished([entry('complete', 25), entry('complete', None)]),
                         ['ports.json: a is complete, and 12 of its 37 planned functions are not written',
                          'ports.json: a is complete, and its functions are not counted'])
        self.assertEqual(tally.unfinished([entry('complete', 37), entry('conformant', 25), entry('started', None)]), [])

    def test_a_release_is_the_newest_tag_its_ref_holds(self):
        with tempfile.TemporaryDirectory() as d:
            run = lambda *a: tally.git(d, '-c', 'user.name=t', '-c', 'user.email=t@example.com', '-c', 'tag.gpgsign=false', '-c', 'commit.gpgsign=false', *a)
            run('init', '-q', '-b', 'main')
            run('commit', '-q', '--allow-empty', '-m', 'a')
            self.assertIsNone(tally.released(d, 'main'))
            for v in ('v0.1.1', 'v0.1.2', 'vendor'):
                run('commit', '-q', '--allow-empty', '-m', v)
                run('tag', '-a', v, '-m', v)
            self.assertEqual((tally.released(d, 'main'), tally.released(d, 'v0.1.1')), ('0.1.2', '0.1.1'))

    def test_the_page_takes_the_newest_record_a_user_could_build(self):
        built = {'bench/results/1.json': None, 'bench/results/2.json': False, 'bench/results/3.json': True, 'bench/results/4.json': False}

        def git(repo, *args):
            return ' '.join(built) if args[0] == 'ls-tree' else 'abc' if args[0] == 'log' else args[1].partition(':')[2]

        def summary(name):
            return types.SimpleNamespace(bench='compare', cases=[types.SimpleNamespace(name='c')],
                                         context={'date': name, 'build': {'scalar_imports': built[name]},
                                                  'compiler': {'patches': [{'file': '0074-x.patch'}] if '4' in name else []}})
        entry = tally.Entry({'name': 'a', 'cases': None}, 'main', Path())
        with (mock.patch.object(tally, 'git', git), mock.patch.object(tally.json, 'loads', lambda t: {}),
              mock.patch.object(tally.an, 'load', lambda text, origin: text), mock.patch.object(tally.an, 'summarise', summary),
              mock.patch.object(tally.an, 'words', lambda s, doc: s)):
            tally.find_record(entry)
        self.assertEqual(entry.record, '2.json')
        self.assertTrue(entry.patched)


class Shipped(unittest.TestCase):
    def test_the_step_finds_the_record_module_beside_it_under_python_I(self):
        with tempfile.TemporaryDirectory() as d:
            for name, path in port.PROVE_FILES.items():
                (Path(d) / Path(name).name).write_bytes(path.read_bytes())
            code = f'import runpy; m = runpy.run_path({d + "/proofs.py"!r}); print(m["kit_module"]("portbench", "record").__file__)'
            got = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, text=True, check=False, cwd=d)
        self.assertEqual(got.stdout.strip(), f'{d}/record.py', got.stderr)


if __name__ == '__main__':
    unittest.main()
