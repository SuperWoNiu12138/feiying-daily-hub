from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Cancelled, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies


def make_ui(frames, game='starrail'):
    frames = iter(frames)
    session = SimpleNamespace(read=lambda: next(frames), sleep=Mock(),
                              click=Mock(), key=Mock(), evidence=Mock())
    return UI(session, game, Mock()), session


def test_missing_button_is_reobserved_without_replaying_input():
    target = Word('日常', (700, 150, 100, 30), .99)
    ui, session = make_ui([[], [target]])
    ui.click('日常', (600, 120, 1800, 230), navigation_guard=lambda: True)
    session.click.assert_called_once_with(target)
    session.key.assert_not_called()


def test_persistent_missing_button_stops_after_bounded_observations():
    ui, session = make_ui([[], [], []])
    with pytest.raises(Attention, match='没有找到按钮'):
        ui.click('日常', navigation_guard=lambda: True)
    assert session.sleep.call_count == 3
    session.click.assert_not_called()


def test_ambiguous_button_is_never_retried_or_clicked():
    ui, session = make_ui([])
    ui.words = [Word('日常', (700, 150, 80, 30)), Word('日常', (900, 150, 80, 30))]
    with pytest.raises(Attention, match='多个目标'):
        ui.click('日常')
    session.sleep.assert_not_called()
    session.click.assert_not_called()


@pytest.mark.parametrize('task', ['shop', 'coffee'])
def test_positive_completion_survives_exit_navigation_failure(task):
    ui, session = make_ui([], 'zzz')
    op = ZZZDailies(ui, SimpleNamespace())
    op.shop_success = Mock(return_value=True)
    op.coffee_reward = Mock(return_value=True)
    ui.click = Mock()
    op.close_reward = Mock()
    ui.wait = Mock(side_effect=Attention('过渡画面未识别'))
    op.guide = Mock(side_effect=AssertionError('completed action must not revisit guide'))
    result = getattr(op, 'finish_' + task)()
    assert '已确认' in result and '过渡画面未识别' in result
    op.guide.assert_not_called()


def test_completion_cleanup_does_not_swallow_cancellation():
    ui, session = make_ui([], 'zzz')
    op = ZZZDailies(ui, SimpleNamespace())
    op.shop_success = Mock(return_value=True)
    ui.click = Mock(side_effect=Cancelled())
    with pytest.raises(Cancelled):
        op.finish_shop()


def test_return_to_world_waits_through_blank_transition_without_input():
    ui, session = make_ui([[], [], [Word('world', (0, 0, 10, 10))]])
    ui.world = lambda: any(word.text == 'world' for word in ui.words)
    ui.back_world()
    session.key.assert_not_called()
    session.click.assert_not_called()


def test_return_to_world_unknown_screen_has_bounded_read_only_retries():
    ui, session = make_ui([[], [], [], []])
    ui.world = lambda: False
    with pytest.raises(Attention, match='无法确认当前'):
        ui.back_world()
    assert session.sleep.call_count == 3
    session.key.assert_not_called()
    session.click.assert_not_called()


def test_navigation_retry_requires_fresh_page_guard():
    target = Word('日常', (700, 150, 100, 30), .99)
    ui, session = make_ui([[target], [target], [target]])
    with pytest.raises(Attention, match='没有找到按钮'):
        ui.click('日常', navigation_guard=lambda: False)
    session.click.assert_not_called()


def test_purchase_missing_label_never_uses_navigation_retry():
    ui, session = make_ui([])
    with pytest.raises(Attention, match='没有找到按钮'):
        ui.click('购买')
    session.sleep.assert_not_called()
    session.click.assert_not_called()
