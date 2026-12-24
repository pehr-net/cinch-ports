"""portkit/effects.py: the scheme reader and the four effects keys, on interface documents in
the shape Stage 3's `cinch-bootstrap inspect-package` prints (README, "Proofs", "Effects")."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit import effects  # noqa: E402

# Schemes as Stage 3 printed them for a probe module on the main lane, 2026-12-24.
PURE = '(Int -> (Int -> Int))'
IO_FREE = 'forall {r: Region}. (data/string.String -> [IO] Unit)'
IO_CAP = 'forall {r: Region}. (p: main.Printer) => (data/string.String -> [IO] Unit)'
FOREIGN = 'forall Lib . (I64 ->{Foreign Lib} I64)'
THUNK = 'forall {r: Region}. (Thunk [IO] Int)'


def doc(values, types=(), foreign=()):
    return {'exports': {'values': [{'name': n, 'scheme': s} for n, s in values], 'types': list(types)},
            'assumptions': {'declared': [], 'foreign': list(foreign), 'primitives': []}}


class Schemes(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(effects.labels(PURE), set())
        self.assertEqual(effects.labels(IO_FREE), {'IO'})
        self.assertEqual(effects.labels(FOREIGN), {'Foreign'})
        self.assertEqual(effects.labels(THUNK), {'IO'})
        self.assertEqual(effects.labels('(a -> [IO, STM] b)'), {'IO', 'STM'})
        self.assertEqual(effects.labels('(a -> [..e] b)'), set())

    def test_capabilities(self):
        self.assertEqual(effects.capabilities(IO_CAP), ['main.Printer'])
        self.assertEqual(effects.capabilities('Read Config => Int'), ['Config'])
        self.assertEqual(effects.capabilities(IO_FREE), [])


SURFACE = {'surface': ['main.cinch']}


class PureCore(unittest.TestCase):
    def test_a_pure_surface_is_proved(self):
        self.assertEqual(effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE)])}),
                         ('proved', []))

    def test_an_export_with_an_effect_fails_naming_it(self):
        state, why = effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE), ('loud', IO_FREE)])})
        self.assertEqual(state, 'failing')
        self.assertEqual(why, [f'main.loud: {IO_FREE}'])

    def test_a_redeclared_intrinsic_anywhere_fails_until_0066(self):
        docs = {'main': doc([('add', PURE)]), 'dep/x': doc([], foreign=['cinch.runtime.envGet'])}
        state, why = effects.evaluate('effects/pure-core', SURFACE, docs)
        self.assertEqual(state, 'failing')
        self.assertIn('friction 81', why[0])
        self.assertEqual(effects.evaluate('effects/pure-core', SURFACE, docs, intrinsics_fixed=True)[0], 'proved')

    def test_the_audited_intrinsics_are_caught_in_interface_and_source(self):
        # Four of the 64 OS-reaching intrinsics the effects audit found redeclarable under a pure
        # contract on Stage 3 (friction 81); each ran from a pure main there.
        for name in ('envGet', 'fsOpen', 'netTcpConnect', 'randomBytes'):
            docs = {'main': doc([('add', PURE)], foreign=[f'cinch.runtime.{name}'])}
            self.assertEqual(effects.evaluate('effects/pure-core', SURFACE, docs)[0], 'failing', name)
            src = {'m.cinch': f'foreign import ccall "cinch.runtime.{name}" f: Int -> Int\nmain: Int = 0\n'}
            self.assertEqual(effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE)])},
                                              sources=src)[0], 'failing', name)

    def test_source_escapes_fail_with_file_and_line(self):
        src = {'a/b.cinch': 'x = 1\nforeign import ccall "cinch.prim.randomBytes" rb: Int -> Int\n',
               'a/c.cinch': 'unsafe prim now: Int uses [Clock]\n'}
        state, why = effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE)])}, sources=src)
        self.assertEqual(state, 'failing')
        self.assertTrue(why[0].startswith('a/b.cinch:2 redeclares the runtime intrinsic cinch.prim.randomBytes'))
        self.assertTrue(why[1].startswith('a/c.cinch:1 has an `unsafe prim`'))

    def test_an_unread_dependency_leaves_it_unanswered(self):
        state, _ = effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE)])}, closure_complete=False)
        self.assertEqual(state, 'unanswered')

    def test_a_surface_module_with_no_interface_is_unanswered(self):
        self.assertEqual(effects.evaluate('effects/pure-core', {'surface': ['gone.cinch']}, {})[0], 'unanswered')


class CapabilityOnly(unittest.TestCase):
    PRINTER = {'name': 'Printer', 'capability': True}

    def test_io_through_a_capability_is_proved(self):
        docs = {'main': doc([('emit', IO_CAP), ('add', PURE)], types=[self.PRINTER])}
        self.assertEqual(effects.evaluate('effects/capability-only', SURFACE, docs), ('proved', []))

    def test_io_from_nowhere_fails_naming_the_export(self):
        docs = {'main': doc([('loud', IO_FREE)], types=[self.PRINTER])}
        state, why = effects.evaluate('effects/capability-only', SURFACE, docs)
        self.assertEqual(state, 'failing')
        self.assertIn('main.loud', why[0])

    def test_a_constraint_on_a_plain_type_fails(self):
        docs = {'main': doc([('emit', IO_CAP)], types=[{'name': 'Printer', 'capability': False}])}
        self.assertEqual(effects.evaluate('effects/capability-only', SURFACE, docs)[0], 'failing')

    def test_a_type_no_interface_describes_is_unanswered(self):
        state, why = effects.evaluate('effects/capability-only', SURFACE, {'main': doc([('emit', IO_CAP)])})
        self.assertEqual(state, 'unanswered')
        self.assertIn('main.Printer', why[0])


class ForeignListed(unittest.TestCase):
    DOCS = {'main': doc([], foreign=['strlen']), 'dep/x': doc([], foreign=['memcpy'])}

    def test_exact_list_is_proved(self):
        self.assertEqual(effects.evaluate('effects/foreign-listed', {'foreign': ['memcpy', 'strlen']}, self.DOCS),
                         ('proved', []))

    def test_an_unlisted_symbol_fails(self):
        self.assertEqual(effects.evaluate('effects/foreign-listed', {'foreign': ['strlen']}, self.DOCS),
                         ('failing', ['memcpy: used and not listed']))

    def test_a_listed_unused_symbol_fails(self):
        state, why = effects.evaluate('effects/foreign-listed', {'foreign': ['memcpy', 'strlen', 'free']}, self.DOCS)
        self.assertEqual((state, why), ('failing', ['free: listed and used by no module']))

    def test_with_a_dependency_unread_only_an_unlisted_symbol_can_fail(self):
        claim = {'foreign': ['memcpy', 'strlen', 'free']}
        self.assertEqual(effects.evaluate('effects/foreign-listed', claim, self.DOCS, closure_complete=False)[0],
                         'unanswered')
        self.assertEqual(effects.evaluate('effects/foreign-listed', {'foreign': []}, self.DOCS,
                                          closure_complete=False)[0], 'failing')


class BoundedWrites(unittest.TestCase):
    def test_is_never_proved_from_the_interface(self):
        state, why = effects.evaluate('effects/bounded-writes', SURFACE, {'main': doc([('add', PURE)])})
        self.assertEqual(state, 'unanswered')
        self.assertIn('friction 83', why[0])


if __name__ == '__main__':
    unittest.main()
