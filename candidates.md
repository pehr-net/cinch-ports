# Libraries to port, by popularity

The list the Cinch Ports work from: every library we know of that qualifies, the most popular
first. The next port is the first row marked "not started"
that Cinch's own library does not cover; the rows it covers come after those. How far each started port has got
is in [ports.json](ports.json) and [results.md](results.md), not here.

## What qualifies

- a. **A Rust version that is native Rust**, on crates.io.
- b. **A Python version in any language but Rust**: a PyPI package or a module of Python's
  standard library.
- c. **Two code bases.** The two versions must not run the same code: neither wraps the other,
  and they do not share one library underneath.

A library that Cinch's own standard library already covers still qualifies. The last column but
one says so, because such a port starts from existing code and is measured against it too.

## Popularity

Downloads in millions a month, read on 2026-12-23 and 2026-12-24: crates.io's last 90 days divided
by three, and pypistats.org's last month. A library ranks by the smaller of its two figures. A
module of Python's standard library has no download figure, and every Python carries it, so its
library ranks by the crate's.

## The list

29 libraries, 10 of them started.

| | Library | Rust crate | Python version | Rust | Python | In Cinch's library | Port |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Base64 | `base64` | `base64`, standard library (C) | 246 | n/a | yes | not started |
| 2 | JSON | `serde_json` | `json`, standard library (C and Python) | 191 | n/a | yes | not started |
| 3 | SHA-2 | `sha2` | `hashlib`, standard library (C) | 178 | n/a | yes | not started |
| 4 | Regular expressions | `regex` | `regex` (C) | 141 | 453 | yes | not started |
| 5 | TOML | `toml` | `tomli` (Python) | 136 | 263 | yes | not started |
| 6 | UUID | `uuid` | `uuid`, standard library (Python) | 113 | n/a | yes | not started |
| 7 | HTTP/1.1 parsing | `httparse` | `h11` (Python) | 109 | 1090 | yes | not started |
| 8 | DEFLATE, zlib, gzip | `flate2` | `zlib`, standard library (C) | 106 | n/a | yes | cinch-compression |
| 9 | SemVer | `semver` | `semver` (Python) | 127 | 91 | no | not started |
| 10 | XML | `quick-xml` | `lxml` (libxml2, C) | 79 | 454 | yes | not started |
| 11 | Protocol Buffers | `prost` | `protobuf` (upb, C) | 72 | 845 | no | cinch-protobuf |
| 12 | Unicode normalization | `unicode-normalization` | `unicodedata`, standard library (C) | 70 | n/a | no | not started |
| 13 | Brotli | `brotli` | `Brotli` (C) | 41 | 126 | no | not started |
| 14 | CBOR | `ciborium` | `cbor2` (C) | 36 | 75 | no | not started |
| 15 | xxHash | `twox-hash` | `xxhash` (C) | 33 | 164 | yes | not started |
| 16 | CommonMark | `pulldown-cmark` | `markdown-it-py` (Python) | 32 | 700 | no | not started |
| 17 | CSV | `csv` | `csv`, standard library (C) | 27 | n/a | yes | not started |
| 18 | LZ4 | `lz4_flex` | `lz4` (C) | 21.1 | 85 | yes | cinch-compression |
| 19 | JSON Schema | `jsonschema` | `jsonschema` (Python) | 21 | 774 | no | not started |
| 20 | bzip2 | `bzip2` | `bz2`, standard library (C) | 17 | n/a | yes | cinch-compression |
| 21 | FlatBuffers | `flatbuffers` | `flatbuffers` (Python) | 13.8 | 194 | no | cinch-flatbuffers |
| 22 | MessagePack | `rmp-serde` | `msgpack` (C) | 13 | 243 | no | not started |
| 23 | Arrow IPC | `arrow-ipc` | `pyarrow` (C++) | 12.5 | 407 | no | cinch-arrow |
| 24 | Parquet | `parquet` | `pyarrow` (C++) | 11 | 407 | no | cinch-parquet |
| 25 | YAML | `yaml-rust2` | `PyYAML` (Python, libyaml in C) | 9.8 | 1509 | yes | not started |
| 26 | Zstandard | `ruzstd` | `zstandard` (libzstd, C) | 9.7 | 202 | yes | cinch-compression |
| 27 | Avro | `apache-avro` | `fastavro` (Cython) | 3 | 33 | no | not started |
| 28 | ML-DSA | `ml-dsa` | `cryptography` (its ML-DSA is C) | 2.8 | 1506 | yes | cinch-ml-dsa |
| 29 | SLH-DSA | `slh-dsa` | `pqcrypto` (C) | 0.5 | 0.2 | no | cinch-slh-dsa |

Notes:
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

## Left out, and why

| Library | Why |
| --- | --- |
| Snappy | `python-snappy` now runs `cramjam`, which is Rust. It is ported all the same, in cinch-compression, because Parquet needs it |
| BLAKE3 | the Python `blake3` package wraps the Rust crate |
| `orjson`, `polars`, `pydantic-core`, `tokenizers`, `tiktoken`, `pendulum` | Rust inside a Python package |
| `memchr`, `bincode` | no Python version |
| URL | `url` follows the WHATWG standard and Python's `urllib.parse` the RFCs: not one library twice |
| `packaging` and `semver`; `python-dateutil` and `chrono` | different specifications or scopes |

## Keeping it

Add a library when it meets a to c, with both figures and the date they were read. Name the port
in the last column when its repository starts. Read the figures again before choosing the next
port if they are more than three months old.
