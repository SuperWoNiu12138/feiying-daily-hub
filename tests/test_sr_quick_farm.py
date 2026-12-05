"""StarRail 快速刷取 (user, 2026-11-13).

Words come from the user's four screenshots (欢愉之蕾·拟造花萼（赤）, cost 10), rescaled to 1920 and read with the repo
OCR; see tests/fixtures/starrail-quick-farm-source.json. Not session captures, not live evidence."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from game_hub.native.accounts import SETTING_GROUPS
from game_hub.native.config import NativeConfig
from game_hub.native.power import PowerState
from game_hub.native.runtime import WindowsEngine
from game_hub.native.session import Attention, Word
from game_hub.native.sr_quick_farm import QuickFarm, RECORD, cost_number_rects, dark_split
from game_hub.native.stages import stage_catalog
from game_hub.native.ui import UI, screens

FIX = Path(__file__).parent / 'fixtures'
STAGE = next(s for s in stage_catalog()['stages'] if s['name'] == '欢愉之蕾')
CAVERN = next(s for s in stage_catalog()['stages'] if s['category'] == '侵蚀隧洞')
PLUS, MINUS = (1339, 589), (508, 589)
CHALLENGE = [Word(STAGE['name'] + '·' + STAGE['category'], (1208, 119, 288, 33), .99),
             Word('快速刷取', (996, 966, 102, 32), .9999), Word('挑战', (1560, 958, 68, 42), .9999)]


def fixture(name):
    data = json.loads((FIX / f'starrail-quick-farm-{name}.json').read_text(encoding='utf-8'))
    words = [Word(w['text'], tuple(w['box']), w['score']) for w in data['words']]
    regions = {tuple(int(v) for v in key.split(',')): [Word(w['text'], tuple(w['box']), w['score']) for w in found]
               for key, found in data['regions'].items()}
    return words, regions


def image(name):
    """The fixture crop pasted back at (440, 530) of a blank 1920x1080 dialog."""
    frame = np.full((1080, 1920, 3), 232, np.uint8)
    frame[530:720, 440:1480] = cv2.imread(str(FIX / f'starrail-quick-farm-{name}.png'))
    return frame


def swap(words, old, new, score=None):
    return [Word(new, w.box, w.score if score is None else score) if w.text == old else w for w in words]


def centre(word):
    x, y, w, h = word.box
    return x + w / 2, y + h / 2


class Game:
    """The dialog and result window as the screenshots show them; every click changes the screen like the game."""

    def __init__(self, tickets=1012, power=74, stuck=False, finish=True, drop=None, question=None, cost=None,
                 opens=True, directory=None):
        self.screen, self.count, self.tickets, self.power = 'challenge', 1, tickets, power
        self.stuck, self.finish, self.drop, self.question, self.cost, self.opens = stuck, finish, drop, question, cost, opens
        self.directory = directory
        self.clicks, self.counts, self.evidences = [], [], []
        self.image, self.regions, self.last_words = None, {}, []

    def frame(self):
        self.image, self.regions = None, {}
        if self.screen == 'challenge':
            return list(CHALLENGE) + [Word(f'{self.power}/300', (1640, 53, 94, 22), .9999)]
        if self.screen == 'dialog':
            name = 'dialog-7' if self.count == 7 else 'dialog-1'
            words, self.regions = fixture(name)
            self.image = image(name)
            if self.count not in (1, 7):
                # Other counts: the whole-screen OCR reading the two cost numbers apart.
                words = [w for w in swap(words, '刷取次数1', f'刷取次数{self.count}') if w.text != '101']
                words += [Word(str(10 * self.count), (963, 684, 27, 24), 1.0), Word(str(self.count), (1046, 684, 12, 24), .9999)]
                self.regions = {}
            if self.question:
                words = [Word(self.question, w.box, w.score) if w.text.startswith('是否快速刷取') else w for w in words]
            if self.cost and self.count == 7:
                self.regions = {k: [Word(self.cost, w.box, w.score) if w.text == '70' else w for w in v]
                                for k, v in self.regions.items()}
            return swap(swap(words, '1012/1000', f'{self.tickets}/1000'), '74/300', f'{self.power}/300')
        if self.screen == 'running':
            words, self.regions = fixture('running-3')
            words = swap(words, '3/7', f'{self.done}/{self.total}')
        else:
            words, self.regions = fixture('done-7')
            words = swap(words, '7/7', f'{self.total}/{self.total}')
        return swap(swap(swap(swap(words, '1009/1000', f'{self.tickets}/1000'), '1005/1000', f'{self.tickets}/1000'),
                         '44/300', f'{self.power}/300'), '4/300', f'{self.power}/300')

    def read(self):
        if self.screen == 'running':
            self.done += 1
            if self.done >= self.total and self.finish:
                self.screen = 'done'
                self.tickets -= self.total if self.drop is None else self.drop
                self.power -= 10 * self.total
            self.done = min(self.done, self.total if self.finish else self.total - 1)
        self.last_words = self.frame()
        return list(self.last_words)

    def ocr_region(self, rect, threshold=.95):
        return list(self.regions.get(tuple(rect), []))

    def click(self, word):
        self.clicks.append(word.text)
        if word.text == '快速刷取' and self.screen == 'challenge':
            self.screen = 'dialog' if self.opens else 'challenge'
        elif word.text in ('次数加', '次数减') and self.screen == 'dialog':
            assert centre(word) == (PLUS if word.text == '次数加' else MINUS)
            if not self.stuck:
                self.count += 1 if word.text == '次数加' else -1
            self.counts.append(self.count)
        elif word.text == '取消' and self.screen == 'dialog':
            self.screen = 'challenge'
        elif word.text == '确认' and self.screen == 'dialog':
            self.screen, self.done, self.total = 'running', 0, self.count
        elif word.text == '关闭' and self.screen == 'done':
            self.screen = 'challenge'
        else:
            raise AssertionError('unexpected click ' + word.text + ' on ' + self.screen)

    def sleep(self, _):
        pass

    def check(self, input_action=False):
        pass

    def evidence(self, name='attention'):
        self.evidences.append(name)


def farm(game, **values):
    config = NativeConfig(game='starrail', stage=values.pop('stage', STAGE['value']), sr_quick_farm=values.pop('on', True), **values)
    port = SimpleNamespace(u=UI(game, 'starrail', lambda *_: None),
                           read=lambda: PowerState(config.stage, game.power, 10, 1, 24), refill_prompt=lambda: False)
    log = Mock()
    return QuickFarm(port, game, config, log), port, log


def start(game, quick, port):
    port.u.read()
    return quick.run(PowerState(quick.c.stage, game.power, 10, 1, 24), game.power // 10)


def test_fixtures_carry_no_uid():
    for name in ('dialog-1', 'dialog-7', 'running-3', 'done-7'):
        text = (FIX / f'starrail-quick-farm-{name}.json').read_text(encoding='utf-8')
        assert 'UID' not in text.upper() and '102304' not in text


def test_hitboxes_sit_inside_the_screenshot_pills_and_clear_the_maximum_button():
    plus, minus = screens()['sr/quick_farm/次数加'], screens()['sr/quick_farm/次数减']
    assert plus['text'] == minus['text'] == '' and 'template' not in plus and 'template' not in minus
    # Pills measured on the rescaled screenshots: minus 476-540, plus 1307-1371, the maximum button from 1379; y 574-604.
    assert 476 < minus['rect'][0] < minus['rect'][2] < 540 and 1307 < plus['rect'][0] < plus['rect'][2] < 1371
    assert all(574 < r['rect'][1] < r['rect'][3] < 604 for r in (plus, minus))


def test_split_reads_find_the_count_digits_and_both_cost_numbers():
    words, _ = fixture('dialog-7')
    count = next(w for w in words if w.text.startswith('刷取次数'))
    assert count.score < .95  # the whole-screen reading alone is not enough
    label, digits = dark_split(image('dialog-7'), count.box)
    assert label[2] < digits[0]
    label = next(w for w in words if w.text == '消耗')
    assert next(w for w in words if w.text == '707').box[0] > label.box[0]  # '70' and '7' joined across the 券 icon
    power, tickets = cost_number_rects(image('dialog-7'), label)
    assert power[2] < tickets[0] and tickets[0] - power[2] > 40


@pytest.mark.parametrize('on,stage', [(False, STAGE['value']), (True, CAVERN['value'])])
def test_switch_off_or_other_category_never_clicks(on, stage):
    game = Game()
    quick, port, _ = farm(game, on=on, stage=stage, **({'rules': [], 'discard_unconfigured_sets': True} if stage == CAVERN['value'] else {}))
    assert start(game, quick, port) == 0
    assert game.clicks == []


def test_full_sweep_sets_the_count_with_readbacks_and_verifies_tickets_and_power(tmp_path):
    game = Game(directory=tmp_path)
    quick, port, log = farm(game)
    assert start(game, quick, port) == 7
    assert game.clicks == ['快速刷取'] + ['次数加'] * 6 + ['确认', '关闭']
    assert game.counts == [2, 3, 4, 5, 6, 7]
    assert (game.tickets, game.power) == (1005, 4)
    assert {'quick-farm-dialog', 'quick-farm-confirm', 'quick-farm-done'} <= set(game.evidences)
    saved = json.loads((tmp_path / RECORD).read_text(encoding='utf-8'))
    assert saved['sweeps'] == [{'stage': STAGE['value'], 'count': 7, 'cost': 10, 'tickets_before': 1012, 'power_before': 74,
                                'state': 'done', 'tickets_after': 1005, 'power_after': 4}]
    assert '券 1012 → 1005' in log.call_args_list[-1].args[0]


def test_wrong_stage_in_the_question_cancels_and_stops():
    game = Game(question='是否快速刷取智识之蕾·拟造花萼（赤）·难度 VI?')
    quick, port, _ = farm(game)
    with pytest.raises(Attention, match='副本'):
        start(game, quick, port)
    assert game.clicks == ['快速刷取', '取消'] and game.screen == 'challenge'


def test_cost_bar_disagreeing_cancels_without_confirm():
    game = Game(cost='60')
    quick, port, _ = farm(game)
    with pytest.raises(Attention, match='消耗'):
        start(game, quick, port)
    assert '确认' not in game.clicks and game.clicks[-1] == '取消'


def test_no_tickets_cancels_and_fights_without_trying_again(tmp_path):
    game = Game(tickets=0, directory=tmp_path)
    quick, port, log = farm(game)
    assert start(game, quick, port) == 0
    assert game.clicks == ['快速刷取', '取消'] and game.screen == 'challenge'
    again, port, _ = farm(game)
    assert start(game, again, port) == 0 and game.clicks == ['快速刷取', '取消']
    assert '没有券' in log.call_args.args[0]


def test_dialog_not_opening_on_the_confirmed_page_fights():
    game = Game(opens=False)
    quick, port, log = farm(game)
    assert start(game, quick, port) == 0 and game.clicks == ['快速刷取']
    assert '未打开' in log.call_args.args[0]


def test_fewer_tickets_than_affordable_sweeps_only_those():
    game = Game(tickets=3)
    quick, port, _ = farm(game)
    assert start(game, quick, port) == 3
    assert game.clicks == ['快速刷取', '次数加', '次数加', '确认', '关闭']
    assert (game.tickets, game.power) == (0, 44)


def test_count_that_does_not_move_cancels_and_stops():
    game = Game(stuck=True)
    quick, port, _ = farm(game)
    with pytest.raises(Attention, match='没有变化'):
        start(game, quick, port)
    # One click and two repeats (every frame still showed the old count), then 取消.
    assert game.clicks == ['快速刷取', '次数加', '次数加', '次数加', '取消']
    assert {'quick-farm-unchanged-1', 'quick-farm-unchanged-3', 'quick-farm-attention'} <= set(game.evidences)


def test_result_never_reaching_n_of_n_clicks_nothing(tmp_path):
    game = Game(finish=False, directory=tmp_path)
    quick, port, _ = farm(game)
    with pytest.raises(Attention, match='时限'):
        start(game, quick, port)
    assert game.clicks[-1] == '确认' and '停止' not in game.clicks
    assert json.loads((tmp_path / RECORD).read_text(encoding='utf-8'))['sweeps'][0]['state'] == 'confirming'


def test_ticket_drop_other_than_n_stops_before_closing():
    game = Game(drop=6)
    quick, port, _ = farm(game)
    with pytest.raises(Attention, match='券数量'):
        start(game, quick, port)
    assert game.clicks[-1] == '确认'


def test_unverified_confirm_never_sweeps_again():
    game = Game()
    quick, port, log = farm(game)
    quick.record['sweeps'].append({'stage': STAGE['value'], 'count': 7, 'state': 'confirming'})
    assert start(game, quick, port) == 0 and game.clicks == []
    fixed, port, _ = farm(game, rounds=5)
    fixed.record['sweeps'].append({'stage': STAGE['value'], 'count': 7, 'state': 'confirming'})
    with pytest.raises(Attention, match='未核对'):
        start(game, fixed, port)
    assert game.clicks == []


def test_digest_unchanged_while_off_and_rejected_outside_starrail():
    config = NativeConfig(game='starrail', tasks=['email'])
    legacy = config.model_dump()
    legacy.pop('sr_quick_farm')
    assert config.digest() == NativeConfig.model_validate(legacy).digest()
    assert config.model_copy(update={'sr_quick_farm': True}).digest() != config.digest()
    with pytest.raises(ValueError):
        NativeConfig(game='zzz', sr_quick_farm=True)
    # A saved switch survives a stage outside the three categories.
    assert NativeConfig(game='starrail', stage=CAVERN['value'], sr_quick_farm=True).sr_quick_farm


def test_switch_is_part_of_the_per_account_power_group():
    assert 'sr_quick_farm' in SETTING_GROUPS['power']


class FakeQuick:
    def __init__(self, done=0, swept=0, applies=True):
        self.done, self.swept, self.applies_value, self.budgets = done, swept, applies, []

    def __call__(self, *_):
        return self

    def recorded(self):
        return self.done

    def applies(self):
        return self.applies_value

    def run(self, state, budget):
        self.budgets.append(budget)
        return min(self.swept, budget)


def engine_with(monkeypatch, quick, rounds=0, available=74, batches=()):
    config = NativeConfig(game='starrail', stage=STAGE['value'], rounds=rounds, auto_battle_confirmed=True, sr_quick_farm=True)
    session = SimpleNamespace(stopping=lambda: False, evidence=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.read = Mock()
    engine.ui.text = Mock(return_value=None)
    waves = iter(batches)
    current = [0]

    def targets(pattern, rect=None):
        return [Word('上轮挑战波次:' + str(current[0]), (100, 100, 100, 30))]
    engine.ui.targets = targets
    engine.wait_power_settlement = Mock()
    port = SimpleNamespace(read=Mock(return_value=PowerState(STAGE['value'], available, 10, 1, 24)),
                           exit_to_world=Mock(), close_challenge=Mock(), return_to_challenge=Mock())
    limits = []

    def begin(port, stage, stopping, log, limit):
        limits.append(limit)
        current[0] = next(waves)
        return current[0]
    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort', lambda *_: port)
    monkeypatch.setattr('game_hub.native.power.begin_batch', begin)
    monkeypatch.setattr('game_hub.native.sr_quick_farm.QuickFarm', quick)
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda *_: SimpleNamespace(navigate_stage=Mock()))
    return engine, port, limits


def test_all_quick_farmed_closes_the_challenge_page_and_reports_both_counts(monkeypatch):
    quick = FakeQuick(swept=7)
    engine, port, limits = engine_with(monkeypatch, quick)
    result = engine.power()
    assert quick.budgets == [7] and limits == []
    assert '完成 7 次（快速刷取 7 次，战斗 0 次）' in result
    port.close_challenge.assert_called_once_with()
    port.exit_to_world.assert_not_called()


def test_runs_left_after_tickets_run_out_are_fought(monkeypatch):
    quick = FakeQuick(swept=3)
    engine, port, limits = engine_with(monkeypatch, quick, batches=[4])
    assert '完成 7 次（快速刷取 3 次，战斗 4 次）' in engine.power()
    assert limits == [4]
    port.close_challenge.assert_not_called()
    port.exit_to_world.assert_called_once_with()


def test_retry_with_fixed_rounds_does_not_sweep_again_what_was_recorded(monkeypatch):
    # Five runs were swept before the item failed; this attempt finds no 券 and fights the last two.
    quick = FakeQuick(done=5)
    engine, _, limits = engine_with(monkeypatch, quick, rounds=7, batches=[2])
    assert '完成 7 次（快速刷取 5 次，战斗 2 次）' in engine.power()
    assert quick.budgets == [2] and limits == [2]


def test_retry_with_all_fixed_rounds_recorded_only_closes_the_page(monkeypatch):
    quick = FakeQuick(done=7)
    engine, port, limits = engine_with(monkeypatch, quick, rounds=7)
    assert '完成 7 次（快速刷取 7 次，战斗 0 次）' in engine.power()
    assert quick.budgets == [] and limits == []
    port.close_challenge.assert_called_once_with()


def test_retry_reads_the_record_of_this_account_only(tmp_path):
    (tmp_path / ('acct2-' + RECORD)).write_text(json.dumps({'sweeps': [{'stage': STAGE['value'], 'count': 4, 'state': 'done'}]}),
                                                encoding='utf-8')
    config = NativeConfig(game='starrail', stage=STAGE['value'], sr_quick_farm=True)
    one = QuickFarm(SimpleNamespace(), SimpleNamespace(directory=tmp_path, evidence_prefix='acct1-'), config, Mock())
    two = QuickFarm(SimpleNamespace(), SimpleNamespace(directory=tmp_path, evidence_prefix='acct2-'), config, Mock())
    assert (one.recorded(), two.recorded()) == (0, 4)
