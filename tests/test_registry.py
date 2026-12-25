"""portkit/registry.py: the registry as committed, and a port's conformance result."""
import csv
import sys
import unittest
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

# The list's crate name where ports.json names the project.
CRATES = {'arrow-ipc': 'arrow-rs'}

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
            key = (r['port'], CRATES.get(r['rust_crate'], r['rust_crate']))
            self.assertEqual(mark, marks[ports[key]], r['library'])
            if r['completed'] == 'yes':
                self.assertEqual(r['callable'], 'yes', f"{r['library']} is complete, which g6 asks a callable port of")
            listed.add(key)
        self.assertEqual(listed, set(ports))
        count = [sum(r[k] == 'yes' for r in rows) for k in ('in_stdlib', 'started', 'callable', 'completed')]
        self.assertIn(f'{len(rows)} libraries: {count[0]} in the standard library, {count[1]} with a port '
                      f'started, {count[2]} callable from Rust and Python, {count[3]} with a port completed.', (KIT / 'Port-Priority-List.md').read_text())

    @unittest.skipUnless(tally, "needs the results page's libraries: README, `tests/`")
    def test_the_callable_marks_agree_with_the_committed_results(self):
        """For each port whose checkout is beside the kit: yes only with a committed exports result,
        and yes wherever that result is current."""
        with (KIT / 'Port-Priority-List.csv').open(newline='') as f:
            marked = {(r['port'], CRATES.get(r['rust_crate'], r['rust_crate'])): r['callable'] for r in csv.DictReader(f, strict=True)}
        ports = strictjson.load(KIT / 'ports.json')['ports']
        for port in ports:
            repo = KIT.parent / port['repo']
            # A port with no remote yet is read at its own main.
            entry = tally.Entry(port, next((r for r in ('origin/main', 'main') if tally.at(repo, r)[0]('port.json')), 'main'),
                                others=tally.others(port, ports))
            entry.repo = repo
            if not (repo / '.git').exists() or not tally.at(repo, entry.ref)[0]('port.json'):
                continue
            tally.find_callable(entry)
            state = (entry.callable or {}).get('state')
            mark = marked[port['repo'], port['competitors']['rust']]
            with self.subTest(port=port['name'], state=state):
                self.assertIn(mark, {'passed': ('yes',), 'stale': ('yes', 'no')}.get(state, ('no',)))


if __name__ == '__main__':
    unittest.main()
