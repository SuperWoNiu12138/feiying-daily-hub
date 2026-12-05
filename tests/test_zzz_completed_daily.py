from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention,Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies


def operation(words):
    session=SimpleNamespace(read=lambda:words,click=Mock(),key=Mock(),sleep=Mock(),
                            evidence=Mock(),template=Mock(return_value=[]))
    ui=UI(session,'zzz',Mock());ui.words=words
    return ZZZDailies(ui,SimpleNamespace()),session


def running_words():
    return [Word('经营状况',(1360,33,110,34),.99831),
            Word('留言信息',(822,406,90,28),.997848),
            Word('正在营业',(1614,956,112,34),.997096)]


@pytest.mark.parametrize('missing',[None,0,1,2])
def test_running_shop_requires_independent_page_and_state_anchors(missing):
    op,s=operation([word for i,word in enumerate(running_words()) if i!=missing])
    assert op.shop_running()==(missing is None)
    s.click.assert_not_called()


def test_running_shop_returns_without_changing_staff_tapes_or_opening_again():
    op,s=operation(running_words());op.u.back_world=Mock();op.u.wait=Mock()
    assert '正在营业' in op.shop()
    op.u.back_world.assert_called_once()
    s.evidence.assert_called_with('zzz-shop-already-running')
    s.click.assert_not_called();s.key.assert_not_called()


def test_dialogue_waits_for_body_then_uses_only_management_option():
    speaker=Word('阿玖',(938,804,42,23),.999479)
    body=Word('嗯呢！今天也请多多关照。',(500,895,700,30),.99)
    choice=Word('查看经营状况',(1500,610,180,30),.99)
    state=[[speaker]]
    op,s=operation(state[0]);s.read=lambda:state[0]
    def wait(predicate,*args,**kwargs):
        if state[0]==[speaker]:state[0]=[speaker,body]
        op.u.read()
        assert predicate()
    def click(word):
        state[0]=[speaker,choice] if word==body else running_words()
    op.u.wait=wait;s.click.side_effect=click
    op.manage_shop=Mock(return_value='running verified')
    assert op.open_shop()=='running verified'
    assert [call.args[0] for call in s.click.call_args_list]==[body,choice]


def shortcuts():
    return [Word('录像店营业点',(1050,1028,124,32),.99),
            Word('片刻闲',(784,1030,62,28),.99),Word('六分街',(1800,871,86,30),.99)]


def teleport_dialog():
    return [Word('是否传送至该地点？',(828,504,252,39),.968576),
            Word('取消',(800,611,56,32),.999421),Word('确认',(1102,611,56,32),.999803)]


def test_preexisting_teleport_is_cancelled_not_confirmed_without_origin():
    op,s=operation(teleport_dialog())
    s.click.side_effect=lambda _:setattr(s,'read',lambda:shortcuts())
    op.prepare()
    assert [call.args[0].text for call in s.click.call_args_list]==['取消']
    s.key.assert_not_called()


@pytest.mark.parametrize('missing',[None,0,1,2])
def test_shop_teleport_requires_exact_three_high_confidence_anchors(missing):
    op,s=operation([w for i,w in enumerate(teleport_dialog()) if i!=missing])
    assert op.shop_teleport_dialog()==(missing is None)
    s.click.assert_not_called()


def daily_words():
    return [Word('今日最大活跃度',(428,264,190,33),.99),Word('400',(470,301,104,36),.99)]+[
        Word(value,(x,319,52,24),.99) for value,x in zip(('100','200','300','400'),(728,998,1270,1540))]


@pytest.mark.parametrize('missing',[None,0,1,2,3])
def test_all_four_claimed_reward_icons_are_required(missing):
    op,s=operation(daily_words());index=[0]
    def template(*args,**kwargs):
        current=index[0];index[0]+=1
        return [] if current==missing else [Word('claimed',(730+current*270,278,37,34),.99)]
    s.template.side_effect=template
    assert op.daily_claimed()==(missing is None)
    s.click.assert_not_called()


def test_full_activity_with_all_claimed_icons_does_not_open_reward_preview():
    op,s=operation(daily_words());op.guide=Mock();op.u.wait=Mock()
    s.template.return_value=[Word('claimed',(732,278,37,34),.99)]
    assert '已领取' in op.daily()
    assert s.template.call_count==4
    s.click.assert_not_called();s.key.assert_not_called()


def test_battle_pass_missing_menu_entry_is_explicit_not_completed():
    op,s=operation([Word('仓库',(1162,1028,38,24),.99),Word('绳网',(1048,1032,34,16),.99)])
    op.menu=Mock()
    with pytest.raises(Attention,match='未提供唯一丽都城募入口'):op.battle_pass()
    s.click.assert_not_called()


def test_local_claimed_icon_is_not_matched_by_plain_green_activity_bar():
    import cv2
    import numpy as np
    from game_hub.native.session import ASSETS
    template=cv2.imread(str(ASSETS/'image/zzz_daily_reward_claimed.png'))
    assert template is not None and template.shape[:2]==(34,37)
    plain=np.zeros((75,80,3),dtype=np.uint8);plain[:]=(0,230,50)
    assert cv2.minMaxLoc(cv2.matchTemplate(plain,template,cv2.TM_CCOEFF_NORMED))[1]<.96
