# Port priority list

What the Cinch Ports work from: every library we know of that qualifies, the most popular
first. The list itself is
[Port-Priority-List.csv](Port-Priority-List.csv); this page says how it is made. The next port is
the first row with no port that is not in Cinch's standard library
either; the rows the library covers come after those.

## What qualifies

- a. **A popular Rust version that is native Rust**, on crates.io.
- b. **An independent way to check our answers**: the format's own conformance suite, or a second
  implementation, in any language, that shares no code with the Rust one.
- c. **A Python version is welcome, not required.** Where there is one, the port is measured
  against it too, and the list says when it runs Rust underneath.

A library that Cinch's own standard library already covers still qualifies: such a port starts
from existing code and is measured against it too.

## Popularity

Downloads in millions a month, read from 2026-12-23 to 2026-12-25: crates.io's last 90 days divided
by three, and pypistats.org's last month. A library ranks by its Rust crate's figure. The Python
figure is there to read beside it; a module of Python's standard library has none.

A library joins at ten million Rust downloads a month or more. A few below that have a port or were
on the first list, and a few are chosen for their use instead: formats that programs in different
languages exchange messages or data by. Each stands where its downloads put it.

## The list

**[Port-Priority-List.csv](Port-Priority-List.csv)**, one row for each library, in order of rank.

91 libraries: 49 in the standard library, 22 with a port started, 19 callable from Rust and Python, 0 with a port completed.

| Column | What it says |
| --- | --- |
| `rank`, `library` | the order to port in, and the library or format |
| `rust_crate`, `rust_version`, `rust_licence` | the crate it is ranked by, and the licence that version declares on crates.io, read on 2026-12-24 or 2026-12-25 |
| `rust_downloads_m`, `python_downloads_m` | millions a month; empty for a module of Python's standard library |
| `python_package`, `python_runs_on` | the Python version, and what does its work underneath |
| `checked_by` | what can check our answers without sharing the crate's code: a conformance suite, or a second implementation. For a library with no port it is a plan: nothing has been run, and its licence is read when the port starts |
| `in_stdlib` | Cinch's standard library has a module for it, at upstream `970e0380b` (2026-12-25), found by the module's name, and by its opening comment for a library added since 2026-12-24; it need not cover the whole format |
| `port`, `started` | the repository of the port that has begun |
| `passes_format_tests` | the port passes its format's own tests: `conformant` or `complete` in [ports.json](ports.json) |
| `callable` | the port installs as a wheel and a crate and answers its route cases alike from Python and Rust, a long input for each export among them, with its result committed: point g6 of the same list |
| `completed` | the port meets every point of "A port is complete when" in the [README](README.md#a-port-is-complete-when) |

How much of its library each port has, in code, tests and proofs, is in the results page's
[Feature coverage](results.md#feature-coverage).

Notes:
- **Rows that stand for several crates.** URL also covers `percent-encoding` (128) and
  `serde_urlencoded` (83), Base64 covers `data-encoding` (70), dates cover `time` (106) and `jiff`
  (65), and AES covers `aes-gcm` (36).
- **What is one library to its users is one row.** Arrow is ranked by `arrow`, the crate that brings
  arrow-rs's others together: the file format (`arrow-ipc`, 12.6) and the calculations on columns
  (`arrow-select`, 14.7, and five more) are parts of it, not rows. Parquet is a crate of its own, and
  so is each compression format.
- **NATS and Zenoh** are here for the bytes on the wire, read and written, without a networking
  client. Zenoh is ranked by the `zenoh` crate; its format is in `zenoh-protocol` and `zenoh-codec`.
  What can check each comes from the same project as the crate, in another language.
- **Near misses in the standard library.** It has Punycode, without the Unicode mapping and
  validity rules IDNA adds. It uses SipHash inside one table and a rapidhash-style mix inside
  another, and offers neither to a caller. It holds columns side by side and shapes arrays, without
  Arrow's operations on them.
- **Whole-package figures.** `pyarrow` counts all of Arrow, and `cryptography` all of its uses,
  not Parquet or ML-DSA alone.
- **Translations.** The `brotli` crate began as a translation of Google's C, and `bzip2`'s Rust
  code (`libbz2-rs-sys`) of bzip2's. They count as Rust versions: each is a separate code base
  that runs no C.
- **DEFLATE** also covers CRC-32 (`crc32fast`, 113), which gzip needs.
- **JSON Schema**: Python's package takes its persistent maps from `rpds-py`, which is Rust; its
  validation is Python.
- **Zstandard**: `ruzstd` is ranked, since the more popular `zstd` crate wraps the same C library
  as the Python package.
- **YAML**: `yaml-rust2` is ranked, since `serde_yaml` runs a translation of the same C library
  PyYAML can use.

## Licences

`rust_licence` is the crate's. All but one on the list are permissive; most offer Apache-2.0,
alone or as a choice, and the rest are MIT, ISC or BSD-3-Clause. The exception is `cssparser`,
MPL-2.0: a file that follows its source stays under that licence, so a CSS port is better written
from the specification. A port may follow another source than the crate, C code for instance: its
licence is read at the pin. What a port owes the source it follows is in the
[README](README.md#m9-readme-notice-and-licence).

## Left out, and why

| Library | Why |
| --- | --- |
| `memchr`, `aho-corasick`, `strsim`, `ryu`, `lexical-core`, `simdutf8`, `num-bigint`, `half` | search, comparison, conversion and arithmetic other code is built from, not a format: a faster one belongs in Cinch itself |
| `foldhash`, `ahash`, `fxhash` | hashes for one program's own tables, whose values nobody else defines |
| `bincode`, `postcard`, `rkyv` | Rust-only formats; we know of nothing independent to check them against |
| `globset`, `unicode-width` | other versions differ by design, so none can say which answer is right |
| `rustls` (123), `quinn-proto` (QUIC, 69) | whole protocols, too large for one port; Cinch has its own TLS and QUIC |
| `polars` (1.5) | a data-frame engine, not a format |
| `orjson`, `pydantic-core`, `pendulum` | Python packages whose Rust is not on crates.io; `orjson`'s format is JSON, on the list |
| Tokenizers (`tokenizers`, 8.4; `tiktoken-rs`, 4.5), ML-KEM (`ml-kem`, 6.1), XZ (`lzma-rust2`, 7.3), JSON5 (`json5`, 7.5), Bech32 (`bech32`, 7.7), Thrift (`thrift`, 5.8), RIPEMD (`ripemd`, 6.4), BSON (`bson`, 2.6) | below ten million a month |

## Keeping it

Add a library when it meets a and b, with its figures and the date they were read. Mark the port
when its repository starts, when its `exports` result is committed, and when [ports.json](ports.json) calls it complete. Read the figures
again before choosing the next port if they are more than three months old.
