"""boundary.py against a small C library: one that keeps the rules passes, and each planted fault
is found. Needs a C compiler, and is skipped without one.

    python3 -m unittest discover -s tests
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

BOUNDARY = Path(__file__).resolve().parent.parent / 'portkit' / 'boundary.py'
CC = shutil.which('cc')

# `twice` gives its input twice over, refusing (code 7) one that starts with '!'. Each macro plants a fault.
SOURCE = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static void each(uint8_t *to, const uint8_t *from, int64_t n) {   /* a stack frame for each byte */
  volatile uint8_t byte = *from;
  if (n > 1) each(to + 1, from + 1, n - 1);
  *to = byte;
}
int64_t twice(const uint8_t *in, int64_t len, uint8_t *out, int64_t cap) {
#ifndef TAKES_NULL
  if (!in || !out) { fputs("cinchruntime: a foreign boundary contract was violated: null pointer\n", stderr); _exit(71); }
#endif
#ifdef TRUSTS_LENGTH
  if (len < 0) return -8;
#endif
  if (!in || len < 0) len = 0;
#ifdef ONE_ANSWER
  return 0;
#endif
  uint8_t *own = malloc(len + 1);
#ifdef FRAME_A_BYTE
  if (len) each(own, in, len);
#else
  memcpy(own, in ? in : (const uint8_t *)"", len);
#endif
#ifdef READS_TWICE
  usleep(200); memcpy(own, in, len / 2);
#endif
  if (len && own[0] == '!') { free(own); return -7; }
  int64_t n = 2 * len;
#ifdef WRITES_ANYWAY
  if (out && cap > 0) out[0] = 1;
#endif
#ifdef PAST_THE_END
  if (n <= cap && out) out[n] = 0;
#endif
#ifdef NO_COPY
  if (n <= (out ? cap : 0)) for (int64_t i = 0; i < n; i++) out[i] = in[i % len];
#else
  if (n <= (out ? cap : 0)) { memcpy(out, own, len); memcpy(out + len, own, len); }
#endif
#ifdef WRITES_INPUT
  if (len) ((uint8_t *)in)[len - 1] = 0xEE;
#endif
  free(own);
  return n;
}
"""
MODULE = r"""
import ctypes, pathlib
class CinchError(Exception):
    def __init__(self, code): self.code = code
f = ctypes.CDLL(str(pathlib.Path(__file__).parent / 'lib.so')).twice
f.restype, f.argtypes = ctypes.c_int64, [ctypes.c_void_p, ctypes.c_int64, ctypes.c_void_p, ctypes.c_int64]
def twice(value):
    own = COPY
    held = ctypes.create_string_buffer(2 * len(value) + 1)
    n = f(ctypes.addressof(own), len(value), held, 2 * len(value))
    if n < 0: raise CinchError(-n)
    return held.raw[:n]
"""
COPIES = '(ctypes.c_char * len(value)).from_buffer_copy(bytes(value))'
LENDS = '(ctypes.c_char * len(value)).from_buffer(value if isinstance(value, bytearray) else bytearray(value))'

ARGS = [{'name': 'input', 'kind': 'bytes', 'params': [0, 1]}, {'name': 'out', 'kind': 'out', 'params': [2, 3]}]
CASES = [{'name': 'text', 'export': 'twice', 'args': [{'hex': bytes(range(1, 65)).hex()}]},
         {'name': 'refused', 'export': 'twice', 'args': [{'hex': '2101'}], 'error': 7}]


@unittest.skipUnless(CC, 'no C compiler')
class Boundary(unittest.TestCase):
    def tried(self, *plant, own=COPIES, params=('ptr', 'i64', 'ptr', 'i64'), args=ARGS, cases=CASES):
        with tempfile.TemporaryDirectory() as tmp:
            # The module is installed, as the step installs a wheel: each null is tried by a new process.
            subprocess.run([sys.executable, '-m', 'venv', '--without-pip', Path(tmp) / 'venv'], check=True)
            python = Path(tmp) / 'venv' / 'bin' / 'python'
            home = next((Path(tmp) / 'venv' / 'lib').glob('python*/site-packages')) / 'demo'
            home.mkdir()
            (home / 'lib.c').write_text(SOURCE)
            subprocess.run([CC, '-shared', '-fPIC', '-o', home / 'lib.so', home / 'lib.c', *(f'-D{p}' for p in plant)], check=True)
            (home / '__init__.py').write_text(MODULE.replace('COPY', own))
            (home / 'exports.json').write_text(json.dumps({'shared': 'lib.so', 'exports': [{
                'name': 'twice', 'symbol': 'twice', 'args': args, 'params': [{'c': c} for c in params],
                'result': {'c': 'i64'}}]}))
            (Path(tmp) / 'cases.json').write_text(json.dumps({'cases': cases}))
            r = subprocess.run([python, '-I', BOUNDARY, 'demo', tmp], capture_output=True, text=True, check=False)
            return r.returncode, r.stdout + r.stderr

    def test_a_library_that_keeps_the_rules_passes(self):
        code, said = self.tried()
        self.assertEqual(code, 0, said)
        self.assertIn('0 faults', said)

    def test_each_planted_fault_is_found(self):
        for plant, words in (('TAKES_NULL', 'with input null: exit'), ('TRUSTS_LENGTH', 'with length -1'),
                             ('WRITES_ANYWAY', 'the buffer after room for'), ('PAST_THE_END', 'after room for exactly'),
                             ('NO_COPY', 'written over input'), ('WRITES_INPUT', 'input after the calls'),
                             ('FRAME_A_BYTE', 'the process ended')):
            with self.subTest(plant):
                code, said = self.tried(plant)
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)

    def test_a_loader_that_does_not_copy_is_found(self):
        code, said = self.tried('READS_TWICE', own=LENDS)
        self.assertEqual(code, 1, said)
        self.assertIn('rewritten by a thread', said)

    def test_a_case_that_answers_is_used_before_one_that_is_refused(self):
        code, said = self.tried('READS_TWICE', own=LENDS, cases=CASES[::-1])
        self.assertEqual(code, 1, said)
        self.assertIn('rewritten by a thread', said)
        self.assertLess(said.index('boundary: twice, text'), said.index('boundary: twice, refused'))

    def test_two_contents_with_one_answer_show_nothing_and_are_said_to(self):
        code, said = self.tried('ONE_ANSWER')
        self.assertEqual(code, 0, said)
        self.assertIn('nothing shown under a writing thread', said)

    def test_a_type_the_check_does_not_know_is_a_fault(self):
        code, said = self.tried(params=('ptr', 'i64', 'ptr', 'i128'))
        self.assertEqual(code, 1, said)
        self.assertIn('no C type for i128', said)

    def test_a_port_that_takes_no_byte_string_passes(self):
        code, said = self.tried(args=[{'name': 'n', 'kind': 'word', 'params': [0]}], params=('i64',))
        self.assertEqual(code, 0, said)
        self.assertIn('no export takes a byte string', said)


if __name__ == '__main__':
    unittest.main()
