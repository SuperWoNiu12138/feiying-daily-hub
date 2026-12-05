"""2026-11-16: friend's v1.0.90 diagnostics, ZZZ run c4118b2a at 2560x1440.

The crafting title read '以太电池× 71' .947 and its one tight re-read stayed under .95 (offline: wider crops
.998, same number), so crafting paused; '合成数量× 1' read .9335. After the unanswered pause 录像店经营's
back_world met the game's 自动战斗 dialog (left there by the crafting page's back button) and stopped."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from test_zzz_disc import _ENTRY, _screens, _sweep_port

FIXTURES = Path(__file__).parent / 'fixtures'
TITLE_BOX = (1414, 204, 198, 38)
COUNT_BOX = (1472, 524, 116, 21)
DIALOG_TITLE_BOX = (790, 430, 188, 34)


def fixture(name):
    return [Word(w['text'], tuple(w['box']), w['score'])
            for w in json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))]


CRAFT = fixture('zzz-craft-title-0947-20261116')
LEFT_OPEN = fixture('zzz-sweep-dialog-left-open-20261116')
DIALOG = fixture('zzz-sweep-dialog-20261116')


def replace(words, text, new=None, score=None):
    return [Word(new or w.text, w.box, w.score if score is None else score) if w.text == text else w for w in words]


def crops(answers, rects=None):
    """ocr_region: for the field whose box lies inside the crop, answers[box](margin) -> (text, score)."""
    def read(rect, threshold=.95):
        if rects is not None:
            rects.append(rect)
        for box, answer in answers.items():
            x, y, w, h = box
            if rect[0] <= x and rect[1] <= y and x+w <= rect[2] and y+h <= rect[3]:
                text, score = answer(x-rect[0])
                return [Word(text, (rect[0], rect[1], rect[2]-rect[0], rect[3]-rect[1]), score)] if text else []
        return []
    return read


def friend_title(margin):
    """The offline replay: the tight crop borderline (live under .95), the wider ones .998."""
    return ('以太电池×71', .94 if margin <= 6 else .998)


def port_on(words, ocr):
    port = _sweep_port(words)
    port.s.ocr_region = ocr
    return port


def test_the_friends_crafting_title_is_confirmed_by_a_wider_crop():
    rects = []
    port = port_on(CRAFT, crops({TITLE_BOX: friend_title}, rects))
    assert port.craft_title_count() == 71
    x, y, w, h = TITLE_BOX
    assert rects == [(x-mx, y-my, x+w+mx, y+h+my) for mx, my in UI.CONFIRM_MARGINS]


@pytest.mark.parametrize('answer', [
    lambda m: ('以太电池×77', .998) if m == 14 else friend_title(m),     # one crop reads another number
    lambda m: ('以太电池×71', .94),                                       # no crop reaches .95
    lambda m: ('以太电池×71', .998) if m == 10 else ('以太电池×17', .9),  # a weak conflict still conflicts
])
def test_the_title_is_never_confirmed_by_a_conflicting_or_weak_crop(answer):
    assert port_on(CRAFT, crops({TITLE_BOX: answer})).craft_title_count() is None


def test_two_titles_in_the_rect_are_never_confirmed():
    words = CRAFT + [Word('以太电池×71', (1414, 214, 198, 30), .99)]
    assert port_on(words, crops({TITLE_BOX: friend_title})).craft_title_count() is None


def test_crops_that_do_not_match_the_pattern_neither_confirm_nor_conflict():
    answer = lambda m: ('以太电池', .999) if m == 6 else ('以太电池×71', .998)
    assert port_on(CRAFT, crops({TITLE_BOX: answer})).craft_title_count() == 71
    answer = lambda m: ('以太电池', .999)
    assert port_on(CRAFT, crops({TITLE_BOX: answer})).craft_title_count() is None


def test_confirmed_needs_a_crop_reader():
    port = _sweep_port(CRAFT)
    assert port.craft_title_count() is None
    assert port.u.confirmed(Word('以太电池×71', TITLE_BOX, .96), r'以太电池[×xX]\d{1,4}')


CONFIRM_1 = [Word('确认使用下列素材合成1个[以太电池]吗？', (692, 406, 522, 28), .987), Word('确认', (1096, 702, 66, 46), 1)]
POPUP = [Word('获得', (926, 403, 66, 37), 1), Word('以太电池', (920, 609, 80, 28), 1), Word('确认', (944, 704, 66, 44), 1)]
AFTER = replace(CRAFT, '以太电池× 71', '以太电池×72', 1)


def crafting_port(screens, answers):
    port = _sweep_port([])
    port.s.ocr_region = crops(answers)
    port.u.wait = lambda condition, *a, **k: condition() or (_ for _ in ()).throw(Attention('wait'))
    port.close_to_entry = Mock(); port.open_sweep_dialog = Mock()
    _screens(port, screens)
    port.u.click = Mock(side_effect=lambda text, rect: port.u.read() if text in ('合成', '确认') else None)
    return port


def test_the_friends_craft_count_is_confirmed_and_one_battery_is_crafted():
    port = crafting_port([CRAFT, CRAFT, CONFIRM_1, POPUP, AFTER],
                         {TITLE_BOX: friend_title, COUNT_BOX: lambda m: ('合成数量×1', .99)})
    assert port.craft_batteries(1) == 1
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成', '合成', '确认']
    port.s.click.assert_not_called()
    assert port.proof['craft']['batteries_after'] == 72


def test_a_craft_count_reread_with_another_count_never_crafts():
    port = crafting_port([CRAFT], {TITLE_BOX: friend_title,
                                   COUNT_BOX: lambda m: ('合成数量×2', .99) if m == 10 else ('合成数量×1', .99)})
    with pytest.raises(Attention, match='合成数量与计划不一致'):
        port.craft_batteries(1)
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成']


def test_crafting_numbers_are_read_again_on_fresh_frames():
    clear = replace(CRAFT, '以太电池× 71', score=.99)
    answers = {TITLE_BOX: lambda m: ('以太电池×71', .94), COUNT_BOX: lambda m: ('合成数量×1', .99)}
    port = crafting_port([CRAFT, clear, clear, CONFIRM_1, POPUP, AFTER], answers)
    assert port.craft_batteries(1) == 1
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成', '合成', '确认']


def test_crafting_numbers_unreadable_on_three_frames_stop_before_any_click():
    port = crafting_port([CRAFT], {TITLE_BOX: lambda m: ('以太电池×71', .94)})
    with pytest.raises(Attention, match='以太电池数量无法唯一确认'):
        port.craft_batteries(1)
    assert port.u.read.call_count == 2                                  # two fresh frames after the first
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成']
    port.s.click.assert_not_called()
    port.s.key.assert_not_called()


def test_crafting_numbers_stop_when_the_fresh_frame_is_not_the_crafting_page():
    port = crafting_port([CRAFT, LEFT_OPEN], {TITLE_BOX: lambda m: ('以太电池×71', .94)})
    with pytest.raises(Attention):
        port.craft_batteries(1)
    assert port.u.read.call_count == 1
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成']


def sweep_port(screens, answers):
    port = _sweep_port([])
    port.s.ocr_region = crops(answers)
    port.c = SimpleNamespace(filter_equipment=False)
    port.entry = lambda: any(w.text == '下一步' for w in port.u.words)
    port.close_to_entry = Mock(side_effect=lambda name: port.u.read())
    port.open_sweep_dialog = Mock(side_effect=lambda navigate=True: port.u.read())
    _screens(port, screens)
    return port


ENTRY_71 = replace(_ENTRY, '212', '71')
ENTRY_70 = replace(_ENTRY, '212', '70')


def test_the_sweep_dialog_count_is_read_again_on_a_fresh_frame():
    # '以太电池 ×71' read .937 on one frame and .961 on another (the same dialog).
    port = sweep_port([ENTRY_71, ENTRY_71, LEFT_OPEN, DIALOG, ENTRY_70, ENTRY_70],
                      {DIALOG_TITLE_BOX: lambda m: ('以太电池×71', .93)})
    port.sweep_filtered(1)
    assert [c.args[0] for c in port.u.click.call_args_list] == ['自动战斗']
    assert port.proof['sweeps'][-1]['batteries_after'] == 70


def test_the_sweep_dialog_unconfirmed_on_three_frames_is_never_clicked():
    port = sweep_port([ENTRY_71, ENTRY_71, LEFT_OPEN], {DIALOG_TITLE_BOX: lambda m: ('以太电池×71', .93)})
    with pytest.raises(Attention, match='自动战斗次数不是1'):
        port.sweep_filtered(1)
    port.u.click.assert_not_called()
    assert 'sweeps' not in port.proof


def test_a_weak_sweep_count_reread_with_another_count_is_never_clicked():
    words = replace(DIALOG, '消耗数量×1', score=.93)
    port = sweep_port([ENTRY_71, ENTRY_71, words],
                      {(892, 597, 120, 28): lambda m: ('消耗数量×2', .99) if m == 6 else ('消耗数量×1', .99)})
    with pytest.raises(Attention, match='自动战斗次数不是1'):
        port.sweep_filtered(1)
    port.u.click.assert_not_called()


def ui_on(words):
    ui = UI(SimpleNamespace(), 'zzz', None)
    ui.words = words
    return ui


def test_sweep_dialog_open_on_both_live_dialogs_and_nowhere_else():
    from game_hub.native.zzz_battery import sweep_dialog_open
    assert sweep_dialog_open(ui_on(LEFT_OPEN)) and sweep_dialog_open(ui_on(DIALOG))
    assert not sweep_dialog_open(ui_on(CRAFT))
    assert not sweep_dialog_open(ui_on(_ENTRY))
    assert not sweep_dialog_open(ui_on([w for w in LEFT_OPEN if w.text != '前往合成']))


def test_return_navigation_closes_the_battery_dialog_with_escape(monkeypatch):
    world = [Word('街区', (290, 36, 60, 30))]
    state = [LEFT_OPEN]
    presses = []

    def key(code):
        presses.append(code)
        state[0] = world
    session = SimpleNamespace(read=lambda: state[0], click=Mock(), sleep=lambda _: None, key=key, evidence=Mock(),
                              image=np.zeros((1080, 1920, 3), np.uint8))
    ui = UI(session, 'zzz', lambda _: None)
    monkeypatch.setattr(ui, 'read', lambda: setattr(ui, 'words', state[0]) or state[0])
    monkeypatch.setattr(ui, 'world', lambda: state[0] is world)
    monkeypatch.setattr(ui, 'locate', lambda *a: None)                 # no 返回 button template on this frame
    for name in ('login_reward', 'decline_pass_gift', 'zzz_leftover_settlement', 'zzz_failed_result_exit'):
        monkeypatch.setattr(ui, name, lambda: None)
    monkeypatch.setattr('game_hub.native.zzz_daily.retry_network_error', lambda ui: False)
    monkeypatch.setattr('game_hub.native.zzz_daily.dismiss_auto_dismantle_notice', lambda ui: False)
    ui.back_world()
    assert presses == [0x1B]
    session.evidence.assert_called_with('zzz-daily-leave-sweep-dialog')
    session.click.assert_not_called()


def test_a_swallowed_escape_is_pressed_again_within_the_budget(monkeypatch):
    world = [Word('街区', (290, 36, 60, 30))]
    state = [LEFT_OPEN]
    presses = []

    def key(code):
        presses.append(code)
        if len(presses) == 2:
            state[0] = world
    session = SimpleNamespace(read=lambda: state[0], click=Mock(), sleep=lambda _: None, key=key, evidence=Mock(),
                              image=np.zeros((1080, 1920, 3), np.uint8))
    ui = UI(session, 'zzz', lambda _: None)
    monkeypatch.setattr(ui, 'read', lambda: setattr(ui, 'words', state[0]) or state[0])
    monkeypatch.setattr(ui, 'world', lambda: state[0] is world)
    monkeypatch.setattr(ui, 'locate', lambda *a: None)                 # no 返回 button template on this frame
    for name in ('login_reward', 'decline_pass_gift', 'zzz_leftover_settlement', 'zzz_failed_result_exit'):
        monkeypatch.setattr(ui, name, lambda: None)
    monkeypatch.setattr('game_hub.native.zzz_daily.retry_network_error', lambda ui: False)
    monkeypatch.setattr('game_hub.native.zzz_daily.dismiss_auto_dismantle_notice', lambda ui: False)
    ui.back_world()
    assert presses == [0x1B, 0x1B]
    session.click.assert_not_called()
