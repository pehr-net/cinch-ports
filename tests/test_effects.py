"""portkit/effects.py: the scheme reader and the four effects keys, on interface documents in
the shape Stage 3's `cinch-bootstrap inspect-package` prints (README, "Proofs", "Effects")."""
import sys
import tempfile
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
# A clock read under a pure type: Stage 3 and the seed at 078988572 both build and run it
# (cinch-patch-series held/effects-cases/prim_uses_entry_with_no_row.cinch).
CLOCK = """export now

-- prim in a comment is nothing
prim now: I64 -> I64
  unsafe llvm {
    %r = call i64 @time(i64 %0)
    ret i64 %r
  } uses (time: I64 -> I64)
"""
PEEK = """prim peek: I64 -> I64
  unsafe llvm {
    %p = inttoptr i64 %0 to ptr
    %v = load i64, ptr %p
    ret i64 %v
  } when endian little

prim anything: I64 -> I64
  llvm {
    %r = freeze i64 undef
    ret i64 %r
  }

add: I64 -> I64
add x = peek x
"""
STD = {'data/bytes', 'data/core', 'effect/file', 'prim/atomic'}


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
        src = {'main.cinch': 'import a/b as b\nimport a/c as c\n',
               'a/b.cinch': 'x = 1\nforeign import ccall "cinch.prim.randomBytes" rb: Int -> Int\n',
               'a/c.cinch': CLOCK}
        state, why = effects.evaluate('effects/pure-core', SURFACE, {'main': doc([('add', PURE)])}, sources=src)
        self.assertEqual(state, 'failing')
        self.assertTrue(why[0].startswith('a/b.cinch:2 cinch.prim.randomBytes redeclares the runtime intrinsic'))
        self.assertTrue(why[1].startswith('a/c.cinch:4 now calls time through `uses` with no effect'), why[1])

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


class Escapes(unittest.TestCase):
    """What the source scan finds that no type says."""

    def test_raw_loads_and_undefined_values_are_named_with_their_operations(self):
        bad = effects.escapes(['main.cinch'], {'main.cinch': PEEK})
        self.assertEqual(bad, ["main.cinch:1 peek is a prim (inttoptr, load), not among the claim's trusts",
                               "main.cinch:8 anything is a prim (freeze, undef), not among the claim's trusts"])

    def test_trusts_is_exact(self):
        self.assertEqual(effects.escapes(['main.cinch'], {'main.cinch': PEEK}, ['main.peek', 'main.anything']), [])
        self.assertEqual(effects.escapes(['main.cinch'], {'main.cinch': PEEK}, ['main.peek', 'main.anything', 'main.gone']),
                         ['main.gone: trusted and found in no module'])

    def test_a_pure_prim_over_uses_cannot_be_trusted_away(self):
        self.assertEqual(len(effects.escapes(['main.cinch'], {'main.cinch': CLOCK}, ['main.now'])), 2)

    def test_a_prim_that_declares_its_effect_can_be_listed(self):
        honest = CLOCK.replace('now: I64 -> I64', 'now: I64 -> [IO] I64')
        self.assertEqual(effects.escapes(['main.cinch'], {'main.cinch': honest}, ['main.now']), [])

    def test_only_what_the_surface_reaches_counts(self):
        src = {'main.cinch': 'import data/bytes as bytes\n', 'bench.cinch': PEEK}
        self.assertEqual(effects.escapes(['main.cinch'], src), [])

    def test_a_dependency_two_imports_away_is_read(self):
        src = {'main.cinch': 'import a (f)\n', 'a.cinch': 'import b as b\n', 'b.cinch': PEEK}
        self.assertEqual(len(effects.escapes(['main.cinch'], src)), 2)

    def test_the_raw_layer_and_axioms_are_named(self):
        src = {'main.cinch': 'import prim/atomic as atomic\naxiom all-in-bounds: (x: I64) -> x == 0\n'}
        self.assertEqual(len(effects.escapes(['main.cinch'], src)), 2)
        self.assertEqual(effects.escapes(['main.cinch'], src, ['prim/atomic', 'main.all-in-bounds']), [])

    def test_a_line_the_scan_cannot_read_fails(self):
        for line in ('local prim x', '  import data/bytes', 'foreign thing', '{- " -} x = 1', 's = """a', 's = <<~END'):
            self.assertEqual(len(effects.escapes(['main.cinch'], {'main.cinch': line})), 1, line)

    def test_strings_comments_and_longer_names_are_not_words(self):
        src = 's = "prim x"\n-- foreign import\nprim-count = 1\nq = \'"\' -- prim\nforeign export ccall "f" f: I64 -> I64\n'
        self.assertEqual(effects.escapes(['main.cinch'], {'main.cinch': src}), [])

    def test_capability_only_reads_the_source_too(self):
        docs = {'main': doc([('now', PURE)])}
        self.assertEqual(effects.evaluate('effects/capability-only', SURFACE, docs, {'main.cinch': CLOCK})[0], 'failing')

    def test_a_uses_symbol_is_a_foreign_symbol(self):
        docs = {'main': doc([('now', PURE)])}
        self.assertEqual(effects.evaluate('effects/foreign-listed', {**SURFACE, 'foreign': []}, docs, {'main.cinch': CLOCK}),
                         ('failing', ['time: used and not listed']))


class FromSource(unittest.TestCase):
    """The keys with nothing built, and the three false programs every port's claims face."""
    FILE = 'import effect/file as file\nexport size\nsize: String -> [IO] I64\nsize p = 0\n'
    FOREIGN = 'export len\nforeign import ccall "strlen" c-len: I64 -> [IO] I64\nlen: I64 -> [IO] I64\nlen x = c-len x\n'

    def of(self, key, text, **claim):
        return effects.from_source(key, {**SURFACE, **claim}, {'main.cinch': text}, STD)

    def test_a_surface_that_reaches_nothing_is_proved(self):
        text = 'import data/bytes as bytes\nexport f\nf: Bytes -> List I64\nf b = [A, B]\n'
        for key in ('effects/pure-core', 'effects/capability-only', 'effects/foreign-listed'):
            self.assertEqual(self.of(key, text), ('proved', []), key)

    def test_a_clock_read_a_file_read_and_an_unlisted_call_are_caught(self):
        for text in (CLOCK, self.FILE, self.FOREIGN):
            self.assertEqual(self.of('effects/pure-core', text)[0], 'failing', text)
            self.assertEqual(self.of('effects/capability-only', text)[0], 'failing', text)
        for text in (CLOCK, self.FOREIGN):
            self.assertEqual(self.of('effects/foreign-listed', text)[0], 'failing', text)
        self.assertEqual(self.of('effects/foreign-listed', self.FOREIGN, foreign=['strlen']), ('proved', []))

    def test_a_row_no_export_signature_shows_is_unanswered(self):
        self.assertEqual(self.of('effects/pure-core', 'export f\ntype Act = [IO] Int\nf: Act\nf = 1\n')[0], 'unanswered')

    def test_an_arrow_effect_is_a_row_and_a_refinement_is_not(self):
        self.assertTrue(effects.TYPE_ROW.search('f: I64 ->{Foreign Lib} I64'))
        self.assertFalse(effects.TYPE_ROW.search('f: Nat -> { r: Nat | r <= 4 }'))

    def test_a_false_program_is_not_refused_for_what_it_leaves_unused(self):
        harmless = {'main.cinch': 'export f\nf: I64 -> I64\nf x = x\n'}
        claim = {**SURFACE, 'trusts': {'dep.peek': 'a test'}, 'foreign': ['strlen']}
        docs = {'main': doc([('f', PURE)])}
        for key in ('effects/pure-core', 'effects/foreign-listed'):
            self.assertEqual(effects.from_source(key, claim, harmless, STD)[0], 'failing', key)
            self.assertEqual(effects.from_source(key, claim, harmless, STD, exact=False), ('proved', []), key)
            self.assertEqual(effects.evaluate(key, claim, docs, harmless, exact=False), ('proved', []), key)

    def test_a_dependency_s_false_programs_are_not_the_port_s(self):
        with tempfile.TemporaryDirectory() as tmp:
            port, dep = Path(tmp) / 'port', Path(tmp) / 'dep'
            for f in (port / 'proofs/false/x/clock/mine.cinch', dep / 'proofs/false/x/clock/theirs.cinch', dep / 'dep/buf.cinch'):
                f.parent.mkdir(parents=True)
                f.write_text('export f\n')
            (port / 'port.json').write_text('{"sources": {"dep": {}}}')
            _, sources = effects.port_sources(port)
        self.assertEqual(sorted(sources), ['dep/buf.cinch', 'proofs/false/x/clock/mine.cinch'])

    def test_an_import_nobody_knows_is_unanswered(self):
        self.assertEqual(self.of('effects/pure-core', 'import who/knows as k\n')[0], 'unanswered')


if __name__ == '__main__':
    unittest.main()
