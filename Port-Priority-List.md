# Port priority list

The list the Cinch Ports work from: every library we know of that qualifies, the most popular
first. The next port is the first row with no port that is not in Cinch's standard library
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

32 libraries: 18 in the standard library, 11 with a port started, 0 with a port completed.

- **In stdlib**: Cinch's standard library has a module for it, at upstream `970e0380b`
  (2026-12-25), found by the module's name. It need not cover the whole format.
- **Started**: the repository of the port that has begun.
- **Completed**: yes once the port meets every point of "A port is complete when" in the
  [README](README.md#a-port-is-complete-when). Until then, the cell says when the port already
  passes its format's own tests. Both follow the port's status in [ports.json](ports.json).

| | Library | Rust crate | Python version | Rust | Python | In stdlib | Started | Completed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Base64 | `base64` | `base64`, standard library (C) | 246 | n/a | yes | no | no |
| 2 | JSON | `serde_json` | `json`, standard library (C and Python) | 191 | n/a | yes | no | no |
| 3 | SHA-2 | `sha2` | `hashlib`, standard library (C) | 178 | n/a | yes | no | no |
| 4 | Regular expressions | `regex` | `regex` (C) | 141 | 453 | yes | no | no |
| 5 | TOML | `toml` | `tomli` (Python) | 136 | 263 | yes | no | no |
| 6 | SemVer | `semver` | `semver` (Python) | 127 | 91 | no | no | no |
| 7 | URL | `url` | `ada-url` (C++) | 119 | 1.5 | yes | no | no |
| 8 | UUID | `uuid` | `uuid`, standard library (Python) | 113 | n/a | yes | no | no |
| 9 | HTTP/1.1 parsing | `httparse` | `h11` (Python) | 109 | 1090 | yes | no | no |
| 10 | DEFLATE, zlib, gzip | `flate2` | `zlib`, standard library (C) | 106 | n/a | yes | yes: cinch-compression | no; passes its format's tests |
| 11 | XML | `quick-xml` | `lxml` (libxml2, C) | 79 | 454 | yes | no | no |
| 12 | Protocol Buffers | `prost` | `protobuf` (upb, C) | 72 | 845 | no | yes: cinch-protobuf | no; passes its format's tests |
| 13 | Unicode normalization | `unicode-normalization` | `unicodedata`, standard library (C) | 70 | n/a | no | no | no |
| 14 | Brotli | `brotli` | `Brotli` (C) | 41 | 126 | no | no | no |
| 15 | CBOR | `ciborium` | `cbor2` (C) | 36 | 75 | no | no | no |
| 16 | xxHash | `twox-hash` | `xxhash` (C) | 33 | 164 | yes | no | no |
| 17 | CommonMark | `pulldown-cmark` | `markdown-it-py` (Python) | 32 | 700 | no | no | no |
| 18 | BLAKE3 | `blake3` | `blake3` (wraps the Rust crate) | 28.2 | 22 | no | no | no |
| 19 | CSV | `csv` | `csv`, standard library (C) | 27 | n/a | yes | no | no |
| 20 | LZ4 | `lz4_flex` | `lz4` (C) | 21.1 | 85 | yes | yes: cinch-compression | no; passes its format's tests |
| 21 | JSON Schema | `jsonschema` | `jsonschema` (Python) | 21 | 774 | no | no | no |
| 22 | bzip2 | `bzip2` | `bz2`, standard library (C) | 17 | n/a | yes | yes: cinch-compression | no; passes its format's tests |
| 23 | FlatBuffers | `flatbuffers` | `flatbuffers` (Python) | 13.8 | 194 | no | yes: cinch-flatbuffers | no |
| 24 | MessagePack | `rmp-serde` | `msgpack` (C) | 13 | 243 | no | no | no |
| 25 | Snappy | `snap` | `python-snappy` (`cramjam`, Rust) | 13.0 | 11 | yes | yes: cinch-compression | no; passes its format's tests |
| 26 | Arrow IPC | `arrow-ipc` | `pyarrow` (C++) | 12.5 | 407 | no | yes: cinch-arrow | no; passes its format's tests |
| 27 | Parquet | `parquet` | `pyarrow` (C++) | 11 | 407 | no | yes: cinch-parquet | no; passes its format's tests |
| 28 | YAML | `yaml-rust2` | `PyYAML` (Python, libyaml in C) | 9.8 | 1509 | yes | no | no |
| 29 | Zstandard | `ruzstd` | `zstandard` (libzstd, C) | 9.7 | 202 | yes | yes: cinch-compression | no; passes its format's tests |
| 30 | Avro | `apache-avro` | `fastavro` (Cython) | 3 | 33 | no | no | no |
| 31 | ML-DSA | `ml-dsa` | `cryptography` (its ML-DSA is C) | 2.8 | 1506 | yes | yes: cinch-ml-dsa | no; passes its format's tests |
| 32 | SLH-DSA | `slh-dsa` | `pqcrypto` (C) | 0.5 | 0.2 | no | yes: cinch-slh-dsa | no; passes its format's tests |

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

As each Rust crate declared on crates.io on 2026-12-24. All are permissive.

- **Apache-2.0, alone or as a choice**: every crate on the list but those below. Most offer MIT as
  the other choice.
- **MIT**: `quick-xml`, `twox-hash`, `pulldown-cmark`, `lz4_flex`, `jsonschema`, `rmp-serde`,
  `ruzstd`; `csv` offers MIT or the Unlicense.
- **BSD-3-Clause**: `snap`; `brotli` is BSD-3-Clause and MIT.
- **With a condition of its own**: `unicode-normalization` adds Unicode-3.0 for its tables.

A port may follow another source than the crate, C code for instance: its licence is read at the
pin. What a port owes the source it follows is in the [README](README.md#m9-readme-notice-and-licence).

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
