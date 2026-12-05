"""Regressions from the first live v0.12.92 run (2026-10-26): real word boxes from that run's evidence."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native.batch import WindowsBatchPort, confirmed_count, count_label_rects
from game_hub.native.config import NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

COUNT=Word('挑战次数 1',(1488,847,114,28),.93)


def count_image(gap=True):
    image=np.full((1080,1920,3),40,np.uint8)
    x,y,_,_=COUNT.box
    image[y+4:y+24,x+2:x+90]=200   # gray label
    image[y+4:y+24,(x+104 if gap else x+92):x+110]=255   # white digit
    return image


def count_session(label='挑战次数',digit='1',score=.99,gap=True):
    def read(rect):
        if rect[2]<=COUNT.box[0]+100:
            return [Word(label,(rect[0],rect[1],rect[2]-rect[0],20),score)]
        return [Word(digit,(rect[0],rect[1],rect[2]-rect[0],20),score)]
    return SimpleNamespace(image=count_image(gap),ocr_region=read)


def test_low_scored_count_label_is_confirmed_by_separate_label_and_digit_reads():
    label,digits=count_label_rects(count_image(),COUNT.box)
    assert label[2]<=COUNT.box[0]+100<=digits[0]+10
    assert confirmed_count(count_session(),COUNT)==1


def test_count_re_read_never_changes_or_guesses_the_number():
    assert confirmed_count(count_session(digit='3'),COUNT) is None
    assert confirmed_count(count_session(label='挑战次'),COUNT) is None
    assert confirmed_count(count_session(score=.9),COUNT) is None
    assert confirmed_count(count_session(gap=False),COUNT) is None
    assert confirmed_count(SimpleNamespace(image=count_image()),COUNT) is None


def gift_prompt_words():
    return [Word('城募赠礼已解锁，',(742,510,240,28),.999),Word('是否立即前往？',(968,510,196,28),.998),
            Word('取消',(794,607,64,38),1.0),Word('确认',(1098,607,62,38),1.0)]


def test_battle_pass_gift_prompt_is_recognized_only_with_all_anchors():
    ui=UI(SimpleNamespace(),'zzz',Mock());ui.words=gift_prompt_words()
    daily=ZZZDailies(ui,SimpleNamespace())
    assert daily.bp_gift_prompt().text=='取消'
    for missing in range(4):
        ui.words=[w for i,w in enumerate(gift_prompt_words()) if i!=missing]
        assert daily.bp_gift_prompt() is None


def test_level_reward_confirm_followed_by_gift_prompt_only_declines():
    clicks=[]
    session=SimpleNamespace(click=lambda w:clicks.append(w.text),evidence=Mock(),sleep=lambda _:None,
                            read=lambda:ui.read())
    ui=UI(session,'zzz',Mock())
    daily=ZZZDailies(ui,SimpleNamespace())
    after={0:'enabled',1:'reward',2:'gift',3:'tab'}
    current=['enabled']
    def read():
        current[0]=after[len(clicks)]
        ui.words=gift_prompt_words() if current[0]=='gift' else []
        return ui.words
    ui.read=read
    daily.bp_open_tab=Mock()
    daily.bp_claim_state=lambda tab:((True,Word('全部领取',(1300,1000,120,40),.99)) if current[0]=='enabled'
                                     else (False,None))
    daily.bp_reward=lambda:current[0]=='reward'
    daily.bp_active_tab=lambda:'等级回馈' if current[0]=='tab' else None
    daily.bp_loaded=lambda tab:current[0]=='tab'
    ui.click=lambda pattern,rect=None,**k:clicks.append(pattern)
    assert daily.bp_claim('等级回馈')=='等级回馈已领取（1次全部领取）'
    assert clicks==['全部领取','确认|确定','取消']


def challenge_words():
    return [Word('侵蚀隧洞',(104,51,102,32)),Word('密伶之径',(300,140,140,40)),Word('挑战',(1616,966,56,32))]


def test_closing_a_challenge_entered_from_the_guide_returns_through_the_guide(monkeypatch):
    guide=[Word('星际和平指南',(102,39,116,22),1.0),Word('生存索引',(100,61,100,28),1.0)]
    world=[Word('导航',(100,50,100,40))]
    state=[challenge_words()];presses=[]
    def key(code):
        presses.append(code)
        state[0]=guide if state[0] is not guide else world
    session=SimpleNamespace(read=lambda:state[0],click=Mock(),sleep=lambda _:None,
                            white_symbol=lambda *a,**k:[],key=key,evidence=Mock())
    ui=UI(session,'starrail',lambda _:None)
    monkeypatch.setattr(ui,'world',lambda:state[0] is world)
    monkeypatch.setattr(ui,'sr_challenge_page',lambda:state[0] is not guide and state[0] is not world)
    ui.back_world()
    assert presses==[0x1B,0x1B]


def test_ready_declines_a_leftover_gift_prompt_and_accepts_the_pass_page(monkeypatch):
    clicks=[]
    page=[Word('等级回馈',(1220,30,110,40),.99),Word('成长任务',(1470,30,110,40),.99),
          Word('城募赠礼',(1700,30,110,40),.99),Word('选择奖励',(220,30,110,40),.99),Word('兑换商店',(440,30,110,40),.99)]
    state=[gift_prompt_words()]
    def click(word):
        clicks.append(word.text);state[0]=page
    session=SimpleNamespace(read=lambda:state[0],click=click,sleep=lambda _:None,evidence=Mock(),key=Mock())
    ui=UI(session,'zzz',Mock())
    monkeypatch.setattr(ui,'world',lambda:False)
    ui.ready()
    assert clicks==['取消']
    session.key.assert_not_called()


def label_only_image(digit=True, button=True):
    image=np.full((1080,1920,3),40,np.uint8)
    image[855:869,1490:1578]=200            # gray '挑战次数' at (1490,851,88,22)
    if digit:
        image[858:872,1586:1596]=255        # white digit to the right
    if button:
        image[878:900,1580:1600]=255        # white centre of the start button below
    return image


def test_count_after_reliable_label_needs_two_agreeing_padded_reads():
    from game_hub.native.batch import count_after_label
    label=Word('挑战次数',(1490,851,88,22),.99998)
    reads=[]
    def read(rect):
        reads.append(rect);return [Word('4',(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),.9999)]
    assert count_after_label(SimpleNamespace(image=label_only_image(),ocr_region=read),label)==4
    assert len(reads)==2 and reads[0][1]>=847 and reads[1][3]<=880
    answers=iter([[Word('4',(0,0,1,1),.99)],[Word('1',(0,0,1,1),.99)]])
    assert count_after_label(SimpleNamespace(image=label_only_image(),ocr_region=lambda r:next(answers)),label) is None
    assert count_after_label(SimpleNamespace(image=label_only_image(),ocr_region=lambda r:[Word('4',(0,0,1,1),.9)]),label) is None
    assert count_after_label(SimpleNamespace(image=label_only_image(digit=False),ocr_region=read),label) is None


def test_tinted_disabled_mail_claim_is_disabled_but_gold_stays_enabled():
    from game_hub.native.starrail import StarRail
    image=np.zeros((1080,1920,3),np.uint8)
    image[968:996,406:498]=(120,140,160)    # translucent gray picking up a warm tint (max saturation 40)
    rail=StarRail(SimpleNamespace(s=SimpleNamespace(image=image)))
    button=Word('全部领取',(406,968,92,28),1.0)
    assert rail.button_enabled(button) is False
    image[968:996,406:498]=(40,170,230)     # active gold
    assert rail.button_enabled(button) is True
    image[968:996,406:498]=(60,120,200)     # strongly tinted, not gold: still unknown, never assumed
    with pytest.raises(Attention):
        rail.button_enabled(button)


def network_words(message='网络连接异常，请检查网络后重试'):
    return [Word(message,(700,470,520,32),.98),Word('重试',(930,610,64,36),.99)]


def test_network_error_dialog_presses_only_retry_and_needs_both_anchors():
    from game_hub.native.zzz_daily import retry_network_error
    clicks=[]
    session=SimpleNamespace(click=lambda w:clicks.append(w.text),evidence=Mock(),sleep=Mock())
    ui=UI(session,'zzz',Mock())
    ui.words=network_words()
    assert retry_network_error(ui) and clicks==['重试'] and session._network_retries==1
    for words in (network_words()[:1], network_words()[1:], network_words('奖励已领取'),
                  network_words()+[Word('重试',(1000,640,64,36),.99)]):
        ui.words=words
        assert not retry_network_error(ui)
    assert clicks==['重试']


def test_network_retry_is_bounded_per_run():
    from game_hub.native.zzz_daily import retry_network_error, NETWORK_RETRY_LIMIT
    session=SimpleNamespace(click=Mock(),evidence=Mock(),sleep=Mock(),_network_retries=NETWORK_RETRY_LIMIT)
    ui=UI(session,'zzz',Mock());ui.words=network_words()
    with pytest.raises(Attention,match='网络持续异常'):
        retry_network_error(ui)
    session.click.assert_not_called()


def test_wait_presses_retry_then_reaches_the_awaited_screen():
    states=[network_words(),[Word('功能导览',(1700,50,120,40),.99)]]
    def click(word): states.pop(0)
    session=SimpleNamespace(read=lambda:states[0],click=click,evidence=Mock(),sleep=lambda _:None)
    ui=UI(session,'zzz',Mock())
    assert ui.wait(lambda:any(w.text=='功能导览' for w in ui.words),'街区')
    assert session._network_retries==1
