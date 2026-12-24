# Seeds Cinch's store with the git packages the port's package.toml and .cinchlock name, so
# `cinch pkg install` finds each one in the build sandbox, which has no network (README, "Git dependencies").
# Shipped by the driver as .cinch-deps/git-deps.sh beside a bundle of each package's rev and
# `list` (lines of: store key, url, rev); the driver runs it before every build step.
#
# Each package goes to $CINCH_STORE/git-packages/KEY, where Cinch looks for a git source:
# cloned from its bundle, checked out at the rev, with origin set to the url.
# An entry already at the rev with a clean status is kept; any other is replaced.
set -euo pipefail
deps=$(dirname "$0")
: "${CINCH_STORE:?the runner sets CINCH_STORE, the store cinch pkg installs from}"
g() { git -c safe.directory='*' -c init.defaultBranch=main "$@"; }
while read -r key url rev; do
  dir="$CINCH_STORE/git-packages/$key"
  if [ -d "$dir/.git" ]; then
    if [ "$(g -C "$dir" rev-parse HEAD)" = "$(g -C "$dir" rev-parse -q --verify "$rev^{commit}" || true)" ] && [ -z "$(g -C "$dir" status --porcelain)" ]; then
      continue
    fi
    echo "git-deps: $dir is not a clean checkout of $rev; replacing it" >&2
  fi
  rm -rf "$dir" "$dir.seed"
  mkdir -p "$(dirname "$dir")"
  g clone --quiet --no-checkout "$deps/$key.bundle" "$dir.seed"
  g -C "$dir.seed" checkout --quiet --detach --force "$rev"
  g -C "$dir.seed" remote set-url origin "$url"
  mv "$dir.seed" "$dir"
  echo "git-deps: $url at $rev into the store" >&2
done < "$deps/list"
