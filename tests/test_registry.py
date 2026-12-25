"""portkit/registry.py: the registry as committed, and a port's conformance result."""
import re
import sys
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
from portkit import registry, strictjson  # noqa: E402

GOOD = {'suite': 'zstd', 'passed': 2, 'total': 3, 'date': '2026-12-25'}


class Registry(unittest.TestCase):
    def test_the_committed_registry_is_sound(self):
        self.assertEqual(registry.faults(strictjson.load(KIT / 'ports.json')), [])

    def test_a_result_may_carry_its_sections(self):
        self.assertIsNone(registry.conformance_fault(GOOD))
        self.assertIsNone(registry.conformance_fault({**GOOD, 'sections': {}}))

    def test_a_result_of_another_shape_is_refused(self):
        for bad in ([], {**GOOD, 'more': 1}, {'suite': 'zstd'}, {**GOOD, 'passed': 4}, {**GOOD, 'passed': '2'},
                    {**GOOD, 'passed': 0, 'total': 0}, {**GOOD, 'passed': True}):
            self.assertIsNotNone(registry.conformance_fault(bad), bad)

    def test_the_priority_list_marks_what_the_registry_says(self):
        text = (KIT / 'Port-Priority-List.md').read_text()
        rows = [[c.strip() for c in line.strip('|').split('|')] for line in text.splitlines()
                if re.match(r'\| \d+ \|', line)]
        self.assertEqual([r[0] for r in rows], [str(n) for n in range(1, len(rows) + 1)])
        # A listed port by its repository and Rust crate; Snappy is ported and not listed.
        ports = {(p['repo'], p['competitors']['rust']): p['status']
                 for p in strictjson.load(KIT / 'ports.json')['ports'] if p['part'] != 'snappy'}
        crates = {'arrow-ipc': 'arrow-rs'}
        marks = {'started': 'no', 'conformant': "no; passes its format's tests", 'complete': 'yes'}
        listed = set()
        for row in rows:
            name, crate, started, completed = row[1], row[2].strip('`'), row[7], row[8]
            self.assertIn(row[6], ('yes', 'no'), name)
            if started == 'no':
                self.assertEqual(completed, 'no', name)
                continue
            key = (started.removeprefix('yes: '), crates.get(crate, crate))
            self.assertEqual(completed, marks[ports[key]], name)
            listed.add(key)
        self.assertEqual(listed, set(ports))
        count = [sum(r[i].startswith('yes') for r in rows) for i in (6, 7, 8)]
        self.assertIn(f'{len(rows)} libraries: {count[0]} in the standard library, {count[1]} with a port '
                      f'started, {count[2]} with a port completed.', text)


if __name__ == '__main__':
    unittest.main()
