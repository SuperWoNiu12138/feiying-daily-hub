"""Level-0 drop substat values. A reading outside them is a misread: it protects the item, never decides it."""
import json
from decimal import Decimal, ROUND_FLOOR
from functools import lru_cache

from .session import ASSETS


def _display(value, mode):
    if mode == 'floor_int':
        return float(value.to_integral_value(rounding=ROUND_FLOOR))
    return float((value * 100).quantize(Decimal('0.1'), rounding=ROUND_FLOOR))


@lru_cache(maxsize=2)
def allowed_substat_values(game):
    table = json.loads((ASSETS / 'catalog' / 'substat-rolls.json').read_text(encoding='utf-8'))[game]['substats']
    if game == 'zzz':
        return {stat: {float(value)} for stat, value in table.items()}
    allowed = {}
    for stat, roll in table.items():
        base, step = Decimal(str(roll['base'])), Decimal(str(roll['step']))
        allowed[stat] = {_display(base + step * k, roll['display']) for k in range(roll['step_num'] + 1)}
    return allowed


def substat_value_ok(game, stat, value):
    return float(value) in allowed_substat_values(game).get(stat, ())
