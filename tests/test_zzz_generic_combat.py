"""Generic ZZZ battle mode: any team, tapped attack with timed E/Q, optional preset card number."""
import re
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native import zzz_combat, zzz_material
from game_hub.native.config import NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.native.zzz_combat import GenericCombat, KEY_E, KEY_Q, TAP_POINT
from game_hub.native.zzz_material import MaterialPort


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def fake_session(clock, log):
    def sleep(seconds):
        clock.now += seconds
    return SimpleNamespace(tap=lambda x, y: log.append(('tap', x, y)),
                           tap_key=lambda code: log.append(('key', code)), sleep=sleep)


def test_burst_starts_with_special_then_taps_and_times_e_and_q():
    clock, log = Clock(), []
    combat = GenericCombat(fake_session(clock, log), clock=clock)
    for _ in range(4):
        combat.burst()
    keys = [entry for entry in log if entry[0] == 'key']
    taps = [entry for entry in log if entry[0] == 'tap']
    assert log[0] == ('key', KEY_E)
    assert all(entry == ('tap', *TAP_POINT) for entry in taps)
    # ~4.8 seconds: E at 0, 2, 4 and Q once at 3.
    assert [code for _, code in keys] == [KEY_E, KEY_E, KEY_Q, KEY_E]
    assert combat.summary() == {'taps': len(taps), 'specials': 3, 'ultimates': 1}
    assert len(taps) >= 25


def config(**extra):
    return NativeConfig(game='zzz', tasks=['power'], stage='zzz:skill:heating-test',
                        zzz_hold_attack_confirmed=True, **extra)


def test_generic_mode_is_saved_with_its_own_digest_and_rejects_preset_for_remi():
    remi = config()
    generic = config(zzz_battle_mode='generic')
    assert remi.digest() != generic.digest()
    assert config(zzz_battle_mode='generic', zzz_preset_team=2).zzz_preset_team == 2
    with pytest.raises(ValueError, match='不使用编队编号'):
        config(zzz_preset_team=2)
    with pytest.raises(ValueError):
        config(zzz_battle_mode='generic', zzz_preset_team=7)


class Screens:
    """Scripted screen reads: each read pops the next set of (pattern, rect) hits."""
    def __init__(self, frames):
        self.frames, self.current = list(frames), set()

    def read(self):
        self.current = self.frames.pop(0) if self.frames else self.current

    def targets(self, pattern, rect=None):
        return [Word(label, (0, 0, 10, 10), 1.0) for label in self.current if re.fullmatch(pattern, label)]


def generic_port(frames, preset=0, monkeypatch=None):
    port = object.__new__(MaterialPort)
    clock, log = Clock(), []
    session = fake_session(clock, log)
    session.evidence = Mock()
    session.release_left = Mock()
    session.directory = None
    screens = Screens(frames)
    port.u, port.s = screens, session
    port.c = config(zzz_battle_mode='generic', zzz_preset_team=preset)
    port.proof = {'battles': []}
    port.current = {'attacks': 0}
    port.save = Mock()
    port.battle_setup()
    return port, log, clock


SETTLED = {'完成', '再来一次'}


def test_generic_battle_taps_until_success_page_and_never_holds(monkeypatch):
    port, log, clock = generic_port([set(), set(), SETTLED])
    monkeypatch.setattr(zzz_combat.time, 'monotonic', clock)
    port.press_attack()
    port.wait_settlement()
    assert port.current['state'] == 'attacking' and port.current['inputs']['specials'] >= 1
    assert log and all(entry[0] in ('tap', 'key') for entry in log)
    port.s.release_left.assert_not_called()


def test_generic_battle_failure_stops_without_retrying(monkeypatch):
    port, log, clock = generic_port([set(), {'挑战失败'}])
    monkeypatch.setattr(zzz_combat.time, 'monotonic', clock)
    port.press_attack()
    with pytest.raises(Attention, match='失败.*已停止按键'):
        port.wait_settlement()
    sent = len(log)
    assert sent > 0
    port.s.evidence.assert_called()


def test_generic_battle_stops_input_while_a_result_page_title_is_shown(monkeypatch):
    port, log, clock = generic_port([{'挑战结果'}] * 3 + [SETTLED])
    monkeypatch.setattr(zzz_combat.time, 'monotonic', clock)
    port.press_attack()
    port.wait_settlement()
    assert log == []      # the success page's buttons arrive after its title: no taps meanwhile


def counter(x, y):
    return Word('3/3', (x, y, 110, 36), .95)


def preset_port(cards, preset):
    port = object.__new__(MaterialPort)
    port.c = config(zzz_battle_mode='generic', zzz_preset_team=preset)
    port.battle_setup()
    image = np.zeros((1080, 1920, 3), dtype=np.uint8)
    port.s = SimpleNamespace(image=image, evidence=Mock(), key=Mock(), sleep=Mock(), click=Mock())
    port.u = SimpleNamespace(click=Mock(), wait=Mock(), read=Mock(), log=Mock(),
                             targets=lambda pattern, rect=None: cards if pattern == r'[0-3]/3' else [])
    return port


CARDS = [counter(1592, 133), counter(776, 420), counter(776, 133), counter(1594, 418), counter(778, 702)]


def test_preset_cards_are_ordered_row_by_row_left_then_right():
    order = [(w.box[0], w.box[1]) for w in preset_port(CARDS, 1).preset_cards()]
    assert order == [(776, 133), (1592, 133), (776, 420), (1594, 418), (778, 702)]


@pytest.mark.parametrize('number,x,y', [(1, 776, 133), (4, 1594, 418)])
def test_chosen_preset_card_header_is_clicked_then_confirmed_once(number, x, y):
    port = preset_port(CARDS, number)
    port.s.image[1010:1050, 1680:1790] = 255
    port.apply_preset()
    card = port.s.click.call_args.args[0]
    cx, cy = card.box[0] + card.box[2] / 2, card.box[1] + card.box[3] / 2
    assert x - 380 <= cx <= x - 300 and abs(cy - (y + 18)) <= 3
    port.u.click.assert_any_call('预备出战', (1600, 990, 1880, 1070))
    port.u.click.reset_mock()
    port.apply_preset()             # once per run
    port.u.click.assert_not_called()


def test_missing_preset_card_closes_the_list_and_stops_before_battle():
    port = preset_port(CARDS, 6)
    with pytest.raises(Attention, match='没有确认到第 6 支队伍'):
        port.apply_preset()
    port.s.key.assert_called_once_with(0x1B)
    port.s.click.assert_not_called()


def test_current_team_is_kept_when_no_preset_number():
    port = preset_port(CARDS, 0)
    port.apply_preset()
    port.u.click.assert_not_called()
