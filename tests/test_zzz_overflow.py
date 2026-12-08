"""The inventory-full notice ("部分物品溢出，请清理背包后再领取") is acknowledged, never left blocking the rest
(2026-12-08 run 4cf50176: the e-mail item timed out on it and the next three items could not navigate past it)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies, dismiss_overflow_notice, overflow_notice

BUTTON = Word('确定', (948, 611, 58, 32), 1.0)
# The four readings of that run's frames: the line whole or in two parts.
NOTICES = [
    [Word('部分物品溢出，请清理背包后再领取', (728, 508, 456, 28), 1.0), BUTTON],
    [Word('部分物品溢出，', (730, 512, 208, 26), .999), Word('请清理背包后再领取', (926, 512, 260, 26), 1.0), BUTTON],
    [Word('部分物品溢出', (730, 512, 178, 26), .999), Word('请清理背包后再领取', (930, 510, 256, 28), 1.0), BUTTON],
    [Word('部分物品溢出，请清理背包后再领取', (730, 510, 456, 28), .998), BUTTON],
]


def ui_with(words):
    session = SimpleNamespace(read=lambda: list(words), click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(),
                              template=Mock(return_value=[]))
    ui = UI(session, 'zzz', Mock())
    ui.words = list(words)
    return ui, session


@pytest.mark.parametrize('words', NOTICES)
def test_the_notice_is_recognized_and_only_its_button_is_clicked(words):
    ui, session = ui_with(words)
    assert overflow_notice(ui) == BUTTON
    assert dismiss_overflow_notice(ui)
    session.click.assert_called_once_with(BUTTON)


@pytest.mark.parametrize('words', [
    [Word('该驱动盘已自动拆解', (800, 505, 300, 30), 1.0), Word('确认', (950, 610, 60, 30), 1.0)],
    [Word('部分物品溢出，请清理背包后再领取', (728, 508, 456, 28), 1.0)],          # no button
    [Word('背包已满', (728, 508, 456, 28), 1.0), BUTTON],                          # other text
    [],
])
def test_other_screens_are_not_the_notice(words):
    ui, session = ui_with(words)
    assert overflow_notice(ui) is None and not dismiss_overflow_notice(ui)
    session.click.assert_not_called()


def test_email_with_a_full_inventory_closes_the_notice_and_reports_it(tmp_path):
    words = NOTICES[0]
    ui, session = ui_with(words)
    op = ZZZDailies(ui, SimpleNamespace())
    op.email_claim_enabled = lambda claim: True
    listing = [Word('邮件', (180, 36, 60, 30), 1.0), Word('全部领取', (120, 1010, 120, 30), 1.0),
               Word('删除已读', (420, 1010, 120, 30), 1.0)]
    screens = iter([listing, listing, words, listing])   # start, 邮件列表, after 全部领取, back to the list
    ui.words = next(screens)
    ui.wait = lambda predicate, *a, **k: setattr(ui, 'words', next(screens)) or predicate()
    ui.observe = lambda predicate, **k: predicate()
    clicks = []
    ui.click = lambda pattern, rect, **k: clicks.append(pattern)
    with pytest.raises(Attention, match='背包已满，部分邮件附件未领取'):
        op.email()
    assert clicks == ['全部领取']                    # claimed once, never again
    session.click.assert_called_once_with(BUTTON)   # the notice's own button
