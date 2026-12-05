"""Read-only, bundled coffee metadata."""
import json
from functools import lru_cache

from .session import ASSETS


@lru_cache(maxsize=1)
def coffee_catalog():
    return json.loads((ASSETS/'catalog/zzz-coffee.json').read_text(encoding='utf-8'))
