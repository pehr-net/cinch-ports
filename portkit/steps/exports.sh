# The kit's `exports-check`, `package` and `exports` steps, offered to every port whose port.json has `exports`
# (portkit/exports.py; README, m11). Argument: check, package or exports.
set -e
exec python3 -I .portkit/exports.py "$@"
