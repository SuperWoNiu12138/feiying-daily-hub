import numpy as np
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Cancelled, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies


def operation(words=()):
    session = SimpleNamespace(read=lambda:list(words), click=Mock(), key=Mock(), sleep=Mock(),
                              evidence=Mock(), template=Mock(return_value=[]))
    ui = UI(session, 'zzz', Mock())
    ui.words = list(words)
    return ZZZDailies(ui, SimpleNamespace()), session


def reward():
    return [Word('获得奖励', (800, 360, 140, 30)), Word('确认', (920, 730, 80, 30))]


def test_free_box_direct_reward_is_handled_without_repeating_claim():
    op, s = operation()
    op.snack_page = Mock(return_value=True)
    op.u.wait = lambda predicate, *a, **k: setattr(op.u, 'words', reward()) or predicate()
    op.finish_snack_reward = Mock(return_value='reward handled')
    assert op.claim_snack() == 'reward handled'
    assert s.click.call_count == 1
    op.finish_snack_reward.assert_called_once()


def test_free_box_partial_reward_does_not_report_success():
    op, s = operation()
    op.snack_page = Mock(return_value=True)
    op.u.wait = lambda *a, **k: setattr(op.u, 'words', reward()[:1])
    op.finish_snack_reward = Mock()
    with pytest.raises(Attention):
        op.claim_snack()
    op.finish_snack_reward.assert_not_called()


@pytest.mark.parametrize('task', ['snack_card', 'daily'])
@pytest.mark.parametrize('error', [Attention('return failed'), Cancelled()])
def test_confirmed_rewards_survive_navigation_failure_but_not_cancellation(task, error):
    op, s = operation()
    op.snack_card = Mock(return_value=True)
    op.daily_reward = Mock(return_value=True)
    op.u.click = Mock(side_effect=error)
    op.close_reward = Mock(side_effect=error)
    op.guide = Mock(side_effect=AssertionError('must not reenter guide'))
    if isinstance(error, Cancelled):
        with pytest.raises(Cancelled):
            getattr(op, 'finish_'+task)()
    else:
        result = getattr(op, 'finish_'+task)()
        assert '已确认' in result and 'return failed' in result
    op.guide.assert_not_called()


def test_mail_reward_confirmation_survives_cleanup_failure():
    words = [Word('邮件',(120,40,80,30)),Word('全部领取',(100,1000,120,30)),
             Word('删除已读',(400,1000,120,30))]
    op, s = operation(words)
    def wait(predicate, label, **kwargs):
        if label == '邮件附件奖励':
            op.u.words = reward()
        assert predicate()
    op.u.wait = wait
    op.email_claim_enabled = Mock(return_value=True)
    op.close_reward = Mock(side_effect=Attention('return failed'))
    result = op.email()
    assert '已确认邮件附件奖励' in result and 'return failed' in result
    assert [call.args[0].text for call in s.click.call_args_list] == ['全部领取']


def test_coffee_waits_for_dialogue_body_without_clicking_blank_transition():
    op, s = operation()
    op.c = SimpleNamespace(coffee='汀曼特调', allow_coffee_purchase=True)
    speaker = Word('汀曼大师', (910,800,98,33))
    body = Word('今天喝点什么？', (600,900,300,30))
    choice = Word('来杯汀曼特调！', (1450,600,220,30))
    menu = [speaker, Word('不喝了',(1450,730,100,30)), choice]
    frames = iter([[speaker], [], [speaker, body], menu])
    s.read = lambda: next(frames)
    op.u.wait = Mock(side_effect=Attention('stop after purchase'))
    with pytest.raises(Attention, match='stop after purchase'):
        op.order_coffee()
    assert [call.args[0] for call in s.click.call_args_list] == [body, choice]


def test_tape_list_waits_for_complete_page_after_click():
    op, s = operation()
    op.shop_page = Mock(return_value=True)
    ready = [Word('选择匹配的录像带',(50,1000,240,30)),
             Word('推荐上架',(1350,1000,120,30)),Word('上架',(1650,1000,80,30))]
    frames = iter([[], ready])
    s.read = lambda: next(frames)
    op.recommend_tapes = Mock(side_effect=lambda: 'ready' if op.tape_page() else 'too early')
    assert op.open_tapes() == 'ready'
    assert s.click.call_count == 1


LIT, FADING = 76, 4      # mean grey of a street frame (median of 112) and of an arrival still fading in


def interact_op(frames, brightness=None):
    """frames: the words of each fresh read; brightness: the mean grey of each read (all lit by default)."""
    frames, levels = iter(frames), iter(brightness or [])
    op, s = operation()
    s.image = np.full((1080, 1920, 3), LIT, np.uint8)

    def read():
        s.image = np.full((1080, 1920, 3), next(levels, LIT), np.uint8)
        return next(frames)
    s.read = read
    s.ocr_region = Mock(side_effect=lambda rect: [Word('F', (1444, 1024, 20, 20), .99)]
                        if rect == (1440, 1020, 1474, 1055) else [])
    op.u.world = lambda: True
    return op, s


def test_npc_misread_during_arrival_fade_is_reobserved_before_pressing_f():
    dim = [Word('打曼大师', (888, 198, 98, 14), .923)]
    clear = [Word('汀曼大师', (888, 198, 98, 20), .99)]
    op, s = interact_op([dim, clear])
    op.u.words = dim
    op.interact('汀曼大师', (800, 100, 1150, 300), label_rect=(880, 198, 964, 224))
    s.key.assert_called_once_with(0x46)


def test_npc_never_confirmed_does_not_press_f_and_two_npcs_stop_immediately():
    dim = [Word('打曼大师', (888, 198, 98, 14), .923)]
    op, s = interact_op([dim] * 8)
    op.u.words = dim
    with pytest.raises(Attention, match='未发送F'):
        op.interact('汀曼大师', (800, 100, 1150, 300))
    s.key.assert_not_called()
    two = [Word('汀曼大师', (888, 198, 98, 20), .99), Word('汀曼大师', (988, 198, 98, 20), .99)]
    op, s = interact_op([])
    op.u.words = two
    with pytest.raises(Attention, match='未发送F'):
        op.interact('汀曼大师', (800, 100, 1150, 300))
    s.key.assert_not_called()


@pytest.mark.parametrize('lines', [
    [('开店大吉，丁尼遍地！', (814, 508, 278, 33))],
    [('诚信经营，丁尼为本！', (814, 508, 278, 33))],
    [('丁尼广进，', (814, 508, 140, 33)), ('生意兴隆！', (960, 508, 140, 33))],
])
def test_random_shop_opening_greetings_are_success(lines):
    words = [Word(t, b, .99) for t, b in lines] + [Word('确认', (952, 613, 54, 30), 1.0)]
    op, s = operation(words)
    assert op.shop_success()


@pytest.mark.parametrize('lines', [
    [('开店大吉，丁尼遍地！', (814, 508, 278, 33))],               # missing confirm
    [('今日营业额：12000丁尼', (814, 508, 278, 33)), ('确认', (952, 613, 54, 30))],
    [('是否开始营业？', (814, 508, 278, 33)), ('确认', (952, 613, 54, 30))],
])
def test_other_banners_are_not_shop_success(lines):
    op, s = operation([Word(t, b, .99) for t, b in lines])
    assert not op.shop_success()


def test_f_waits_until_the_arrival_has_faded_in():
    # 2026-12-05 run c9bc509a: name and F prompt were read on a frame still fading in (mean grey 4.4); the game
    # ignored F and the bakery dialog never came.
    name = [Word('吼吼先生', (990, 80, 86, 24), .99)]
    op, s = interact_op([name] * 4, brightness=[FADING, FADING, LIT, LIT])
    op.u.words = name
    s.image = np.full((1080, 1920, 3), FADING, np.uint8)
    op.interact('吼吼先生', (800, 0, 1150, 150))
    s.key.assert_called_once_with(0x46)
    assert s.image.mean() == LIT


def test_an_arrival_that_stays_dark_stops_without_f():
    name = [Word('吼吼先生', (990, 80, 86, 24), .99)]
    op, s = interact_op([name] * 9, brightness=[FADING] * 9)
    op.u.words = name
    s.image = np.full((1080, 1920, 3), FADING, np.uint8)
    with pytest.raises(Attention, match='画面.*未发送F'):
        op.interact('吼吼先生', (800, 0, 1150, 150))
    s.key.assert_not_called()


def test_an_absent_npc_is_named_as_absent():
    # 2026-12-05: nobody stood behind the coffee counter; the old reason said the screen was "not unique".
    op, s = interact_op([[]] * 9)
    op.u.words = []
    with pytest.raises(Attention, match='没有找到「汀曼大师」，未发送F'):
        op.interact('汀曼大师', (800, 100, 1150, 300))
    s.key.assert_not_called()
