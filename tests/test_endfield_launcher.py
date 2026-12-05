import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from game_hub.endfield_launcher import ensure_game, launch_spec, page_action
from game_hub.native.session import Attention, Cancelled, Word


def start_target(words, width, height, logo_words=()):
    """The page's unique ready-to-play button, as ensure_game acts on it."""
    action = page_action(words, width, height, logo_words)
    return action[1] if action and action[0] == 'start' else None


@pytest.fixture
def launch_context(hub, tmp_path, monkeypatch):
    path = hub.catalog.root / 'config/mxu-MaaEnd.json'
    class FakeMxu:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def find(self): return None
    monkeypatch.setattr('game_hub.maa_current.MxuClient', FakeMxu)
    folder = tmp_path / 'Official'
    game = folder / 'games' / 'Endfield Game' / 'Endfield.exe'
    game.parent.mkdir(parents=True)
    game.touch()
    launcher = folder / 'Launcher.exe'
    launcher.touch()
    config = json.loads(path.read_text())
    config['lastActiveInstanceId'] = 'daily'
    config['instances'][0]['savedDevice'] = {'connectedProgramPath': str(game), 'windowName': 'Endfield'}
    config['instances'][0]['preActions'] = [{'enabled': True, 'program': str(game), 'skipIfRunning': True}]
    path.write_text(json.dumps(config))
    hub.store.set_setting('endfield_launcher_path', str(launcher))
    return hub, path, FakeMxu, launcher, game


def test_launcher_spec_keeps_maa_settings_and_rejects_unsafe_direct_preaction(launch_context):
    hub, path, _, launcher, game = launch_context
    before = path.read_bytes()
    assert launch_spec(hub.catalog, 'daily') == (launcher, game, 'Endfield')
    assert path.read_bytes() == before
    config = json.loads(before)
    config['instances'][0]['preActions'][0]['skipIfRunning'] = False
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match='运行中跳过'):
        launch_spec(hub.catalog, 'daily')


def test_start_target_requires_owned_game_page_unique_ready_button():
    title = Word('明日方舟：终末地', (20, 20, 300, 50), .99)
    button = Word('开始游戏', (1500, 800, 200, 60), .99)
    assert start_target([title, button], 1920, 1080) == button
    assert start_target([button], 1920, 1080) is None
    assert start_target([title, button, button], 1920, 1080) is None
    assert start_target([title, Word('开始游戏', button.box, .94)], 1920, 1080) is None
    # An update is no longer a stop (user, 2026-10-28): the page asks for its update button instead.
    update = Word('更新游戏', (20, 300, 100, 30), .99)
    assert start_target([title, button, update], 1920, 1080) is None
    assert page_action([title, button, update], 1920, 1080) == ('update', update)
    # The header's account button reads 登录 when no one signed in to the launcher; the game still starts.
    assert page_action([title, button, Word('登录', (1500, 60, 60, 30), .99)], 1920, 1080) == ('start', button)
    # Signing in where the page's button belongs is what blocks the game.
    for words in ([title, Word('登录', (1500, 900, 120, 40), .99)], [title, button, Word('立即登录', (1500, 1000, 120, 40), .99)]):
        with pytest.raises(Attention, match='登录'):
            page_action(words, 1920, 1080)


def run_ensure(launch_context, ready, stopping=lambda: False, mutate=None):
    hub, _, _, _, _ = launch_context
    run = hub.submit_current('probe', launch_only=True)['run']
    snapshot = hub.store.run(run['id'], internal=True)['snapshot']
    clock = [0]
    calls = []
    class Port:
        def __init__(self, *_): pass
        def ready(self): return ready(clock[0])
        def launch(self): calls.append('launcher')
        def click_start(self): calls.append('start-game');return True
        def close(self): calls.append('close-observer')
    def sleep(amount):
        clock[0] += amount
        if mutate: mutate(hub)
    ensure_game(hub.catalog, snapshot, stopping, calls.append, Path('unused'),
                port_factory=Port, clock=lambda: clock[0], sleep=sleep)
    return calls


def test_existing_game_reused_without_launching_any_exe(launch_context):
    calls = run_ensure(launch_context, lambda _: True)
    assert 'launcher' not in calls and 'start-game' not in calls
    assert calls[-1] == 'close-observer'


def test_launcher_clicked_once_then_waits_stable_game(launch_context):
    calls = run_ensure(launch_context, lambda now: now >= 3)
    assert calls.count('launcher') == calls.count('start-game') == 1
    assert calls[-1] == 'close-observer'


def test_cancel_and_setting_change_cannot_start_maa(launch_context):
    with pytest.raises(Cancelled):
        run_ensure(launch_context, lambda _: False, stopping=lambda: True)
    # Fresh request key in a separate fixture isn't needed: no execution occurs
    # before configuration validation, and the original immutable snapshot wins.
    with pytest.raises(Attention, match='路径已变化'):
        run_ensure(launch_context, lambda _: False,
                   mutate=lambda hub: hub.store.set_setting('endfield_launcher_path', 'changed'))


def test_launcher_click_retries_when_foreground_not_yet_ready(tmp_path):
    from game_hub.endfield_launcher import LauncherPort
    port = LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path, lambda: False)
    class Session:
        def read(self): raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
    port.session = Session()
    assert port.click_start() is False
    assert '前台' in port.focus_error
    class Other:
        def read(self): raise Attention('官方启动器截屏失败')
    port.session = Other()
    with pytest.raises(Attention, match='截屏'):
        port.click_start()


def test_start_target_accepts_the_logo_subtitle_when_the_stylized_title_splits():
    # Live 2026-10-26 launcher 1.6.0: the whole-window read gave '明日方舟' + '地' and never '终末地';
    # an OCR inside the logo region reads the small 'ARKNIGHTS / ENDFIELD' lines at 1.0.
    from game_hub.endfield_launcher import logo_region
    words = [Word('明日方舟', (260, 119, 64, 29), .999), Word('地', (248, 188, 92, 93), 1.0),
             Word('《云·终末地》正式上线，新增网页版！', (656, 908, 310, 26), .989),
             Word('开始游戏', (1564, 940, 102, 33), 1.0)]
    logo = [Word('ARKNIGHTS', (331, 250, 62, 16), 1.0), Word('ENDFIELD', (331, 259, 62, 16), 1.0)]
    assert start_target(words, 1920, 1103) is None
    assert start_target(words, 1920, 1103, logo) == words[-1]
    assert logo_region(1920, 1103) == (192, 88, 480, 330)
    # Another game's page (e.g. Arknights) or a weak subtitle never identifies Endfield.
    assert start_target(words, 1920, 1103, logo[:1]) is None
    assert start_target(words, 1920, 1103, [logo[0], Word('ENDFIELD', logo[1].box, .9)]) is None
    update = Word('更新游戏', (1500, 1000, 100, 30), .99)
    assert page_action(words + [update], 1920, 1103, logo) == ('update', update)


def test_open_launcher_on_the_endfield_page_is_clicked_without_relaunching(launch_context):
    hub, _, _, _, _ = launch_context
    run = hub.submit_current('probe-open', launch_only=True)['run']
    snapshot = hub.store.run(run['id'], internal=True)['snapshot']
    for already_open in (True, False):
        clock = [0]
        calls = []
        class Port:
            def __init__(self, *_): pass
            def ready(self): return clock[0] >= 3
            def launch(self): calls.append('launcher')
            def click_start_if_open(self): calls.append('reuse'); return already_open
            def click_start(self): calls.append('start-game'); return True
            def close(self): calls.append('close-observer')
        def sleep(amount): clock[0] += amount
        ensure_game(hub.catalog, snapshot, lambda: False, calls.append, Path('unused'),
                    port_factory=Port, clock=lambda: clock[0], sleep=sleep)
        if already_open:
            assert 'launcher' not in calls and 'start-game' not in calls
        else:
            assert calls.count('launcher') == calls.count('start-game') == 1
        assert calls.count('reuse') == 1 and calls[-1] == 'close-observer'


def test_click_attempts_are_traced_with_their_reason(tmp_path):
    import json
    from game_hub.endfield_launcher import LauncherPort
    port = LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path / 'run', lambda: False)
    class Session:
        def read(self): raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
    port.session = Session()
    assert port.click_start() is False
    lines = [json.loads(line) for line in (tmp_path / 'run' / 'launcher-trace.jsonl').read_text(encoding='utf-8').splitlines()]
    assert lines[0]['outcome'] == 'focus-failed' and '前台' in lines[0]['reason'] and lines[0]['t'] >= 0


def test_one_launcher_window_shared_by_two_processes_is_one_candidate(tmp_path, monkeypatch):
    # Live 2026-10-26 13:03: two processes of the same launcher EXE made one window count twice.
    from types import SimpleNamespace
    import game_hub.endfield_launcher as module
    games = tmp_path / '1.6.0' / 'Games.exe'
    games.parent.mkdir()
    games.write_bytes(b'x')
    procs = [SimpleNamespace(info={'name': 'Games.exe', 'exe': str(games)}) for _ in range(2)]
    monkeypatch.setattr(module.psutil, 'process_iter', lambda *_: procs)
    window = SimpleNamespace(hwnd=11, window_name='鹰角启动器')
    windows = [window]
    monkeypatch.setattr(module, 'game_windows', lambda path, title: ([(w, 1) for w in windows], False))
    created = []
    class Session:
        def __init__(self, config, *a, **k): created.append(config.window_title)
        def read(self): raise Attention('游戏窗口不在前台，自动切回未成功，已停止输入')
    monkeypatch.setattr(module, 'LauncherSession', Session)
    port = module.LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path / 'run', lambda: False)
    assert port.click_start() is False and created == ['鹰角启动器']
    windows.append(SimpleNamespace(hwnd=12, window_name='鹰角启动器'))
    port.session = None
    with pytest.raises(Attention, match='不唯一'):
        port.click_start()


def test_launcher_without_an_account_still_starts_endfield():
    # Friend's launcher, 2026-10-28 (3840x2160 screen, photo): 登录 in the header, a sign-in QR card at the
    # right edge, and 开始游戏 at the bottom right. v1.0.17-1.0.19 stopped here although the game starts.
    width, height = 2736, 1584
    words = [Word('明日方舟', (110, 110, 90, 30), .99), Word('登录', (1920, 50, 70, 40), .99),
             Word('扫码登录', (2200, 1000, 120, 30), .97), Word('开始游戏', (2280, 1380, 150, 50), .99)]
    logo = [Word('ARKNIGHTS', (0, 0, 1, 1), 1.0), Word('ENDFIELD', (0, 0, 1, 1), 1.0)]
    assert page_action(words, width, height, logo) == ('start', words[-1])


def test_page_action_waits_for_a_running_update_and_refuses_install_or_repair():
    title = Word('明日方舟：终末地', (20, 20, 300, 50), .99)
    button = Word('开始游戏', (1500, 900, 200, 60), .99)
    assert page_action([title, Word('正在更新', (1500, 900, 120, 30), .99)], 1920, 1080) == ('updating', None)
    assert page_action([title, Word('暂停', (1700, 900, 60, 30), .99)], 1920, 1080) == ('updating', None)
    # A percentage counts only beside the page's button, not in news text elsewhere.
    assert page_action([title, Word('45.3%', (1500, 950, 80, 30), .99)], 1920, 1080) == ('updating', None)
    assert page_action([title, button, Word('45%', (300, 300, 80, 30), .99)], 1920, 1080) == ('start', button)
    # The bare word '更新' is a button only in the button area; news headlines never fullmatch it.
    assert page_action([title, Word('更新', (1500, 900, 80, 40), .99)], 1920, 1080)[0] == 'update'
    assert page_action([title, button, Word('更新', (300, 300, 80, 40), .99)], 1920, 1080) == ('start', button)
    for word in ('下载游戏', '修复游戏', '立即登录'):
        with pytest.raises(Attention):
            page_action([title, Word(word, (1500, 900, 120, 40), .99)], 1920, 1080)
    # Not the Endfield page: nothing is clicked, not even an update.
    assert page_action([Word('更新游戏', (1500, 900, 120, 40), .99)], 1920, 1080) is None


class FakeLauncherSession:
    """Screens the launcher shows in turn; each read() returns the next page (the last one repeats)."""
    def __init__(self, pages):
        import numpy
        self.pages, self.clicks, self.saved = list(pages), [], []
        self.image = numpy.zeros((1080, 1920, 3), dtype=numpy.uint8)
    def read(self):
        page = self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]
        if isinstance(page, Exception):
            raise page
        return page
    def logo_words(self): return []
    def evidence(self, name): self.saved.append(name)
    def click(self, word): self.clicks.append(word.text)
    def close(self): pass


def test_launcher_port_clicks_update_waits_then_starts(tmp_path, monkeypatch):
    from game_hub.endfield_launcher import LauncherPort
    title = Word('明日方舟：终末地', (20, 20, 300, 50), .99)
    update = [title, Word('更新游戏', (1500, 900, 120, 40), .99)]
    progress = [title, Word('正在更新', (1500, 900, 120, 40), .99)]
    start = [title, Word('开始游戏', (1500, 900, 120, 40), .99)]
    now = [0]
    monkeypatch.setattr('game_hub.endfield_launcher.time.monotonic', lambda: now[0])
    port = LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path, lambda: False)
    port.session = FakeLauncherSession([update, update, progress, start, start])
    assert port.click_start() is False and port.session.clicks == ['更新游戏'] and port.updating
    assert port.click_start() is False  # read again only after a pause while updating
    now[0] = 11
    assert port.click_start() is False and port.updating  # still updating: nothing clicked
    now[0] = 22
    assert port.click_start() is True and port.session.clicks == ['更新游戏', '开始游戏']
    assert not port.updating
    assert port.session.saved == ['official-launcher-before-update', 'official-launcher-before-start']
    trace = [json.loads(line)['outcome'] for line in (tmp_path / 'launcher-trace.jsonl').read_text(encoding='utf-8').splitlines()]
    assert trace == ['update-clicked', 'updating', 'clicked']


def test_launcher_port_keeps_evidence_when_it_must_stop(tmp_path):
    from game_hub.endfield_launcher import LauncherPort
    title = Word('明日方舟：终末地', (20, 20, 300, 50), .99)
    port = LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path, lambda: False)
    port.session = FakeLauncherSession([[title, Word('立即登录', (1500, 900, 120, 40), .99)]])
    with pytest.raises(Attention, match='登录'):
        port.click_start()
    assert port.session.saved == ['official-launcher-attention']
    assert '立即登录' in (tmp_path / 'launcher-trace.jsonl').read_text(encoding='utf-8')


def test_launcher_update_that_restarts_the_launcher_is_found_again(tmp_path):
    from game_hub.endfield_launcher import LauncherPort
    title = Word('明日方舟：终末地', (20, 20, 300, 50), .99)
    port = LauncherPort(tmp_path / 'Launcher.exe', tmp_path / 'Endfield.exe', 'Endfield', tmp_path, lambda: False)
    port.session = FakeLauncherSession([[title, Word('立即更新', (900, 500, 120, 40), .99)]] * 2 +
                                       [Attention('游戏窗口所属进程已变化，未切换窗口')])
    assert port.click_start() is False and port.update_clicks
    port.next_read = 0
    assert port.click_start() is False and port.session is None


def test_ensure_game_keeps_waiting_while_the_launcher_updates(launch_context):
    hub, _, _, _, _ = launch_context
    run = hub.submit_current('probe-update', launch_only=True)['run']
    snapshot = hub.store.run(run['id'], internal=True)['snapshot']
    clock = [0]
    calls = []
    class Port:
        updating = False
        def __init__(self, *_): pass
        def ready(self): return clock[0] >= 1300
        def launch(self): calls.append('launcher')
        def click_start(self):
            # The update runs for 20 minutes, far past the usual 3-minute launch window.
            self.updating = clock[0] < 1200
            if self.updating:
                return False
            calls.append('start-game')
            return True
        def close(self): calls.append('close-observer')
    def sleep(amount): clock[0] += amount
    ensure_game(hub.catalog, snapshot, lambda: False, calls.append, Path('unused'),
                port_factory=Port, clock=lambda: clock[0], sleep=sleep)
    assert calls.count('start-game') == 1 and calls[-1] == 'close-observer'
    assert any('正在更新终末地' in str(c) for c in calls)
    # An update that never ends still stops, with its own reason.
    clock[0] = 0
    class Stuck(Port):
        def ready(self): return False
        def click_start(self): self.updating = True; return False
    with pytest.raises(Attention, match='2 小时'):
        ensure_game(hub.catalog, snapshot, lambda: False, calls.append, Path('unused'),
                    port_factory=Stuck, clock=lambda: clock[0], sleep=lambda amount: sleep(amount * 20))


def test_saved_profile_of_the_current_instance_takes_the_launcher_path():
    # 2026-11-05: a run submitted with the saved profile id went to the old adapter, which started MaaEnd
    # alone; its direct Endfield.exe preaction was refused by the game ("请通过官方启动器打开游戏").
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.service import Hub
    hub = Hub.__new__(Hub)
    hub.store = SimpleNamespace(profile=lambda pid: {'id': pid, 'game': 'endfield', 'instance_id': 'gvq9xxg'})
    hub.catalog = SimpleNamespace(current=lambda: {'id': 'gvq9xxg'})
    hub.submit_current = Mock(return_value={'run': 'current'})
    assert hub.submit('endfield-gvq9xxg', 'key') == {'run': 'current'}
    hub.submit_current.assert_called_once_with('key', launch_only=False)
    hub.catalog = SimpleNamespace(current=lambda: {'id': 'other'})
    assert not hub._is_current_endfield('endfield-gvq9xxg')
