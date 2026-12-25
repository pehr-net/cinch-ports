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

Downloads in millions a month, read on 2026-12-23 and 2026-12-24: crates.io's last 90 days divided
by three, and pypistats.org's last month. A library ranks by its Rust crate's figure. The Python
figure is there to read beside it; a module of Python's standard library has none.

## The list

**[Port-Priority-List.csv](Port-Priority-List.csv)**, one row for each library, in order of rank.

32 libraries: 18 in the standard library, 11 with a port started, 0 with a port completed.

| Column | What it says |
| --- | --- |
| `rank`, `library` | the order to port in, and the library or format |
| `rust_crate`, `rust_version`, `rust_licence` | the crate it is ranked by, and the licence that version declares on crates.io, read on 2026-12-24 |
| `rust_downloads_m`, `python_downloads_m` | millions a month; empty for a module of Python's standard library |
| `python_package`, `python_runs_on` | the Python version, and what does its work underneath |
| `in_stdlib` | Cinch's standard library has a module for it, at upstream `970e0380b` (2026-12-25), found by the module's name; it need not cover the whole format |
| `port`, `started` | the repository of the port that has begun |
| `passes_format_tests` | the port passes its format's own tests: `conformant` or `complete` in [ports.json](ports.json) |
| `completed` | the port meets every point of "A port is complete when" in the [README](README.md#a-port-is-complete-when) |

Notes:
- **What checks BLAKE3, Snappy and URL**, whose Python version is Rust or not Python's usual one:
  BLAKE3 has its project's test vectors and C code, Snappy has Google's C++ library, and URL has
  the web platform tests that go with the WHATWG standard it follows.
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

`rust_licence` is the crate's. All on the list are permissive; most offer Apache-2.0, alone or as
a choice, and the rest are MIT or BSD-3-Clause. A port may follow another source than the crate, C
code for instance: its licence is read at the pin. What a port owes the source it follows is in the
[README](README.md#m9-readme-notice-and-licence).

## Left out, and why

| Library | Why |
| --- | --- |
| `memchr` | a byte search other code is built from, not a format: a faster search belongs in Cinch itself |
| `bincode` | a Rust-only format; we know of nothing independent to check it against |
| `orjson`, `polars`, `pydantic-core`, `tokenizers`, `tiktoken`, `pendulum`, `chrono` | left out while a Python version in another language was required; not yet read against a and b |

## Keeping it

Add a library when it meets a and b, with its figures and the date they were read. Mark the port
when its repository starts, and when [ports.json](ports.json) calls it complete. Read the figures
again before choosing the next port if they are more than three months old.
