"""The failures of 2026-12-27/28: relic details without the set name (client 4.8), an ambush right after login, and the
ZZZ 快捷导航 page after a new district pushed 六分街 off its first page."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native.relic_reader import parse_relic, stat_rows_bottom
from game_hub.native.session import Attention, Unreadable, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

# Run f1b2a8e8, item 2: the page as OCR read it.
RELIC = [Word('头部 + 0', (548, 720, 88, 30), .96), Word('翔鹰的长喙头盔', (788, 335, 230, 38), 1.0),
         Word('生命值', (832, 406, 86, 34), 1.0), Word('112', (1426, 406, 50, 34), 1.0),
         Word('攻击力', (832, 448, 70, 32), 1.0), Word('19', (1442, 446, 34, 34), 1.0),
         Word('效果命中', (830, 486, 94, 30), 1.0), Word('4.3%', (1416, 484, 60, 32), 1.0),
         Word('效果抵抗', (830, 522, 94, 30), 1.0), Word('4.3%', (1412, 518, 64, 34), 1.0),
         Word('攻击力（+3可激活）', (832, 561, 200, 26), .97), Word('3.4%', (1414, 555, 62, 34), 1.0),
         Word('二件套：风属性伤害提高10%。', (790, 595, 336, 28), 1.0),
         Word('四件套：当装备者施放终结技后，使其行动提前25%。', (790, 627, 580, 28), 1.0)]
SET = Word('晨昏交界的翔鹰', (790, 601, 170, 28), 1.0)


def read(words):
    return parse_relic(words, locked=False, discarded=False)


def test_a_relic_without_a_set_name_line_is_identified_by_its_piece_name():
    item = read(RELIC)
    assert (item.set_name, item.slot, item.main) == ('晨昏交界的翔鹰', '头部', '生命值')
    assert item.subs == {'攻击力': 19.0, '效果命中': 4.3, '效果抵抗': 4.3, '攻击力%': 3.4}
    assert item.complete and item.confidence >= .95
    assert stat_rows_bottom(RELIC) == 592


def test_the_old_layout_reads_the_same_item():
    moved = [Word(w.text, (w.box[0], w.box[1] + 40, *w.box[2:]), w.score) if '件套' in w.text else w for w in RELIC]
    assert read(moved + [SET]) == read(RELIC)


@pytest.mark.parametrize('extra', [Word('晨昏交界的翔', (790, 570, 170, 28), .9), Word('晨昏交界翔鹰', (790, 590, 170, 20), .99)])
def test_a_set_name_that_is_shown_but_reads_otherwise_is_never_reliable(extra):
    moved = [Word(w.text, (w.box[0], w.box[1] + 40, *w.box[2:]), w.score) if '件套' in w.text else w for w in RELIC]
    assert not read(moved + [extra]).complete


def test_another_sets_name_on_the_page_refuses():
    moved = [Word(w.text, (w.box[0], w.box[1] + 40, *w.box[2:]), w.score) if '件套' in w.text else w for w in RELIC]
    with pytest.raises(Unreadable, match='未确认套装名称'):
        read(moved + [Word('野穗伴行的快枪手', SET.box, 1.0)])


def test_without_the_set_effect_line_it_stays_under_review():
    with pytest.raises(Unreadable, match='未确认套装名称'):
        read([w for w in RELIC if not w.text.startswith('二件套')])


# ---- 快捷导航 -----------------------------------------------------------------------------------------
PLACES = [Word('未来邦布研究室', (146, 1032, 138, 24), 1.0), Word('吼吼饼铺', (472, 1028, 84, 28), 1.0),
          Word('片刻闲', (780, 1028, 64, 30), 1.0), Word('录像店营业点', (1052, 1028, 120, 30), 1.0),
          Word('「布连邦」雕像', (1354, 1030, 124, 26), .97), Word('齿轮街', (1678, 1028, 66, 30), 1.0)]
DISTRICTS = [Word('布亚斯特城区', (440, 311, 174, 36), 1.0), Word('[管制区]宁息屿', (1678, 307, 210, 40), 1.0),
             Word('澄辉坪', (1796, 865, 90, 40), 1.0)]


def zzz(words):
    session = SimpleNamespace(ocr_region=lambda *a, **k: [], template=lambda *a, **k: [])
    ui = UI(session, 'zzz', Mock())
    ui.words = words
    return ZZZDailies(ui, None)


def test_shortcuts_are_recognized_with_six_street_on_another_page():
    assert zzz(DISTRICTS + PLACES).shortcuts_page()


@pytest.mark.parametrize('missing', ['片刻闲', '录像店营业点'])
def test_shortcuts_need_both_targets(missing):
    assert not zzz(DISTRICTS + [w for w in PLACES if w.text != missing]).shortcuts_page()


def test_shortcuts_need_more_than_the_two_targets():
    assert not zzz([w for w in PLACES if w.text in ('片刻闲', '录像店营业点', '齿轮街')]).shortcuts_page()


# ---- battle right after login ----------------------------------------------------------------------------
WORLD, BATTLE, PAUSED, LOADING = 'world', 'battle', 'paused', 'loading'
PAUSE_WORDS = [Word('战斗暂停', (100, 35, 82, 30), 1.0), Word('关卡信息', (98, 59, 104, 38), 1.0),
               Word('撤退', (1192, 962, 60, 40), 1.0), Word('继续战斗', (1572, 960, 110, 44), 1.0)]
LOADING_WORDS = [Word('CNPR0DWin4.8.0_D17736805_A17759838_L17718909 UID:100000000', (36, 1042, 540, 20), 1.0),
                 Word('星穹列车', (900, 847, 120, 36), 1.0), Word('行于星空的轨道上，驶过诸多世界。', (766, 921, 380, 28), 1.0)]


def starrail(monkeypatch, screens, auto=False):
    state = {'screen': None, 'auto': auto}
    frames = iter(screens)
    clock = iter(range(0, 10 ** 7, 5))
    monkeypatch.setattr('game_hub.native.ui.time.monotonic', lambda: next(clock))
    session = SimpleNamespace(image=np.zeros((1080, 1920, 3), np.uint8), click=Mock(), key=Mock(), sleep=Mock(),
                              evidence=Mock(), template=lambda *a, **k: [], white_symbol=lambda *a, **k: [])
    ui = UI(session, 'starrail', Mock())

    def read():
        state['screen'] = next(frames)
        ui.words = {PAUSED: PAUSE_WORDS, LOADING: LOADING_WORDS}.get(state['screen'], [])
    ui.read = read
    ui.world = lambda: state['screen'] == WORLD
    monkeypatch.setattr('game_hub.native.battle.auto_state',
                        lambda image: state['auto'] if state['screen'] == BATTLE else None)
    enabled = Mock(side_effect=lambda: state.update(auto=True))
    monkeypatch.setattr('game_hub.native.battle.AutoBattle', lambda *a: SimpleNamespace(ensure=enabled))
    return ui, session, enabled


def test_an_ambush_after_login_is_fought_on_auto_until_the_world_is_back(monkeypatch):
    ui, session, enabled = starrail(monkeypatch, [LOADING, BATTLE] + [BATTLE] * 150 + [WORLD])
    ui.ready()                                    # longer than the 120 looks of an ordinary start
    enabled.assert_called_once()
    session.key.assert_not_called()


def test_a_battle_left_on_its_pause_page_is_continued(monkeypatch):
    ui, session, enabled = starrail(monkeypatch, [PAUSED, BATTLE, WORLD], auto=True)
    ui.ready()
    assert [c.args[0].text for c in session.click.call_args_list] == ['继续战斗']      # never 撤退
    enabled.assert_not_called()


def test_a_battle_that_never_ends_is_reported(monkeypatch):
    ui, _, _ = starrail(monkeypatch, [BATTLE] * 400)
    with pytest.raises(Attention, match='战斗长时间没有结束'):
        ui.ready()


def test_the_loading_page_gets_no_escape(monkeypatch):
    ui, session, _ = starrail(monkeypatch, [LOADING] * 40 + [WORLD])
    ui.ready()
    session.key.assert_not_called()


def test_a_read_only_session_never_touches_the_battle(monkeypatch):
    ui, session, enabled = starrail(monkeypatch, [])
    session.readonly = True
    assert ui.startup_battle() is False
    enabled.assert_not_called()
