# A port called from Rust and Python: what goes where

How a port is called from Rust and Python: what each port writes, and what cinch-bindings and
this kit hold for all of them. The README's m11 says what to do; this says why it is so. What is
designed and not built is marked.

The machinery exists. cinch-bindings turns a program's `foreign export`s into a Rust crate
and a Python wheel with no code written per library (its `docs/cross-language.md` and
`project/README.md`, "Routes"), and `--make-cargo` and `--make-pypi` lay them out for the
registries. A port adds its interface, bytes in and bytes or a number out, and never a copy of the
boundary code.

## The answer: thin in the port, the machinery shared

- a. **Each port** owns its interface and nothing else:
  - a1. One exports module at the tree's root (cinch-arrow's `cinch-arrow.cinch` is the
    model), thin `foreign export` wrappers over the port's own API. Tens of lines, two
    hundred at most. No `unsafe llvm`, no build script, no Cargo.toml or pyproject, nothing
    generated.
  - a2. An `exports` entry in port.json, the module and the case directory, and a
    `package.toml` with a `[publish]` table: the version, licence, description and page text
    both packages carry. Their name is the module's.
  - a3. Route cases under `conformance/routes/`: calls with the answer each must give
    (the output bytes, a number, or the error), taken from the port's gold cases and its malformed
    inputs. They are data; the port writes no Rust or Python to run them.
- b. **cinch-bindings** owns everything about crossing: the driver, the loader, the macro, the
  type mapping, packaging, the route checks and gaps. Among them:
  - b1. A Cinch module, `route/lent`, beside `route/held` in `project/route/cinch/route/`,
    which ports already receive as the cinch-bindings source: the boundary's only unsafe code. It turns a lent pointer and length into `Bytes` and
    writes a result into a lent buffer, bounds checked once. Today cinch-arrow and
    `routes/exports` each carry their own copy of `lent-u8` and `lent-null`, "kept small until
    a library module holds them".
  - b2. The result convention (below, "Bytes out"), read by the loader and the macro.
  - b3. One harness for route cases, a fixed `check.py` and `check.rs` that read a port's
    cases as data, call each export from Python and from Rust, and compare.
  - b4. The compiler patches the routes want (below), proposed to the Patch Series like any
    other.
- c. **The kit** runs it the same way for every port:
  - c1. Two steps that need no script from the port. `package` builds the crate and the wheel
    through cinch-bindings. `exports` builds them, installs both offline, runs the port's route
    cases from Rust and from Python under the runtime's leak check, and refuses any answer that
    is wrong or differs.
  - c2. Not built: a record of call overhead: one small call and one large call from each language,
    against the native library's own call (`zlib.decompress`, flate2). It is a timing step,
    so it is Preliminary outside a window.
  - c3. A **callable** column in the registry's tally, computed from port.json's `exports` and
    the port's last exports run, never written by hand.
  - c4. The convention as a step of "Making a port" (m11) in this README.

cinch-bindings comes in as a source, as it does now. Once it has a release it could be a
locked `cinch pkg` dependency like cinch-flatbuffers ("Git dependencies"). But its modules
would then have to be copied out of `vendor/`, as cinch-arrow's are (Patch Series friction 68
and 69), so the source overlay stays until one of those closes.

## Bytes in, bytes out

**Bytes in works today.** A `RawPtr U8` followed by an integer is one byte-string argument:
`bytes`, `bytearray`, `str` or a path from Python, and anything `AsRef<[u8]>` from Rust
(route-types.md, "The export routes"). The export copies the bytes into `Bytes` and calls the
port. b1 moves the copy into the shared module.

**Bytes out** goes through a buffer the caller lends; a compiler patch would make it a value:

- d. **With no compiler change: a buffer the caller lends.** An export that ends with a
  `RawPtr U8` named `out` and an integer `cap` writes its result there. It returns `n`:
  - d1. `0 <= n <= cap`: `n` bytes written.
  - d2. `n > cap`: nothing written, and `n` bytes are needed.
  - d3. `n < 0`: the port's error, code `-n`.
  The loader and the macro recognise the pair by its names, as they already recognise a
  byte-string argument, and hide it: Python returns `bytes` and raises on d3, Rust returns
  `Result<Vec<u8>, Error>`. Each sizes the buffer from a hint and calls again on d2. The cost
  is a second run of the whole call when the first buffer was too small; for inflate a
  `max_out` argument bounds that.
- e. **With a compiler patch: `Bytes` as a result** (Patch Series 0064, both halves). The
  export returns the `Bytes` value's own handle, which the caller then owns. The library keeps
  the three runtime functions that read and release it, renamed with the library's prefix
  (`<lib>_bytes_len`, `<lib>_bytes_data`, `<lib>_drop`) so two Cinch libraries in one program
  do not collide. The loader and the macro copy the bytes into `bytes` or `Vec<u8>` and release
  the handle. That is one run of the call and one copy, and the d pair stays for callers who
  lend their own memory. A `String` result is still refused: an export returns
  `string/to-bytes` of it.

**A structure out** is bytes the caller already reads, or several scalar exports: no route
should invent a record type before a port needs one. For FlatBuffers that means verify (a
status), and then reads through the caller's own FlatBuffers library on the verified buffer.
For Arrow it means IPC bytes, which pyarrow and arrow-rs read. A port whose answer is
naturally a few numbers returns them from separate exports, or as a `#[repr(C)]` record of
scalars, which Stage 3 already admits.

## Compiler patches the routes want

For the Patch Series, numbered by the hub when they are written, each behind a `--route`
build as cross-language.md asks:

- f. **`Bytes` as an export parameter** (Patch Series 0062, both halves): C's pointer and
  length, copied into a fresh `Bytes` at the export's entry, which the export owns. This
  removes b1's unsafe read and makes the boundary a checked type. The loader and the macro
  take any byte string for it.
- g. **`Bool` as an export parameter and result** (0063): C's `bool`, one byte; a byte
  coming in from C is made 0 or 1.
- h. **`Bytes` as an export result** (0064): e above.
- **A string in or out is `Bytes`.** A `String` parameter or result stays refused, and
  `String` parameters are Patch Series 0072, deferred. An exports module takes `Bytes` and
  calls `from-bytes` itself, so the UTF-8 check is Cinch code the port's proofs cover, and
  refuses invalid text with one of its own codes. The loader and the macro pass a Python `str`
  or a Rust `&str` to a `Bytes` parameter as its UTF-8 bytes; both are valid by type, so the
  module's check matters only to a caller from C. A text result is `string/to-bytes` of it,
  which the caller decodes.
- i. **`Result E (Bytes)` as an export result**: a status, a pointer and a length, so an
  error is a value across the boundary and not a code the port invents. It waits for h and a
  second port that needs it.

The four library-mode gaps in cross-language.md (no library output, no runtime start without
`main`, `@` in symbols, text relocations) are worked around in the driver and are not needed
for any of this.

## What holds at the boundary

The point of calling a port from Rust or Python instead of the library it replaces is its
proofs and its effects. Both have to hold for a caller's call, and here is how:

- j. **The bounds proofs cover the caller's bytes.** A port's proofs are over its `Bytes`
  input: every read in bounds, for any input. The export hands the port exactly the caller's
  bytes, copied with the caller's length, so a malformed buffer from Python is one of the
  inputs the proofs already quantify over. Nothing between the caller and the port's code
  parses or trims the bytes.
- k. **The one unproved step is the lend, and it lives in one place.** Reading `len` bytes at
  `ptr` assumes the caller lent that much live memory. The port cannot prove it, and need not:
  only the fixed loader and macro make the call, from a Python buffer or a Rust slice, which
  are that memory by construction. The assumption is written down once, in b1, beside the
  loader and macro that establish it. No port carries `unsafe` code for the boundary, so a
  review of a port's proofs never has to read any. d's writes into `out` go through b1 too,
  checked against `cap`.
- l. **Effects are the export's type.** An export whose type has no
  `[IO]` is a function of its arguments: it reads no file, opens no socket and keeps no state
  between calls. That is what makes it safe to import from a process that holds secrets or
  serves requests, and safe to call from several threads. The manifest carries each
  export's Cinch type, and the result `exports` commits holds them. Not built: an
  `effects` key in port.json's `exports` (`"pure"` for a decoder; cinch-arrow's `sum` reads a path,
  so `"io"`), with c1 refusing an export whose type exceeds it. A write into the caller's memory is an effect, so a d export's
  own type carries `[IO]`: until h, its purity rests on review of its wrapper, a few lines
  of a1 calling one function of the port's API whose type has no `[IO]`. With h the export
  returns its bytes and its own type says pure. The loader shows the type in `help()` and the macro in the item's
  documentation, so a caller sees the claim where they call.
- m. **Failure is a value or a stopped process, never a wrong answer.** A decoder returns its
  errors (d3). What the runtime cannot return (allocation failure, an internal assertion) stops
  the process, as a Rust panic does under the bridge's `panic = "abort"`. The route cases
  include the port's malformed inputs, so c1 shows that none of them stops the process, a 16 MiB
  input on a 2 MiB stack shows that length alone does not, a long case of the format's
  smallest items (the README's x2) that their number does not, and
  the leak check shows that none leaks.

## Settled

So that every port builds with one line, these hold for all of them:
the split above, with a port's whole footprint a1 to a3; the lent buffer (d) now, with e to follow
as a patch; both steps the kit's own, with no script in the port. cinch-compression's DEFLATE is
the first port to use them.
