# The porting kit's `exports` step (README, "Called from Rust and Python"), the same for every
# port: shipped as .portkit/exports.sh when port.json has an `exports` entry, and run in the
# build sandbox. It builds port.json's exports module as a wheel and as a crate through
# cinch-bindings' routes, then runs the port's route cases (cinch-ports docs/callable.md, a3)
# from Python and from Rust with cinch-bindings' fixed harness (project/cases/), each under the
# runtime's leak check, and refuses when either gets an answer wrong, they disagree, or either
# leaks.
#
# The crate's Cargo.toml is written here, at the tree's root, for this run only: a port writes
# no Rust. Its crates resolve offline from what cinch-bindings' own route checks fetched.
set -eo pipefail
read -r MODULE CASES < <(python3 -I -c '
import json; e = json.load(open("port.json"))["exports"]; print(e["module"], e["cases"])')
STEM=$(basename "$MODULE" .cinch)
LIB=$(echo "$STEM" | tr - _)
for need in project/rust/lib.rs project/rust/build.rs project/rust/exports project/python project/cases/check.py project/cases/check.rs; do
  [ -e "$need" ] || { echo "exports: no $need in the tree: ship cinch-bindings' project (port.json, sources)" >&2; exit 2; }
done
[ ! -e Cargo.toml ] || { echo "exports: the tree has its own Cargo.toml; the step writes the crate's" >&2; exit 2; }
OUT="$PORT_CACHE/exports"
mkdir -p "$OUT"

echo "== wheel"
CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . \
  --out "$OUT/programs" --route python --opt 2 "$MODULE" 2>&1 | grep -v '^cinch-leak' | tail -n 3
V="$OUT/venv"
rm -rf "$V"
python3 -m venv --system-site-packages --without-pip "$V"
SITE=$("$V/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
python3 -m zipfile -e "$OUT/programs/wheels/${LIB}-0.0.0-py3-none-"*.whl "$SITE"

echo "== crate"
cat > Cargo.toml <<EOF
# Written by the porting kit's exports step for one run: $STEM as a Rust crate, with
# cinch-bindings' route-case harness as its binary.
[package]
name = "$STEM"
version = "0.0.0"
edition = "2024"
publish = false
build = "project/rust/build.rs"
links = "$LIB"

[workspace]

[lib]
name = "library"
path = "project/rust/lib.rs"

[[bin]]
name = "route-cases"
path = "project/cases/check.rs"

[dependencies]
cinch-exports = { path = "project/rust/exports" }
serde_json = "=1.0.157"
sha2 = "=0.11.3"

[profile.release]
panic = "abort"
EOF
CINCH_STAGE="$CINCH_STAGE3" CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" CARGO_TARGET_DIR="$OUT/rust" \
  cargo build --offline --release --quiet --bin route-cases

echo "== cases"
failed=0
CINCH_LEAK_CHECK=1 "$OUT/rust/release/route-cases" "$CASES" > "$OUT/rust.txt" 2> "$OUT/rust.err" || failed=1
CINCH_LEAK_CHECK=1 "$V/bin/python" -I project/cases/check.py "$LIB" "$CASES" > "$OUT/python.txt" 2> "$OUT/python.err" || failed=1
for side in rust python; do
  leak=$(grep '^cinch-leak:' "$OUT/$side.err" || true)
  echo "$side: $(wc -l < "$OUT/$side.txt") cases; ${leak:-no cinch-leak line}"
  printf '%s\n' "$leak" | grep -qw 'leaked=0' || failed=1
done
diff "$OUT/rust.txt" "$OUT/python.txt" || failed=1
if [ $failed = 0 ]; then
  echo "exports: Rust and Python give every answer in $CASES/cases.json, nothing leaked"
else
  grep -hv '^cinch-leak:' "$OUT/rust.err" "$OUT/python.err" | tail -n 20
  exit 1
fi
