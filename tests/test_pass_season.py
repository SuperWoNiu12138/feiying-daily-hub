"""Battle pass season end (user, 2026-11-09): once the recorded season has ended and the menu has no entry, the pass
item is not run, without a pause and without counting as a failure. StarRail 无名勋礼 and ZZZ 丽都城募."""
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native import pass_season
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.session import Attention, Unavailable, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies
from game_hub.service import Hub
from game_hub.store import Store

PHONE = Word('开拓等级', (1290, 250, 120, 30))
ENDS = datetime(2026, 11, 8, 19, 59, 30, tzinfo=timezone.utc)  # 11-09 04:59:30 JST, from the 11-08 page
SR_REGION = (300, 200, 700, 270)
ZZZ_REGION = (60, 980, 500, 1050)


@pytest.mark.parametrize('game,text,expected', [
    ('starrail', '剩余时间 18小时52分钟23秒', (timedelta(hours=18, minutes=52, seconds=23), timedelta(seconds=1))),
    ('starrail', '剩余时间 2天18小时49分钟', (timedelta(days=2, hours=18, minutes=49), timedelta(minutes=1))),
    ('zzz', '本期剩余20天', (timedelta(days=20), timedelta(days=1))),          # 2026-11-09 ZZZ page
    ('zzz', '①本期剩余05时50分', (timedelta(hours=5, minutes=50), timedelta(minutes=1))),  # 2026-10-18 last day
    ('zzz', '本期剩余 5小时', (timedelta(hours=5), timedelta(hours=1))),
    ('starrail', '剩余时间 ', None), ('starrail', '本周经验上限6300/8000', None),
    ('starrail', '剩余时间 18小时5x分钟', None), ('zzz', '剩余时间 2天', None), ('zzz', '已完成购买', None),
])
def test_countdown_text(game, text, expected):
    assert pass_season.remaining(game, text) == expected


def session_at(tmp_path, frames=()):
    run_dir = tmp_path / 'data' / 'native-runs' / 'run1'
    run_dir.mkdir(parents=True)
    frames = iter(frames)
    return SimpleNamespace(read=lambda: next(frames), click=Mock(), key=Mock(), sleep=Mock(), evidence=Mock(),
                           template=Mock(return_value=[]), white_symbol=Mock(return_value=[]), directory=run_dir)


def saved_end(tmp_path, game):
    return datetime.fromisoformat(json.loads((tmp_path / 'data' / pass_season.FILES[game]).read_text(encoding='utf-8'))['ends_at'])


def test_page_countdown_records_the_latest_possible_end(tmp_path):
    s = session_at(tmp_path)
    at = ENDS - timedelta(hours=18, minutes=52, seconds=23)
    pass_season.record(s, 'starrail', [Word('剩余时间 18小时52分钟23秒', (364, 226, 288, 26), .991)], SR_REGION, at)
    assert saved_end(tmp_path, 'starrail') == ENDS
    # A whole-day countdown may hide most of a day: never end the season early.
    at = datetime(2026, 11, 9, 2, 18, tzinfo=timezone.utc)
    pass_season.record(s, 'zzz', [Word('本期剩余20天', (102, 1010, 174, 34), 1.0)], ZZZ_REGION, at)
    assert saved_end(tmp_path, 'zzz') == at + timedelta(days=21)


@pytest.mark.parametrize('words', [
    [Word('剩余时间 18小时52分钟23秒', (364, 226, 288, 26), .94)],   # unsure reading
    [Word('剩余时间 18小时52分钟23秒', (364, 900, 288, 26), .99)],   # elsewhere on screen
    [Word('剩余时间 1小时', (364, 226, 120, 26), .99), Word('剩余时间 2小时', (500, 226, 120, 26), .99)],
])
def test_unclear_countdown_records_nothing(tmp_path, words):
    pass_season.record(session_at(tmp_path), 'starrail', words, SR_REGION, ENDS)
    assert not (tmp_path / 'data' / pass_season.FILES['starrail']).exists()


def season(tmp_path, game, ends=ENDS):
    (tmp_path / 'data' / pass_season.FILES[game]).write_text(json.dumps({'ends_at': ends.isoformat()}), encoding='utf-8')


def starrail(tmp_path, frames, now, monkeypatch, known=None):
    monkeypatch.setattr(pass_season, 'now', lambda: now)
    monkeypatch.setattr(pass_season, 'KNOWN_ENDS', known or {})
    s = session_at(tmp_path, frames)
    return StarRail(UI(s, 'starrail', Mock())), s


def test_starrail_missing_entry_after_season_end_is_not_run(tmp_path, monkeypatch):
    op, s = starrail(tmp_path, [[PHONE]] * 6, ENDS + timedelta(hours=5), monkeypatch)
    season(tmp_path, 'starrail')
    op.u.words = [PHONE]
    with pytest.raises(Unavailable, match='本期无名勋礼已于 .* 结束'):
        op.phone_entry('pass')
    s.click.assert_not_called()


@pytest.mark.parametrize('now,write', [
    (ENDS - timedelta(minutes=1), True),               # season still running: something else is wrong
    (ENDS + timedelta(days=14, minutes=1), True),      # too long ago to explain a missing entry
    (ENDS + timedelta(hours=5), False),                # nothing recorded
])
def test_starrail_missing_entry_otherwise_still_pauses(tmp_path, monkeypatch, now, write):
    op, _ = starrail(tmp_path, [[PHONE]] * 6, now, monkeypatch)
    if write:
        season(tmp_path, 'starrail')
    op.u.words = [PHONE]
    with pytest.raises(Attention, match='手机菜单入口无法唯一定位'):
        op.phone_entry('pass')


def test_season_end_never_hides_a_present_entry_or_other_pages(tmp_path, monkeypatch):
    entry = Word('无名勋礼', (1430, 650, 90, 30), .99)
    op, _ = starrail(tmp_path, [], ENDS + timedelta(hours=5), monkeypatch)
    season(tmp_path, 'starrail')
    op.u.words = [PHONE, entry]
    assert op.phone_entry('pass') == entry
    # A frame that is not the phone menu is never taken as "no entry".
    op, _ = starrail(tmp_path / 'b', [[Word('邮箱', (100, 40, 80, 30))]] * 6, ENDS + timedelta(hours=5), monkeypatch)
    season(tmp_path / 'b', 'starrail')
    op.u.words = []
    with pytest.raises(Attention):
        op.phone_entry('pass')


def test_built_in_season_end_covers_installs_without_a_reading(tmp_path, monkeypatch):
    # Friend's install never read this season's countdown: the shipped end still explains the missing entry.
    op, s = starrail(tmp_path, [[PHONE]] * 6, ENDS + timedelta(hours=14), monkeypatch, {'starrail': ENDS})
    op.u.words = [PHONE]
    with pytest.raises(Unavailable):
        op.phone_entry('pass')
    s.click.assert_not_called()


@pytest.mark.parametrize('now,saved', [
    (ENDS - timedelta(minutes=1), None),                          # before the shipped end
    (ENDS + timedelta(days=14, minutes=1), None),                 # long after it
    (ENDS + timedelta(hours=5), ENDS + timedelta(days=40)),       # a newer season's reading wins
])
def test_built_in_season_end_never_hides_a_running_season(tmp_path, monkeypatch, now, saved):
    op, _ = starrail(tmp_path, [[PHONE]] * 6, now, monkeypatch, {'starrail': ENDS})
    if saved:
        season(tmp_path, 'starrail', saved)
    op.u.words = [PHONE]
    with pytest.raises(Attention, match='手机菜单入口无法唯一定位'):
        op.phone_entry('pass')


def test_shipped_starrail_end_matches_the_2026_11_08_page():
    assert pass_season.KNOWN_ENDS['starrail'] == datetime(2026, 11, 9, 4, 59, 59, tzinfo=timezone(timedelta(hours=9)))


ZZZ_MENU = [Word('仓库', (300, 1000, 60, 30)), Word('绳网', (500, 1000, 60, 30))]


def zzz(tmp_path, frame, now, monkeypatch):
    monkeypatch.setattr(pass_season, 'now', lambda: now)
    monkeypatch.setattr(pass_season, 'KNOWN_ENDS', {})
    s = session_at(tmp_path, [frame] * 4)
    daily = ZZZDailies(UI(s, 'zzz', Mock()), SimpleNamespace())
    daily.menu = lambda: setattr(daily.u, 'words', frame)
    return daily, s


def test_zzz_missing_entry_after_season_end_is_not_run(tmp_path, monkeypatch):
    daily, s = zzz(tmp_path, ZZZ_MENU, ENDS + timedelta(hours=5), monkeypatch)
    season(tmp_path, 'zzz')
    with pytest.raises(Unavailable, match='本期丽都城募已于 .* 结束'):
        daily.battle_pass()
    s.click.assert_not_called()


@pytest.mark.parametrize('frame,ends', [
    (ZZZ_MENU, ENDS + timedelta(days=1)),                         # season not over yet
    ([Word('仓库', (300, 1000, 60, 30))], ENDS),                   # not clearly the menu
])
def test_zzz_missing_entry_otherwise_still_pauses(tmp_path, monkeypatch, frame, ends):
    daily, s = zzz(tmp_path, frame, ENDS + timedelta(hours=5), monkeypatch)
    season(tmp_path, 'zzz', ends)
    with pytest.raises(Attention, match='丽都城募入口'):
        daily.battle_pass()
    s.click.assert_not_called()


def test_not_run_item_neither_pauses_nor_fails_the_run(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'fixture')
    config = NativeConfig(game='starrail', game_path=str(exe), window_title='Fixture', tasks=['email', 'pass'])
    profile = NativeCatalog(store, 'starrail').save(config)
    Hub(store).submit(profile['id'])
    run = store.claim()
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    session = SimpleNamespace(focus=Mock(), check=Mock(), close=Mock(), evidence=Mock())
    def execute(task):
        if task == 'pass':
            raise Unavailable('本期无名勋礼已于 11-09 04:59 结束，菜单里没有入口；未执行')
        return '邮件已领取'
    adapter = NativeAdapter(store, session_factory=lambda *a: session, engine_factory=lambda *a: SimpleNamespace(execute=execute))
    adapter.await_decision = Mock(side_effect=AssertionError('must not pause'))
    status, _ = adapter.execute(run, lambda: False)
    items = {i['id']: i for i in store.run(run['id'], internal=True)['items']}
    assert status == 'succeeded'
    assert items['email']['status'] == 'succeeded' and items['pass']['status'] == 'skipped'
    assert any('本期无名勋礼' in e['message'] for e in store.events(run['id'], 0))
