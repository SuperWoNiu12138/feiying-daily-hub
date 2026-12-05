"""Bundled metadata only; importing options never downloads or edits rules."""
import json
from functools import lru_cache

from .session import ASSETS
from .catalog_icons import icon_catalog


@lru_cache(maxsize=2)
def equipment_catalog(game: str):
    if game not in ('starrail', 'zzz'):
        raise ValueError('不支持的装备目录')
    catalog = json.loads((ASSETS / 'catalog' / (game + '.json')).read_text(encoding='utf-8'))
    metadata = icon_catalog()
    return {**catalog, 'icon_notice':metadata['notice'],
            'sets':[{**option, 'icon':metadata['equipment'][game].get(option['id'])}
                    for option in catalog['sets']]}
