import hashlib
import json

import pytest
from pydantic import ValidationError

from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.rules import Equipment, KeepRule, decide
from game_hub.store import Store


def item(slot, main, subs=None):
    return Equipment(fingerprint='fixture', set_name='测试套装', slot=slot, main=main,
                     subs={'速度': 2.6, '暴击伤害': 5.8} if subs is None else subs,
                     complete=True, confidence=.99, all_substats_revealed=True)


@pytest.mark.parametrize('slot,main,expected', [
    ('头部', '生命值', 'lock'), ('手部', '攻击力', 'lock'),
    ('躯干', '暴击率', 'lock'), ('躯干', '暴击伤害', 'lock'),
    ('躯干', '防御力%', 'discard'), ('脚部', '速度', 'review'),
    ('脚部', '攻击力%', 'discard'), ('位面球', '火属性伤害提高', 'lock'),
    ('连结绳', '能量恢复效率', 'lock'),
])
def test_slot_main_limits_only_own_slot_and_keeps_shared_substats(slot, main, expected):
    rule=KeepRule(name='一套共用副词条', sets=['测试套装'], required=['速度'],
                  mains_by_slot={'躯干':['暴击率','暴击伤害'], '脚部':['速度']})
    assert decide(item(slot,main),[rule]).action == expected
    assert decide(item(slot,main,{}),[rule]).action == ('review' if expected == 'review' else 'discard')
    assert decide(item(slot,main).model_copy(update={'confidence':.8}),[rule]).action == 'review'


def test_empty_slot_is_unrestricted_legacy_main_and_or_rules_stay_effective():
    scoped=KeepRule(name='仅限定衣服', required=['速度'], mains_by_slot={'躯干':['暴击率'], '脚部':[]})
    assert decide(item('脚部','防御力%'),[scoped]).action == 'lock'
    assert decide(item('躯干','防御力%'),[scoped]).action == 'discard'
    legacy=scoped.model_copy(update={'mains':['速度']})
    assert decide(item('头部','生命值'),[legacy]).action == 'discard'
    assert decide(item('躯干','防御力%'),[scoped,KeepRule(name='备用',required=['暴击伤害'])]).action == 'lock'
    with pytest.raises(ValidationError):KeepRule(name='空条件',mains_by_slot={'脚部':[]})
    with pytest.raises(ValidationError):KeepRule(name='错误部位',mains_by_slot={'头部':['生命值']})
    with pytest.raises(ValidationError):NativeConfig(game='starrail',rules=[scoped.model_copy(update={'mains_by_slot':{'脚部':['暴击率']}})])
    with pytest.raises(ValidationError):NativeConfig(game='zzz',rules=[scoped])


def test_old_fingerprint_and_saved_conditions_preserved_with_empty_new_option(tmp_path):
    original=NativeConfig(game='starrail', tasks=['email'], rules=[KeepRule(name='旧条件',sets=['测试套装'],mains=['暴击率'],required=['速度'])])
    old_values=original.model_dump()
    old_values.pop('discard_unconfigured_sets')
    old_values.pop('zzz_hold_attack_confirmed')
    old_values.pop('capture_method')
    old_values.pop('zzz_battle_mode')
    old_values.pop('zzz_preset_team')
    for field in ('zzz_craft_batteries','zzz_craft_count','zzz_battery_sweep','zzz_sweep_count','sr_quick_farm','skip_unreadable_equipment','equipment_reread_seconds'):
        old_values.pop(field)
    for rule in old_values['rules']:
        rule.pop('mains_by_slot')
        rule.pop('substats_by_slot')
    expected=hashlib.sha256(json.dumps(old_values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    restored=NativeConfig.model_validate(old_values)
    assert restored.digest()==expected
    empty=restored.model_copy(deep=True);empty.rules[0].mains_by_slot={'脚部':[]}
    assert empty.digest()==expected
    store=Store(tmp_path/'data')
    store.set_setting('native_starrail',old_values)
    assert NativeCatalog(store,'starrail').config().digest()==expected
    assert store.setting('native_starrail')==old_values  # Loading never rewrites.
    scoped=restored.model_copy(deep=True);scoped.rules[0].mains_by_slot={'躯干':['暴击率'],'脚部':['速度']}
    assert scoped.digest()!=expected
    exe=tmp_path/'fixture.exe';exe.write_bytes(b'fixture')
    scoped.game_path=str(exe);scoped.window_title='Fixture'
    profile=NativeCatalog(store,'starrail').save(scoped)
    snapshot=NativeCatalog(store,'starrail').validate(profile)
    assert snapshot['config']['rules'][0]['mains_by_slot']==scoped.rules[0].mains_by_slot


@pytest.mark.parametrize('slot,main,expected', [
    ('1', '生命值', 'lock'), ('2', '攻击力', 'lock'), ('3', '防御力', 'lock'),
    ('4', '暴击率', 'lock'), ('4', '暴击伤害', 'lock'), ('4', '攻击力%', 'discard'),
    ('5', '穿透率', 'lock'), ('5', '攻击力%', 'discard'),
    ('6', '冲击力', 'lock'), ('6', '异常掌控', 'discard'),
])
def test_zzz_disc_mains_apply_per_slot_and_require_shared_substats(slot, main, expected):
    rule = KeepRule(name='整套驱动盘', sets=['测试套装'], required=['暴击伤害'],
                    mains_by_slot={'4':['暴击率','暴击伤害'], '5':['穿透率'], '6':['冲击力']})
    NativeConfig(game='zzz', rules=[rule])
    assert decide(item(slot, main), [rule], game='zzz').action == expected
    assert decide(item(slot, main, {}), [rule], game='zzz').action == 'discard'
    assert decide(item(slot, main).model_copy(update={'confidence':.8}), [rule], game='zzz').action == 'review'


def test_zzz_disc_validation_legacy_and_save_reload(tmp_path):
    rule = KeepRule(name='旧条件', sets=['测试套装'], slots=['6'], mains=['冲击力'])
    original = NativeConfig(game='zzz', tasks=['email'], rules=[rule])
    old = original.model_dump()
    for field in ['discard_unconfigured_sets', 'zzz_hold_attack_confirmed', 'capture_method', 'zzz_battle_mode', 'zzz_preset_team', 'zzz_craft_batteries', 'zzz_craft_count', 'zzz_battery_sweep', 'zzz_sweep_count', 'sr_quick_farm', 'skip_unreadable_equipment', 'equipment_reread_seconds']:
        old.pop(field)
    for field in ['mains_by_slot', 'substats_by_slot']:
        old['rules'][0].pop(field)
    assert NativeConfig.model_validate(old).digest() == hashlib.sha256(
        json.dumps(old, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    scoped = KeepRule(name='新条件', sets=['测试套装'], required=['暴击伤害'], mains_by_slot={'4':['暴击率'],'6':[]})
    assert decide(item('6','攻击力%'), [scoped], game='zzz').action == 'lock'
    assert decide(item('4','攻击力%'), [scoped, rule], game='zzz').action == 'discard'
    assert decide(item('6','攻击力%'), [rule], game='zzz').action == 'discard'
    assert decide(item('6','冲击力'), [rule], game='zzz').action == 'lock'
    assert decide(item('6','攻击力%'), [rule, scoped], game='zzz').action == 'lock'
    for game, mapping in [('zzz', {'4':['冲击力']}), ('zzz', {'躯干':[]}),
                          ('starrail', {'4':[]}), ('zzz', {'5':['暴击率']})]:
        with pytest.raises(ValidationError):
            NativeConfig(game=game, rules=[KeepRule(name='非法条件', sets=['测试套装'], mains_by_slot=mapping)])
    exe = tmp_path/'fixture.exe'; exe.write_bytes(b'fixture')
    config = NativeConfig(game='zzz', tasks=['email'], game_path=str(exe), window_title='Fixture', rules=[scoped])
    store = Store(tmp_path/'data'); catalog = NativeCatalog(store, 'zzz')
    profile = catalog.save(config)
    assert catalog.config() == config
    assert catalog.validate(profile)['config']['rules'][0]['mains_by_slot'] == scoped.mains_by_slot
