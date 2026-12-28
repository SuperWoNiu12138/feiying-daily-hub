"""2026-11-14: friend's v1.0.89 diagnostics, StarRail multi-account run 2026-11-13T224637.

Account 1, relic 0: the 适配培养目标的优秀遗器 badge pushed the stat rows down 68 px, so the grey
'速度（+3可激活）' label (y=627, .9406) was outside the y<=590 re-read band and the relic went to review.
Account 2: 快速刷取 ran live (21 runs), then Esc on the challenge page opened from the guide returned to
生存索引, while close_challenge waited only for the open world."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.batch import WindowsBatchPort
from game_hub.native.config import NativeConfig
from game_hub.native.relic_reader import STAT_ROWS_BOTTOM, parse_relic, refine_detail_words, stat_rows_bottom
from game_hub.native.session import Attention, Word

FIXTURES = Path(__file__).parent / 'fixtures'


def badge_words():
    words = [Word(**w) for w in json.loads((FIXTURES / 'sr-relic-badge-inactive-20261114.json').read_text(encoding='utf8'))]
    # The slot label's own split re-read needs the frame; it passed live (手部 .99999, 0 .999).
    return [Word('手部+0', w.box, .999) if w.text == '手部 + 0' else w for w in words]


def crop(text, score, rects):
    def read(rect):
        rects.append(rect)
        return [Word(text, (rect[0], rect[1], rect[2]-rect[0], rect[3]-rect[1]), score)]
    return read


def test_stat_rows_end_above_the_set_name_and_default_to_the_calibrated_band():
    words = badge_words()
    assert stat_rows_bottom(words) == 669-3
    # Without a set name (client 4.8 no longer shows it) the set effect ends the rows; without both, the band does.
    unnamed = [w for w in words if w.text != '戏梦点星的伶人']
    assert stat_rows_bottom(unnamed) == next(w for w in words if w.text.startswith('二件套')).box[1]-3
    assert stat_rows_bottom([w for w in unnamed if not w.text.startswith('二件套')]) == STAT_ROWS_BOTTOM
    twice = words + [Word('戏梦点星的伶人', (790, 700, 168, 25), .999)]
    assert stat_rows_bottom(twice) == STAT_ROWS_BOTTOM
    # A set name above the calibrated band never narrows it.
    assert stat_rows_bottom([Word('戏梦点星的伶人', (790, 560, 168, 25), .999)]) == STAT_ROWS_BOTTOM


def test_badge_shifted_inactive_label_is_reread_and_confirmed():
    words = badge_words()
    before = parse_relic(words, locked=False, discarded=False)
    assert before.complete and before.confidence < .95
    rects = []
    refined, trace = refine_detail_words(words, None, crop('速度（+3可激活）', .999, rects))
    item = parse_relic(refined, locked=False, discarded=False)
    assert item.complete and item.confidence >= .95
    assert rects == [(832, 625, 1000, 649)]
    assert item.slot == '手部' and item.main == '攻击力'
    assert item.subs == {'暴击率': 3.2, '效果命中': 3.8, '效果抵抗': 3.4, '速度': 2.0}
    assert item.fingerprint == before.fingerprint
    assert any(t.get('accepted') for t in trace)


@pytest.mark.parametrize('text,score', [('速度（+3可激活）', .94), ('攻击力（+3可激活）', .999), ('速度', .999)])
def test_badge_reread_never_accepts_a_weak_or_different_reading(text, score):
    refined, _ = refine_detail_words(badge_words(), None, crop(text, score, []))
    assert parse_relic(refined, locked=False, discarded=False).confidence < .95


def challenge_words():
    return [Word('密伶之径', (100, 50, 180, 35)), Word('47/300+', (1646, 51, 124, 28)),
            Word('挑战', (1550, 960, 100, 36))]


GUIDE = [Word('星际和平指南', (102, 39, 116, 22)), Word('生存索引', (102, 63, 96, 30)),
         Word('拟造花萼（赤）', (300, 700, 204, 34))]
WORLD = [Word('导航', (100, 50, 100, 40))]


def port_with(state, on_key):
    presses = []

    def key(code):
        presses.append(code)
        on_key(len(presses))
    session = SimpleNamespace(read=lambda: state[0], sleep=lambda _: None, white_symbol=lambda *a, **k: [],
                              evidence=Mock(), key=key, click=Mock(side_effect=AssertionError('no click')))
    port = WindowsBatchPort(session, NativeConfig(game='starrail', stage='sr:a1a6cc12ebdddce7'))
    return port, presses


def test_challenge_page_closing_to_the_guide_then_leaves_the_guide():
    state = [challenge_words()]
    port, presses = port_with(state, lambda n: state.__setitem__(0, GUIDE if n == 1 else WORLD))
    port.close_challenge()
    assert presses == [0x1B, 0x1B] and state[0] is WORLD


def test_challenge_page_closing_straight_to_the_world_needs_one_escape():
    state = [challenge_words()]
    port, presses = port_with(state, lambda n: state.__setitem__(0, WORLD))
    port.close_challenge()
    assert presses == [0x1B]


def test_an_unknown_page_after_escape_still_stops(monkeypatch):
    unknown = [Word('其他页面', (900, 500, 120, 30))]
    state = [challenge_words()]
    port, presses = port_with(state, lambda n: state.__setitem__(0, unknown))
    monkeypatch.setattr(port.u, 'wait', Mock(side_effect=Attention('等待画面超时：关闭已确认的副本挑战页')))
    with pytest.raises(Attention):
        port.close_challenge()
    assert presses == [0x1B]
