"""portkit/library.py: what a port's modules reach of a small standard library."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from portkit import library  # noqa: E402

LIBRARY = {
    'prelude': 'import base/num\nexport module base/num\n',
    'base/num': '''infixl 8 +
export Add, (+), Wide
signature Add a
  (+): a -> a -> a
data Wide = Wide I64
instance Add_Nat: Add Nat
  (+) x y = nat-add x y
instance Add_Wide: Add Wide
  (+) x y = wide-add x y
foreign import ccall "cinch.runtime.natAdd" nat-add: Nat -> Nat -> Nat
prim wide-add: Wide -> Wide -> Wide
  llvm { ret i64 %0 }
''',
    'data/buf': '''export load, peek, quiet, twice
foreign import ccall "cinch.runtime.bytesLoad" load: Bytes -> I64
prim peek: I64 -> I64
  unsafe llvm {
    %p = inttoptr i64 %0 to ptr
    %v = load i64, ptr %p
    ret i64 %v
  }
twice: I64 -> I64
twice a = peek (peek a)
-- peek is only a comment here, and "peek" a string
quiet: I64 -> I64
quiet x = x
proof fine: peek 0 == 0
  by trivial
''',
}


class Reach(unittest.TestCase):
    def of(self, text):
        with tempfile.TemporaryDirectory() as d:
            for name, body in {**LIBRARY, 'port/main': text}.items():
                path = Path(d, f'{name}.cinch')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(body)
            return {f"{f['module']}.{f['name']}": f['kind'] for f in library.primitives([Path(d)], ['port/main'])[0]}

    def test_an_import_alone_reaches_nothing(self):
        self.assertEqual(self.of('import data/buf as buf\nf: I64 -> I64\nf x = buf/quiet x\n'), {})

    def test_a_primitive_two_calls_away_is_found_with_its_kind(self):
        for text in ('import data/buf as b\nf x = b/twice x\n', 'import data/buf (twice)\nf x = twice x\n',
                     'import data/buf\nf x = data/buf/twice x\n', 'import data/buf\nf x = twice x\n'):
            self.assertEqual(self.of(text), {'data/buf.peek': 'unsafe prim'}, text)

    def test_a_runtime_intrinsic_is_told_from_a_foreign_import(self):
        got = self.of('import data/buf (load)\nforeign import ccall "labs" labs: I64 -> [IO] I64\nf x = labs (load x)\n')
        self.assertEqual(got, {'data/buf.load': 'intrinsic', 'port/main.labs': 'foreign import'})

    def test_an_operator_reaches_the_instances_of_the_types_named(self):
        self.assertEqual(self.of('f: Nat -> Nat\nf x = x + 1\n'), {'base/num.nat-add': 'intrinsic'})
        self.assertEqual(self.of('f: Wide -> Wide\nf x = x + x\n'),
                         {'base/num.nat-add': 'intrinsic', 'base/num.wide-add': 'prim'})

    def test_a_name_left_out_of_a_selection_or_hidden_is_not_that_function(self):
        self.assertEqual(self.of('import data/buf (quiet)\nf twice = twice\n'), {})
        self.assertEqual(self.of('import data/buf hiding (twice)\nf twice = twice\n'), {})


if __name__ == '__main__':
    unittest.main()
