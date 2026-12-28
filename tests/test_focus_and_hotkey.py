"""Stop hotkey and the 'stop fighting the user for the foreground' rule."""
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub import hotkey
from game_hub.native import session as session_module
from game_hub.native.session import Attention, Session


def bare_session(monkeypatch, clock, tmp_path, last_input):
    monkeypatch.setattr(session_module.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(session_module, 'last_input_time', lambda: last_input[0])
    s = Session.__new__(Session)
    s.focus = Mock()
    s.release_left = Mock()
    s.foreground_note = lambda: '（当前前台：explorer.exe「任务切换」）'
    s.platform_in_front = lambda: False
    s.directory = tmp_path
    return s


def test_alt_tab_out_pauses_at_once_and_never_grabs_the_window(monkeypatch, tmp_path):
    # Live 2026-11-05: the user Alt+Tabbed out and the game was taken back.
    clock, last_input = [100.0], [99.0]          # a key press one second before the loss was noticed
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    with pytest.raises(Attention, match='不再抢前台.*任务切换'):
        s._regain()
    s.focus.assert_not_called()
    assert s.release_left.called


def test_input_after_a_regain_pauses_the_next_loss(monkeypatch, tmp_path):
    clock, last_input = [100.0], [50.0]
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    s._regain()                                   # no input: a program took it, regained
    assert s.focus.call_count == 1
    last_input[0] = 105.0                         # the user clicks elsewhere afterwards
    clock[0] = 125.0                              # noticed 20 s later, still within 30 s of the regain
    with pytest.raises(Attention, match='不再抢前台'):
        s._regain()
    assert s.focus.call_count == 1


def test_programs_taking_the_window_are_regained_at_most_the_limit(monkeypatch, tmp_path):
    clock, last_input = [100.0], [50.0]          # nobody at the keyboard
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    for _ in range(session_module.PROGRAM_REGAIN_LIMIT):
        s._regain()
        clock[0] += 40
    assert s.focus.call_count == session_module.PROGRAM_REGAIN_LIMIT
    with pytest.raises(session_module.WindowContested, match='反复抢走'):    # skipped, never a pause for the user
        s._regain()
    events = (tmp_path / 'focus-events.jsonl').read_text(encoding='utf-8').splitlines()
    assert len(events) == session_module.PROGRAM_REGAIN_LIMIT + 1 and '"user_input": false' in events[0]


def test_our_own_input_is_not_taken_for_the_user(monkeypatch, tmp_path):
    clock, last_input = [100.0], [0.0]
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    s._sent()                                    # our click; GetLastInputInfo reports it
    last_input[0] = clock[0] + .1
    clock[0] += 3
    s._regain()                                  # a program took the window right after our click: regained
    assert s.focus.call_count == 1


def test_continue_resets_the_count(monkeypatch, tmp_path):
    clock, last_input = [100.0], [50.0]
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    for _ in range(session_module.PROGRAM_REGAIN_LIMIT):
        s._regain()
        clock[0] += 40
    s.reset_regain()                             # the user chose "continue"
    s._regain()
    assert s.focus.call_count == session_module.PROGRAM_REGAIN_LIMIT + 1


def test_platform_window_after_start_or_an_answer_hands_the_turn_to_the_game(monkeypatch, tmp_path):
    # Friend 2026-11-11: after choosing skip/continue in the platform, the next item paused at once
    # ('当前前台：GameDailyHub.exe「绯英小助手」', user_input true).
    clock, last_input = [100.0], [99.0]
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    s.platform_in_front = lambda: True
    s._regain()                                  # the run was just started from the platform: regained
    assert s.focus.call_count == 1 and s._program_regains == 0
    s._handoff = False                           # the game has been in front at an input since
    with pytest.raises(Attention, match='不再抢前台'):
        s._regain()                              # clicking the platform mid-run is the user's choice
    s.reset_regain()                             # the user answered a pause there (continue or skip)
    s._regain()
    assert s.focus.call_count == 2


def test_other_windows_right_after_an_answer_still_pause(monkeypatch, tmp_path):
    clock, last_input = [100.0], [99.0]
    s = bare_session(monkeypatch, clock, tmp_path, last_input)
    s.reset_regain()
    with pytest.raises(Attention, match='不再抢前台.*任务切换'):
        s._regain()                              # Alt+Tab to another program is never fought
    s.focus.assert_not_called()


def test_equipment_assist_never_regains():
    from game_hub.native.equipment_assist import AssistSession
    s = AssistSession.__new__(AssistSession)
    with pytest.raises(Attention, match='不会切换或抢占'):
        s._regain()
    with pytest.raises(Attention, match='不会切换或抢占'):
        s._regain()


def test_stop_all_cancels_queued_and_running_only():
    runs = [{'id': 'a', 'status': 'running', 'profile_name': '崩铁'},
            {'id': 'b', 'status': 'queued', 'profile_name': '绝区零'},
            {'id': 'c', 'status': 'succeeded', 'profile_name': '旧任务'}]
    store = SimpleNamespace(runs=lambda limit: runs, cancel=Mock(), setting=lambda key, default=None: None, set_setting=Mock())
    assert hotkey.stop_all(store) == ['崩铁', '绝区零']
    assert [call.args[0] for call in store.cancel.call_args_list] == ['a', 'b']
    assert hotkey.stop_all(SimpleNamespace(runs=lambda limit: runs[2:], cancel=Mock(), setting=lambda key, default=None: None,
                                           set_setting=Mock())) == []


class FakeUser32:
    def __init__(self, taken=(), presses=0):
        self.taken, self.presses, self.registered = set(taken), presses, []

    def RegisterHotKey(self, hwnd, ident, modifiers, key):
        if (modifiers & ~hotkey.MOD_NOREPEAT, key) in self.taken:
            return 0
        self.registered.append((ident, modifiers & ~hotkey.MOD_NOREPEAT, key))
        return 1

    def PeekMessageW(self, message, hwnd, low, high, remove):
        if self.presses:
            self.presses -= 1
            message._obj.wParam = hotkey.HOTKEY_ID
            return 1
        return 0

    def UnregisterHotKey(self, hwnd, ident):
        self.registered = [r for r in self.registered if r[0] != ident]


CTRL_ALT_S = (hotkey.MOD_CONTROL | hotkey.MOD_ALT, ord('S'))


def test_hotkey_press_runs_the_handler_and_unregisters_on_exit(monkeypatch):
    fake = FakeUser32(presses=1)
    monkeypatch.setattr(hotkey.ctypes, 'WinDLL', lambda *a, **k: fake)
    quitting = threading.Event()
    pressed = []

    def on_press():
        pressed.append(True)
        quitting.set()
    assert hotkey.listen(on_press, quitting) is True
    assert pressed == [True] and fake.registered == []
    assert hotkey.status()['active'] is False


def test_a_combination_taken_by_another_program_is_reported_not_fired(monkeypatch):
    monkeypatch.setattr(hotkey.ctypes, 'WinDLL', lambda *a, **k: FakeUser32(taken=[CTRL_ALT_S]))
    quitting = threading.Event()
    seen = []

    def source():
        seen.append(1)
        if len(seen) > 1:
            quitting.set()
        return hotkey.DEFAULT
    hotkey.listen(lambda: pytest.fail('must not fire'), quitting, source)
    assert '占用' in hotkey.status()['error']


def test_a_changed_setting_re_registers_the_new_combination(monkeypatch):
    fake = FakeUser32()
    monkeypatch.setattr(hotkey.ctypes, 'WinDLL', lambda *a, **k: fake)
    clock = [0.0]
    monkeypatch.setattr(hotkey.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(hotkey.time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + 1))
    specs = iter([hotkey.DEFAULT, {**hotkey.DEFAULT, 'alt': False, 'key': 'F9'}])
    quitting = threading.Event()
    states = []

    def source():
        try:
            return next(specs)
        except StopIteration:
            states.append(list(fake.registered))
            quitting.set()
            return {**hotkey.DEFAULT, 'alt': False, 'key': 'F9'}
    hotkey.listen(lambda: None, quitting, source)
    assert states[0] == [(hotkey.HOTKEY_ID, hotkey.MOD_CONTROL, 0x78)]


def test_combinations_must_include_ctrl_or_alt_and_a_supported_key():
    assert hotkey.label(hotkey.normalize({'ctrl': True, 'key': 'f5'})) == 'Ctrl+F5'
    assert hotkey.label(hotkey.normalize({'alt': True, 'shift': True, 'key': 'q'})) == 'Alt+Shift+Q'
    with pytest.raises(ValueError, match='Ctrl 或 Alt'):
        hotkey.normalize({'shift': True, 'key': 'S'})
    with pytest.raises(ValueError, match='只能使用'):
        hotkey.normalize({'ctrl': True, 'key': 'Esc'})


def test_save_checks_availability_and_api_reports_the_label(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    fake = FakeUser32(taken=[(hotkey.MOD_CONTROL, 0x78)])
    monkeypatch.setattr(hotkey.ctypes, 'WinDLL', lambda *a, **k: fake)
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.get('/api/stop-hotkey').json()['label'] == 'Ctrl+Alt+S'
        taken = client.put('/api/stop-hotkey', json={'ctrl': True, 'key': 'F9'})
        assert taken.status_code == 400 and '占用' in taken.json()['detail']
        assert client.put('/api/stop-hotkey', json={'shift': True, 'key': 'S'}).status_code == 400
        saved = client.put('/api/stop-hotkey', json={'ctrl': True, 'shift': True, 'key': 'x'})
        assert saved.status_code == 200 and saved.json()['label'] == 'Ctrl+Shift+X'
        assert client.get('/api/stop-hotkey').json()['label'] == 'Ctrl+Shift+X'
    assert fake.registered == []                       # the availability probe is released again
