import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from game_hub.app import create_app
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.rules import Equipment, KeepRule, decide
from game_hub.store import Store


def equipment(slot='躯干', main='暴击率', subs=None, **changes):
    values = dict(fingerprint='isolated', set_name='测试套装', slot=slot, main=main,
                  subs={'暴击伤害': 5.8, '速度': 2.6} if subs is None else subs,
                  complete=True, confidence=.99, all_substats_revealed=True)
    return Equipment(**(values | changes))


def test_slot_substats_replace_shared_conditions_and_unset_slots_inherit():
    rule = KeepRule(name='分部位', sets=['测试套装'], required=['暴击率'],
                    any_of=['攻击力%', '击破特攻'], minimum_matches=2,
                    minimum_values={'攻击力%': 3},
                    substats_by_slot={'躯干': {'required': ['暴击伤害'], 'minimum_values': {'速度': 2}}})
    assert decide(equipment(), [rule]).action == 'lock'
    assert decide(equipment(subs={'速度': 2.6}), [rule]).action == 'discard'
    assert decide(equipment(subs={'暴击伤害': 5.8, '速度': 1}), [rule]).action == 'discard'
    assert decide(equipment('头部', '生命值', {'暴击率': 3, '攻击力%': 4, '击破特攻': 5}), [rule]).action == 'lock'
    assert decide(equipment('头部', '生命值'), [rule]).action == 'discard'


def test_empty_override_is_explicitly_unrestricted_not_inherited():
    rule = KeepRule(name='独立留空', required=['暴击率'], substats_by_slot={'躯干': {}})
    assert decide(equipment(subs={}), [rule]).action == 'lock'
    assert decide(equipment('头部', '生命值', {}), [rule]).action == 'discard'
    assert decide(equipment(locked=True), [rule]).action == 'unchanged'
    assert decide(equipment(confidence=.8), [rule]).action == 'review'


def test_main_never_counts_as_a_candidate_and_candidate_count_is_not_reduced():
    rule = KeepRule(name='三选二', any_of=['暴击率', '暴击伤害', '速度'], minimum_matches=2)
    assert decide(equipment(), [rule]).action == 'lock'
    assert decide(equipment(subs={'暴击伤害': 5.8}), [rule]).action == 'discard'
    assert decide(equipment(subs={'暴击率': 3, '速度': 2.6}), [rule]).action == 'discard'


@pytest.mark.parametrize('conditions', [
    {'required': ['暴击率']},
    {'minimum_values': {'暴击率': 0}},
    {'any_of': ['暴击率', '暴击伤害'], 'minimum_matches': 2},
    {'required': ['攻击力%', '防御力%', '生命值%', '效果命中'],
     'any_of': ['速度'], 'minimum_matches': 1},
])
def test_impossible_main_substat_conditions_protect_even_if_partial_discard_enabled(conditions):
    rule = KeepRule(name='冲突规则', sets=['测试套装'], **conditions)
    result = decide(equipment(), [rule], True)
    assert result.action == 'review'
    assert '冲突' in result.reason and '冲突规则' in result.reason
    assert decide(equipment(), [rule, KeepRule(name='可满足', required=['速度'])]).action == 'lock'
    scoped = rule.model_copy(update={'slots': ['脚部']})
    assert decide(equipment(), [scoped]).action == 'discard'


def test_flat_and_percent_stats_do_not_conflict_and_main_scope_still_applies():
    rule = KeepRule(name='头部', required=['生命值%'], substats_by_slot={'头部': {'required': ['生命值%']}},
                    mains_by_slot={'躯干': ['暴击伤害']})
    assert decide(equipment('头部', '生命值', {'生命值%': 4}), [rule]).action == 'lock'
    assert decide(equipment(), [rule]).action == 'discard'


@pytest.mark.parametrize('override', [
    {'头部': {'required': ['随机']}},
    {'脚部': {'any_of': ['速度'], 'minimum_matches': 2}},
    {'脚部': {'any_of': ['速度']}},
    {'脚部': {'minimum_values': {'速度': float('nan')}}},
    {'头部': {'unexpected': True}},
    {'未知部位': {}},
])
def test_invalid_overrides_rejected(override):
    with pytest.raises(ValidationError):
        KeepRule(name='错误条件', substats_by_slot=override)


def test_starrail_slot_override_rejected_in_zzz():
    with pytest.raises(ValidationError):
        NativeConfig(game='zzz', rules=[KeepRule(name='不支持', substats_by_slot={'头部': {}})])


def test_old_fingerprint_empty_override_and_rest_snapshot_roundtrip(tmp_path):
    old = NativeConfig(game='starrail', tasks=['email'], rules=[KeepRule(name='原规则', required=['速度'])]).model_dump()
    old.pop('discard_unconfigured_sets')
    old.pop('zzz_hold_attack_confirmed')
    old.pop('capture_method')
    old.pop('zzz_battle_mode')
    old.pop('zzz_preset_team')
    for field in ('zzz_craft_batteries','zzz_craft_count','zzz_battery_sweep','zzz_sweep_count','sr_quick_farm','skip_unreadable_equipment','equipment_reread_seconds'):
        old.pop(field)
    for rule in old['rules']:
        rule.pop('mains_by_slot')
        rule.pop('substats_by_slot')
    expected = hashlib.sha256(json.dumps(old, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    config = NativeConfig.model_validate(old)
    assert config.digest() == expected
    store = Store(tmp_path / 'data')
    store.set_setting('native_starrail', old)
    assert NativeCatalog(store, 'starrail').config().digest() == expected
    assert store.setting('native_starrail') == old
    changed = config.model_copy(deep=True)
    values = changed.model_dump()
    values['rules'][0]['substats_by_slot'] = {'头部': {}}
    changed = NativeConfig.model_validate(values)
    assert changed.digest() != expected
    exe = tmp_path / 'fixture.exe'
    exe.write_bytes(b'isolated')
    changed.game_path = str(exe)
    changed.window_title = 'Fixture'
    with TestClient(create_app(store.directory, start_worker=False)) as client:
        saved = client.put('/api/native/starrail', json=changed.model_dump())
        assert saved.status_code == 200, saved.text
        loaded = client.get('/api/native/starrail').json()['config']
        assert loaded['rules'][0]['substats_by_slot']['头部']['required'] == []
        profile = saved.json()
        snapshot = NativeCatalog(store, 'starrail').validate(profile)
        assert snapshot['config'] == loaded
