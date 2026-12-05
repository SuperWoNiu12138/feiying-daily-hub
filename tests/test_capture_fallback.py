"""Window connection falls back from Windows Graphics Capture, and an unset MaaEnd folder never marks the platform busy."""
import os
from pathlib import Path
from types import SimpleNamespace

import psutil
import pytest

from game_hub.adapters import tool_processes
from game_hub.catalog import Catalog
from game_hub.native.session import CAPTURE_METHODS, Attention, connect_window
from game_hub.store import Store


class FakeController:
    def __init__(self, method, works, frame=None):
        self.method, self.works, self.long_side, self.frame = method, works, None, frame

    def set_screenshot_target_long_side(self, side):
        self.long_side = side

    def post_connection(self):
        return SimpleNamespace(succeeded=self.method in self.works)

    def post_screencap(self):
        return SimpleNamespace(succeeded=self.frame is not None, get=lambda: self.frame)


def connect(tmp_path, works):
    made, log_dirs = [], []

    def factory(method):
        made.append(FakeController(method, works))
        return made[-1]
    result = connect_window(1, tmp_path, lambda job: job, factory=factory, log_dir=log_dirs.append)
    return result, made, log_dirs


def test_frame_pool_is_used_when_it_connects(tmp_path):
    (controller, method), made, log_dirs = connect(tmp_path, {'FramePool'})
    assert method == 'FramePool' and len(made) == 1 and controller.long_side == 1920
    assert log_dirs == []  # MaaFramework's log cannot be closed again, so a working connect never opens it


def test_a_failed_frame_pool_falls_back_to_print_window(tmp_path):
    (controller, method), made, log_dirs = connect(tmp_path, {'PrintWindow'})
    assert method == 'PrintWindow' and [c.method for c in made] == ['FramePool', 'PrintWindow']
    assert log_dirs == []


def test_all_captures_failing_are_retried_once_with_the_maa_log_on(tmp_path):
    log_dirs, made = [], []

    def factory(method):
        made.append(method)
        return FakeController(method, set())
    with pytest.raises(Attention, match='都失败了'):
        connect_window(1, tmp_path, lambda job: job, factory=factory, log_dir=log_dirs.append)
    assert log_dirs == [tmp_path / 'debug'] and made == list(CAPTURE_METHODS) * 2
    assert CAPTURE_METHODS == ('FramePool', 'PrintWindow', 'GDI')  # calibrated first; none takes the foreground


def test_capture_method_names_exist_in_maa():
    from maa.define import MaaWin32ScreencapMethodEnum
    for method in CAPTURE_METHODS:
        assert MaaWin32ScreencapMethodEnum[method]


def test_unset_maaend_folder_matches_no_process_in_the_working_directory(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    monkeypatch.chdir(Path(psutil.Process().exe()).parent)  # the interpreter itself runs from here
    assert Catalog(store).root is None
    assert os.getpid() not in {p.pid for p in tool_processes(Catalog(store).root)}
    assert Catalog(store).inspect()['path'] == ''


def test_a_chosen_method_is_used_alone_and_named_when_it_fails(tmp_path):
    made = []

    def factory(method):
        made.append(method)
        return FakeController(method, set())
    with pytest.raises(Attention, match='无法用 BitBlt 截取'):
        connect_window(1, tmp_path, lambda job: job, factory=factory, log_dir=lambda _: None, methods=('GDI',))
    assert made == ['GDI', 'GDI']  # the retry with the log on uses the same method, never another one


def test_default_capture_method_keeps_saved_profile_fingerprints():
    from game_hub.native.config import NativeConfig
    config = NativeConfig(game='zzz', game_path='C:/G/ZenlessZoneZero.exe')
    legacy = config.model_dump()
    legacy.pop('capture_method')
    assert NativeConfig(**legacy).digest() == config.digest()
    assert config.model_copy(update={'capture_method': 'PrintWindow'}).digest() != config.digest()
    with pytest.raises(ValueError):
        NativeConfig(game='zzz', capture_method='ScreenDC')  # takes the foreground: never offered


@pytest.mark.parametrize('brightness,used', [(0, None), (120, 'GDI')])
def test_bitblt_is_the_last_resort_and_a_black_frame_counts_as_failure(tmp_path, brightness, used):
    import numpy as np
    frame = np.full((1080, 1920, 3), brightness, np.uint8)
    factory = lambda m: FakeController(m, {'GDI'}, frame)
    if used is None:
        with pytest.raises(Attention, match='都失败了'):
            connect_window(1, tmp_path, lambda job: job, factory=factory, log_dir=lambda _: None)
    else:
        assert connect_window(1, tmp_path, lambda job: job, factory=factory, log_dir=lambda _: None)[1] == used
