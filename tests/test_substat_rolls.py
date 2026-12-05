"""Level-0 substat value tiers: derived from pinned sources, equal to every value seen in live runs."""
import hashlib
import json
from pathlib import Path

import pytest

from game_hub.native.disc_reader import parse_disc
from game_hub.native.relic_reader import parse_relic
from game_hub.native.session import ASSETS, Word
from game_hub.native.substat_rolls import allowed_substat_values, substat_value_ok

FIXTURES = Path(__file__).parent / 'fixtures'


def test_tables_equal_all_values_observed_in_live_runs_through_2026_10_26():
    # 547 complete StarRail reads and 226 ZZZ S-disc substats from data/native-runs.
    assert allowed_substat_values('starrail') == {
        '生命值': {33.0, 38.0, 42.0}, '攻击力': {16.0, 19.0, 21.0}, '防御力': {16.0, 19.0, 21.0},
        '生命值%': {3.4, 3.8, 4.3}, '攻击力%': {3.4, 3.8, 4.3}, '防御力%': {4.3, 4.8, 5.4}, '速度': {2.0},
        '暴击率': {2.5, 2.9, 3.2}, '暴击伤害': {5.1, 5.8, 6.4}, '效果命中': {3.4, 3.8, 4.3},
        '效果抵抗': {3.4, 3.8, 4.3}, '击破特攻': {5.1, 5.8, 6.4}}
    assert allowed_substat_values('zzz') == {
        '生命值': {112.0}, '攻击力': {19.0}, '防御力': {15.0}, '生命值%': {3.0}, '攻击力%': {3.0},
        '防御力%': {4.8}, '穿透值': {9.0}, '暴击率': {2.4}, '暴击伤害': {4.8}, '异常精通': {9.0}}


def test_table_keys_cover_the_catalog_substats_and_sources_are_the_pinned_files():
    rolls = json.loads((ASSETS / 'catalog' / 'substat-rolls.json').read_text(encoding='utf-8'))
    manifest = {entry['url']: entry['sha256'] for entry in
                json.loads((ASSETS / 'catalog' / 'manifest.json').read_text(encoding='utf-8'))}
    for game in ('starrail', 'zzz'):
        catalog = json.loads((ASSETS / 'catalog' / (game + '.json')).read_text(encoding='utf-8'))
        assert set(allowed_substat_values(game)) == {s['value'] for s in catalog['substats']}
        source = rolls[game]['source']
        assert manifest[source['url']] == source['sha256']


def test_unknown_stat_or_off_tier_value_is_not_ok():
    assert substat_value_ok('starrail', '暴击率', 2.9)
    assert not substat_value_ok('starrail', '暴击率', 2.6)
    assert not substat_value_ok('starrail', '速度', 2.3)   # the game shows 2.3 speed as 2
    assert not substat_value_ok('zzz', '暴击率', 2.1)
    assert not substat_value_ok('zzz', '未知', 1.0)


def disc_words(crit='2.4%'):
    return [Word(text, box, .99) for text, box in [
        ('自由蓝调[1]', (628, 240, 206, 41)), ('等级00/15', (626, 285, 132, 34)),
        ('自由蓝调', (642, 708, 84, 28)), ('生命值', (640, 464, 66, 28)), ('550', (888, 462, 50, 30)),
        ('穿透值', (640, 557, 68, 30)), ('9', (914, 557, 26, 26)),
        ('暴击伤害', (984, 557, 84, 30)), ('4.8%', (1220, 557, 60, 28)),
        ('暴击率', (640, 613, 66, 30)), (crit, (876, 611, 62, 30))]]


@pytest.mark.parametrize('crit,complete', [('2.4%', True), ('2.1%', False), ('24%', False)])
def test_disc_with_an_off_tier_substat_is_protected_not_decided(crit, complete):
    item = parse_disc(disc_words(crit), locked=False, discarded=False, states_reliable=True)
    assert item.complete is complete


def relic_words():
    data = json.loads((FIXTURES / 'sr-relic-empty-noise-20261023.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data]


def test_relic_with_an_off_tier_substat_is_protected_not_decided():
    words = relic_words()
    assert parse_relic(words, locked=False, discarded=True).complete
    misread = [Word('31' if w.text.strip() == '38' else w.text, w.box, w.score) for w in words]
    assert misread != words
    assert not parse_relic(misread, locked=False, discarded=True).complete
