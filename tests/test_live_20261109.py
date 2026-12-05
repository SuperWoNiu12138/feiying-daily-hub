"""Friend's v1.0.77 diagnostics (2026-11-08/09, ZZZ battery sweep): one DETAIL field just under .95 stopped the run
('9' .901, then '防御力' .92). The same crops read 1.0 tight with this machine's OCR."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.disc_reader import SWEEP_LAYOUT, parse_disc
from game_hub.native.session import Word
from game_hub.native.sweep_reward import SweepRewards

FIXTURES = Path(__file__).parent / 'fixtures'


def words(name):
    return [Word(w['text'], tuple(w['box']), w['score'])
            for w in json.loads((FIXTURES / name).read_text(encoding='utf-8'))]


def sweep(reread):
    s = SimpleNamespace(ocr_region=Mock(side_effect=lambda rect: [Word(t, rect, score) for t, score in reread]))
    return SweepRewards(SimpleNamespace(u=SimpleNamespace(), s=s), 4), s


def parsed(found):
    return parse_disc(found, locked=False, discarded=False, states_reliable=True, layout=SWEEP_LAYOUT)


CASES = [('zzz-sweep-label-092-20261109.json', '防御力'), ('zzz-sweep-value-090-20261108.json', '9')]


@pytest.mark.parametrize('name,weak', CASES)
def test_weak_detail_field_confirmed_by_identical_tight_reread(name, weak):
    found = words(name)
    assert parsed(found).confidence < .95
    rewards, s = sweep([(weak, 1.0)])
    item = parsed([rewards.reread_field(w) for w in found])
    assert item.complete and item.confidence >= .95
    assert item.model_dump(exclude={'confidence'}) == parsed(
        [Word(w.text, w.box, max(w.score, .99)) if w.text == weak else w for w in found]).model_dump(exclude={'confidence'})
    x, y, w, h = next(w for w in found if w.text == weak and w.score < .95).box
    s.ocr_region.assert_called_once_with((x, y + 1, x + w, y + h - 1))


@pytest.mark.parametrize('name,weak', CASES)
@pytest.mark.parametrize('reread', [[], [('攻击力', 1.0)], [('8', 1.0)], [('防御力', .93), ('9', .93)],
                                    [('防御力', 1.0), ('攻击力', .99)], [('9', 1.0), ('8', .99)]])
def test_reread_never_supplies_a_new_or_weak_reading(name, weak, reread):
    found = words(name)
    rewards, _ = sweep(reread)
    assert parsed([rewards.reread_field(w) for w in found]).confidence < .95


def test_only_weak_stat_fields_in_the_detail_rows_are_reread():
    rewards, s = sweep([('套装效果', 1.0)])
    for word in [Word('防御力', (1104, 631, 68, 28), .99),        # already sure
                 Word('套装效果', (1108, 738, 74, 22), .9),         # not a stat
                 Word('V', (1288, 764, 24, 14), .38),             # arrow decoration
                 Word('防御力', (600, 631, 68, 28), .9)]:          # outside the panel
        assert rewards.reread_field(word) is word
    s.ocr_region.assert_not_called()
