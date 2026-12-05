import numpy as np
import pytest

from game_hub.native.relic_reader import refine_detail_words
from game_hub.native.session import Word


def sample():
    image=np.full((1080,1920,3),210,dtype=np.uint8)
    image[410:437,1458:1475]=(0,155,255)
    words=[Word('速度',(792,403,102,41),.999),Word('1',(1466,418,6,12),.178)]
    return words,image


def test_rejected_partial_digit_is_recovered_only_by_two_full_field_reads():
    words,image=sample();seen=[]
    def read(rect):
        seen.append(rect)
        assert rect[0]<=1458 and rect[2]>=1475 and rect[1]<=410 and rect[3]>=437
        return [Word('4',(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),.99)]
    result,trace=refine_detail_words(words,image,read)
    assert len(seen)==2 and seen[0]!=seen[1]
    assert result[-1].text=='4' and result[-1].score>=.95
    assert trace[-1]['original']['text']=='1' and trace[-1]['corroborated_unusable_number']


@pytest.mark.parametrize('values',[[('4',.99),('1',.99)],[('4',.99),('4',.94)],[('4',.99),('',.99)]])
def test_disagreement_low_confidence_or_missing_field_keeps_original(values):
    words,image=sample();values=iter(values)
    def read(rect):
        text,score=next(values)
        return [Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
    result,_=refine_detail_words(words,image,read)
    assert result[-1] is words[-1]


def test_entire_field_includes_leading_digits_and_requires_unique_reliable_label():
    words,image=sample();image[410:437,1402:1410]=0
    def read(rect):
        assert rect[0]<1402 and rect[2]>=1475
        return [Word('14',(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),.99)]
    result,_=refine_detail_words(words,image,read)
    assert result[-1].text=='14'
    for labels in [[Word('速度',words[0].box,.94)], [words[0],words[0]]]:
        # The weak label itself may be re-read (two crops left of the value column); its value never is.
        result,_=refine_detail_words([*labels,words[-1]],image,
                                     lambda rect:[] if rect[2]<=1180 else pytest.fail('ambiguous label'))
        assert result[-1] is words[-1]


def test_value_touching_column_boundary_is_not_a_complete_token():
    words,image=sample();image[410:437,1300:1310]=0
    result,_=refine_detail_words(words,image,lambda _:pytest.fail('clipped token'))
    assert result[-1] is words[-1]


def test_entirely_missing_value_requires_two_high_confidence_full_token_reads():
    words,image=sample();seen=[]
    def read(rect):
        seen.append(rect)
        return [Word('4',(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),.99)]
    result,trace=refine_detail_words(words[:1],image,read)
    assert len(seen)==2 and result[-1].text=='4'
    assert trace[-1]['missing_value_for']['text']=='速度'
    results=iter([('4',.99),('1',.99)])
    def disagree(rect):
        text,score=next(results)
        return [Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
    result,_=refine_detail_words(words[:1],image,disagree)
    assert result==words[:1]


def test_readonly_item_retry_does_not_navigate_or_accept_incomplete_identity():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.reward_screen import RewardScreen
    screen=object.__new__(RewardScreen)
    screen.s=SimpleNamespace(sleep=Mock())
    weak=SimpleNamespace(complete=False,confidence=.99)
    reliable=SimpleNamespace(complete=True,confidence=.99)
    screen._read_item_once=Mock(side_effect=[weak,reliable])
    assert screen.read_item() is reliable
    assert screen._read_item_once.call_count==2
    screen._read_item_once=Mock(return_value=weak)
    assert screen.read_item() is weak
    assert screen._read_item_once.call_count==3


def test_claim_navigation_can_leave_verified_settlement_without_starting_battle():
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    phase=['settlement'];clicked=[]
    exit_word=Word('退出关卡',(500,950,100,30),.99)
    def click(word):
        clicked.append(word.text);phase[0]='world'
    ui=UI(SimpleNamespace(click=click),'starrail',lambda _:None)
    ui.read=lambda:None
    ui.world=lambda:phase[0]=='world'
    ui.reward_popup=lambda:False;ui.team=lambda:False
    ui.targets=lambda *_args:[]
    ui.text=lambda pattern,*_:exit_word if pattern=='退出关卡' else (
        Word('confirmed',(0,0,10,10),.99) if pattern in ('挑战成功|挑战完成','再来一次|再次挑战') else None)
    ui.wait=lambda predicate,*_args:predicate()
    ui.back_world()
    assert clicked==['退出关卡']


def test_unconfirmed_settlement_never_guesses_exit():
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    from game_hub.native.session import Attention
    ui=UI(SimpleNamespace(click=lambda _:pytest.fail('unknown click'),sleep=lambda _:None),'starrail',lambda _:None)
    ui.read=lambda:None;ui.world=lambda:False;ui.reward_popup=lambda:False;ui.team=lambda:False
    ui.targets=lambda *_args:[]
    ui.text=lambda pattern,*_:Word('uncertain',(500,950,100,30),.94) if pattern=='退出关卡' else None
    with pytest.raises(Attention):ui.back_world()


def test_leftover_settlement_detail_is_closed_then_settlement_exited_without_battle():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.ui import UI
    detail = [Word('异端的饥饿短靴', (792, 336, 224, 36), .99)]
    settlement = [Word('挑战成功', (850, 200, 200, 40), .99), Word('退出关卡', (600, 950, 120, 30), .99),
                  Word('再来一次', (1200, 950, 120, 30), .99)]
    world = [Word('导航', (100, 50, 60, 30), .99), Word('任务', (200, 50, 60, 30), .99)]
    frames = iter([detail, settlement, settlement, world, world])
    clicks = []
    s = SimpleNamespace(read=lambda: next(frames), click=lambda w: clicks.append(w.text), key=Mock(),
                        sleep=Mock(), evidence=Mock(), white_symbol=Mock(return_value=[]))
    ui = UI(s, 'starrail', lambda _: None)
    ui.back_world()
    assert clicks == ['关闭结算物品详情', '退出关卡']
    s.key.assert_not_called()


def test_startup_accepts_leftover_settlement_detail_as_operable():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.ui import UI
    detail = [Word('异端的饥饿短靴', (792, 336, 224, 36), .99)]
    s = SimpleNamespace(read=lambda: detail, click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(),
                        white_symbol=Mock(return_value=[]))
    UI(s, 'starrail', lambda _: None).ready()
    s.click.assert_not_called()
    assert not UI(SimpleNamespace(), 'starrail', None).sr_reward_detail()
