"""The memory a caller lends, at its edges: each export called past the loader, by ctypes, as a
C program would call it (docs/callable.md, b1). The kit's `exports` step runs it in the wheel's
own virtual environment, after the route cases, for every port alike:

    boundary.py MODULE CASES

For each export that takes byte strings, with the arguments of its first route case that answers
and its first that is refused:

    null      a null pointer, for an input or for the result, stops the process with the message of
              Cinch's runtime, before the library reads or writes anything: an export's `RawPtr` is
              never null. Each is tried in a process of its own
    empty     a length of 0, of -1 and of the least I64 each read as empty input
    room      with too little room, none or a negative amount, the export asks for what it needs
              and writes nothing; with exactly enough it writes that and no more
    overlap   the result's buffer lying over an input gives the same answer
    kept      the memory lent as input is as it was after every call
    threads   a bytearray that another thread rewrites during the calls gives the answer for the
              one content or for the other, never for a mixture
    large     an input of 16 MiB, the case's own bytes over and over, is answered or refused by an
              export called on a stack of 2 MiB, what a Rust thread has: a copy or a reader that
              takes a stack frame for each byte ends the process. Each in a process of its own

A length longer than the memory lent is the caller's fault and cannot be seen from the callee, so
no case passes one. Prints a line per export; exit status 1 when one does not hold.

Standard library only: this runs with `python -I`.
"""
import ctypes
import faulthandler
import importlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

LEAST = -(1 << 63)
NULL_REFUSED = 'a foreign boundary contract was violated: null pointer'   # Cinch's runtime, which then exits
MARK = 0xA5
SPARE = 64          # bytes past the room lent, which no call may touch
SMALL = 1 << 16     # input bytes: a case above this is passed over while a smaller one exists
THREAD_SECONDS = 5
THREAD_CALLS = 20   # calls during which the other thread wrote
LARGE = 1 << 24     # input bytes, over eight times the bytes of STACK
STACK = 1 << 21
LARGE_SECONDS = 120
C = {'i8': ctypes.c_int8, 'i16': ctypes.c_int16, 'i32': ctypes.c_int32, 'i64': ctypes.c_int64,
     'u8': ctypes.c_uint8, 'u16': ctypes.c_uint16, 'u32': ctypes.c_uint32, 'u64': ctypes.c_uint64,
     'f32': ctypes.c_float, 'f64': ctypes.c_double, 'ptr': ctypes.c_void_p, 'bool': ctypes.c_bool}


class Raw:
    """An export's C function, its arguments given as words."""

    def __init__(self, library, runtime, export):
        self.entry = getattr(library, export['symbol'])
        self.entry.argtypes = [C[p['c']] for p in export['params']]
        self.handle = export['result']['c'] == 'bytes'
        self.entry.restype = ctypes.c_int64 if self.handle else C[export['result']['c']]
        self.out = next((a['params'] for a in export['args'] if a['kind'] == 'out'), None)
        self.args = [a for a in export['args'] if a['kind'] != 'out']
        self.width = len(export['params'])
        if self.handle:
            self.length, self.data, self.drop = (getattr(library, runtime[k]) for k in ('bytes_len', 'bytes_data', 'drop'))
            for f in (self.length, self.data, self.drop):
                f.argtypes, f.restype = [ctypes.c_int64], ctypes.c_int64
            self.drop.restype = None

    def words(self, values):
        """The words for a case's arguments, and the buffers they point into, by argument."""
        words, held = [None] * self.width, {}
        for i, (arg, value) in enumerate(zip(self.args, values, strict=True)):
            if arg['kind'] == 'bytes':
                held[i] = ctypes.create_string_buffer(value, max(len(value), 1))
                words[arg['params'][0]], words[arg['params'][1]] = ctypes.addressof(held[i]), len(value)
            else:
                words[arg['params'][0]] = value
        return words, held

    def lend(self, words, address, cap):
        words = list(words)
        if self.out:
            words[self.out[0]], words[self.out[1]] = address, cap
        return self.entry(*words)

    def answer(self, words):
        """What the call gives: its bytes, or the number it returns."""
        if not self.out:
            got = self.entry(*words)
            if not self.handle:
                return got
            try:
                n = self.length(got)
                return bytes((ctypes.c_char * n).from_address(self.data(got))) if n else b''
            finally:
                self.drop(got)
        room = ctypes.create_string_buffer(1)
        n = self.lend(words, ctypes.addressof(room), 0)
        if n <= 0:
            return n or b''
        room = ctypes.create_string_buffer(n + SPARE)   # an export that writes past it is found by `edges`, not by a crash here
        again = self.lend(words, ctypes.addressof(room), n)
        return room.raw[:n] if again == n else ('asked for', n, 'then returned', again)


def told(value):
    return f'{len(value)} bytes {value[:16].hex()}' if isinstance(value, bytes) else repr(value)


def room_and_overlap(raw, values, words, right, strings, expect):
    """The buffer lent for a result: too small, exact, and lying over each input."""
    need = len(right)
    clean = bytes([MARK]) * (need + SPARE)
    for cap in sorted({LEAST, -1, 0, need // 2, need - 1} - {need}):
        room = ctypes.create_string_buffer(clean, len(clean))
        expect(f'room for {cap} of {need}', raw.lend(words, ctypes.addressof(room), cap), need)
        expect(f'the buffer after room for {cap} of {need}', room.raw, clean)
    room = ctypes.create_string_buffer(clean, len(clean))
    expect(f'room for exactly {need}', raw.lend(words, ctypes.addressof(room), need), need)
    expect(f'the buffer after room for exactly {need}', room.raw, right + clean[need:])
    for i, name, (at, _) in strings:
        for shift in (0, 1):
            over = ctypes.create_string_buffer(values[i], max(len(values[i]), need + shift) + SPARE)
            changed = list(words)
            changed[at] = ctypes.addressof(over)
            expect(f'the result over {name}, {shift} on', raw.lend(changed, ctypes.addressof(over) + shift, need), need)
            expect(f'the bytes written over {name}, {shift} on', over.raw[shift:shift + need], right)


def edges(raw, values):
    """The faults of one export with one case's arguments, as sentences, and the calls made."""
    faults, calls = [], 0

    def expect(what, got, want):
        nonlocal calls
        calls += 1
        if got != want:
            faults.append(f'{what}: gave {told(got)}, not {told(want)}')

    words, held = raw.words(values)
    right = raw.answer(words)
    strings = [(i, raw.args[i]['name'], raw.args[i]['params']) for i in held]

    for i, name, (at, length) in strings:
        def put(address, n, at=at, length=length):
            changed = list(words)
            changed[at], changed[length] = address, n
            return raw.answer(changed)
        empty = put(ctypes.addressof(held[i]), 0)
        for n in (-1, LEAST):
            expect(f'{name} with length {n}', put(ctypes.addressof(held[i]), n), empty)

    if raw.out and isinstance(right, bytes):
        room_and_overlap(raw, values, words, right, strings, expect)
    for i, name, _ in strings:
        expect(f'{name} after the calls', held[i].raw[:len(values[i])], values[i])
    return faults, calls


def alone(case, check, place):
    """The command that makes one call in a process of its own, which the call may end."""
    return [sys.executable, '-I', __file__, *sys.argv[1:3], case, check, str(place)]


def larges(raw, name, case):
    """The faults of one export given a large input for each byte string in turn."""
    faults, tried = [], 0
    for i, arg in enumerate(raw.args):
        if arg['kind'] != 'bytes':
            continue
        tried += 1
        what = f'{name} with {arg["name"]} of {LARGE} bytes on a stack of {STACK}'
        try:
            r = subprocess.run(alone(case, 'large', i), capture_output=True, text=True, check=False, timeout=LARGE_SECONDS)
        except subprocess.TimeoutExpired:
            faults.append(f'{what}: no answer in {LARGE_SECONDS} s, so nothing was shown')
            continue
        if r.returncode or 'answered' not in r.stdout:
            faults.append(f'{what}: the process ended, exit {r.returncode}: {r.stderr.strip()[:200]}')
    return faults, tried


def large(module, name, values, i):
    """One call through the loader, on a thread with a small stack, argument `i` made large."""
    unit = values[i] or b'\0'
    values = [*values[:i], (unit * (LARGE // len(unit) + 1))[:LARGE], *values[i + 1:]]

    def ask():
        try:
            got = getattr(module, name)(*values)
        except module.CinchError as e:
            got = f'refused {e.code}'
        print('answered', told(got))

    threading.stack_size(STACK)
    caller = threading.Thread(target=ask)
    caller.start()
    caller.join()


def nulls(raw, name, case):
    """The faults of one export given a null pointer in each place that takes one."""
    faults = []
    places = [(a['name'], a['params'][0]) for a in raw.args if a['kind'] == 'bytes'] + ([('out', raw.out[0])] if raw.out else [])
    for what, at in places:
        r = subprocess.run(alone(case, 'null', at), capture_output=True, text=True, check=False)
        if r.returncode == 0 or NULL_REFUSED not in r.stderr:
            faults.append(f'{name} with {what} null: exit {r.returncode}, and not by the runtime\'s refusal: {r.stderr.strip()[-200:]}')
    return faults, len(places)


def threads(module, name, cases):
    """(faults, calls during which the other thread wrote) for a byte string rewritten in turn by a
    thread, through the loader: the first of the cases' whose two contents are answered differently.
    (None, 0) when there is none, since then no answer could give a mixture away."""
    def ask(*args):
        try:
            return getattr(module, name)(*args)
        except module.CinchError as e:
            return f'refused {e.code}'

    for values, at in ((case, i) for case in cases for i, v in enumerate(case) if isinstance(v, bytes) and v):
        one, other = values[at], bytes(b ^ 0xFF for b in values[at])
        before, after = values[:at], values[at + 1:]
        right = [ask(*before, content, *after) for content in (one, other)]
        if right[0] != right[1]:
            break
    else:
        return None, 0
    shared, wrote, stop = bytearray(one), 0, threading.Event()

    def rewrite():
        nonlocal wrote
        while not stop.is_set():
            shared[:] = other
            shared[:] = one
            wrote += 1

    faults, during, until = [], 0, time.monotonic() + THREAD_SECONDS
    writer = threading.Thread(target=rewrite, daemon=True)
    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-5)
    writer.start()
    try:
        while during < THREAD_CALLS and not faults and time.monotonic() < until:
            seen = wrote
            got = ask(*before, shared, *after)
            during += wrote != seen
            if got not in right:
                faults.append(f'rewritten by a thread: gave {told(got)}, neither content\'s answer')
    finally:
        stop.set()
        writer.join()
        sys.setswitchinterval(interval)
    if not during:
        faults.append(f'no call in {THREAD_SECONDS} s overlapped a write by the other thread: nothing was shown')
    return faults, during


def chosen(cases, given):
    """The first case that answers, then the first that is refused, the small ones before the rest."""
    def large(case):
        return sum(len(v) for v in given(case) if isinstance(v, bytes)) > SMALL
    ordered = sorted((c for c in cases if any(isinstance(v, bytes) and v for v in given(c))), key=large)
    kinds = {}
    for case in ordered:
        kinds.setdefault('error' in case, case)
    return [kinds[refused] for refused in (False, True) if refused in kinds]


def main():
    module, cases = importlib.import_module(sys.argv[1]), Path(sys.argv[2])
    home = Path(module.__file__).resolve().parent
    manifest = json.loads((home / 'exports.json').read_text())
    library = ctypes.CDLL(str(home / manifest['shared']))
    listed = json.loads((cases / 'cases.json').read_text())['cases']

    def given(case):
        return [a if not isinstance(a, dict) else (cases / a['file']).read_bytes() if 'file' in a else bytes.fromhex(a['hex'])
                for a in case['args']]

    if len(sys.argv) > 3:   # one call in a process of its own (`alone`)
        case = next(c for c in listed if c['name'] == sys.argv[3])
        if sys.argv[4] == 'large':
            large(module, case['export'], given(case), int(sys.argv[5]))
            return 0
        raw = Raw(library, manifest.get('runtime', {}), next(e for e in manifest['exports'] if e['name'] == case['export']))
        words, _held = raw.words(given(case))
        if raw.out:
            room = ctypes.create_string_buffer(1)
            words[raw.out[0]], words[raw.out[1]] = ctypes.addressof(room), 1
        words[int(sys.argv[5])] = None
        raw.entry(*words)
        return 0
    faulthandler.enable()
    wrong = tried = 0
    for export in manifest['exports']:
        name = export['name']
        if not any(a['kind'] == 'bytes' for a in export['args']):
            print(f'{name}: takes no byte string', flush=True)
            continue
        unknown = sorted({c for c in (*(p['c'] for p in export['params']), export['result']['c']) if c not in C and c != 'bytes'})
        if unknown:
            print(f'{name}: not tried, boundary.py has no C type for {", ".join(unknown)}', flush=True)
            wrong += 1
            continue
        picked = chosen([c for c in listed if c['export'] == name], given)
        if not picked:
            print(f'{name}: no case gives it a byte string', flush=True)
            wrong += 1
            continue
        raw, faults, calls = Raw(library, manifest.get('runtime', {}), export), [], 0
        for case in picked:
            print(f'boundary: {name}, {case["name"]}', file=sys.stderr, flush=True)   # what a crash was doing
            found, made = edges(raw, given(case))
            faults += [f'{case["name"]}: {f}' for f in found]
            calls += made
        found, made = nulls(raw, name, picked[0]['name'])
        faults += found
        calls += made
        found, made = larges(raw, name, picked[0]['name'])
        faults += found
        calls += made
        found, during = threads(module, name, [given(case) for case in picked])
        faults += found or []
        written = f'{during} calls under a writing thread' if found is not None else 'nothing shown under a writing thread (no case tells two contents apart)'
        tried += 1
        wrong += bool(faults)
        print(f'{name}: {calls} checks at the edges, {written}, {len(faults)} faults', *faults[:10], sep='\n  ', flush=True)
    print(f'boundary: {tried} exports tried, {wrong} at fault' if tried or wrong else 'boundary: no export takes a byte string, so there is no lent memory to check')
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main())
