"""StarRail 每日实训 「使用1次「万能合成机」」 (user 2026-12-08: 铁那边 加一个合成任意东西吧): one of the selected
consumable, from the phone menu's 合成, only while that card still shows 前往. Screens from the user's screenshots."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI

PHONE = [Word('开拓等级70', (1284, 248, 124, 22), 1.0), Word('均衡等级', (1388, 123, 96, 27), 1.0), Word('合成', (1578, 524, 44, 23), 1.0),
         Word('指南', (1318, 782, 44, 24), 1.0)]


def page(held, count='合成数量：', number='1'):
    return [Word('合成', (106, 42, 40, 20), 1.0), Word('消耗品合成', (105, 66, 118, 26), 1.0),
            Word('一瞬间的幸福', (1027, 168, 216, 34), 1.0), Word('消耗品效果', (1027, 228, 120, 24), 1.0),
            Word(f'当前持有：{held}', (768, 499, 161, 29), .99), Word('所需材料', (1133, 570, 103, 24), 1.0),
            Word('142/3', (970, 724, 70, 26), 1.0), Word(count, (1119, 834, 110, 24), .99),
            Word(number, (1236, 834, 12, 24), .99), Word('1', (858, 860, 12, 24), 1.0),
            Word('47', (1490, 860, 26, 24), 1.0), Word('合成', (1162, 970, 46, 26), 1.0)]


CONFIRM = [Word('确认合成', (898, 372, 124, 30), 1.0), Word('确认消耗以上物品进行合成', (701, 600, 286, 26), 1.0),
           Word('一瞬间的幸福 x 1', (989, 600, 180, 26), .98), Word('吗？', (1170, 600, 40, 26), .97),
           Word('取消', (747, 688, 46, 26), 1.0), Word('确认', (1165, 688, 46, 26), 1.0)]
REWARD = [Word('获得物品', (912, 160, 96, 26), 1.0), Word('一瞬间的幸福', (902, 609, 114, 22), 1.0),
          Word('点击空白处关闭', (876, 777, 167, 26), 1.0)]


def starrail(screens):
    frames = iter(screens)
    session = SimpleNamespace(click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(), template=Mock(return_value=[]),
                              white_symbol=Mock(return_value=[]))
    ui = UI(session, 'starrail', Mock())
    ui.words = []

    def read():
        ui.words = next(frames)
        return ui.words
    ui.read = read
    ui.sure = lambda word: True
    ui.world = lambda: False
    sr = StarRail(ui)
    return sr, ui, session


def test_one_consumable_is_synthesized():
    sr, ui, session = starrail([PHONE, PHONE, page(76), CONFIRM, REWARD, page(77), PHONE])
    assert sr.synthesize() == '已用万能合成机合成一瞬间的幸福 x1（持有 76→77）'
    clicked = [c.args[0].text for c in session.click.call_args_list]
    assert clicked == ['合成', '合成', '确认', '点击空白处关闭']
    session.key.assert_called_once_with(0x1B)   # back to the phone menu


def test_names_and_counts_read_weakly_or_not_at_all_do_not_stop_it():
    weak = [Word(w.text, w.box, .5) if w.text in ('一瞬间的幸福', '当前持有：76') else w for w in page(76)]
    confirm = [w for w in CONFIRM if 'x 1' not in w.text]
    sr, ui, session = starrail([PHONE, PHONE, weak, confirm, [REWARD[0], REWARD[2]], page(79), PHONE])
    assert sr.synthesize() == '已用万能合成机合成选中的消耗品 x1'
    assert [c.args[0].text for c in session.click.call_args_list].count('确认') == 1


def test_a_quantity_other_than_one_on_the_page_is_not_synthesized():
    sr, ui, session = starrail([PHONE, PHONE, page(76, number='2')])
    with pytest.raises(Attention, match='合成数量是2，未合成'):
        sr.synthesize()
    assert [c.args[0].text for c in session.click.call_args_list] == ['合成']   # only the phone entry


def test_a_quantity_other_than_one_in_the_dialog_is_cancelled():
    two = [Word('一瞬间的幸福 x 2', w.box, w.score) if 'x 1' in w.text else w for w in CONFIRM]
    sr, ui, session = starrail([PHONE, PHONE, page(76), two])
    with pytest.raises(Attention, match='确认框里的数量是2，已取消'):
        sr.synthesize()
    assert [c.args[0].text for c in session.click.call_args_list] == ['合成', '合成', '取消']


CARD = Word('使用1次「万能合成', (639, 496, 230, 28), 1.0)


@pytest.mark.parametrize('button,expected', [
    (Word('前往', (740, 812, 58, 31), 1.0), True),        # its own column
    (Word('前往', (1412, 810, 58, 31), 1.0), False),      # another card's
    (Word('领取', (740, 812, 58, 31), 1.0), False),
])
def test_the_card_counts_only_with_its_own_go_button(button, expected):
    sr, ui, session = starrail([])
    ui.words = [CARD, button]
    assert sr.synthesis_open() is expected


def test_daily_synthesizes_once_then_claims(monkeypatch):
    sr, ui, session = starrail([])
    title = Word('每日实训', (100, 63, 100, 28), 1.0)
    calls = []
    open_card = [title, CARD, Word('前往', (740, 812, 58, 31), 1.0)]
    states = iter([open_card, [title, CARD, Word('前往', (740, 812, 58, 31), 1.0)]])
    monkeypatch.setattr(sr, 'enter', lambda task: calls.append('enter'))
    monkeypatch.setattr(sr, 'read_claim_frame', lambda task: setattr(ui, 'words', next(states)))
    monkeypatch.setattr(sr, 'synthesize', lambda: calls.append('synth') or 'done')
    ui.navigation_targets = lambda pattern, rect, threshold=.9: [title]
    with pytest.raises(Attention, match='每日实训活跃度未满'):
        sr.daily()      # the card still shows 前往 afterwards: reported, never synthesized twice
    assert calls == ['enter', 'synth', 'enter']
