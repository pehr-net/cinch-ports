"""A figure from a patched compiler says what it means for a reader's own build."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'portbench'))
try:
    import render
except ImportError:     # it draws with matplotlib
    render = None


def ctx(*files, own=()):
    return {'compiler': {'patches': [{'file': f} for f in files]},
            'implementations': {'cinch': {'compiler': {'patches': [{'file': f} for f in own]}}, 'rust': {}}}


@unittest.skipUnless(render, "needs the results page's libraries: README, `tests/`")
class PatchedNote(unittest.TestCase):
    def test_plain_says_nothing(self):
        self.assertEqual(render.patched_note([ctx()]), '')

    def test_patches_are_named_as_not_in_cinch(self):
        note = render.patched_note([ctx(), ctx('0074-x.patch')])
        self.assertIn('`cinch build`', note)
        self.assertNotIn('0011', note)

    def test_scalar_imports_need_the_driver_wherever_the_patch_is_recorded(self):
        for c in (ctx('0011-x.patch'), ctx(own=['0011-x.patch'])):
            self.assertIn('`cinch-project`', render.patched_note([c]))

    def test_a_build_with_scalar_imports_names_the_option(self):
        with_it = {**ctx(), 'build': {'scalar_imports': True}}
        self.assertIn('`cinch-project --scalar-imports`', render.patched_note([ctx(), with_it]))
        self.assertIn('`cinch-project --scalar-imports`', render.patched_note([ctx('0074-x.patch'), with_it]))
        self.assertEqual(render.patched_note([{**ctx(), 'build': {'scalar_imports': None}}]), '')


if __name__ == '__main__':
    unittest.main()
