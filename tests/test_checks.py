"""What each side of a comparison checks of its input (portbench/README.md, "What each side checks")."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'portbench'))
import record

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


@unittest.skipUnless(render, "needs the results page's libraries: README, `tests/`")
class Reports(unittest.TestCase):
    def summary(self, table, case='read'):
        impls = {'cinch-x': {'role': 'cinch'}, 'x-rs': {'role': 'rust'}}
        entries = [{'case': case, 'implementation': i, 'repetition_index': n, 'real_time': 100 + n, 'time_unit': 'ns', 'answer': 1, 'input': 'verified'}
                   for i in impls for n in range(3)]
        return analysis.checks(analysis.summarise({'context': {'implementations': impls, 'date': '2026-12-25', 'port': 'cinch-x', 'machine': 'm'}, 'benchmarks': entries}),
                               json.dumps(table) if table else None)

    def test_a_difference_is_named_in_either_direction(self):
        for ours, theirs, said in ((OURS, THEIRS, 'in read, x-rs checks null counts, which Cinch does not'),
                                   (THEIRS, OURS, 'in read, Cinch checks null counts, which x-rs does not'), (OURS, OURS, '')):
            s = self.summary({'*': {'cinch-x': ours, 'x-rs': theirs}})
            self.assertEqual(render.input_note(s, s.cases[0], 'x-rs'), said)
            self.assertIn('x-rs: ' + ', '.join(theirs['checks']) + ' (read in the source, x 1.0)', render.results_table(s))

    def test_two_sides_said_to_verify_are_not_taken_for_alike(self):
        for table in (None, {'*': {'cinch-x': OURS}}):
            self.assertIn('has not been read', render.results_table(self.summary(table)))
        self.assertNotIn('has not been read', render.results_table(self.summary({'*': {'cinch-x': OURS, 'x-rs': OURS}})))

    def test_a_record_that_holds_its_checks_keeps_them(self):
        s = self.summary({'*': {'cinch-x': OURS, 'x-rs': THEIRS}})
        self.assertEqual(analysis.checks(s, '{}').context['checks']['*']['x-rs'], THEIRS)


if __name__ == '__main__':
    unittest.main()
