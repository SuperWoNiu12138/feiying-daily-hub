"""检测运行环境: read-only verdicts on window, capture, resolution, recognition margin, brightness and HDR."""
import json
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest

from game_hub.native import envcheck
from game_hub.native.config import NativeConfig
from game_hub.native.session import Attention, Word


class FakeSession:
    """Read-only stand-in: frames come from a list, inputs are forbidden."""

    def __init__(self, frames, *, resolution=(1920, 1080), method='FramePool', words=(), anchor=.95):
        self.frames, self.resolution, self.capture_method = list(frames), resolution, method
        self.controller = SimpleNamespace(post_screencap=self.capture, resolution=resolution)
        self.words, self.anchor = list(words), anchor
        self.pid, self.hwnd, self.image, self.closed, self.evidenced = 4242, 7, None, False, []

    def capture(self):
        image = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
        return SimpleNamespace(succeeded=image is not None, get=lambda: image)

    def wait(self, job):
        return job

    def read(self):
        self.image = self.frames[0]
        self.last_words = self.words
        return self.words

    def white_symbol(self, name, region, threshold=.85):
        return [Word(name, (1850, 20, 40, 40), self.anchor)] if self.anchor >= threshold else []

    def template(self, name, region=None, threshold=.9):
        return [Word(name, (1790, 40, 60, 60), self.anchor)] if self.anchor >= threshold else []

    def evidence(self, name):
        self.evidenced.append(name)

    def close(self):
        self.closed = True

    def __getattr__(self, name):
        if name in ('click', 'key', 'focus', 'swipe', 'hold_key'):
            raise AssertionError('environment check must not send input: ' + name)
        raise AttributeError(name)


def world(peak=255):
    image = np.full((1080, 1920, 3), 60, np.uint8)
    image[20:60, 1850:1890] = peak  # HUD icons and UI text are the brightest pixels
    image[1000:1030, 100:400] = peak
    return image


def run(tmp_path, session, game='starrail', hdr=False):
    config = NativeConfig(game=game, game_path='C:/Games/Game.exe', window_title='崩坏：星穹铁道')
    result = envcheck.check(config, tmp_path, session_factory=lambda *a, **k: session,
                            hdr=lambda hwnd: hdr, sleep=lambda s: None)
    return result, {i['key']: i for i in result['items']}


def test_healthy_world_screen_is_all_ok(tmp_path):
    session = FakeSession([world()], words=[Word('导航', (1700, 30, 60, 30), .99)])
    result, items = run(tmp_path, session)
    assert result['status'] == 'ok' and all(i['status'] == 'ok' for i in result['items'])
    assert items['anchor']['value'].startswith('HUD 图标 0.95')
    assert session.closed and session.evidenced == ['env-check']
    saved = json.loads((tmp_path / 'env-check-result.json').read_text(encoding='utf-8'))
    assert saved['status'] == 'ok' and '未发送任何游戏输入' in saved['message']


def test_dim_low_res_fallback_and_hdr_are_reported_as_warnings(tmp_path):
    session = FakeSession([world(216)], resolution=(1600, 900), method='PrintWindow', anchor=.87,
                          words=[Word('导航', (1700, 30, 60, 30), .99)])
    result, items = run(tmp_path, session, hdr=True)
    assert result['status'] == 'warn'
    assert items['capture']['status'] == 'info' and 'PrintWindow' in items['capture']['value']
    assert items['resolution']['status'] == 'warn' and '1600×900' in items['resolution']['value']
    assert items['anchor']['status'] == 'warn' and '余量偏小' in items['anchor']['advice']
    assert items['brightness']['status'] == 'warn' and '216/255' in items['brightness']['value']
    assert items['hdr']['status'] == 'warn'


def test_brightest_of_several_frames_counts_so_a_fade_in_does_not_warn(tmp_path):
    session = FakeSession([world(100), world(255), world(120)], words=[Word('导航', (1700, 30, 60, 30), .99)])
    _, items = run(tmp_path, session)
    assert items['brightness']['status'] == 'ok'


def test_not_on_world_skips_margin_and_brightness(tmp_path):
    session = FakeSession([world()], anchor=.4, words=[Word('开拓等级', (300, 100, 120, 30), .99)])
    result, items = run(tmp_path, session)
    assert items['page']['status'] == 'warn' and '大世界' in items['page']['advice']
    assert items['anchor']['status'] == items['brightness']['status'] == 'info'


@pytest.mark.parametrize('frame,resolution,key', [
    (np.zeros((1080, 1920, 3), np.uint8), (1920, 1080), 'frame'),
    (np.full((1080, 1440, 3), 200, np.uint8), (1440, 1080), 'resolution'),
])
def test_black_or_wrong_shape_frames_fail(tmp_path, frame, resolution, key):
    result, items = run(tmp_path, FakeSession([frame], resolution=resolution))
    assert result['status'] == 'fail' and items[key]['status'] == 'fail'


def test_missing_window_fails_with_advice(tmp_path):
    def missing(*args, **kwargs):
        raise Attention('没有找到唯一的游戏窗口，请启动游戏后在配置中重新识别窗口')
    config = NativeConfig(game='zzz', game_path='C:/Games/Game.exe')
    result = envcheck.check(config, tmp_path, session_factory=missing, hdr=lambda h: False)
    assert result['status'] == 'fail' and result['items'][0]['key'] == 'window'
    assert '管理员' in result['items'][0]['advice']


def test_zzz_uses_the_function_menu_anchor(tmp_path):
    session = FakeSession([world()], anchor=.95)
    result, items = run(tmp_path, session, game='zzz')
    assert items['page']['status'] == 'ok' and items['anchor']['value'].startswith('功能导览图标 0.95')


def test_api_refuses_while_queue_busy_and_exposes_last_result(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    from game_hub.store import Store
    body = NativeConfig(game='zzz', game_path='C:/Games/Game.exe').model_dump()
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.get('/api/native/zzz/env-check').json() is None
        assert client.post('/api/native/zzz/env-check', json={**body, 'game_path': ''}).status_code == 400
        monkeypatch.setattr(Store, 'runs', lambda self, limit=50: [{'status': 'running'}])
        assert client.post('/api/native/zzz/env-check', json=body).status_code == 409
        monkeypatch.setattr(Store, 'runs', lambda self, limit=50: [])
        monkeypatch.setattr(envcheck, 'check', lambda config, directory: envcheck.finish(directory, 'zzz', []))
        assert client.post('/api/native/zzz/env-check', json=body).json()['status'] == 'ok'
        assert client.get('/api/native/zzz/env-check').json()['status'] == 'ok'


def test_diagnostics_bundle_carries_the_last_env_check(tmp_path, monkeypatch):
    from game_hub import diagnostics
    from game_hub.store import Store
    data = tmp_path / 'data'
    store = Store(data)
    monkeypatch.setattr(store, 'runs', lambda limit: [])
    envcheck.finish(data / 'native-inspect' / 'starrail', 'starrail',
                    [envcheck.item('hdr', 'Windows HDR', 'warn', '已开启')])
    with zipfile.ZipFile(diagnostics.export(store, data, tmp_path / 'out')) as zf:
        assert json.loads(zf.read('env-check/starrail.json'))['items'][0]['value'] == '已开启'
