"""portkit/registry.py: the registry as committed, and a port's conformance result."""
import csv
import sys
import unittest
import warnings
from pathlib import Path
from unittest import mock

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import exports, ledger, registry, strictjson  # noqa: E402

try:
    import scipy  # noqa: F401 -- the tally's own dependency
    sys.path.insert(0, str(KIT / 'portbench'))
    import tally
except ImportError:
    tally = None

GOOD = {'suite': 'zstd', 'passed': 2, 'total': 3, 'date': '2026-12-25'}


class Registry(unittest.TestCase):
    def test_the_committed_registry_is_sound(self):
        self.assertEqual(registry.faults(strictjson.load(KIT / 'ports.json')), [])

    def test_a_result_may_carry_its_sections(self):
        self.assertIsNone(registry.conformance_fault(GOOD))
        self.assertIsNone(registry.conformance_fault({**GOOD, 'sections': {}}))

    def test_a_result_may_name_the_commit_it_ran_on(self):
        for commit in ('85777be', '85777be-dirty'):
            self.assertIsNone(registry.conformance_fault({**GOOD, 'sections': {}, 'port_commit': commit}))
        for commit in (None, '', 'main', 7):
            self.assertIsNotNone(registry.conformance_fault({**GOOD, 'port_commit': commit}), commit)

    def test_a_result_of_another_shape_is_refused(self):
        for bad in ([], {**GOOD, 'more': 1}, {'suite': 'zstd'}, {**GOOD, 'passed': 4}, {**GOOD, 'passed': '2'},
                    {**GOOD, 'passed': 0, 'total': 0}, {**GOOD, 'passed': True}):
            self.assertIsNotNone(registry.conformance_fault(bad), bad)

    def test_a_whole_repository_does_not_count_its_parts(self):
        self.assertTrue(registry.owns('compute/filter', 'compute/'))
        self.assertFalse(registry.owns('read/ints', 'compute/'))
        self.assertTrue(registry.owns('read/ints', None, ('compute/',)))
        self.assertFalse(registry.owns('compute/filter', None, ('compute/',)))
        self.assertTrue(registry.owns('compute/filter', None))
        entry = {'module': 'm', 'cases': 'conformance/routes'}
        result = {'module': 'm', 'files': {}, 'cases': {'read/ints': {}, 'compute/filter': {}, 'compute/sum': {}}, 'date': '2026-12-25'}
        self.assertEqual(exports.standing(entry, result, None, None, ('compute/',))['cases'], 1)
        self.assertEqual(exports.standing(entry, result, None, 'compute/')['cases'], 2)
        doc = {'entries': {str(n): {'recorded': '2026-12-25', 'ours': [o]} for n, o in enumerate(('arrow/buf.cinch', 'compute/sum.cinch'))}}
        with mock.patch.object(ledger, 'pending', lambda d: d['entries'].items()):
            self.assertEqual(ledger.figures(doc, others=('compute/',))['pending'], 1)
            self.assertEqual(ledger.figures(doc, prefix='compute/')['pending'], 1)
            self.assertEqual(ledger.figures(doc)['pending'], 2)

    def test_a_library_counted_in_several_lists_has_a_line_for_each(self):
        entry = {'name': 'x', 'repo': 'x', 'part': None, 'cases': None, 'library': 'X', 'competitors': {}, 'url': None, 'status': 'started', 'proof_kinds': ['parser', 'kernel'],
                 'lists': [{'name': 'the file format', 'part': None, 'proof_kinds': ['parser']}, {'name': 'the calculations', 'part': 'compute', 'proof_kinds': ['kernel']}]}
        self.assertEqual(registry.faults({'ports': [entry]}), [])
        self.assertEqual([(p['name'], p['part'], p['cases']) for p in registry.lines(entry)],
                         [('x: the file format', None, None), ('x: the calculations', 'compute', 'compute/')])
        self.assertEqual(registry.lines({**entry, 'lists': []}), [])
        self.assertEqual([registry.lines(p) for p in registry.lines(entry)], [[], []], 'a line has no lines of its own')
        for bad in ({'lists': entry['lists'][:1]}, {'lists': entry['lists'][:1] * 2}, {'lists': ['compute', 'ipc']}, {'part': 'y', 'cases': 'y/'}, {'proof_kinds': ['parser']}):
            self.assertEqual(len(registry.faults({'ports': [{**entry, **bad}]})), 1, bad)

    @unittest.skipUnless(tally, "needs the results page's libraries: README, `tests/`")
    def test_the_row_of_such_a_library_is_of_all_its_lists(self):
        def entry(name, code, status='conformant', lines=()):
            c = {'total': 10, 'planned': 10, 'counted_by': 'feature', 'reference': name, 'missing': [], 'partly': {}, 'left_out': {},
                 'faults': [], 'code': code, 'tests': code, 'bounds': 0, 'traps': 0, 'ends': 0, 'right': 0, 'safe': 0}
            return tally.Entry({'name': name, 'status': status}, 'main', coverage=c, lines=list(lines))
        parts = [entry('x: the file format', 10), entry('x: the calculations', 0)]
        e = entry('x', 0, 'complete', parts)
        e.coverage = tally.coverage.together([p.coverage for p in parts])
        rows = [r for r in tally.coverage_section([e]).splitlines() if '10 of' in r or '0 of' in r]
        self.assertEqual([r.split(' | ')[0:3] for r in rows], [['| x', '20 features, roughly', '50% (10 of 20)'], ['| - the file format', '10 features, roughly', '100% (10 of 10)'],
                                                             ['| - the calculations', '10 features, roughly', '0% (0 of 10)']])
        self.assertEqual(len(tally.unfinished([e])), 1, 'complete needs every list')
        self.assertIn('**Of the whole library, 50% (10 of 20) of the planned features are written**', tally.coverage.block(parts[0].coverage, tally.coverage.whole(e.coverage)))

    def test_the_priority_list_marks_what_the_registry_says(self):
        with (KIT / 'Port-Priority-List.csv').open(newline='') as f:
            rows = list(csv.DictReader(f, strict=True))
        self.assertEqual([r['rank'] for r in rows], [str(n) for n in range(1, len(rows) + 1)])
        downloads = [float(r['rust_downloads_m']) for r in rows]
        self.assertEqual(downloads, sorted(downloads, reverse=True))
        # A port by its repository and Rust crate.
        ports = {(p['repo'], p['competitors']['rust']): p['status']
                 for p in strictjson.load(KIT / 'ports.json')['ports']}
        marks = {'started': ('yes', 'no', 'no'), 'conformant': ('yes', 'yes', 'no'), 'complete': ('yes', 'yes', 'yes')}
        listed = set()
        for r in rows:
            self.assertTrue(all(r[k] for k in r if k not in ('port', 'python_downloads_m')), r)
            self.assertIn(r['in_stdlib'], ('yes', 'no'), r['library'])
            mark = (r['started'], r['passes_format_tests'], r['completed'])
            self.assertIn(r['callable'], ('yes', 'no'), r['library'])
            if not r['port']:
                self.assertEqual((*mark, r['callable']), ('no',) * 4, r['library'])
                continue
            key = (r['port'], r['rust_crate'])
            self.assertEqual(mark, marks[ports[key]], r['library'])
            if r['completed'] == 'yes':
                self.assertEqual(r['callable'], 'yes', f"{r['library']} is complete, which g6 asks a callable port of")
            listed.add(key)
        self.assertEqual(listed, set(ports))
        count = [sum(r[k] == 'yes' for r in rows) for k in ('in_stdlib', 'started', 'callable', 'completed')]
        self.assertIn(f'{len(rows)} libraries: {count[0]} in the standard library, {count[1]} with a port '
                      f'started, {count[2]} callable from Rust and Python, {count[3]} with a port completed.', (KIT / 'Port-Priority-List.md').read_text())

    @unittest.skipUnless(tally, "needs the results page's libraries: README, `tests/`")
    def test_a_callable_mark_agrees_with_its_result(self):
        rows = [{'port': 'cinch-x', 'rust_crate': 'x', 'callable': 'no'}, {'port': 'cinch-arrow', 'rust_crate': 'arrow', 'callable': 'yes'}]
        for x, arrow, wrong in ((None, 'passed', 0), ('stale', 'stale', 0), ('passed', 'passed', 1), ('failed', 'failed', 1), (None, None, 1)):
            got = tally.wrong_marks({('cinch-x', 'x'): x, ('cinch-arrow', 'arrow'): arrow}, rows)
            self.assertEqual(len(got), wrong, got)

    @unittest.skipUnless(tally, "needs the results page's libraries: README, `tests/`")
    def test_the_marks_of_the_ports_beside_the_kit(self):
        """Only a warning: a port that lands a result makes its mark here wrong with no commit of the kit's."""
        ports = strictjson.load(KIT / 'ports.json')['ports']
        for line in tally.marks(ports, tally.beside(ports)):
            warnings.warn(line, stacklevel=1)


if __name__ == '__main__':
    unittest.main()
