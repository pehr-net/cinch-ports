"""The memory a caller lends, at its edges: each export called past the loader, by ctypes, as a
C program would call it (docs/callable.md, b1). The kit's `exports` step runs it in the wheel's
own virtual environment, after the route cases, for every port alike:

    boundary.py MODULE CASES

For each export that takes byte strings, with the arguments of its first route case that answers
and its first that is refused:

    empty     a length of 0, of -1 and of the least I64 each read as empty input; a null pointer
              reads the same whatever length comes with it
    room      with too little room, none, a negative amount or a null buffer, the export asks for
              what it needs and writes nothing; with exactly enough it writes that and no more
    overlap   the result's buffer lying over an input gives the same answer
    kept      the memory lent as input is as it was after every call
    threads   a bytearray that another thread rewrites during the calls gives the answer for the
              one content or for the other, never for a mixture

A length longer than the memory lent is the caller's fault and cannot be seen from the callee, so
no case passes one. Prints a line per export; exit status 1 when one does not hold.

Standard library only: this runs with `python -I`.
"""
import ctypes
import faulthandler
import importlib
import json
import sys
import threading
import time
from pathlib import Path

LEAST = -(1 << 63)
MARK = 0xA5
SPARE = 64          # bytes past the room lent, which no call may touch
SMALL = 1 << 16     # input bytes: a case above this is passed over while a smaller one exists
THREAD_SECONDS = 5
THREAD_CALLS = 20   # calls during which the other thread wrote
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
        n = self.lend(words, None, 0)
        if n <= 0:
            return n or b''
        room = ctypes.create_string_buffer(n)
        again = self.lend(words, ctypes.addressof(room), n)
        return room.raw if again == n else ('asked for', n, 'then returned', again)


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
    expect(f'a null buffer said to hold {need}', raw.lend(words, None, need), need)
    room = ctypes.create_string_buffer(clean, len(clean))
    expect(f'room for exactly {need}', raw.lend(words, ctypes.addressof(room), need), need)
    expect(f'the buffer after room for exactly {need}', room.raw, right + clean[need:])
    for i, name, (at, _) in strings:
        for shift in (0, 1):
            over = ctypes.create_string_buffer(values[i], max(len(values[i]), need + shift) + 1)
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
        null = put(None, 0)   # an export may tell null from empty (route/lent, lent-null)
        for n in (1, 1 << 20, -1, LEAST):
            expect(f'{name} null with length {n}', put(None, n), null)

    if raw.out and isinstance(right, bytes):
        room_and_overlap(raw, values, words, right, strings, expect)
    for i, name, _ in strings:
        expect(f'{name} after the calls', held[i].raw[:len(values[i])], values[i])
    return faults, calls


def threads(module, name, values):
    """(faults, calls during which the other thread wrote) for the first byte string rewritten in turn
    by a thread, through the loader."""
    def ask(*args):
        try:
            return getattr(module, name)(*args)
        except module.CinchError as e:
            return f'refused {e.code}'

    at = next(i for i, v in enumerate(values) if isinstance(v, bytes) and v)
    one, other = values[at], bytes(b ^ 0xFF for b in values[at])
    before, after = values[:at], values[at + 1:]
    right = [ask(*before, content, *after) for content in (one, other)]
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
    """The first case that answers and the first that is refused, the small ones before the rest."""
    def large(case):
        return sum(len(v) for v in given(case) if isinstance(v, bytes)) > SMALL
    ordered = sorted((c for c in cases if any(isinstance(v, bytes) and v for v in given(c))), key=large)
    kinds = {}
    for case in ordered:
        kinds.setdefault('error' in case, case)
    return list(kinds.values())


def main():
    faulthandler.enable()
    module, cases = importlib.import_module(sys.argv[1]), Path(sys.argv[2])
    home = Path(module.__file__).resolve().parent
    manifest = json.loads((home / 'exports.json').read_text())
    library = ctypes.CDLL(str(home / manifest['shared']))
    listed = json.loads((cases / 'cases.json').read_text())['cases']

    def given(case):
        return [a if not isinstance(a, dict) else (cases / a['file']).read_bytes() if 'file' in a else bytes.fromhex(a['hex'])
                for a in case['args']]

    wrong = tried = 0
    for export in manifest['exports']:
        name = export['name']
        if not any(a['kind'] == 'bytes' for a in export['args']) or any(p['c'] not in C for p in export['params']):
            print(f'{name}: takes no byte string', flush=True)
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
        found, during = threads(module, name, given(picked[0]))
        faults += found
        tried += 1
        wrong += bool(faults)
        print(f'{name}: {calls} checks at the edges, {during} calls under a writing thread, {len(faults)} faults', *faults[:10], sep='\n  ', flush=True)
    print(f'boundary: {tried} exports tried, {wrong} at fault')
    return 1 if wrong or not tried else 0


if __name__ == '__main__':
    sys.exit(main())
