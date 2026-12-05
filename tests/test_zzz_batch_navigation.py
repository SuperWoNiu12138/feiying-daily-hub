from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.config import NativeConfig
from game_hub.native.runtime import WindowsEngine
from game_hub.native.session import Attention, Word
from game_hub.native.stages import validate_navigation_stages
from game_hub.native.zzz_power import stage_catalog as zzz_catalog


def zzz_values(category, count):
    return [s['value'] for s in zzz_catalog()['stages'] if s['category'] == category][:count]


def test_zzz_stage_lists_validate_by_game_and_catalog():
    discs, skills = zzz_values('驱动盘', 2), zzz_values('技能材料', 2)
    validate_navigation_stages(discs + skills, 'zzz')
    with pytest.raises(ValueError):
        validate_navigation_stages(discs + ['sr:a1a6cc12ebdddce7'])
    with pytest.raises(ValueError):
        validate_navigation_stages(discs, 'starrail')
    with pytest.raises(ValueError):
        validate_navigation_stages(['zzz:weekly:unknown'], 'zzz')


def engine(tmp_path, monkeypatch, calls, fail=None):
    s = SimpleNamespace(directory=tmp_path, check=Mock(), evidence=Mock(), read=lambda: [])
    eng = object.__new__(WindowsEngine)
    eng.s, eng.c, eng.log = s, NativeConfig(game='zzz'), lambda _: None
    eng.ui = SimpleNamespace(read=Mock(), world=lambda: True, targets=lambda *a: [], back_world=Mock(),
                             ready=Mock(), zzz_disc_entry=lambda: False)

    class Route:
        def __init__(self, ui):
            pass

        def navigate_power(self, value, origin=None, adjust_preset=True, open_team=True):
            assert not (adjust_preset and open_team)  # verification never edits presets or opens the team
            calls.append((value, origin))
            if value == fail:
                raise Attention('stop here')
            return 'ok'

        def leave_unsaved_editor(self):
            return False

        def _return_world(self):
            calls.append(('return', None))

    monkeypatch.setattr('game_hub.native.zzz.ZZZ', Route)
    return eng


def test_zzz_batch_navigates_materials_from_street_then_discs(tmp_path, monkeypatch):
    calls = []
    discs, skills = zzz_values('驱动盘', 2), zzz_values('技能材料', 2)
    eng = engine(tmp_path, monkeypatch, calls)
    assert '4 个' in eng.navigate_stages(discs[:1] + skills + discs[1:])
    assert calls == [(skills[0], 'world'), (skills[1], 'world'), (discs[0], None), (discs[1], None)]


def test_zzz_batch_stops_at_first_unknown_state(tmp_path, monkeypatch):
    calls = []
    skills = zzz_values('技能材料', 3)
    eng = engine(tmp_path, monkeypatch, calls, fail=skills[1])
    with pytest.raises(Attention):
        eng.navigate_stages(skills)
    assert [c[0] for c in calls] == skills[:2]
    import json
    record = json.loads((tmp_path / 'navigation-stages.json').read_text(encoding='utf-8'))
    assert [r['status'] for r in record] == ['succeeded', 'needs_attention']


def test_material_verification_never_opens_card_editor_for_non_sixty_preset(monkeypatch):
    from game_hub.native import zzz as zzz_module
    from game_hub.native.ui import UI
    target = next(s for s in zzz_catalog()['stages'] if s['category'] == '基础材料')
    words = [Word(target['name'], (1164, 742, 98, 28), .99), Word('共计1轮敌袭', (856, 150, 210, 40), .99),
             Word('35/100', (1516, 1014, 76, 30), .99)]
    s = SimpleNamespace(click=Mock(), evidence=Mock(), image=None, read=lambda: words)
    ui = UI(s, 'zzz', lambda _: None)
    ui.words = words
    monkeypatch.setattr(zzz_module, 'selected_preset', lambda image, words, **_: target['name'])
    message = zzz_module.ZZZ(ui).configure_material(target, adjust_preset=False)
    assert '100 电量' in message and '未修改预设' in message
    s.click.assert_not_called()


EDITOR = [Word('随机怪物卡', (602, 136, 100, 28), .99), Word('保存方案', (1670, 1012, 108, 34), .99)]
MATERIAL = [Word('随机敌人', (380, 1014, 90, 30), .99), Word('35/60', (1516, 1014, 76, 30), .99)]


def editor_route(frames, monkeypatch):
    import itertools
    from game_hub.native import ui as ui_module, zzz as zzz_module
    from game_hub.native.ui import UI
    clock = itertools.count(0, .5)
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda: next(clock))
    frames = iter(frames)
    s = SimpleNamespace(read=lambda: next(frames), click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock())
    return zzz_module.ZZZ(UI(s, 'zzz', lambda _: None)), s


def test_unchanged_editor_is_left_with_escape(monkeypatch):
    route, s = editor_route([EDITOR, MATERIAL], monkeypatch)
    assert route.leave_unsaved_editor()
    s.key.assert_called_once_with(0x1B)
    s.click.assert_not_called()


def test_editor_save_prompt_chooses_only_the_discard_option(monkeypatch):
    prompt = [Word('是否保存修改？', (800, 450, 300, 40), .99), Word('不保存', (700, 700, 100, 30), .99),
              Word('保存', (1100, 700, 80, 30), .99)]
    route, s = editor_route([EDITOR, prompt, MATERIAL], monkeypatch)
    assert route.leave_unsaved_editor()
    assert [c.args[0].text for c in s.click.call_args_list] == ['不保存']


def test_unknown_prompt_after_leaving_editor_stops_without_clicking(monkeypatch):
    unknown = [Word('确认', (900, 700, 80, 30), .99)]
    route, s = editor_route([EDITOR] + [unknown] * 60, monkeypatch)
    with pytest.raises(Attention):
        route.leave_unsaved_editor()
    s.click.assert_not_called()


def test_no_editor_means_no_input(monkeypatch):
    route, s = editor_route([MATERIAL], monkeypatch)
    assert not route.leave_unsaved_editor()
    s.key.assert_not_called()


def test_offscreen_selected_preset_is_treated_as_not_selected():
    import numpy as np
    from game_hub.native.zzz import selected_preset
    image = np.zeros((1080, 1920, 3), np.uint8)
    assert selected_preset(image, [], allow_none=True) is None
    with pytest.raises(Attention):
        selected_preset(image, [])


def test_low_battery_never_presses_next_or_opens_refill():
    from game_hub.native.zzz_disc import DiscPort
    disc = next(s['value'] for s in zzz_catalog()['stages'] if s['category'] == '驱动盘')
    port = object.__new__(DiscPort)
    port.u = SimpleNamespace(click=Mock())
    port.s = SimpleNamespace(directory=None)
    port.target = {'power': 60}
    port.proof = {}
    port.save = Mock()
    port.read_battery = Mock(return_value=SimpleNamespace(available=40))
    with pytest.raises(Attention, match='电量不足'):
        port.open_team()
    port.u.click.assert_not_called()


def test_refill_prompt_is_only_ever_cancelled(monkeypatch):
    import itertools
    from game_hub.native import ui as ui_module
    from game_hub.native.ui import UI
    from game_hub.native.zzz_disc import cancel_refill_prompt
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda c=itertools.count(0, .5): next(c))
    prompt = [Word('恢复电量', (904, 360, 112, 30), .99), Word('取出等量储备电量', (870, 410, 180, 26), .99),
              Word('取消', (800, 765, 54, 28), .99), Word('确认', (1104, 765, 54, 28), .99)]
    frames = iter([[]])
    s = SimpleNamespace(read=lambda: next(frames), click=Mock(), evidence=Mock(), sleep=Mock(), key=Mock())
    ui = UI(s, 'zzz', lambda _: None)
    ui.words = prompt
    assert cancel_refill_prompt(ui)
    assert [c.args[0].text for c in s.click.call_args_list] == ['取消']
    ui.words = [Word('确认', (1104, 765, 54, 28), .99)]
    assert not cancel_refill_prompt(ui)
