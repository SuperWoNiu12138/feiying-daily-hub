import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from unittest.mock import Mock

from game_hub.native.session import Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import dismiss_login_bonus, dismiss_training_update, login_bonus_page


def page(title='全新放送',description='累计登录7天即可获赠【加密母带】10！',remaining='剩余38天'):
    return [Word(title,(1478,150,364,90),.99),
            Word(description,(1342,250,484,33),.99),
            Word(remaining,(1664,329,168,40),.99),
            *[Word('REWARD',(x,478,84,22),.99) for x in (658,886,1114)],
            Word('领取×01',(924,776,118,34),.99)]


@pytest.mark.parametrize('words',[page(),page('「嗯呢」从天降','累计登录7天即可获得[邦布券]*10!','剩余18天')])
def test_known_login_announcement_closes_without_claim_or_spend(words):
    words=[words]
    s=SimpleNamespace(key=Mock(),click=Mock(),evidence=Mock(),read=lambda:words[0],sleep=Mock())
    s.key.side_effect=lambda _:words.__setitem__(0,[])
    ui=UI(s,'zzz',Mock());ui.read()
    assert dismiss_login_bonus(ui)
    s.key.assert_called_once_with(0x1B);s.click.assert_not_called()


def test_missing_page_identity_never_closes_or_clicks_unrelated_dialog():
    s=SimpleNamespace(key=Mock(),click=Mock(),evidence=Mock())
    ui=UI(s,'zzz',Mock());ui.words=[w for w in page() if not w.text.startswith('剩余')]
    assert not dismiss_login_bonus(ui)
    ui.words=[w if not w.text.startswith('累计') else Word(w.text,w.box,.90) for w in page()]
    assert not dismiss_login_bonus(ui)                 # unsure description and no way to re-read it
    ui.words=[w for w in page() if w.text!='REWARD'][:3]+[Word('REWARD',(658,478,84,22),.99)]
    assert not dismiss_login_bonus(ui)
    s.key.assert_not_called();s.click.assert_not_called()


def training_notice():
    return [Word('菲欧妮的特训方案有以下更新：',(758,456,390,34),.99),
            Word('代理人方案：初试身手',(846,504,228,34),.99),
            Word('技能方案：初试身手',(844,538,210,27),.99),
            Word('驱动盘方案：',(846,567,138,28),.99),
            Word('系统推荐',(974,567,100,28),.99),
            Word('确认',(952,663,54,31),.99)]


def test_training_notice_is_closed_during_navigation_wait_without_plan_edits():
    words=[training_notice()]
    s=SimpleNamespace(key=Mock(),click=Mock(),evidence=Mock(),sleep=Mock(),read=lambda:words[0])
    s.click.side_effect=lambda _:words.__setitem__(0,[Word('区域巡防',(180,300,130,30),.99)])
    ui=UI(s,'zzz',Mock())
    assert ui.wait(lambda:ui.targets('区域巡防'),'分类')
    s.click.assert_called_once_with(training_notice()[-1]);s.key.assert_not_called()


def test_partial_or_low_confidence_training_notice_does_not_acknowledge():
    s=SimpleNamespace(key=Mock(),click=Mock(),evidence=Mock())
    ui=UI(s,'zzz',Mock())
    for missing in range(6):
        ui.words=[w for index,w in enumerate(training_notice()) if index!=missing]
        assert not dismiss_training_update(ui)
    ui.words=[Word(w.text,w.box,.94) for w in training_notice()]
    assert not dismiss_training_update(ui)
    s.click.assert_not_called();s.key.assert_not_called()


def test_live_enne_login_event_frame_is_recognized():
    # This PC, 2026-11-12: the run waited on 「嗯呢」从天降 until it paused (v1.0.84 knew only 全新放送).
    words=[Word(w['text'],tuple(w['box']),w['score']) for w in json.loads(
        (Path(__file__).parent/'fixtures'/'zzz-login-event-enne-20261112.json').read_text(encoding='utf-8'))]
    ui=UI(SimpleNamespace(),'zzz',Mock());ui.words=words
    assert login_bonus_page(ui)
