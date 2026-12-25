# The kit's guards step, offered beside prove to every port whose port.json states `proofs`:
# a claim's guards removed one at a time, each edit put to the seed and to Stage 3, the report
# written to PORT_OUT (portkit/guards.py). Arguments: --claim NAME [--limit N] [--match REGEX] [--wait SECONDS].
set -e
exec python3 -I .portkit/guards.py run "$@"
