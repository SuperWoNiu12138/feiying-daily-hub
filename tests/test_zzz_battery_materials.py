"""以太电池 crafting/sweeps on simulation-room material stages (user, 2026-11-05: 其他本也可以用)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.config import NativeConfig
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_material import MaterialPort
from game_hub.native.zzz_power import BatteryState, clear_battery

TARGET = 'zzz:skill:heating-test'


def material_port(words):
    port = MaterialPort.__new__(MaterialPort)
    port.s = SimpleNamespace(click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(), directory=None,
                             ocr_region=Mock(return_value=[]))
    port.u = UI(port.s, 'zzz', Mock())
    port.u.read = Mock(); port.u.wait = Mock(); port.u.click = Mock()
    port.u.words = words
    port.entry = Mock(return_value=True)
    port.proof = {'battles': []}; port.save = Mock()
    return port


# Bottom row of a live material page (2026-10, navigation-zzz-material-8d75ae5c1ecbe5d9): the count's box takes
# in the battery icon and reads .865.
MATERIAL_ROW = [Word(' 205', (1106, 1006, 88, 44), .865), Word('自动战斗', (1268, 1010, 108, 36), .996),
                Word('38/60', (1516, 1014, 76, 30), .999), Word('下一步', (1698, 1014, 76, 28), 1)]


def test_material_battery_count_rereads_only_the_digits():
    port = material_port(MATERIAL_ROW)
    port.s.ocr_region.return_value = [Word('205', (1146, 1012, 48, 32), 1.0)]
    assert port.entry_batteries() == 205
    port.s.ocr_region.assert_called_once_with(MaterialPort.BATTERY_TIGHT_RECT)


def test_material_battery_count_stops_when_the_digits_stay_unclear():
    port = material_port(MATERIAL_ROW)
    port.s.ocr_region.return_value = [Word('205', (1146, 1012, 48, 32), .9)]
    with pytest.raises(Attention, match='以太电池数量无法确认'):
        port.entry_batteries()


def test_material_sweep_button_is_the_one_right_of_the_count():
    port = material_port(MATERIAL_ROW)
    port.battery_navigate = Mock()
    port.u.words = MATERIAL_ROW
    port.close_to_entry = Mock()
    port.sweep_probe()
    port.battery_navigate.assert_called_once_with()
    port.s.click.assert_called_once_with(MATERIAL_ROW[1])


def test_material_sweep_spends_one_battery_and_never_filters():
    port = material_port([])
    port.c = SimpleNamespace()                     # no equipment settings are read on a material stage
    port.entry_batteries = Mock(side_effect=[205, 204])
    dialog = [Word('选择使用次数', (640, 307, 180, 34), 1), Word('以太电池×205', (792, 434, 204, 28), .999),
              Word('消耗数量×1', (892, 597, 120, 28), 1), Word('前往合成', (762, 738, 112, 34), 1),
              Word('自动战斗', (1048, 736, 110, 36), 1)]
    port.open_sweep_dialog = Mock(side_effect=lambda navigate=True: setattr(port.u, 'words', dialog))
    port.close_to_entry = Mock()
    port.sweep_filtered(1)
    assert port.u.click.call_args.args[0] == '自动战斗'
    assert port.proof['sweeps'] == [{'index': 1, 'batteries_before': 205, 'state': 'returned', 'batteries_after': 204}]


def test_material_sweep_stops_when_the_count_does_not_drop_by_one():
    port = material_port([])
    port.entry_batteries = Mock(side_effect=[205, 205])
    dialog = [Word('选择使用次数', (640, 307, 180, 34), 1), Word('以太电池×205', (792, 434, 204, 28), .999),
              Word('消耗数量×1', (892, 597, 120, 28), 1), Word('前往合成', (762, 738, 112, 34), 1),
              Word('自动战斗', (1048, 736, 110, 36), 1)]
    port.open_sweep_dialog = Mock(side_effect=lambda navigate=True: setattr(port.u, 'words', dialog))
    port.close_to_entry = Mock()
    with pytest.raises(Attention, match='不是减少1'):
        port.sweep_filtered(1)


def config(**changes):
    return NativeConfig(game='zzz', tasks=['power'], stage=TARGET, zzz_hold_attack_confirmed=True, **changes)


def battery_fixture(battery, phase):
    state = {'battery': battery, 'battles': 0}
    session = SimpleNamespace(check=Mock(), sleep=Mock(), release_left=Mock())

    def start():
        state['battery'] -= 60
        state['battles'] += 1

    def battery_phase():
        state['battery'] -= phase[2]
        return phase[:2]
    port = SimpleNamespace(
        navigate=Mock(), read_battery=lambda: BatteryState(TARGET, state['battery'], 60), start=start,
        wait_battle_ready=Mock(), assert_battle=Mock(), press_attack=Mock(), wait_settlement=Mock(),
        assert_settlement=Mock(), filter_settlement=Mock(), return_to_challenge=Mock(),
        battery_phase=Mock(side_effect=battery_phase))
    return port, session, state


def test_crafting_and_sweeping_first_then_nothing_left_ends_the_run():
    port, session, state = battery_fixture(320, (5, 4, 300))
    result = clear_battery(port, session, config(zzz_craft_batteries=True, zzz_battery_sweep=True), Mock())
    assert result == '合成以太电池 5 个，扫荡 4 次；剩余电量不足一场，结束'
    assert state['battles'] == 0


def test_power_left_after_the_battery_phase_is_fought():
    port, session, state = battery_fixture(250, (0, 0, 0))
    result = clear_battery(port, session, config(zzz_battery_sweep=True), Mock())
    assert state == {'battery': 10, 'battles': 4}
    assert result.startswith('合成以太电池 0 个，扫荡 0 次；已确认完成 4 场')


def test_switches_off_or_single_battle_calibration_skip_the_battery_phase():
    port, session, _ = battery_fixture(250, (0, 0, 0))
    clear_battery(port, session, config(), Mock())
    port.battery_phase.assert_not_called()
    port, session, _ = battery_fixture(250, (0, 0, 0))
    clear_battery(port, session, config(zzz_battery_sweep=True), Mock(), max_battles=1)
    port.battery_phase.assert_not_called()


def test_switches_are_accepted_for_material_stages_and_refused_outside_zzz():
    assert config(zzz_craft_batteries=True, zzz_battery_sweep=True).zzz_battery_sweep
    with pytest.raises(ValueError, match='以太电池'):
        NativeConfig(game='starrail', zzz_battery_sweep=True)


def test_material_stages_take_only_the_battery_calibrations(monkeypatch):
    from game_hub.native.runtime import WindowsEngine
    engine = WindowsEngine.__new__(WindowsEngine)
    engine.c = config()
    engine.ui = Mock()
    with pytest.raises(Attention, match='材料本只支持以太电池校准'):
        engine.check_zzz_disc('single')
    calls = []
    monkeypatch.setattr(MaterialPort, '__init__', lambda self, ui, c: None)
    monkeypatch.setattr(MaterialPort, 'sweep_probe', lambda self: calls.append('probe') or 'ok')
    assert engine.check_zzz_disc('sweep_probe') == 'ok' and calls == ['probe']
