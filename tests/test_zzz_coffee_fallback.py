"""汀曼大师 away from the shop the guide leads to (friend 2026-12-08: 挽昼's affection quest; 2026-12-05 runs c9bc509a and
2331e2d0 stopped at the empty counter): the map's 快捷导航 to 片刻闲 is tried once, only on a positively empty counter."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

# The 2026-12-05 arrival (nobody behind the counter) and the 2026-12-08 one (汀曼大师 in front of the board).
BOARD = [Word("Tin Masler's Supe", (760, 202, 82, 8), .95), Word('Herbal Tea', (776, 218, 54, 14), 1.0),
         Word('Black Tea', (780, 236, 46, 14), 1.0), Word('TEA FIRST', (774, 279, 62, 20), 1.0),
         Word('Order & Collect', (380, 246, 84, 24), 1.0)]
NAME = Word('汀曼大师', (884, 198, 80, 22), .99)
LIT = np.full((1080, 1920, 3), 120, np.uint8)


def make(words, label=()):
    session = SimpleNamespace(read=lambda: list(ui.words), click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(),
                              template=Mock(return_value=[]), image=LIT, ocr_region=Mock(return_value=list(label)))
    ui = UI(session, 'zzz', Mock())
    ui.words = list(words)
    ui.world = lambda: True
    ui.sure = lambda word: True
    op = ZZZDailies(ui, SimpleNamespace())
    return op, ui, session


def test_the_empty_counter_is_recognized():
    op, *_ = make(BOARD)
    assert op.coffee_counter_empty()


@pytest.mark.parametrize('words,label,dark', [
    (BOARD + [NAME], (), False),                                # he is there
    (BOARD, [Word('汀曼大', (880, 200, 70, 22), .7)], False),     # his label, read weakly in the field
    (BOARD, (), True),                                          # arrival still fading in
    (BOARD[:2], (), False),                                     # not the shop's board
])
def test_anything_less_certain_is_not_an_empty_counter(words, label, dark):
    op, ui, session = make(words, label)
    if dark:
        session.image = np.zeros((1080, 1920, 3), np.uint8)
    assert not op.coffee_counter_empty()


def fallback(empty, second=None, choices=(Word('片刻闲', (784, 1030, 62, 28), 1.0),)):
    op, ui, session = make(BOARD if empty else BOARD + [NAME])
    calls = []

    def talk():
        calls.append('talk')
        if len(calls) == 1:
            raise Attention('没有找到「汀曼大师」，未发送F')
        if second:
            raise Attention(second)
    op.talk_to_tin_master = talk
    ui.observe = lambda predicate, **k: predicate()
    op.open_map_shortcuts = lambda target: calls.append('map:' + target)
    ui.words = list(BOARD if empty else BOARD + [NAME]) + list(choices)
    op.map_teleport = lambda choice, target: calls.append('teleport:' + choice.text)
    return op, ui, calls


def test_an_empty_counter_takes_the_map_to_pianke_xian_once():
    op, ui, calls = fallback(empty=True)
    op.meet_tin_master()
    assert calls == ['talk', 'map:片刻闲', 'teleport:片刻闲', 'talk']
    assert '柜台后没有人，改用地图快捷导航前往片刻闲' in ui.log.call_args_list[0].args[0]


def test_without_an_empty_counter_the_first_failure_stands():
    op, ui, calls = fallback(empty=False)
    with pytest.raises(Attention, match='^没有找到「汀曼大师」，未发送F$'):
        op.meet_tin_master()
    assert calls == ['talk']


def test_nobody_at_the_second_shop_either_names_it():
    op, ui, calls = fallback(empty=True, second='没有找到「汀曼大师」，未发送F')
    with pytest.raises(Attention, match='^地图快捷导航的片刻闲：没有找到「汀曼大师」，未发送F$'):
        op.meet_tin_master()
    assert calls == ['talk', 'map:片刻闲', 'teleport:片刻闲', 'talk']


def test_no_unique_pianke_xian_entry_means_no_teleport():
    op, ui, calls = fallback(empty=True, choices=())
    with pytest.raises(Attention, match='快捷导航中没有唯一的「片刻闲」，未传送'):
        op.meet_tin_master()
    assert calls == ['talk', 'map:片刻闲']


def test_the_shop_still_uses_the_shared_map_steps():
    op, ui, session = make([Word('录像店营业点', (1054, 1034, 118, 22), 1.0)])
    calls = []
    op.open_map_shortcuts = lambda target: calls.append(target)
    op.map_teleport = lambda choice, target: calls.append((choice.text, target))
    op.open_shop_dialog = lambda: None
    op.shop_dialog = lambda: True
    op.open_shop = lambda: 'opened'
    assert op.shop_via_map() == 'opened'
    assert calls == ['录像店', ('录像店营业点', '录像店营业点')]
