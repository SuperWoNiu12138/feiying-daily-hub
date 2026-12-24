"""无名勋礼 with 无名客的荣勋 bought: the reward page's button reads 「查看无名客的荣勋」 instead of 「解锁无名客的荣勋」
(2026-12-25 runs c25fc5b7 and 2dcfbb84 stopped on 「无名勋礼领奖后画面无法确认」 with everything claimed)."""
from types import SimpleNamespace

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI

TASKS = [Word('无名勋礼', (100, 35, 82, 28), 1.0), Word('任务', (100, 61, 54, 32), 1.0), Word('追踪', (1600, 400, 90, 30), 1.0)]
# The reward page of run 2dcfbb84 (attention.json), level 19, all claimed.
REWARDS = [Word('无名勋礼', (100, 35, 82, 28), 1.0), Word('奖励', (100, 61, 54, 32), 1.0),
           Word('无名客的赠礼', (178, 536, 134, 27), 1.0), Word('无名客的荣勋', (180, 796, 130, 21), 1.0),
           Word('剩余时间 37天21小时4分钟', (364, 226, 276, 26), .972), Word('17级', (384, 369, 56, 26), 1.0),
           Word('→19级', (646, 367, 74, 28), .963), Word('20级', (794, 367, 60, 28), 1.0),
           Word('本周经验上限6400/8000', (1326, 268, 246, 25), 1.0), Word('72', (1450, 792, 22, 18), 1.0),
           Word('光锥碎忆', (1598, 720, 164, 28), 1.0), Word('查看无名客的荣勋', (1616, 895, 196, 28), 1.0),
           Word('购买等级', (1662, 244, 102, 27), 1.0), Word('规则说明', (1686, 49, 102, 28), 1.0)]


def pass_run(reward_words):
    page = ['tasks']
    clicks = []

    def click(word):
        clicks.append(word.text)
        page[0] = 'rewards'
    session = SimpleNamespace(read=lambda: list(TASKS if page[0] == 'tasks' else reward_words), click=click,
                              sleep=lambda _: None, evidence=lambda _: None, directory=None,
                              template=lambda *a, **k: [Word('reward-tab', (850, 30, 80, 50))])
    ui = UI(session, 'starrail', lambda _: None)
    ui.reward_popup = lambda: False
    operation = StarRail(ui)
    operation.enter = lambda _: None
    return operation, clicks


def test_a_bought_pass_with_everything_claimed_is_done(monkeypatch):
    monkeypatch.setattr('game_hub.native.starrail.pass_season.record', lambda *a, **k: None)
    operation, clicks = pass_run(REWARDS)
    assert operation.battle_pass().startswith('已核对无名勋礼')
    assert clicks == ['reward-tab']                   # nothing else pressed


def test_without_either_button_the_page_is_still_unconfirmed(monkeypatch):
    monkeypatch.setattr('game_hub.native.starrail.pass_season.record', lambda *a, **k: None)
    operation, _ = pass_run([w for w in REWARDS if w.text != '查看无名客的荣勋'])
    with pytest.raises(Attention, match='无名勋礼领奖后画面无法确认'):
        operation.battle_pass()
