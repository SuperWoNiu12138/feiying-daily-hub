import pytest
from pydantic import ValidationError

from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.rules import Equipment, KeepRule, decide
from game_hub.store import Store


def disc(slot, main, subs):
    return Equipment(fingerprint='fixture', set_name='fixture', slot=slot, main=main,
                     subs=subs, confidence=.99, complete=True, all_substats_revealed=True)


def test_each_disc_override_replaces_defaults_and_empty_is_unrestricted():
    rule=KeepRule(name='整套', sets=['fixture'], required=['异常精通'],
        mains_by_slot={'4':['暴击率'],'5':['穿透率'],'6':['冲击力']},
        substats_by_slot={'4':{'required':['攻击力%']},
                         '5':{'any_of':['暴击率','暴击伤害'], 'minimum_matches':2,
                              'minimum_values':{'暴击率':3}}, '6':{}})
    NativeConfig(game='zzz', rules=[rule])
    cases=[('1','生命值',{'异常精通':9},'lock'), ('2','攻击力',{},'discard'),
           ('3','防御力',{'异常精通':9},'lock'),
           ('4','暴击率',{'攻击力%':3},'lock'), ('4','暴击率',{'异常精通':9},'discard'),
           ('4','攻击力%',{'攻击力%':3},'discard'),
           ('5','穿透率',{'暴击率':3,'暴击伤害':5},'lock'),
           ('5','穿透率',{'暴击率':2,'暴击伤害':5},'discard'),
           ('5','穿透率',{'暴击率':3},'discard'),
           ('6','冲击力',{},'lock'), ('6','攻击力%',{},'discard')]
    for slot,main,subs,expected in cases:
        item=disc(slot,main,subs)
        assert decide(item,[rule],game='zzz').action==expected
        assert decide(item.model_copy(update={'confidence':.8}),[rule],game='zzz').action=='review'
    fallback=KeepRule(name='另一规则',sets=['fixture'],required=['异常精通'])
    assert decide(disc('4','暴击率',{'异常精通':9}),[rule,fallback],game='zzz').action=='lock'
    rule.substats_by_slot.pop('6')
    assert decide(disc('6','冲击力',{}),[rule],game='zzz').action=='discard'


def test_fixed_discs_also_support_override_and_cross_game_slots_rejected(tmp_path):
    rule=KeepRule(name='固定盘', sets=['fixture'], required=['异常精通'],
                  substats_by_slot={'1':{'required':['暴击率']},'2':{},'3':{'required':['攻击力%']}})
    for game,key in [('zzz','头部'),('starrail','4')]:
        with pytest.raises(ValidationError):
            NativeConfig(game=game,rules=[KeepRule(name='错误游戏',substats_by_slot={key:{}})])
    assert decide(disc('1','生命值',{'暴击率':3}),[rule],game='zzz').action=='lock'
    assert decide(disc('2','攻击力',{}),[rule],game='zzz').action=='lock'
    assert decide(disc('3','防御力',{'异常精通':9}),[rule],game='zzz').action=='discard'
    exe=tmp_path/'fixture.exe';exe.write_bytes(b'fixture')
    config=NativeConfig(game='zzz',tasks=['email'],game_path=str(exe),window_title='Fixture',rules=[rule])
    store=Store(tmp_path/'data');catalog=NativeCatalog(store,'zzz')
    profile=catalog.save(config)
    assert catalog.config()==config
    assert catalog.validate(profile)['config']['rules'][0]['substats_by_slot']==rule.model_dump()['substats_by_slot']
