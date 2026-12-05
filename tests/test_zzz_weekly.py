"""丽都周纪: claim only completed cells and reached milestones, verify each, stop on unknown state."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native.config import NativeConfig, task_items
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

BOARD = [Word('三格连线额外奖励', (180,170,260,40), .99), Word('积分特赏', (1620,175,140,40), .99),
         Word('累计获取积分', (1548,895,170,35), .99)]


def make(state):
    """state: cells {name: (done, goal, claimed)}, total, milestones {points: claimed}, popup."""
    def read():
        if state['popup']:
            return [Word('获得物品', (850,350,200,40), .99), Word('确认', (900,720,100,40), .99)]
        words = list(BOARD)+[Word(str(state['total']), (1795,895,60,35), .99)]
        for i, (name, (done, goal, claimed)) in enumerate(state['cells'].items()):
            x, y = 560 + i*320, 340
            words.append(Word(f'{done}/{goal}', (x,y,120,34), .99))
            words.append(Word('完成' if claimed else '100', (x+20,y+70,80,34), .99))
        for i, points in enumerate(sorted(state['milestones'])):
            words.append(Word(str(points), (1560,270+i*130,50,30), .99))
        return words
    def click(word):
        state['clicks'].append(word.text)
        if word.text == '确认':
            state['popup'] = False
            return
        for i, (name, (done, goal, claimed)) in enumerate(state['cells'].items()):
            if word.box[0] == 580 + i*320:
                state['cells'][name] = (done, goal, True); state['popup'] = True
        if word.text.isdigit() and int(word.text) in state['milestones']:
            state['milestones'][int(word.text)] = True; state['popup'] = True
    s = SimpleNamespace(read=read, click=click, sleep=lambda _: None, evidence=Mock(), key=Mock(),
                        image=np.zeros((1080,1920,3), np.uint8))
    ui = UI(s, 'zzz', lambda _: None)
    op = ZZZDailies(ui, SimpleNamespace(game='zzz'))
    op.guide = lambda: None
    def green(rect):
        cy = (rect[1]+rect[3])//2
        rows = sorted(state['milestones'])
        index = round((cy-15-270)/130)
        return 200 if 0 <= index < len(rows) and state['milestones'][rows[index]] else 0
    op.green_pixels = green
    return s, op


def with_entry(s):
    board_read = s.read
    opened = [False]
    def read():
        if not opened[0]:
            return [Word('丽都周纪', (454,849,106,34), .99), Word('今日最大活跃度', (420,265,190,30), .99)]
        return board_read()
    def click(word, inner=s.click):
        if word.text == '丽都周纪':
            opened[0] = True
            return
        inner(word)
    s.read, s.click = read, click
    return s


def test_weekly_claims_completed_cells_and_reached_milestones_then_returns_to_daily_page():
    state = {'cells': {'a': (1,1,False), 'b': (3,4,False), 'c': (2,2,True)}, 'total': 750,
             'milestones': {600: True, 700: False, 800: False}, 'popup': False, 'clicks': []}
    s, op = make(state)
    with_entry(s)
    s.key.side_effect = lambda _: s.__setattr__('read', lambda: [Word('今日最大活跃度', (420,265,190,30), .99)])
    message = op.weekly()
    assert state['clicks'] == ['100', '确认', '700', '确认']
    assert state['cells']['b'] == (3,4,False) and state['milestones'][800] is False
    assert '1 个已完成格子' in message and '1 档积分特赏' in message


def test_weekly_with_nothing_open_clicks_nothing():
    state = {'cells': {'a': (1,1,True)}, 'total': 650, 'milestones': {600: True, 700: False},
             'popup': False, 'clicks': []}
    s, op = make(state)
    with_entry(s)
    s.key.side_effect = lambda _: s.__setattr__('read', lambda: [Word('今日最大活跃度', (420,265,190,30), .99)])
    assert '领取 0 个' in op.weekly()
    assert state['clicks'] == []


def test_completed_cell_with_unreadable_state_stops_without_clicking():
    state = {'cells': {}, 'total': 650, 'milestones': {}, 'popup': False, 'clicks': []}
    s, op = make(state)
    s.read = lambda: BOARD+[Word('1/1', (560,340,120,34), .99)]
    op.u.read()
    with pytest.raises(Attention, match='领取状态未确认'):
        op.weekly_cells()


def test_missing_entry_never_guesses_a_click():
    s = SimpleNamespace(read=lambda: [Word('今日最大活跃度', (420,265,190,30), .99)], click=Mock(),
                        sleep=lambda _: None, evidence=Mock(), key=Mock())
    op = ZZZDailies(UI(s, 'zzz', lambda _: None), SimpleNamespace(game='zzz'))
    op.guide = lambda: None
    with pytest.raises(Attention, match='丽都周纪入口'):
        op.weekly()
    s.click.assert_not_called()


def test_weekly_is_an_opt_in_zzz_task_after_daily_activity():
    config = NativeConfig(game='zzz', tasks=['pass', 'weekly', 'daily'])
    assert [item['id'] for item in task_items('zzz', config.tasks)] == ['daily', 'weekly', 'pass']
    with pytest.raises(ValueError):
        NativeConfig(game='starrail', tasks=['weekly'])
