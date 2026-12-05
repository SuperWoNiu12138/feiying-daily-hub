from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Cancelled, Word
from game_hub.native.ui import UI


def ui_frames(frames):
    frames = iter(frames)
    session = SimpleNamespace(read=Mock(side_effect=lambda: next(frames)), sleep=Mock(),
                              click=Mock(), key=Mock(), evidence=Mock())
    return UI(session, 'starrail', Mock())


def test_observe_requires_consecutive_fresh_positive_frames():
    yes = [Word('就绪', (0, 0, 10, 10))]
    ui = ui_frames([yes, [], yes, yes])
    assert ui.observe(lambda: ui.text('就绪'), stable_reads=2)
    assert ui.s.read.call_count == 4
    ui.s.click.assert_not_called()
    ui.s.key.assert_not_called()


def test_observe_unknown_is_bounded_and_does_not_swallow_ambiguity():
    ui = ui_frames([[], [], [], []])
    assert not ui.observe(lambda: ui.text('就绪'))
    assert ui.s.read.call_count == 4
    ui = ui_frames([[Word('就绪', (0, 0, 10, 10))] * 2])
    with pytest.raises(Attention):
        ui.observe(lambda: ui.text('就绪'))
    assert ui.s.read.call_count == 1


def test_observe_cancelled_is_immediate():
    ui = ui_frames([])
    ui.s.read.side_effect = Cancelled()
    with pytest.raises(Cancelled):
        ui.observe(lambda: True)
    ui.s.sleep.assert_not_called()


def test_wait_stability_resets_after_negative_frame():
    ui = ui_frames([[Word('ok', (0, 0, 10, 10))], [],
                    [Word('ok', (0, 0, 10, 10))], [Word('ok', (0, 0, 10, 10))]])
    assert ui.wait(lambda: ui.text('ok'), 'stable', stable_reads=2)
    assert ui.s.read.call_count == 4


@pytest.mark.parametrize('dx,dy', [(0, 0), (18, 8), (-12, -5)])
def test_navigation_label_joins_only_adjacent_exact_fragments(dx, dy):
    ui = ui_frames([])
    ui.words = [Word('星际和平', (100+dx, 50+dy, 100, 30), .98),
                Word('指南', (204+dx, 51+dy, 50, 30), .99)]
    result = ui.navigation_targets('星际和平指南', (0, 0, 700, 150))
    assert len(result) == 1 and result[0].text == '星际和平指南'
    assert result[0].score == .98
    assert ui.targets('星际和平指南') == []  # strict paths remain unchanged


@pytest.mark.parametrize('box,score', [((350, 50, 50, 30), .99),
                                     ((204, 100, 50, 30), .99),
                                     ((204, 50, 50, 30), .85),
                                     ((190, 50, 50, 30), .99)])
def test_navigation_label_never_joins_distant_cross_row_low_score_or_overlapping(box, score):
    ui = ui_frames([])
    ui.words = [Word('星际和平', (100, 50, 100, 30), .99), Word('指南', box, score)]
    assert ui.navigation_targets('星际和平指南', (0, 0, 700, 150)) == []


def test_navigation_split_and_whole_duplicates_remain_ambiguous():
    ui = ui_frames([])
    ui.words = [Word('无名', (1400, 400, 60, 30), .99),
                Word('勋礼', (1465, 400, 60, 30), .99),
                Word('无名勋礼', (1400, 600, 120, 30), .99)]
    assert len(ui.navigation_targets('无名勋礼', (1250, 300, 1810, 1000))) == 2


def test_navigation_guard_also_applies_to_initial_cached_target():
    ui = ui_frames([[], [], []])
    ui.words = [Word('日常', (700, 150, 80, 30), .99)]
    with pytest.raises(Attention):
        ui.click('日常', navigation_guard=lambda: False)
    ui.s.click.assert_not_called()
