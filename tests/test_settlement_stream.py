"""StarRail settlement marks each relic while the tooltip shows it, in one forward pass."""
from types import SimpleNamespace

import pytest

from game_hub.native.reward_screen import RewardScreen
from game_hub.native.rules import Equipment, KeepRule
from game_hub.native.session import Attention
from game_hub.native.settlement import process_settlement


def relic(fingerprint, sub='攻击力%'):
    return Equipment(fingerprint=fingerprint, set_name='戏梦点星的伶人', slot='手部', main='攻击力',
                     subs={sub: 4.3, '速度': 2.0, '暴击率': 2.9, '暴击伤害': 5.8}, complete=True, confidence=.99,
                     all_substats_revealed=True)


def screen(drops):
    """A RewardScreen whose tooltip shows `drops` in order and ends on the credit card (None)."""
    port = object.__new__(RewardScreen)
    port.cards, port.current, port.visited, port.cursor, port.entries = [], None, set(), None, []
    shown = list(drops) + [None]
    events, state = [], {'at': 0, 'marked': {}}

    def read_item():
        item = shown[state['at']]
        action = item and state['marked'].get(item.fingerprint)
        return item.model_copy(update={'locked' if action == 'lock' else 'discarded': True}) if action else item

    def mark(action):
        events.append(('mark', state['at'], action))
        state['marked'][shown[state['at']].fingerprint] = action

    def advance(direction):
        events.append(('advance', direction))
        state['at'] += direction

    port.open_first = lambda: (port.__dict__.update(cursor=0, entries=[]), events.append(('open',)))
    port.read_item, port.mark, port.advance = read_item, mark, advance
    port.assert_settlement = lambda: None
    port.enumeration_complete = lambda: RewardScreen.enumeration_complete.__wrapped__(port) \
        if hasattr(RewardScreen.enumeration_complete, '__wrapped__') else (
            port.visited == {str(i) for i in range(len(port.entries))} and port.entries[-1] is None)
    return port, events


def test_each_relic_is_marked_while_shown_in_one_forward_pass():
    port, events = screen([relic('a'), relic('b', sub='生命值%'), relic('c')])
    rules = [KeepRule(name='攻击', required=['攻击力%'])]
    results = process_settlement(port, rules, False, lambda _: None, lambda: False)
    assert [r['action'] for r in results] == ['lock', 'discard', 'lock']
    assert events == [('open',), ('mark', 0, 'lock'), ('advance', 1), ('mark', 1, 'discard'), ('advance', 1),
                      ('mark', 2, 'lock'), ('advance', 1)]  # never turns back
    assert port.visited == {'0', '1', '2', '3'}  # the credit card closes the list


def test_a_page_turn_showing_the_same_relic_again_still_stops():
    port, _ = screen([relic('a'), relic('a')])
    with pytest.raises(Attention, match='翻页未确认变化'):
        process_settlement(port, [KeepRule(name='攻击', required=['攻击力%'])], False, lambda _: None, lambda: False)


def test_a_review_relic_still_stops_the_batch_after_the_others_are_marked():
    port, events = screen([relic('a'), relic('b', sub='生命值%').model_copy(update={'all_substats_revealed': False}), relic('c')])
    with pytest.raises(Attention, match='本批 1 件装备仍待核对'):
        process_settlement(port, [KeepRule(name='攻击', required=['攻击力%'])], False, lambda _: None, lambda: False)
    assert [e for e in events if e[0] == 'mark'] == [('mark', 0, 'lock'), ('mark', 2, 'lock')]
