"""Bounded Esc on an unknown startup screen (user 2026-11-12: 可以加上这个限次的esc)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native import ui as ui_module
from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI

EVENT = [Word('「新的活动」开始啦', (1250, 138, 600, 104), .98), Word('活动期间每日可领取', (1232, 250, 596, 33), .97),
         Word('DAY', (700, 450, 60, 22), .99)]
WORLD = [Word('城市地图', (100, 100, 120, 30), .99)]


def startup(monkeypatch, screens, game='zzz', after_esc=None):
    """A fake game whose screen is screens[0]; Esc moves to after_esc (or stays). The clock moves with sleep."""
    clock = [0.0]
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda: clock[0])
    state = [screens]
    def key(code):
        assert code == 0x1B
        if after_esc is not None:
            state[0] = after_esc
    session = SimpleNamespace(read=lambda: state[0], click=Mock(), key=Mock(side_effect=key), evidence=Mock(),
                              sleep=lambda s: clock.__setitem__(0, clock[0] + s), white_symbol=lambda *a, **k: [],
                              template=lambda *a, **k: [])
    log = Mock()
    ui = UI(session, game, log)
    monkeypatch.setattr(ui, 'world', lambda: state[0] is WORLD)
    return ui, session, log, clock


@pytest.mark.parametrize('game', ['zzz', 'starrail'])
def test_an_unknown_event_page_is_closed_with_esc_after_ten_seconds(monkeypatch, game):
    ui, session, log, clock = startup(monkeypatch, EVENT, game, after_esc=WORLD)
    ui.ready()
    session.key.assert_called_once_with(0x1B)
    session.click.assert_not_called()
    assert clock[0] >= ui.STARTUP_ESC_AFTER
    assert '第 1/5 次' in log.call_args_list[0].args[0]


def test_at_most_five_presses_per_run_then_it_stops_as_before(monkeypatch):
    ui, session, log, _ = startup(monkeypatch, EVENT)
    with pytest.raises(Attention, match='游戏未进入可操作画面'):
        ui.ready()
    assert session.key.call_count == ui.STARTUP_ESC_LIMIT
    with pytest.raises(Attention):
        ui.ready()                                   # a later item in the same run presses no more
    assert session.key.call_count == ui.STARTUP_ESC_LIMIT
    session.click.assert_not_called()


@pytest.mark.parametrize('words', [
    [],                                                                          # blank or loading
    [Word('Loading', (900, 900, 120, 30), .99)],                                 # too little to read
    EVENT + [Word('正在加载资源', (800, 1000, 200, 30), .99)],
    EVENT + [Word('网络连接已断开', (700, 500, 400, 40), .99)],
    EVENT + [Word('是否退出游戏？', (760, 480, 400, 40), .99)],
    EVENT + [Word('请输入账号', (760, 480, 400, 40), .99)],
])
def test_never_presses_esc_where_it_could_cancel_or_quit(monkeypatch, words):
    ui, session, _, _ = startup(monkeypatch, words)
    with pytest.raises(Attention, match='游戏未进入可操作画面'):
        ui.ready()
    session.key.assert_not_called()
    session.click.assert_not_called()


ZZZ_TV_LOADING = [Word('[015]', (32, 879, 24, 44), .975), Word('08', (76, 31, 28, 26), .99),
                  Word('9E-1', (114, 476, 24, 44), .918), Word('03', (208, 47, 28, 34), .972),
                  Word('oxo', (1452, 919, 86, 35), .921), Word('新艾利都', (904, 978, 114, 36), .99)]
SIGN_IN = [Word('决战于黎明之前', (1200, 138, 646, 102), .934), Word('活动期间，累计签到7日即可获赠[菲林]*480！', (1240, 248, 588, 35), .994),
           Word('领取×60', (692, 774, 122, 36), .99), Word('剩余10天', (1698, 327, 132, 34), .99)]


def test_the_zzz_loading_screen_uses_no_press_and_the_event_after_it_still_gets_one(monkeypatch):
    """Run e671e1af (2026-11-20): five presses went on the loading television, none was left for the event page."""
    ui, session, log, clock = startup(monkeypatch, ZZZ_TV_LOADING, after_esc=WORLD)
    loading = session.read
    session.read = lambda: SIGN_IN if clock[0] >= 40 and loading() is not WORLD else loading()
    ui.ready()
    session.key.assert_called_once_with(0x1B)
    session.click.assert_not_called()
    assert clock[0] >= 40 + ui.STARTUP_ESC_AFTER                  # the wait starts at the event page, not before
    assert ui.startup_loading() is False


def test_an_event_page_naming_a_version_number_still_gets_a_press(monkeypatch):
    """Run 0ccd7659 (2026-11-21): '距离3.4版本上线还有10天' on the sign-in page stopped every press."""
    page = SIGN_IN + [Word('距离3.4版本上线还有10天', (1462, 921, 348, 33), .99)]
    ui, session, _, _ = startup(monkeypatch, page, after_esc=WORLD)
    ui.ready()
    session.key.assert_called_once_with(0x1B)
    session.click.assert_not_called()


@pytest.mark.parametrize('text', ['游戏已有新版本，请前往启动器下载最新客户端', '客户端版本过低', '「丹青渡」版本更新说明'])
def test_version_and_update_words_do_not_hold_the_press_back(monkeypatch, text):
    """User 2026-11-21: 不管是不是版本相关 都跳."""
    ui, session, _, _ = startup(monkeypatch, SIGN_IN + [Word(text, (700, 500, 500, 40), .99)], after_esc=WORLD)
    ui.ready()
    session.key.assert_called_once_with(0x1B)


def test_the_loading_labels_mean_nothing_outside_zzz(monkeypatch):
    ui, session, _, _ = startup(monkeypatch, ZZZ_TV_LOADING, 'starrail', after_esc=WORLD)
    ui.ready()
    session.key.assert_called_once_with(0x1B)


def test_the_age_rating_splash_gets_no_press(monkeypatch):
    splash = [Word('CNPRODWin4.7.0_D17006872_A17006872_L17006872', (0, 1050, 500, 20), .99),
              Word('适龄提示', (100, 100, 120, 30), .99), Word('12+', (100, 140, 40, 30), .99), Word('CADPA', (100, 180, 80, 30), .99)]
    ui, session, _, _ = startup(monkeypatch, splash, 'starrail')
    with pytest.raises(Attention):
        ui.ready()
    session.key.assert_not_called()


def test_the_title_screen_is_still_entered_by_its_own_button(monkeypatch):
    title = [Word('点击进入', (900, 900, 120, 30), .99), Word('适龄提示', (100, 100, 120, 30), .99)]
    ui, session, _, _ = startup(monkeypatch, title)
    with pytest.raises(Attention):
        ui.ready()
    session.key.assert_not_called()
    assert session.click.call_count == 120
