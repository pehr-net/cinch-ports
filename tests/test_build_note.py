"""A timing record reads how its program was built from the driver's note, and from no other build's."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_the_cpu_is_the_one_the_note_names(self):
        for said in ({}, {'target_cpu': None}):
            self.note(**said)
            self.assertNotIn('target_cpu', record.built(self.program), 'nothing is said that the note does not say')
        self.note(target_cpu='x86-64-v3')
        self.assertEqual(record.built(self.program)['target_cpu'], 'x86-64-v3')

    def test_the_context_carries_it(self):
        self.note()
        ctx = record.context('p', 'm', str(self.program), {}, {'opt': 2}, {}, 0, 'c')
        said = {k: v for k, v in ctx['build'].items() if not k.startswith('target_cpu')}
        self.assertEqual(said, {'opt': 2, **record.driver(), 'scalar_imports': True})

    def clang(self, *lines):
        script = self.program.with_name('clang')
        script.write_text('#!/bin/sh\n' + '\n'.join(lines) + '\n')
        script.chmod(0o755)
        return mock.patch.dict('os.environ', CINCH_CLANG=str(script))

    def test_clang_is_asked_with_the_builds_flags_and_the_note_goes_first(self):
        def build(**said):
            return record.context('p', 'm', str(self.program), {}, {'opt': 2, **said}, {}, 0, 'c')['build']
        with self.clang('case "$*" in *-march=x86-64-v3*) c=x86-64-v3;; *) c=x86-64;; esac', 'echo "\\"-target-cpu\\" \\"$c\\"" >&2'):
            self.assertEqual((build()['target_cpu'], build()['target_cpu_from']), ('x86-64', 'asked'))
            self.assertEqual(build(clang_flags=['-march=x86-64-v3'])['target_cpu'], 'x86-64-v3')
            self.note(target_cpu='x86-64-v4')
            self.assertEqual((build()['target_cpu'], build()['target_cpu_from']), ('x86-64-v4', 'built'))
        with self.clang('exit 1'):
            self.note()
            self.assertNotIn('target_cpu', build())


if __name__ == '__main__':
    unittest.main()
