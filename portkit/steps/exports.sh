# The kit's `exports-check`, `package` and `exports` steps, offered to every port whose port.json has `exports`
# (portkit/exports.py; README, m11). Argument: check, package or exports.
set -e
# Every run of a checkout builds in PORT_CACHE/exports, so one runs at a time.
lock=$PORT_CACHE/exports.lock
flock -n "$lock" true || echo "waiting: another run of this checkout is in exports"
exec flock -o "$lock" python3 -I .portkit/exports.py "$@"
