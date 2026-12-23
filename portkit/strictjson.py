"""JSON read strictly: no duplicate keys, no NaN or Infinity. A port's port.json and
upstream.json are read only through this, so a repeated key is an error rather than a silent
last-one-wins."""
import json
import sys
from pathlib import Path


def loads(text, origin=''):
    """The document in `text`; ValueError, naming `origin`, for anything not strict JSON."""
    def pairs(items):
        seen = {}
        for k, v in items:
            if k in seen:
                raise ValueError(f'{origin}: duplicate key {k!r}')
            seen[k] = v
        return seen

    def constant(name):
        raise ValueError(f'{origin}: {name} is not JSON')
    return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)


def load(path):
    """The document at `path`, or exit naming what is wrong with it."""
    try:
        return loads(Path(path).read_text(), path)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
