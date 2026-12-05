import hashlib
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from game_hub.app import create_app
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.engine import Engine
from game_hub.native.equipment_catalog import equipment_catalog
from game_hub.native.rules import Equipment, KeepRule, decide
from game_hub.native.session import Attention
from game_hub.store import Store


def drop(game='starrail', **changes):
    values = dict(fingerprint='drop-1', set_name=equipment_catalog(game)['sets'][0]['value'],
                  slot='躯干', main='暴击率', subs={'暴击率': 3.2}, complete=True,
                  confidence=.99, all_substats_revealed=False)
    values.update(changes)
    return Equipment(**values)


@pytest.mark.parametrize('game', ['starrail', 'zzz'])
def test_unconfigured_switch_is_set_exclusion_even_before_hidden_substats(game):
    item = drop(game)
    other = KeepRule(name='另一个套装', sets=[equipment_catalog(game)['sets'][1]['value']])
    for rules in ([], [other]):
        assert decide(item, rules, game=game).action == 'review'
        assert decide(item, rules, discard_unconfigured_sets=True, game=game).action == 'discard'


@pytest.mark.parametrize('changes,expected', [
    ({'locked': True}, 'unchanged'), ({'equipped': True}, 'unchanged'),
    ({'complete': False}, 'review'), ({'confidence': .94}, 'review'),
    ({'fingerprint': ''}, 'review'), ({'main': ''}, 'review'),
    ({'slot': ''}, 'review'), ({'set_name': ''}, 'review'),
    ({'set_name': 'OCR错误或未来套装'}, 'review'),
    ({'set_name': equipment_catalog('zzz')['sets'][0]['value']}, 'review'),
])
def test_unconfigured_switch_never_overrides_recognition_or_status_protection(changes, expected):
    assert decide(drop(**changes), [], discard_unconfigured_sets=True).action == expected


def test_global_and_set_rules_still_cover_their_sets_and_protect_hidden_substats():
    item = drop(main='暴击伤害')
    for sets in ([], [item.set_name]):
        rule = KeepRule(name='要速度', sets=sets, required=['速度'])
        assert decide(item, [rule], discard_unconfigured_sets=True).action == 'review'
        assert decide(item, [rule], True, True).action == 'review'
        assert decide(item, [rule], True, True, game='zzz').action == 'discard'
        assert decide(item.model_copy(update={'all_substats_revealed': True}), [rule]).action == 'discard'
        matching = rule.model_copy(update={'required': ['暴击率']})
        assert decide(item, [matching], discard_unconfigured_sets=True).action == 'lock'
        assert decide(item.model_copy(update={'discarded': True}), [matching],
                      discard_unconfigured_sets=True).action == 'review'


def test_rule_with_different_slot_still_covers_the_set():
    item = drop()
    rule = KeepRule(name='只留头部', sets=[item.set_name], slots=['头部'])
    result = decide(item, [rule], discard_unconfigured_sets=True)
    assert result.action == 'review' and '未显示副词条' in result.reason


def test_empty_rules_require_explicit_discard_consent_and_keep_legacy_digest():
    values = dict(game='starrail', tasks=['power'], stage='关卡甲', auto_battle_confirmed=True)
    with pytest.raises(ValidationError):
        NativeConfig(**values)
    assert NativeConfig(**values, discard_unconfigured_sets=True).rules == []
    config = NativeConfig(game='starrail', tasks=['email'])
    legacy = config.model_dump(exclude={'discard_unconfigured_sets','zzz_hold_attack_confirmed','capture_method','zzz_battle_mode','zzz_preset_team','zzz_craft_batteries','zzz_craft_count','zzz_battery_sweep','zzz_sweep_count','sr_quick_farm','skip_unreadable_equipment','equipment_reread_seconds'})
    fingerprint = hashlib.sha256(json.dumps(legacy, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    assert NativeConfig.model_validate(legacy).digest() == fingerprint == config.digest()
    assert config.model_copy(update={'discard_unconfigured_sets': True}).digest() != fingerprint


@pytest.mark.parametrize('game', ['starrail', 'zzz'])
def test_option_roundtrip_preview_and_profile_change_guard(tmp_path, game):
    exe = tmp_path/'Game.exe'
    exe.write_bytes(b'fixture')
    config = NativeConfig(game=game, game_path=str(exe), window_title='Fixture', tasks=['email'])
    with TestClient(create_app(tmp_path/'data', start_worker=False)) as client:
        assert client.get('/api/native/'+game).json()['config']['discard_unconfigured_sets'] is False
        old = client.put('/api/native/'+game, json=config.model_dump()).json()
        config.discard_unconfigured_sets = True
        new = client.put('/api/native/'+game, json=config.model_dump()).json()
        assert old['fingerprint'] != new['fingerprint']
        assert client.get('/api/native/'+game).json()['config']['discard_unconfigured_sets'] is True
        payload = dict(game=game, equipment=drop(game).model_dump(), rules=[], discard_unconfigured_sets=True)
        assert client.post('/api/native/rules/preview', json=payload).json()['action'] == 'discard'
        store = Store(tmp_path/'data')
        store.set_setting('native_'+game, config.model_copy(update={'discard_unconfigured_sets': False}).model_dump())
        with pytest.raises(ValueError, match='发生变化'):
            NativeCatalog(store, game).validate(new)
        assert store.runs() == []


def test_engine_passes_option_to_settlement_and_requires_verified_mark():
    class Port:
        def __init__(self): self.marks = []; self.verified = True
        def assert_settlement(self): pass
        def item_ids(self): return ['drop-1']
        def open_item(self, _): pass
        def read_item(self): return drop('zzz')
        def mark(self, action): self.marks.append(action)
        def verify(self, fingerprint, action): return self.verified
        def close_item(self): pass
        def enumeration_complete(self): return True

    port = Port()
    config = NativeConfig(game='zzz', discard_unconfigured_sets=True)
    engine = Engine(SimpleNamespace(stopping=lambda: False), config, lambda _: None,
                    settlement_factory=lambda _: port)
    engine.filter_settlement()
    assert port.marks == ['discard']
    port.verified = False
    with pytest.raises(Attention, match='标记已经生效'):
        engine.filter_settlement()


def test_sets_added_in_zzz_3_4_are_catalog_sets():
    # 2026-12-02: 星之碑 and 赤翼夜曲 arrived with ZZZ 3.4; outside the catalog they could only be kept for review.
    from game_hub.native.equipment_catalog import equipment_catalog
    names = {entry['value'] for entry in equipment_catalog('zzz')['sets']}
    assert {'星之碑', '赤翼夜曲'} <= names
