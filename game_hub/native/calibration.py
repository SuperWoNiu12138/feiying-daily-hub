"""Historical live evidence, separate from the authorized regular-farming scope."""
import json

from .session import ASSETS
from .stages import stage_target

PORT_REVISION=1


def validation_record():
    path=ASSETS/'starrail-validation.json'
    record=json.loads(path.read_text(encoding='utf8')) if path.is_file() else {}
    if record.get('schema')!=1 or record.get('port_revision')!=PORT_REVISION:
        return {}
    return record


def battle_preflight(config):
    if config.game == 'zzz':
        from .zzz_power import navigation_preflight
        from .session import Attention
        try:
            navigation_preflight(config.stage)
        except Attention as exc:
            return str(exc)
        return None
    category=stage_target(config.stage)['category']
    if category not in {'侵蚀隧洞','拟造花萼（金）','拟造花萼（赤）','凝滞虚影','饰品提取'}:
        return '自动刷取仅开放目录内常规材料、遗器及饰品副本，不包含周常或高难；请重新选择目标'
    return None
