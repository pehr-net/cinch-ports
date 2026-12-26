"""What each side of a comparison checks of its input (portbench/README.md, "What each side checks")."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

KIT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(KIT), str(KIT / 'portbench')]
import record  # noqa: E402 - after the kit is on the path
from portkit import port  # noqa: E402

try:
    import analysis
    import render
except ImportError:     # they draw with matplotlib
    render = None

OURS, THEIRS = ({'checks': c, 'read': 'x 1.0'} for c in (['lengths'], ['lengths', 'null counts']))


class Table(unittest.TestCase):
    def test_the_longest_key_that_fits_holds(self):
        table = {'*': {'a': 1}, 'read/': {'a': 2}, 'read/ints': {'a': 3}}
        self.assertEqual([record.checks_of(table, c)['a'] for c in ('write', 'read/text', 'read/ints')], [1, 2, 3])
        self.assertEqual(record.checks_of({'read/': {}}, 'write'), {})

    def test_a_row_without_its_source_is_refused(self):
        self.assertEqual(record.stated({'*': {'a': OURS}}), {'*': {'a': OURS}})
        for bad in ({'checks': ['x']}, {'checks': 'x', 'read': 'y'}, {'checks': [], 'read': ''}, ['x']):
            self.assertRaises(ValueError, record.stated, {'*': {'a': bad}})

    def test_the_file_beside_the_copy_is_read_and_none_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'checks.json'
            self.assertEqual(record.checks(path), {})
            path.write_text(json.dumps({'*': {'a': OURS}}))
            self.assertEqual(record.checks(path), {'*': {'a': OURS}})


class Shipped(unittest.TestCase):
    def test_the_file_ships_wherever_the_record_module_does(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'bench').mkdir()
            for f in ('checks.json', 'record.py', 'compare.py'):
                (Path(d) / 'bench' / f).write_text('{}')
            for ship, held in ((['bench/record.py'], True), (['bench'], True), (['bench/compare.py'], False)):
                p = object.__new__(port.Port)
                p.root, p.name, p.doc = Path(d), 'cinch-x', {'port': 'cinch-x', 'ship': ship}
                self.assertEqual(PurePosixPath('bench/checks.json') in p.overlay(), held, ship)


class Driver(unittest.TestCase):
    def test_a_record_names_the_build_of_the_driver(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'base.driver' / 'abc123' / 'cinch-project'
            path.parent.mkdir(parents=True)
            path.write_text('driver')
            with mock.patch.dict(os.environ, {'CINCH_PROJECT': str(path)}):
                self.assertEqual(record.driver(), {'driver_key': 'abc123', 'driver_sha256': hashlib.sha256(b'driver').hexdigest()})
            with mock.patch.dict(os.environ, {'CINCH_PROJECT': ''}):
                self.assertEqual(record.driver(), {'driver_key': None, 'driver_sha256': None})


@unittest.skipUnless(render, "needs the reports' libraries: README, `tests/`")
class Copy(unittest.TestCase):
    def test_a_copy_newer_than_the_kit_stops_the_report(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / 'bench').mkdir()
            copy = Path(d) / 'bench' / 'record.py'
            copy.write_text(render.COPY_HEADER.format(commit='0' * 40) + '\nnewer = 1\n')
            with self.assertRaises(SystemExit) as e:
                render.check_copy(Path(d))
            self.assertIn('does not hold', str(e.exception))
            head = subprocess.run(['git', '-C', str(KIT), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
            copy.write_text(render.COPY_HEADER.format(commit=head) + '\nolder = 1\n')
            with contextlib.redirect_stderr(io.StringIO()) as said:
                render.check_copy(Path(d))
            self.assertIn('warning', said.getvalue())


@unittest.skipUnless(render, "needs the results page's libraries: README, `tests/`")
class Reports(unittest.TestCase):
    def summary(self, table, case='read', date='2026-12-25'):
        impls = {'cinch-x': {'role': 'cinch'}, 'x-rs': {'role': 'rust'}}
        entries = [{'case': case, 'implementation': i, 'repetition_index': n, 'real_time': 100 + n, 'time_unit': 'ns', 'answer': 1, 'input': 'verified'}
                   for i in impls for n in range(3)]
        return analysis.checks([analysis.summarise({'context': {'implementations': impls, 'date': date, 'port': 'cinch-x', 'machine': 'm'}, 'benchmarks': entries})],
                               json.dumps(table) if table else None)[0]

    def test_a_difference_is_named_in_either_direction(self):
        for ours, theirs, said in ((OURS, THEIRS, 'x-rs checks null counts, which Cinch does not'),
                                   (THEIRS, OURS, 'Cinch checks null counts, which x-rs does not'), (OURS, OURS, '')):
            s = self.summary({'*': {'cinch-x': ours, 'x-rs': theirs}})
            self.assertEqual(render.input_note(s, s.cases[0], 'x-rs'), said)
            self.assertIn('x-rs: ' + ', '.join(theirs['checks']) + ' (read in the source, x 1.0)', render.results_table(s))

    def test_rows_of_no_case_in_the_record_are_not_printed(self):
        said = render.checks_lines(self.summary({'read': {'cinch-x': OURS}, 'checked/': {'x-rs': THEIRS}, '*': {'x-rs': OURS}}))
        self.assertIn('`read`', said)
        self.assertNotRegex(said, 'checked/|every')

    def test_a_whole_group_of_cases_is_named_once(self):
        every = ['sign/a', 'sign/b', 'verify/a', 'verify/b', 'keygen']
        self.assertEqual(render.where(every, every), '')
        self.assertEqual(render.where(['sign/a', 'sign/b', 'verify/b', 'keygen'], every), ' (in sign/, verify/b, keygen)')

    def test_two_sides_said_to_verify_are_not_taken_for_alike(self):
        for table in (None, {'*': {'cinch-x': OURS}}):
            self.assertIn('does not say', render.results_table(self.summary(table)))
        self.assertNotIn('does not say', render.results_table(self.summary({'*': {'cinch-x': OURS, 'x-rs': OURS}})))

    def test_the_readme_has_the_times_and_the_report_the_ratios_too(self):
        s = self.summary({'*': {'cinch-x': OURS, 'x-rs': THEIRS}})
        full, times = render.results_table(s), render.results_table(s, ratios=False)
        self.assertIn('time ratio, below 1', full)
        self.assertNotIn('ratio, below 1', times)
        self.assertNotIn('a ratio is', times)
        head, rule, *rows = [x for x in times.splitlines() if x.startswith('|')]
        self.assertEqual(head.count('ms per call'), len(s.implementations))
        self.assertTrue(rows and all(r.count('|') == head.count('|') == rule.count('|') for r in rows))
        self.assertIn('Not like for like', times)    # what stands under the table stays

    def test_the_readme_names_the_cases_without_a_difference(self):
        s = self.summary({})
        case, n = next((c, n) for c in s.cases for n in c.comparisons)
        said = render.significance_line([case.comparisons[n]] * 2)
        with mock.patch.object(analysis.Comparison, 'verdict', 'no difference shown'):
            self.assertIn('No difference is shown', render.results_table(s, ratios=False))
        shown = mock.Mock(verdict='Cinch slower', p=0.0001)
        self.assertIn('except `a` against x-rs.', render.significance_line([shown, mock.Mock(verdict='', p=1)], '`a` against x-rs'))
        self.assertNotIn(render.SAME, said)

    def test_a_record_that_holds_its_checks_keeps_them(self):
        s = self.summary({'*': {'cinch-x': OURS, 'x-rs': THEIRS}})
        old, only = self.summary(None, date='2026-12-24'), self.summary(None, case='write', date='2026-12-23')
        analysis.checks([only, s, old], json.dumps({'*': {'x-rs': OURS}}))
        self.assertEqual((s.context['checks']['*']['x-rs'], old.context['checks']), (THEIRS, {}), 'the file is of the newer program')
        self.assertEqual(only.context['checks'], {'*': {'x-rs': OURS}}, 'the newest record of its case')

    def test_the_file_describes_only_the_newest_record_of_a_case(self):
        new, old = self.summary(None), self.summary(None, date='2026-12-24')
        analysis.checks([new, old], json.dumps({'*': {'x-rs': OURS}}))
        self.assertEqual((new.context['checks'], old.context['checks']), ({'*': {'x-rs': OURS}}, {}))


if __name__ == '__main__':
    unittest.main()
