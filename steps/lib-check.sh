# portlib's check on the seed compiler, then built by Stage 3 (port.json, step "lib-check").
set -eo pipefail
"$CINCH" run portlib/check.cinch 2>&1
CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . \
  --out "$PORT_CACHE/programs" --opt 2 portlib/check.cinch --run 2>&1 | tail -2
