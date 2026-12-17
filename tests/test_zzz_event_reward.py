"""A power event's item popup (「获得」 with 前往 and 确认) is closed with 确认, never 前往 (2026-12-17 run b71d3618:
「获得 心意卡」 over the 区域巡防 entry page; the item and the next five could not get past it)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import dismiss_event_reward, event_reward_popup

CONFIRM = Word('确认', (1102, 712, 54, 32), 1.0)
GO = Word('前往', (792, 706, 66, 42), 1.0)
POPUP = [Word('获得', (926, 403, 66, 37), 1.0), Word('心意卡', (926, 607, 62, 32), 1.0), GO, CONFIRM,
         Word('相关代理人', (1590, 190, 138, 36), .967)]
FOOD = [Word('获得', (928, 405, 64, 37), .997), Word('食物', (948, 619, 28, 14), .999),          # 2026-10-18 frame
        Word('前往', (800, 714, 56, 32), .995), Word('确认', (1104, 714, 54, 30), 1.0)]
ENTRY = [Word('区域巡防', (100, 30, 140, 30), 1.0)]


def ui_with(words, read=None):
    session = SimpleNamespace(click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(), template=Mock(return_value=[]),
                              ocr_region=Mock(return_value=[]))
    ui = UI(session, 'zzz', Mock())
    ui.words = list(words)
    if read is not None:
        ui.read = read
    return ui, session


@pytest.mark.parametrize('words', [POPUP, FOOD])
def test_the_popup_is_closed_with_confirm(words):
    ui, session = ui_with(words)
    assert event_reward_popup(ui).text == '确认'
    assert dismiss_event_reward(ui)
    session.click.assert_called_once()
    assert session.click.call_args.args[0].text == '确认'


@pytest.mark.parametrize('words', [
    [w for w in POPUP if w is not GO],                       # an ordinary reward: 确认 only
    [w for w in POPUP if w is not CONFIRM],
    [Word('获得', (400, 200, 60, 30), 1.0), Word('第1次使用获得：', (420, 330, 160, 30), 1.0), CONFIRM],  # battery sweep
    [Word('部分物品溢出，请清理背包后再领取', (728, 508, 456, 28), 1.0), Word('确定', (948, 611, 58, 32), 1.0)],
    [],
])
def test_other_screens_are_left_alone(words):
    ui, session = ui_with(words)
    assert event_reward_popup(ui) is None and not dismiss_event_reward(ui)
    session.click.assert_not_called()


def test_a_wait_closes_it_and_reaches_the_page_behind(monkeypatch):
    clock = iter(range(10 ** 6))
    monkeypatch.setattr('game_hub.native.ui.time.monotonic', lambda: next(clock))
    frames = iter([POPUP, ENTRY])
    ui, session = ui_with([], read=lambda: setattr(ui, 'words', next(frames)))
    assert ui.wait(lambda: ui.targets('区域巡防'), '返回区域巡防Lv60入口')
    assert session.click.call_args.args[0].text == '确认'


def test_a_wait_for_that_popup_itself_still_sees_it(monkeypatch):
    clock = iter(range(10 ** 6))
    monkeypatch.setattr('game_hub.native.ui.time.monotonic', lambda: next(clock))
    ui, session = ui_with([], read=lambda: setattr(ui, 'words', list(POPUP)))
    assert ui.wait(lambda: ui.targets('心意卡'), '奖励')
    session.click.assert_not_called()


def test_a_wait_closes_it_at_most_three_times(monkeypatch):
    clock = iter(range(0, 10 ** 6, 5))
    monkeypatch.setattr('game_hub.native.ui.time.monotonic', lambda: next(clock))
    ui, session = ui_with([], read=lambda: setattr(ui, 'words', list(POPUP)))
    with pytest.raises(Attention, match='等待画面超时'):
        ui.wait(lambda: ui.targets('区域巡防'), '返回区域巡防Lv60入口', timeout=200)
    assert session.click.call_count == 3
