# The kit's guards step, offered beside prove to every port whose port.json states `proofs`:
# a claim's guards removed one at a time, each edit put to the seed and to Stage 3, the report
# written to PORT_OUT (portkit/guards.py). Arguments: --claim NAME [--limit N] [--match REGEX] [--wait SECONDS].
set -e
# Every run of a checkout builds in PORT_CACHE/guards, so one runs at a time.
lock=$PORT_CACHE/guards.lock
flock -n "$lock" true || echo "waiting: another run of this checkout is in guards"
exec flock -o "$lock" python3 -I .portkit/guards.py run "$@"
