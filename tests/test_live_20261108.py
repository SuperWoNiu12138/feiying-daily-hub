"""2026-11-08: friend's v1.0.75 at 2560x1440 crafted 5 以太电池 (69 -> 74) but the title read .941 (< .95)."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from test_zzz_disc import _craft_page as _disc_craft_page, _screens, _sweep_port


def _craft_page(batteries, count=1, power='203/60'):
    """The friend's page: slider maximum 10."""
    return [Word('10', w.box, w.score) if w.text == '3' else w for w in _disc_craft_page(batteries, count, power)]

CONFIRM = [Word('确认使用下列素材合成5个[以太电池]吗？', (692, 406, 522, 28), .987), Word('确认', (1096, 702, 66, 46), 1)]
POPUP = [Word('获得', (926, 403, 66, 37), 1), Word('以太电池', (920, 609, 80, 28), 1), Word('确认', (944, 704, 66, 44), 1)]


def weak_title(page, score):
    return [Word(w.text.replace('×', '× '), w.box, score) if w.text.startswith('以太电池') else w for w in page]


def friend_port(tmp_path, reread):
    port = _sweep_port([])
    port.s.directory = tmp_path
    port.s.ocr_region = Mock(side_effect=lambda rect, threshold=.95: reread)
    port.u.wait = lambda condition, *a, **k: condition() or (_ for _ in ()).throw(Attention('wait'))
    port.close_to_entry = Mock(); port.open_sweep_dialog = Mock()
    return port


def test_a_weak_title_after_crafting_is_confirmed_by_a_tight_reread(tmp_path):
    port = friend_port(tmp_path, [Word('以太电池× 74', (1416, 208, 196, 30), .968)])
    before = _craft_page(69, power='320/60')
    _screens(port, [before, _craft_page(69, 5, '320/60'), CONFIRM, POPUP, weak_title(_craft_page(74, 1, '20/60'), .941)])
    port.u.click = Mock(side_effect=lambda text, rect: port.u.read() if text in ('合成', '确认') else None)
    assert port.craft_batteries(5) == 5
    assert port.proof['craft']['batteries_after'] == 74
    assert not (tmp_path / 'zzz-craft-confirmed.json').exists()


@pytest.mark.parametrize('reread', [[], [Word('以太电池× 71', (1416, 208, 196, 30), .99)],
                                    [Word('以太电池× 74', (1416, 208, 196, 30), .9)]])
def test_the_reread_never_supplies_a_new_or_weak_number(tmp_path, reread):
    port = friend_port(tmp_path, reread)
    port.u.words = weak_title(_craft_page(74), .941)
    assert port.craft_title_count() is None


def retry_port(tmp_path, count):
    port = friend_port(tmp_path, [])
    (tmp_path / 'zzz-craft-confirmed.json').write_text('{"batteries_before": 69, "count": 5}', encoding='utf-8')
    _screens(port, [_craft_page(count, power='20/60' if count == 74 else '320/60')])
    port.u.click = Mock()
    port.u.log = Mock()
    return port


def test_a_retry_after_an_unseen_confirmed_craft_does_not_craft_again(tmp_path):
    port = retry_port(tmp_path, 74)
    assert port.craft_batteries(5) == 0
    assert [c.args[0] for c in port.u.click.call_args_list] == ['前往合成']
    assert not (tmp_path / 'zzz-craft-confirmed.json').exists()


def test_a_retry_where_the_craft_never_happened_crafts_normally(tmp_path):
    port = retry_port(tmp_path, 69)
    port.u.click = Mock(side_effect=lambda text, rect: port.u.read() if text in ('合成', '确认') else None)
    _screens(port, [_craft_page(69, power='320/60'), _craft_page(69, 5, '320/60'), CONFIRM, POPUP, _craft_page(74, 1, '20/60')])
    assert port.craft_batteries(5) == 5


def test_a_retry_with_an_unexpected_count_stops(tmp_path):
    port = retry_port(tmp_path, 72)
    with pytest.raises(Attention, match='对不上'):
        port.craft_batteries(5)


def test_a_weak_sweep_dialog_count_is_confirmed_by_a_tight_reread(tmp_path):
    # Friend's 2nd sweep of 5 (2026-11-08): '以太电池 × 70' read under .95 and stopped before clicking.
    from test_zzz_disc import _DIALOG, _ENTRY
    port = friend_port(tmp_path, [Word('以太电池 ×70', (790, 430, 190, 34), .97)])
    port.c = SimpleNamespace(filter_equipment=False)
    port.entry = lambda: any(w.text == '下一步' for w in port.u.words)
    port.u.wait = Mock()
    port.close_to_entry = Mock(side_effect=lambda name: port.u.read())
    entry = [w if w.text != '212' else Word('70', w.box, w.score) for w in _ENTRY]
    after = [w if w.text != '212' else Word('69', w.box, w.score) for w in _ENTRY]
    dialog = [w if not w.text.startswith('以太电池') else Word('以太电池 ×70', (790, 430, 190, 34), .94) for w in _DIALOG]
    _screens(port, [entry, entry, dialog, after, after])
    port.open_sweep_dialog = Mock(side_effect=lambda navigate=True: port.u.read())
    port.sweep_filtered(2)
    assert port.u.click.call_args.args[0] == '自动战斗'
    assert port.proof['sweeps'][-1]['batteries_after'] == 69


def test_a_weak_sweep_dialog_count_with_a_different_reread_never_clicks(tmp_path):
    from test_zzz_disc import _DIALOG, _ENTRY
    port = friend_port(tmp_path, [Word('以太电池 ×76', (790, 430, 190, 34), .99)])
    port.entry = lambda: True
    entry = [w if w.text != '212' else Word('70', w.box, w.score) for w in _ENTRY]
    dialog = [w if not w.text.startswith('以太电池') else Word('以太电池 ×70', (790, 430, 190, 34), .94) for w in _DIALOG]
    _screens(port, [entry, entry, dialog])
    port.open_sweep_dialog = Mock(side_effect=lambda navigate=True: port.u.read())
    with pytest.raises(Attention, match='自动战斗次数不是1'):
        port.sweep_filtered(2)
    port.u.click.assert_not_called()
