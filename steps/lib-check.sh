# portlib's check on the seed compiler and on Stage 3 (port.json, step "lib-check"). Each runs
# whatever the other did, and each line it prints names its compiler, since the two resolve
# names apart; the step fails when either fails.
set -o pipefail
seed=0 stage3=0
"$CINCH" run portlib-check.cinch 2>&1 | sed 's/^/seed: /' || seed=$?
CINCH_SHARED_CACHE="$CINCH_STAGE3_CACHE" "$CINCH_PROJECT" --stage "$CINCH_STAGE3" --root . \
  --out "$PORT_CACHE/programs" --opt 2 portlib-check.cinch --run 2>&1 | tail -n 4 | sed 's/^/stage3: /' || stage3=$?
echo "lib-check: seed exit $seed, Stage 3 exit $stage3"
[ "$seed" = 0 ] && [ "$stage3" = 0 ]
