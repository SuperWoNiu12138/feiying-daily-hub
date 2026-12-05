"""Friend's 2026-11-17 StarRail run: one relic read its 「防御力」 label at .909 and the whole 清体力 paused.

Unreadable equipment is now re-read for a while, then left as it is; farming goes on and the item ends not
complete without a pause, naming what was left. A low-score stat label gets a corroborated re-read."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from game_hub.native import accounts as accounts_module
from game_hub.native.accounts import SETTING_GROUPS, Accounts, merged_values
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.relic_reader import refine_detail_words
from game_hub.native.reward_screen import RewardScreen
from game_hub.native.rules import Equipment, KeepRule
from game_hub.native.runtime import WindowsEngine
from game_hub.native.session import Attention, Unreadable, Word
from game_hub.native.settlement import left_summary, process_settlement
from game_hub.native.stages import stage_catalog
from game_hub.native.starrail import EquipmentLeft, TrainingNotFull
from game_hub.service import Hub
from game_hub.store import Store
from game_hub.worker import execute_one

RULES = [KeepRule(name='攻击', required=['攻击力%'])]
CAVERN = next(s for s in stage_catalog()['stages'] if s['category'] == '侵蚀隧洞')['value']


def relic(fingerprint, *, set_name='贪噬禁果的异端', sub='攻击力%', **update):
    item = Equipment(fingerprint=fingerprint, set_name=set_name, slot='手部', main='攻击力',
                     subs={sub: 4.3, '速度': 2.0, '暴击率': 2.9, '暴击伤害': 5.8}, complete=True, confidence=.99,
                     all_substats_revealed=True)
    return item.model_copy(update=update)


LOW = dict(confidence=.909)  # the friend's item 10: complete, one label at .909


def screen(drops, titles=None):
    """A RewardScreen walking `drops` (Equipment, Unreadable or a list of successive reads of one item)."""
    port = object.__new__(RewardScreen)
    port.cards, port.current, port.visited, port.cursor, port.entries = [], None, set(), None, []
    shown = [d if isinstance(d, list) else [d] for d in drops] + [[None]]
    events, state = [], {'at': 0, 'reads': 0, 'marked': {}}
    port.s = SimpleNamespace(sleep=Mock(), evidence=Mock())

    def read_item():
        reads = shown[state['at']]
        item = reads[min(state['reads'], len(reads) - 1)]
        state['reads'] += 1
        if isinstance(item, Unreadable):
            raise item
        action = item and state['marked'].get(item.fingerprint)
        return item.model_copy(update={'locked' if action == 'lock' else 'discarded': True}) if action else item

    def mark(action):
        events.append(('mark', state['at'], action))
        state['marked'][read_item().fingerprint] = action

    def advance(direction):
        events.append(('advance', direction))
        state['at'] += direction
        state['reads'] = 0

    def title():
        return (titles or {}).get(state['at'], '异端的注射手套')

    port.open_first = lambda: (port.__dict__.update(cursor=0, entries=[]), events.append(('open',)))
    port.read_item, port.mark, port.advance, port.detail_title = read_item, mark, advance, title
    port.assert_settlement = lambda: None
    port.enumeration_complete = lambda: port.visited == {str(i) for i in range(len(port.entries))} and \
        port.entries[-1] is None
    return port, events


def settle(port, **options):
    return process_settlement(port, RULES, False, lambda *a, **k: None, lambda: False, **options)


# ---- Part A: skip and re-read ---------------------------------------------------------------------------

def test_skip_on_leaves_the_review_item_untouched_and_marks_the_rest():
    port, events = screen([relic('a'), relic('b', **LOW), relic('c', sub='生命值%')])
    results = settle(port, skip_unreadable=True)
    assert [r['action'] for r in results] == ['lock', 'review', 'discard']
    assert [e for e in events if e[0] == 'mark'] == [('mark', 0, 'lock'), ('mark', 2, 'discard')]
    assert results[1]['left'] == {'position': 2, 'name': '异端的注射手套（手部）', 'reason': '装备信息未完整可靠识别',
                                  'unreadable': True}
    port.s.evidence.assert_called_once_with('equipment-left-1')


def test_skip_off_keeps_the_old_stop():
    port, events = screen([relic('a'), relic('b', **LOW), relic('c')])
    with pytest.raises(Attention, match='本批 1 件装备仍待核对'):
        settle(port)
    assert [e for e in events if e[0] == 'mark'] == [('mark', 0, 'lock'), ('mark', 2, 'lock')]


def test_reread_turns_an_incomplete_first_read_into_a_normal_decision():
    for skip in (False, True):
        port, events = screen([[relic('a', **LOW), relic('a', **LOW), relic('a')]])
        results = settle(port, skip_unreadable=skip, reread_seconds=5)
        assert [r['action'] for r in results] == ['lock'] and not results[0].get('left')
        assert ('mark', 0, 'lock') in events
        assert port.s.sleep.call_count == 2  # two fresh reads, no input in between
        assert port.entries[0].confidence == .99  # the walk compares the next page with the newer read


def test_reread_that_never_becomes_reliable_is_left_when_skipping():
    port, _ = screen([relic('a', **LOW)])
    results = settle(port, skip_unreadable=True, reread_seconds=.01)
    assert results[0]['left']['position'] == 1


def test_parse_failure_with_a_known_page_turn_is_left():
    failure = Unreadable('遗器详情未确认套装名称，未执行标记', name='异端的注射手套', slot='手部')
    port, events = screen([relic('a', set_name='戏梦点星的伶人'), failure, relic('c', set_name='戏梦点星的伶人')],
                          titles={0: '伶人的斑斓折扇', 2: '伶人的斑斓折扇'})
    results = settle(port, skip_unreadable=True)
    assert [r['action'] for r in results] == ['lock', 'review', 'lock']
    assert results[1]['left'] == {'position': 2, 'name': '异端的注射手套（手部）', 'reason': '遗器详情未确认套装名称',
                                  'unreadable': True}
    # Skip off: the same stop as before.
    port, _ = screen([relic('a', set_name='戏梦点星的伶人'), failure], titles={0: '伶人的斑斓折扇'})
    with pytest.raises(Unreadable, match='未确认套装名称'):
        settle(port)


def test_parse_failure_without_proof_of_a_page_turn_still_stops():
    failure = Unreadable('遗器详情未确认套装名称，未执行标记', name='异端的注射手套', slot='手部')
    # Same piece name as the previous relic: the turn may not have happened.
    port, _ = screen([relic('a'), failure])
    with pytest.raises(Unreadable):
        settle(port, skip_unreadable=True)
    # Unknown piece name: nothing tells this relic from the previous one.
    port, _ = screen([relic('a'), Unreadable('结算详情的遗器名称未唯一识别；不会猜测套装或弃置')])
    with pytest.raises(Unreadable):
        settle(port, skip_unreadable=True)
    # The next relic shows the same name as the unparsed one: possibly the same page again.
    port, _ = screen([relic('a', set_name='戏梦点星的伶人'), failure, relic('c')], titles={0: '伶人的斑斓折扇'})
    with pytest.raises(Attention, match='翻页未确认变化'):
        settle(port, skip_unreadable=True)


class Discs:
    """An enumerate-first port (ZZZ settlement and battery sweep) whose read can raise Unreadable."""

    def __init__(self, reads):
        self.reads, self.at, self.marks, self.closed = reads, None, [], []
        self.s = SimpleNamespace(sleep=Mock(), evidence=Mock())

    def assert_settlement(self): pass
    def item_ids(self): return list(range(len(self.reads)))
    def open_item(self, item_id): self.at = item_id

    def read_item(self):
        item = self.reads[self.at]
        if isinstance(item, Unreadable):
            raise item
        return item

    def mark(self, action): self.marks.append((self.at, action))
    def verify(self, fingerprint, action): return True
    def close_item(self): self.closed.append(self.at)
    def enumeration_complete(self): return self.closed == list(range(len(self.reads)))


def disc(fingerprint, sub='攻击力%'):
    return Equipment(fingerprint=fingerprint, set_name='啄木鸟电音', slot='4', main='暴击率',
                     subs={sub: 3.0, '暴击伤害': 4.8, '异常精通': 9, '穿透值': 9}, complete=True, confidence=.99,
                     all_substats_revealed=True)


def test_zzz_unreadable_disc_is_left_and_closed_the_usual_way():
    failure = Unreadable('驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续挑战', name='啄木鸟电音', slot='4')
    port = Discs([disc('a'), failure, disc('c', sub='生命值%')])
    results = process_settlement(port, RULES, False, lambda *a, **k: None, lambda: False, game='zzz',
                                 skip_unreadable=True)
    assert port.marks == [(0, 'lock'), (2, 'discard')] and port.closed == [0, 1, 2]
    assert results[1]['left'] == {'position': 2, 'name': '啄木鸟电音[4]', 'reason': '驱动盘信息或已有锁/弃状态未完整可靠识别',
                                  'unreadable': True}
    with pytest.raises(Unreadable):
        process_settlement(Discs([disc('a'), failure]), RULES, False, lambda *a: None, lambda: False, game='zzz')


def test_summary_names_positions_and_caps_the_list():
    left = [{'position': 11, 'name': '异端的注射手套（手部）', 'reason': '装备信息未完整可靠识别', 'unreadable': True}]
    assert left_summary(left) == '1 件装备未识别，保持原样：第 11 件 异端的注射手套（手部）'
    many = [{'position': i, 'name': '', 'reason': '此套装未配置保留规则，保留待看', 'unreadable': False} for i in range(1, 8)]
    assert left_summary(many) == '7 件装备待核对，保持原样：第 1 件、第 2 件、第 3 件、第 4 件、第 5 件 等'


def test_starrail_farming_runs_to_its_end_then_reports_what_was_left(monkeypatch):
    from game_hub.native.power import PowerState
    config = NativeConfig(game='starrail', stage=CAVERN, rounds=1, rules=RULES, auto_battle_confirmed=True)
    session = SimpleNamespace(stopping=lambda: False, evidence=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.read = Mock()
    engine.ui.text = Mock(return_value=None)
    engine.ui.targets = Mock(return_value=[Word('上轮挑战波次:1', (100, 100, 100, 30))])
    engine.wait_power_settlement = Mock()
    port = SimpleNamespace(read=Mock(return_value=PowerState(CAVERN, 40, 40, 1, 6)), exit_to_world=Mock())
    calls = []

    def parser(*args, **options):
        calls.append(options)
        return [{'item': '10', 'action': 'review', 'reason': '装备信息未完整可靠识别',
                 'left': {'position': 11, 'name': '异端的注射手套（手部）', 'reason': '装备信息未完整可靠识别',
                          'unreadable': True}}]
    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort', lambda *_: port)
    monkeypatch.setattr('game_hub.native.power.begin_batch', lambda *_: 1)
    monkeypatch.setattr('game_hub.native.settlement.process_settlement', parser)
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda *_: SimpleNamespace(navigate_stage=Mock()))
    with pytest.raises(EquipmentLeft) as raised:
        engine.power()
    assert str(raised.value) == '已确认完成 1 次；1 件装备未识别，保持原样：第 11 件 异端的注射手套（手部）'
    assert not isinstance(raised.value, TrainingNotFull)
    assert calls == [{'game': 'starrail', 'skip_unreadable': True, 'reread_seconds': 10}]
    port.exit_to_world.assert_called_once_with()  # the farming reached its normal end
    assert engine.equipment_left == []


def test_checks_keep_the_old_settlement_behaviour(monkeypatch):
    config = NativeConfig(game='starrail', stage=CAVERN, rules=RULES, auto_battle_confirmed=True)
    engine = WindowsEngine(SimpleNamespace(stopping=lambda: False), config, Mock())
    calls = []
    monkeypatch.setattr('game_hub.native.settlement.process_settlement',
                        lambda *a, **options: calls.append(options) or [])
    engine.filter_current_settlement()
    assert calls == [{'game': 'starrail', 'skip_unreadable': False, 'reread_seconds': 0}]


# ---- config -------------------------------------------------------------------------------------------------

def test_new_options_default_on_stay_out_of_the_fingerprint_and_follow_account_groups():
    saved = NativeConfig(game='starrail')
    assert saved.skip_unreadable_equipment is True and saved.equipment_reread_seconds == 10
    changed = saved.model_copy(update={'skip_unreadable_equipment': False, 'equipment_reread_seconds': 0})
    assert changed.digest() == saved.digest()
    assert NativeConfig.model_validate({'game': 'starrail'}).digest() == saved.digest()
    with pytest.raises(ValueError):
        NativeConfig(game='starrail', equipment_reread_seconds=301)
    assert {'skip_unreadable_equipment', 'equipment_reread_seconds'} <= set(SETTING_GROUPS['equipment'])
    # An account's equipment group saved before these options follows the game's values.
    base = changed
    merged = merged_values(base, {'equipment': {'filter_equipment': True, 'rules': []}})
    assert merged['skip_unreadable_equipment'] is False and merged['equipment_reread_seconds'] == 0


# ---- adapter ------------------------------------------------------------------------------------------------

LEFT = EquipmentLeft('已确认完成 6 次；1 件装备未识别，保持原样：第 11 件 异端的注射手套（手部）')


def test_single_account_item_ends_not_complete_without_a_pause(tmp_path, monkeypatch):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    profile = NativeCatalog(store, 'starrail').save(NativeConfig(
        game='starrail', game_path=str(exe), window_title='Fixture', tasks=['power', 'assignments'], stage=CAVERN,
        auto_battle_confirmed=True, rules=RULES))
    Hub(store).submit(profile['id'], 'left')
    claimed = store.claim()
    calls = []

    def execute(task):
        calls.append(task)
        if task == 'power':
            raise LEFT
        return '已确认'
    session = SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(), release_left=Mock(),
                              reset_regain=Mock(), deadline=1000.0)
    engine = SimpleNamespace(execute=execute, started=True)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    paused = []
    adapter = NativeAdapter(store, lambda *_: session, lambda *_: engine, decision_wait=1, sleep=paused.append)
    execute_one(store, adapter, claimed, lambda: False)
    run = store.run(claimed['id'])
    assert calls == ['power', 'assignments'] and paused == []  # no retry, no pause
    assert [i['status'] for i in run['items']] == ['needs_attention', 'succeeded']
    assert run['status'] == 'needs_attention'
    assert run['message'] == str(LEFT) + '（其余 1 项已完成）'
    logs = [e['message'] for e in store.events(run['id'])]
    assert not any('需要你处理' in m for m in logs)
    assert [n['level'] for n in store.notifications(pending=True)['items']] == ['warning']  # the result only


def test_several_accounts_handle_it_the_same_way(tmp_path, monkeypatch):
    login = {'MIHOYOSDK_ADL_PROD_CN_h1': [3, 'original']}
    monkeypatch.setattr(accounts_module, 'read_login', lambda game: dict(login))
    monkeypatch.setattr(accounts_module, 'write_login', lambda game, values: None)
    monkeypatch.setattr(accounts_module, 'close_game', lambda *a, **k: None)
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'isolated')
    profile = NativeCatalog(store, 'starrail').save(NativeConfig(
        game='starrail', game_path=str(exe), window_title='Fixture', tasks=['power', 'pass'], stage=CAVERN,
        auto_battle_confirmed=True, rules=RULES))
    saved = Accounts(store, 'starrail')
    for i, name in enumerate('AB', 1):
        saved.add_current(f'1000000{i}', {'MIHOYOSDK_ADL_PROD_CN_h1': [3, str(i).encode().hex()]}, name)
    Hub(store).submit(profile['id'], 'accounts')
    claimed = store.claim()
    executed = []

    class Engine:
        def __init__(self, session):
            self.s, self.ui = session, SimpleNamespace(s=session)

        def enter_account(self, uid, login):
            self.name = 'AB'[int(uid[-1]) - 1]
            return '已确认'

        def execute(self, task):
            executed.append((self.name, task))
            if task == 'power' and self.name == 'A':
                raise LEFT
            return '已确认'
    session = lambda *_: SimpleNamespace(focus=Mock(), check=lambda: None, close=Mock(), evidence=Mock(),
                                         release_left=Mock(), deadline=1000.0)
    adapter = NativeAdapter(store, session, lambda s, c, l: Engine(s), decision_wait=1,
                            sleep=Mock(side_effect=AssertionError('no pause')))
    execute_one(store, adapter, claimed, lambda: False)
    run = store.run(claimed['id'])
    assert executed == [(n, t) for n in 'AB' for t in ('power', 'pass')]
    assert [i['status'] for i in run['items']] == ['needs_attention', 'succeeded', 'succeeded', 'succeeded']
    assert run['status'] == 'needs_attention' and '1 件装备未识别' in run['message']
    assert '每日实训' not in run['message']


# ---- Part B: low-score stat label ---------------------------------------------------------------------------

def label_frame():
    image = np.full((1080, 1920, 3), 230, np.uint8)
    image[456:472, 840:892] = 40  # dark glyph ink of 「防御力」 inside its box [832,450,68,28]
    return image


def test_low_score_label_is_accepted_only_when_two_crops_read_it_exactly():
    word = Word('防御力', (832, 450, 68, 28), .909)
    rects = []

    def agree(rect):
        rects.append(rect)
        return [Word('防御力', (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]), .998)]
    output, trace = refine_detail_words([word], label_frame(), agree)
    assert output == [Word('防御力', (832, 450, 68, 28), .998)]  # text and box stay the original's
    assert len(set(rects)) == 2 and all(rect[0] >= 832 for rect in rects)
    assert trace[0]['stat_label'] and trace[0]['accepted']

    for reader in (lambda rect: [Word('防御', rect, .99)],
                   lambda rect: [Word('防御力', rect, .99), Word('力', rect, .97)],
                   lambda rect: [Word('防御力', rect, .93)],
                   lambda rect: [Word('防御力', rect, .99)] if rect == rects[0] else []):
        output, _ = refine_detail_words([word], label_frame(), reader)
        assert output == [word]
    # Without the second (ink) crop there is nothing independent to corroborate with.
    output, _ = refine_detail_words([word], np.full((1080, 1920, 3), 230, np.uint8), agree)
    assert output == [word]
