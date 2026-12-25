"""A timing record reads how its program was built from the driver's note, and from no other build's."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'portbench'))
import record


class BuildNote(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.program = Path(d.name) / 'compare'
        self.program.write_bytes(b'program')

    def note(self, **said):
        own = {'sha256': hashlib.sha256(b'program').hexdigest(), 'scalar_imports': True}
        Path(f'{self.program}.build.json').write_text(json.dumps({**own, **said}))

    def test_the_note_is_read(self):
        for said in (True, False):
            self.note(scalar_imports=said)
            self.assertIs(record.built(self.program)["scalar_imports"], said)

    def test_no_note_or_another_builds_says_nothing(self):
        self.assertIsNone(record.built(self.program)["scalar_imports"])
        self.note(sha256='0' * 64)
        self.assertIsNone(record.built(self.program)["scalar_imports"])
        Path(f'{self.program}.build.json').write_text('[]')
        self.assertIsNone(record.built(self.program)["scalar_imports"])

    def test_the_flags_clang_was_given_name_the_cpu(self):
        self.note()
        self.assertNotIn('target_cpu', record.built(self.program), 'a note without the flags says nothing of the CPU')
        for flags, cpu in (([], record.BASE_CPU), (['-march=x86-64-v3'], 'x86-64-v3')):
            self.note(clang_flags=flags)
            self.assertEqual(record.built(self.program)['target_cpu'], cpu)

    def test_the_context_carries_it(self):
        self.note()
        ctx = record.context('p', 'm', str(self.program), {}, {'opt': 2}, {}, 0, 'c')
        self.assertEqual(ctx['build'], {'opt': 2, **record.driver(), 'scalar_imports': True})


if __name__ == '__main__':
    unittest.main()
