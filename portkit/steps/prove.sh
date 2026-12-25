# The kit's prove step, offered to every port whose port.json states `proofs`: each claim's
# check built with the lane's Stage 3, each of its false programs built and required to be
# refused with a proof refusal, the result written to PORT_OUT (portkit/proofs.py; README,
# "Proofs"). Arguments: --opt N, the optimisation level, 2 by default.
set -e
# Every run of a checkout builds in PORT_CACHE/prove, so one runs at a time.
lock=$PORT_CACHE/prove.lock
flock -n "$lock" true || echo "waiting: another run of this checkout is in prove"
exec flock -o "$lock" python3 -I .portkit/proofs.py run "$@"
