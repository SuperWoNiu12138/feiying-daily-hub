import json
from pathlib import Path

import pytest

from game_hub.native.disc_reader import parse_disc
from game_hub.native.relic_reader import parse_relic
from game_hub.native.session import Word

FIXTURES = Path(__file__).parent / 'fixtures'


def relic_words():
    data = json.loads((FIXTURES / 'sr-relic-empty-noise-20261023.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data]


def test_real_post_mark_reread_with_empty_noise_box_is_complete():
    words = relic_words()
    assert any(not w.text.strip() for w in words)  # the live detector artifact
    item = parse_relic(words, locked=False, discarded=True)
    assert item.complete and item.discarded
    clean = parse_relic([w for w in words if w.text.strip()], locked=False, discarded=True)
    assert item.fingerprint == clean.fingerprint
    assert item.subs == {'生命值': 38.0, '攻击力': 21.0, '防御力': 19.0, '速度': 2.0}


def test_non_empty_extra_value_still_makes_relic_incomplete():
    words = relic_words() + [Word('7', (1458, 518, 10, 6), .99)]
    assert not parse_relic(words, locked=False, discarded=True).complete


def badge_words():
    data = json.loads((FIXTURES / 'sr-relic-recommend-badge-20261023.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data]


def test_real_recommendation_badge_is_not_a_stat_row():
    item = parse_relic(badge_words(), locked=False, discarded=False)
    assert item.complete
    assert (item.set_name, item.slot, item.main) == ('戏梦点星的伶人', '手部', '攻击力')
    # The fourth, grey (+3可激活) line counts since 2026-10-28.
    assert item.subs == {'生命值%': 4.3, '速度': 2.0, '暴击率': 3.2, '防御力%': 4.8}


def test_badge_with_a_value_on_its_row_or_unknown_label_still_protects():
    words = badge_words()
    badge = next(w for w in words if w.text == '适配培养目标的优秀遗器')
    with_value = words + [Word('9', (1450, badge.box[1], 20, badge.box[3]), .99)]
    assert not parse_relic(with_value, locked=False, discarded=False).complete
    other = [Word('适配其他目标的遗器', badge.box, badge.score) if w is badge else w for w in words]
    assert not parse_relic(other, locked=False, discarded=False).complete


def disc_words(title='自由蓝调[ 1]'):
    return [Word(text, box, .99) for text, box in [
        (title, (628, 240, 206, 41)), ('等级 00 / 15', (626, 285, 132, 34)),
        ('自由蓝调', (642, 708, 84, 28)), ('生命值', (640, 464, 66, 28)), ('550', (888, 462, 50, 30)),
        ('穿透值', (640, 557, 68, 30)), ('9', (914, 557, 26, 26)),
        ('暴击伤害', (984, 557, 84, 30)), ('4.8%', (1220, 557, 60, 28)),
        ('暴击率', (640, 613, 66, 30)), ('2.4%', (876, 611, 62, 30))]]


def parse(words):
    return parse_disc(words, locked=False, discarded=False, states_reliable=True)


@pytest.mark.parametrize('title', ['自由蓝调[1］', '自由蓝调［1】', '自由蓝调【1]'])
def test_disc_title_bracket_width_variants_are_the_same_slot(title):
    item = parse(disc_words(title))
    assert item.complete and item.slot == '1'
    assert item.fingerprint == parse(disc_words()).fingerprint


def test_disc_empty_noise_box_does_not_break_row_count():
    base = parse(disc_words())
    item = parse(disc_words() + [Word('', (700, 570, 10, 6), 0.0)])
    assert item.complete and item.fingerprint == base.fingerprint


def test_disc_real_extra_text_in_row_still_protects():
    assert not parse(disc_words() + [Word('7', (700, 570, 10, 10), .99)]).complete


def icon_glyph_words():
    # Live PrintWindow capture (2026-10-28): the HP stat icon read as "3" with score .89.
    data = json.loads((FIXTURES / 'sr-relic-icon-glyph-20261028.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data]


def test_real_stat_icon_read_as_a_digit_is_not_a_stat_row():
    words = icon_glyph_words()
    assert any(w.text == '3' and w.score >= .8 and w.box[0] < 830 for w in words)
    item = parse_relic(words, locked=False, discarded=False)
    assert item.complete
    assert (item.set_name, item.slot, item.main) == ('密林卧雪的猎人', '手部', '攻击力')
    assert item.subs == {'生命值%': 4.3, '攻击力%': 3.8, '击破特攻': 5.8, '防御力%': 4.3}


def test_unknown_text_beyond_the_icon_column_still_protects():
    words = [Word(w.text, (860, w.box[1], 22, w.box[3]), w.score) if w.text == '3' else w for w in icon_glyph_words()]
    assert not parse_relic(words, locked=False, discarded=False).complete
