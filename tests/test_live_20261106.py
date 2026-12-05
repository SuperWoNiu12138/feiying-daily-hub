"""2026-11-06: 丽都周纪 claimed-tick strip, and a leftover battery-sweep 获得 window on a friend's v1.0.73."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from game_hub.native.session import Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

FIXTURES = Path(__file__).parent / 'fixtures'


def milestone_rows(name):
    """The fixture is the 积分特赏 column cut at (1450, 200) from a full 1920x1080 frame."""
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[200:900, 1450:1900] = cv2.imread(str(FIXTURES / f'{name}.png'))
    words = [Word(w['text'], tuple(w['box']), w['score'])
             for w in json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))]
    daily = ZZZDailies.__new__(ZZZDailies)
    daily.s = SimpleNamespace(image=image)
    daily.u = UI(daily.s, 'zzz', None)
    daily.u.words = words
    return {points: claimed for points, _, claimed in daily.weekly_milestones()}


def test_claimed_1100_row_reads_as_claimed():
    # Live run 80eeba51: 1100 had its ticks but read 52 green pixels (< 60) and was clicked again.
    assert milestone_rows('zzz-weekly-claimed-1100-20261106') == {900: True, 1000: True, 1100: True,
                                                                   1200: False, 1300: False}


def test_reached_unclaimed_rows_still_read_as_unclaimed():
    # Live run 4ebd8df1, just before it claimed 700-1100.
    assert milestone_rows('zzz-weekly-unclaimed-20261105') == {700: False, 800: False, 900: False,
                                                                1000: False, 1100: False}


SWEEP_WINDOW = [Word('获得', (394, 204, 62, 32), .999865), Word('第1次使用获得：', (406, 335, 134, 22), .979368)]


def test_return_navigation_closes_a_leftover_sweep_window(monkeypatch):
    # Friend's run 8a67ff5a: a sweep's review pause left the 获得 window open, and 录像店经营 could not leave it.
    world = [Word('街区', (290, 36, 60, 30))]
    state = [SWEEP_WINDOW]
    presses = []

    def key(code):
        presses.append(code)
        state[0] = world
    session = SimpleNamespace(read=lambda: state[0], click=Mock(), sleep=lambda _: None, key=key, evidence=Mock(),
                              image=np.zeros((1080, 1920, 3), np.uint8))
    ui = UI(session, 'zzz', lambda _: None)
    monkeypatch.setattr(ui, 'read', lambda: setattr(ui, 'words', state[0]) or state[0])
    monkeypatch.setattr(ui, 'world', lambda: state[0] is world)
    for name in ('login_reward', 'decline_pass_gift', 'zzz_leftover_settlement', 'zzz_failed_result_exit'):
        monkeypatch.setattr(ui, name, lambda: None)
    monkeypatch.setattr('game_hub.native.zzz_daily.retry_network_error', lambda ui: False)
    monkeypatch.setattr('game_hub.native.zzz_daily.dismiss_auto_dismantle_notice', lambda ui: False)
    ui.back_world()
    assert presses == [0x1B]
    session.evidence.assert_called_with('zzz-daily-leave-sweep-result')
    session.click.assert_not_called()


def test_sweep_window_needs_both_anchors():
    from game_hub.native.zzz_battery import sweep_result_window
    ui = UI(SimpleNamespace(), 'zzz', None)
    ui.words = SWEEP_WINDOW[:1]
    assert not sweep_result_window(ui)
    ui.words = SWEEP_WINDOW
    assert sweep_result_window(ui)


# 三词条驱动盘 (user, 2026-11-06): 只看必带词条；没设必带就看副带；不锁也不弃时不停下。
from game_hub.native.rules import Equipment, KeepRule, decide  # noqa: E402


def three_sub_disc(subs, slot='4', main='攻击力'):
    return Equipment(fingerprint='f', set_name='自由蓝调', slot=slot, main=main, subs={s: 1 for s in subs},
                     complete=True, confidence=.99, all_substats_revealed=False)


@pytest.mark.parametrize('subs,action', [
    (['暴击率', '暴击伤害', '攻击力'], 'keep'),        # both required shown, candidate minimum not reached
    (['暴击率', '生命值', '防御力'], 'discard'),        # a required substat missing
])
def test_required_substats_decide_a_three_substat_disc(subs, action):
    rule = KeepRule(name='双暴', sets=['自由蓝调'], required=['暴击率', '暴击伤害'],
                    any_of=['攻击力', '穿透值', '异常精通'], minimum_matches=3)
    assert decide(three_sub_disc(subs), [rule], game='zzz').action == action


@pytest.mark.parametrize('subs,minimum,action', [
    (['暴击率', '生命值', '防御力'], 2, 'keep'),        # 1 shown + the hidden 4th can reach 2
    (['生命值', '防御力', '攻击力'], 2, 'discard'),     # 0 shown: at most 1
    (['暴击率', '生命值', '防御力'], 3, 'discard'),     # 1 + 1 < 3
    (['暴击率', '暴击伤害', '防御力'], 3, 'keep'),
])
def test_without_required_the_candidates_plus_the_hidden_one_decide(subs, minimum, action):
    rule = KeepRule(name='副带', sets=['自由蓝调'], any_of=['暴击率', '暴击伤害', '异常精通', '穿透值'],
                    minimum_matches=minimum)
    assert decide(three_sub_disc(subs), [rule], game='zzz').action == action


def test_a_rule_for_another_slot_or_main_never_keeps_the_disc():
    rule = KeepRule(name='别的位', slots=['5'], required=['暴击率'])
    assert decide(three_sub_disc(['暴击率', '生命值', '防御力']), [rule], game='zzz').action == 'discard'
    rule = KeepRule(name='别的主', mains_by_slot={'4': ['暴击率']}, required=['暴击率'])
    assert decide(three_sub_disc(['暴击率', '生命值', '防御力']), [rule], game='zzz').action == 'discard'


def test_partial_discard_switch_still_discards_and_matches_still_lock():
    rule = KeepRule(name='双暴', required=['暴击率', '暴击伤害'], any_of=['攻击力', '穿透值'], minimum_matches=2)
    assert decide(three_sub_disc(['暴击率', '暴击伤害', '生命值']), [rule], True, game='zzz').action == 'discard'
    rule = KeepRule(name='双暴', required=['暴击率', '暴击伤害'])
    assert decide(three_sub_disc(['暴击率', '暴击伤害', '生命值']), [rule], game='zzz').action == 'lock'


def test_kept_discs_are_neither_marked_nor_paused_on():
    from game_hub.native.settlement import process_settlement
    item = three_sub_disc(['暴击率', '暴击伤害', '生命值'])
    port = SimpleNamespace(assert_settlement=Mock(), item_ids=lambda: ['a'], open_item=Mock(),
                           read_item=lambda: item, close_item=Mock(), mark=Mock(), verify=Mock(),
                           enumeration_complete=lambda: True)
    rule = KeepRule(name='双暴', required=['暴击率', '暴击伤害'], any_of=['攻击力', '穿透值'], minimum_matches=2)
    decisions = process_settlement(port, [rule], False, Mock(), lambda: False, game='zzz')
    assert [d['action'] for d in decisions] == ['keep']
    port.mark.assert_not_called()
