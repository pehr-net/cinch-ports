"""portkit/registry.py: the registry as committed, and a port's conformance result."""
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


if __name__ == '__main__':
    unittest.main()
