"""Game client resolution precheck and the rescaling-robust pixel checks it relies on."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native import session as session_module
from game_hub.native.session import Attention, Session, resolution_problem


def frame(width=1920, height=1080):
    return np.zeros((height, width, 3), dtype=np.uint8)


@pytest.mark.parametrize('raw', [(1920, 1080), (2560, 1440), (3840, 2160), (1366, 768), (session_module.MIN_CLIENT_WIDTH, 720)])
def test_any_16_9_client_at_or_above_the_floor_is_accepted(raw):
    assert resolution_problem(raw, frame()) is None


@pytest.mark.parametrize('raw,scaled', [((1920, 1200), (1920, 1200)), ((2560, 1080), (1920, 810)), ((1920, 1070), (1920, 1070))])
def test_other_aspect_ratios_are_refused_with_the_actual_size(raw, scaled):
    problem = resolution_problem(raw, frame(*scaled))
    assert '不是 16:9' in problem and f'{raw[0]}×{raw[1]}' in problem and '1920×1080' in problem


def test_a_client_below_the_floor_is_refused():
    problem = resolution_problem((session_module.MIN_CLIENT_WIDTH - 2, 1080 * (session_module.MIN_CLIENT_WIDTH - 2) // 1920),
                                 frame())
    assert '太低' in problem


def bare(images, raw=(1920, 1080)):
    s = object.__new__(Session)
    s.stopping, s.deadline, s.readonly = (lambda: False), float('inf'), False
    s.check = Mock()
    s.wait = lambda job: job
    shots = iter(images)
    s.controller = SimpleNamespace(resolution=raw, post_screencap=lambda: SimpleNamespace(
        succeeded=True, get=lambda: next(shots)))
    return s


def test_precheck_refuses_before_any_input(monkeypatch):
    s = bare([frame(1920, 1200)], raw=(1920, 1200))
    with pytest.raises(Attention, match='不是 16:9'):
        s.check_resolution()


def test_a_just_launched_game_may_settle_from_its_splash_window(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(session_module.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(session_module.time, 'sleep', lambda sec: clock.__setitem__(0, clock[0] + sec))
    s = bare([frame(1920, 1200), frame(1920, 1200), frame()])
    s.check_resolution(settle_seconds=60)
    assert s.check.call_count == 2
    s = bare([frame(1920, 1200)] * 100, raw=(1920, 1200))
    with pytest.raises(Attention, match='不是 16:9'):
        s.check_resolution(settle_seconds=5)


def test_red_stamina_cost_digits_are_still_found():
    from game_hub.native.batch import cost_digit_rect
    image = np.full((1080, 1920, 3), 228, dtype=np.uint8)
    for x in (1384, 1397):  # two red digits, stroke gray value ~125 after rescaling blur
        image[975:992, x:x + 9] = [90, 90, 215]
    assert cost_digit_rect(image) == (1381, 966, 1409, 1001)


def test_s_rank_gold_strip_is_found_through_a_desaturating_filter():
    import cv2
    from types import SimpleNamespace
    from game_hub.native.zzz_disc import DiscPort
    image = frame()
    image[534:544, 1349:1419] = [0, 178, 255]          # gold strip under the first settlement cell
    image[534:544, 1473:1543] = [255, 60, 150]         # purple A-rank strip
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV).astype(float)
    hsv[:, :, 1] *= .7
    filtered = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    for img in (image, filtered):
        assert [w.box for w in DiscPort.gold_rewards(SimpleNamespace(s=SimpleNamespace(image=img)))] == [(1359, 479, 50, 40)]


def test_the_endfield_launcher_window_is_not_held_to_the_game_resolution_rule():
    from game_hub.endfield_launcher import LauncherSession
    s = object.__new__(LauncherSession)
    s.controller = SimpleNamespace(post_screencap=Mock(side_effect=AssertionError('no capture needed')))
    s.check_resolution(settle_seconds=60)      # the 1280x730 launcher must not be refused before its own read()
    s.controller.post_screencap.assert_not_called()


def test_templates_and_screenshots_load_from_a_chinese_install_folder(tmp_path, monkeypatch):
    """cv2.imread silently fails on non-ASCII paths on Windows; a friend's install broke every template check."""
    import shutil
    from game_hub.native import battle, session as session_mod
    from game_hub.native.session import read_image
    assets = tmp_path / '绯英小助手' / 'assets' / 'native'
    shutil.copytree(session_mod.ASSETS / 'image', assets / 'image')
    shutil.copy(session_mod.ASSETS / 'starrail-battle.json', assets / 'starrail-battle.json')
    icon = assets / 'image' / 'sr_normal_world_ui_icon_01.png'
    assert read_image(icon) is not None and read_image(assets / 'missing.png') is None
    monkeypatch.setattr(session_mod, 'ASSETS', assets)
    monkeypatch.setattr(battle, 'ASSETS', assets)
    # The open-world icon is found on a frame that contains it.
    image = frame()
    template = read_image(icon)
    image[20:20 + template.shape[0], 1830:1830 + template.shape[1]] = template
    s = object.__new__(Session)
    s.image = image
    assert s.white_symbol('sr_normal_world_ui_icon_01', (1800, 0, 1910, 110))
    # The auto-battle state is decided from templates instead of always "unknown".
    import json
    spec = json.loads((assets / 'starrail-battle.json').read_text(encoding='utf8'))
    battle_frame = frame()
    for rect, name in ((spec['marker_rect'], spec['marker']), (spec['auto_rect'], spec['off'])):
        x1, y1, x2, y2 = rect
        battle_frame[y1:y2, x1:x2] = read_image(assets / 'image' / name)
    assert battle.auto_state(battle_frame) is False
