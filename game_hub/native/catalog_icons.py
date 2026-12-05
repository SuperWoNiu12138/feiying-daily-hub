"""Presentation metadata only; no changes to saved names, IDs or capabilities."""
import json
from functools import lru_cache

from .session import ASSETS


@lru_cache(maxsize=1)
def icon_catalog():
    return json.loads((ASSETS/'catalog/catalog-icons.json').read_text(encoding='utf-8'))


def stage_icons(game, catalog):
    metadata = icon_catalog()
    icons = metadata['stages'][game]
    return {**catalog, 'icon_notice':metadata['notice'],
            'stages':[{**stage, 'icons':icons.get(stage['value'],[])} for stage in catalog['stages']]}
