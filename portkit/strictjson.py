"""JSON read strictly: no duplicate keys, no NaN or Infinity. A port's port.json and
upstream.json are read only through this, so a repeated key is an error rather than a silent
last-one-wins."""
import json
import sys
from pathlib import Path


def load(path):
    """The document at `path`, or exit naming what is wrong with it."""
    def pairs(items):
        seen = {}
        for k, v in items:
            if k in seen:
                raise ValueError(f'{path}: duplicate key {k!r}')
            seen[k] = v
        return seen

    def constant(name):
        raise ValueError(f'{path}: {name} is not JSON')
    try:
        return json.loads(Path(path).read_text(), object_pairs_hook=pairs, parse_constant=constant)
    except (OSError, ValueError) as e:
        sys.exit(str(e))
