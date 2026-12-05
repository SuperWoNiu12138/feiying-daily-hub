"""ZZZ 丽都城募 (battle pass) claim flow on a simulated screen.

Tab labels/positions, the yellow active-tab highlight and the red dot are taken
from the live captures of 2026-10-18 and 2026-10-23; claim-button positions
follow the upstream OneDragon layout and still need live calibration.
"""
import itertools
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native import ui as ui_module
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

TABS = {'等级回馈': (1228, 33, 108, 34), '成长任务': (1450, 35, 110, 36), '城募赠礼': (1672, 35, 110, 34),
        '选择奖励': (256, 37, 96, 28), '兑换商店': (480, 31, 94, 38)}
YELLOW, GRAY, RED = (0, 200, 230), (55, 55, 55), (40, 40, 220)
TASK_CLAIM, LEVEL_CLAIM = (1675, 1014, 130, 34), (1300, 1012, 130, 34)


class BattlePass:
    def __init__(self, tasks=True, levels=True, *, task_color=None, sticky_dot=False, level_loads=True):
        self.tab = '等级回馈'
        self.tasks, self.levels = tasks, levels
        self.popup = False
        self.loading = 1  # first frame after opening a tab has no content
        self.task_color = task_color
        self.sticky_dot = sticky_dot
        self.level_loads = level_loads
        self.clicked = []
        self.image = None

    def paint(self, image, box, color):
        x, y, w, h = box
        image[y:y+h, x:x+w] = color

    def read(self):
        image = np.zeros((1080, 1920, 3), np.uint8)
        words = [Word(t, b, .99) for t, b in TABS.items()]
        for name in ('等级回馈', '成长任务', '城募赠礼'):
            x, y, w, h = TABS[name]
            self.paint(image, (x-30, y-8, w+60, h+16), YELLOW if name == self.tab else GRAY)
        if self.tasks or self.sticky_dot:
            self.paint(image, (1410, 15, 30, 25), RED)
        if self.loading:
            self.loading -= 1
        elif self.tab == '等级回馈':
            words.append(Word('丽都城募', (70, 496, 218, 61), .99))
            words.append(Word('已完成购买', (1628, 1012, 132, 34), .99))
            words.append(Word('购买等级', (132, 891, 106, 34), .99))
            if self.level_loads:
                words.append(Word('LEVEL', (776, 266, 94, 29), .99))
            if self.levels:
                words.append(Word('全部领取', LEVEL_CLAIM, .99))
                self.paint(image, LEVEL_CLAIM, YELLOW)
        else:
            words += [Word('今日', (100, 150, 60, 30), .99), Word('本周', (100, 250, 60, 30), .99),
                      Word('本期任务', (100, 350, 100, 30), .99), Word('全部领取', TASK_CLAIM, .99)]
            self.paint(image, TASK_CLAIM, self.task_color or (YELLOW if self.tasks else GRAY))
        if self.popup:
            words += [Word('获得奖励', (880, 380, 160, 40), .99), Word('确认', (930, 700, 60, 30), .99)]
        self.image = image
        return words

    def click(self, word):
        self.clicked.append(word.text)
        if self.popup:
            assert word.text == '确认'
            self.popup = False
        elif word.text in ('等级回馈', '成长任务'):
            self.tab, self.loading = word.text, 1
        elif word.text == '全部领取':
            if self.tab == '成长任务' and self.tasks:
                self.tasks, self.popup = False, True
                self.levels = True  # task EXP raised the level
            elif self.tab == '等级回馈' and self.levels:
                self.levels, self.popup = False, True
        else:
            pytest.fail('unexpected click ' + word.text)


def operation(screen, monkeypatch):
    clock = itertools.count(0, .5)
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda: next(clock))
    s = SimpleNamespace(click=screen.click, key=Mock(), sleep=Mock(), evidence=Mock(),
                        template=Mock(return_value=[]), image=None)

    def read():
        words = screen.read()
        s.image = screen.image
        return words
    s.read = read
    ui = UI(s, 'zzz', lambda _: None)
    op = ZZZDailies(ui, SimpleNamespace())
    ui.back_world = Mock()
    op.menu = Mock(side_effect=AssertionError('already on the battle pass page'))
    ui.read()
    return op, s


def test_claims_growth_tasks_then_unlocked_level_rewards(monkeypatch):
    screen = BattlePass(tasks=True, levels=False)
    op, s = operation(screen, monkeypatch)
    result = op.battle_pass()
    assert '成长任务已领取' in result and '等级回馈已领取' in result
    assert screen.clicked == ['成长任务', '全部领取', '确认', '等级回馈', '全部领取', '确认']
    assert not screen.tasks and not screen.levels
    op.u.back_world.assert_called_once()


def test_nothing_to_claim_only_switches_tabs(monkeypatch):
    screen = BattlePass(tasks=False, levels=False)
    op, s = operation(screen, monkeypatch)
    result = op.battle_pass()
    assert '成长任务无可领取' in result and '等级回馈无可领取' in result
    assert screen.clicked == ['成长任务', '等级回馈']


def test_purchase_controls_are_never_clicked(monkeypatch):
    screen = BattlePass()
    op, s = operation(screen, monkeypatch)
    op.battle_pass()
    assert not {'购买等级', '已完成购买', '城募赠礼', '选择奖励', '兑换商店'} & set(screen.clicked)


@pytest.mark.parametrize('tasks', [True, False])
def test_unknown_claim_button_color_is_settled_by_a_single_click(monkeypatch, tasks):
    # 全部领取 with nothing to claim does nothing, so an unclear colour is clicked once and judged by the result.
    screen = BattlePass(tasks=tasks, levels=False, task_color=(30, 30, 200))
    op, s = operation(screen, monkeypatch)
    result = op.battle_pass()
    assert screen.clicked[:2] == ['成长任务', '全部领取'] and screen.clicked.count('全部领取') == 1 + tasks
    assert ('成长任务已领取（1次' in result) if tasks else ('成长任务无可领取（按钮颜色不确定' in result)


def test_remaining_red_dot_is_reported_not_success(monkeypatch):
    screen = BattlePass(tasks=True, levels=False, sticky_dot=True)
    op, s = operation(screen, monkeypatch)
    with pytest.raises(Attention, match='红点仍在'):
        op.battle_pass()


def test_unloaded_level_grid_is_not_reported_as_nothing_to_claim(monkeypatch):
    screen = BattlePass(tasks=False, levels=False, level_loads=False)
    op, s = operation(screen, monkeypatch)
    with pytest.raises(Attention, match='等级回馈内容加载'):
        op.battle_pass()
    assert '全部领取' not in screen.clicked
