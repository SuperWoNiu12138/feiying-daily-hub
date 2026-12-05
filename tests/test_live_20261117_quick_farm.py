"""2026-11-17: friend's v1.0.91 diagnostics, StarRail run 18913e5a at 2560x1440, account 2 (毁灭之蕾·收容舱段,
拟造花萼（赤） VI, 开拓力 245/300, 券 608, dialog maximum 24, so 24 runs planned).

21 plus clicks read back 1→22; the one frame read after the next click showed '刷取次数 22' at .877 (the cost bar
on that frame '22022', i.e. 220 and 22, at .9999), the count read-back took that single frame, and the item
stopped with '快速刷取次数点击后没有变化一次' and nothing spent. The pack has only the frames' OCR words
(tests/fixtures/sr-quick-farm-count-22-20261116.json, player id removed), no image: whether that frame came right
after the click to 22 or after a click to 23 the game did not take cannot be told from it. Offline the same
dialog (friend's v1.0.89 count-21 frame, glyphs rebuilt as '22') reads '刷取次数22' at .9999, so the .877 was
not the font. Both cases are covered: read the count on further fresh frames, and click once more only when the
frames surely show the old count. The cost bar here is two separate words; the live joined-bar split stays
covered by tests/test_sr_quick_farm.py."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.config import NativeConfig
from game_hub.native.power import PowerState
from game_hub.native.session import Attention, Word
from game_hub.native.stages import bind_stage, clear_stage_binding, stage_target
from game_hub.native.sr_quick_farm import CLICK_READS, QuickFarm
from game_hub.native.ui import UI

FIXTURE = Path(__file__).parent / 'fixtures' / 'sr-quick-farm-count-22-20261116.json'
STAGE = 'sr:712ee817b0952547'  # 毁灭之蕾 · 收容舱段
COUNT_BOX = (896, 549, 126, 28)
DATA = json.loads(FIXTURE.read_text(encoding='utf-8'))


def words(key):
    return [Word(w['text'], tuple(w['box']), w['score']) for w in DATA[key]]


DIALOG_1, COUNT_22 = words('dialog-1'), words('count-22')
FRIEND_WEAK = next(w for w in COUNT_22 if w.text.startswith('刷取次数'))
CHALLENGE = [Word('毁灭之蕾·拟造花萼（赤）', (1208, 119, 360, 33), .99), Word('快速刷取', (996, 966, 102, 32), .9999),
             Word('挑战', (1560, 958, 68, 42), .9999)]


class Game:
    """The friend's dialog. `hold[n]`: reads after a click still showing the old count before n appears;
    `swallow`: counts whose first click the game ignores; `weak[n]`: first reads of n giving the friend's .877
    word (or `weak_score`); `crop`: ocr_region answer for the count field (none by default)."""

    def __init__(self, hold=None, swallow=(), weak=None, crop=None, late=False, weak_score=None):
        self.weak_score = weak_score or FRIEND_WEAK.score
        self.screen, self.count, self.shown, self.tickets, self.power = 'challenge', 1, 1, 608, 245
        self.hold, self.swallow, self.weak, self.crop, self.late = dict(hold or {}), set(swallow), dict(weak or {}), crop, late
        self.clicks, self.evidences, self.directory, self.image, self.last_words = [], [], None, None, []
        self.pending = 0

    def dialog_words(self):
        base = [w for w in DIALOG_1 if not w.text.startswith('刷取次数') and w.text not in ('10', 'A1')]
        n = self.shown
        if self.weak.get(n):
            self.weak[n] -= 1
            count = Word(FRIEND_WEAK.text.replace('22', str(n)), FRIEND_WEAK.box, self.weak_score)
        else:
            count = Word(f'刷取次数 {n}', COUNT_BOX, .9999)
        return base + [count, Word(str(10 * n), (942, 680, 50, 30), .9999), Word(str(n), (1036, 682, 32, 26), .9999)]

    def read(self):
        if self.screen == 'dialog' and self.shown != self.count:
            if self.pending:
                self.pending -= 1
            else:
                self.shown = self.count
        if self.screen == 'challenge':
            self.last_words = CHALLENGE + [Word(f'{self.power}/300', (1638, 53, 96, 22), .9999)]
        elif self.screen == 'dialog':
            self.last_words = self.dialog_words()
        else:
            self.last_words = [Word('快速刷取', (892, 246, 134, 36), .9999), Word('刷取次数', (860, 319, 100, 30), .9999),
                               Word(f'{self.total}/{self.total}', (1010, 319, 50, 30), .9999),
                               Word('关闭', (740, 798, 58, 32), .9999), Word(f'{self.tickets}/1000', (1278, 53, 108, 22), .9999)]
        return list(self.last_words)

    def ocr_region(self, rect, threshold=.95):
        x, y, w, h = COUNT_BOX
        if self.crop and rect[0] <= x and rect[1] <= y and x + w <= rect[2] and y + h <= rect[3]:
            text, score = self.crop(self.shown)
            return [Word(text, (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]), score)]
        return []

    def click(self, word):
        self.clicks.append(word.text)
        if word.text == '快速刷取' and self.screen == 'challenge':
            self.screen = 'dialog'
        elif word.text == '次数加' and self.screen == 'dialog':
            target = self.count + 1
            if target in self.swallow:
                self.swallow.discard(target)
                if self.late:  # taken after all, but every read-back frame still shows the old count
                    self.count, self.pending = target, CLICK_READS
                return
            self.count = target
            self.pending = self.hold.pop(target, 0)
        elif word.text == '取消' and self.screen == 'dialog':
            self.screen = 'challenge'
        elif word.text == '确认' and self.screen == 'dialog':
            self.screen, self.total = 'done', self.count
            self.tickets -= self.count
            self.power -= 10 * self.count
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


@pytest.fixture(autouse=True)
def bound_stage():
    # Same-name calyxes show no region on their page; the navigation binds the stage it entered.
    bind_stage(stage_target(STAGE))
    yield
    clear_stage_binding()


def run(game):
    config = NativeConfig(game='starrail', stage=STAGE, sr_quick_farm=True)
    port = SimpleNamespace(u=UI(game, 'starrail', lambda *_: None),
                           read=lambda: PowerState(STAGE, game.power, 10, 1, 24), refill_prompt=lambda: False)
    log = Mock()
    quick = QuickFarm(port, game, config, log)
    port.u.read()
    return quick.run(PowerState(STAGE, game.power, 10, 1, 24), game.power // 10), log


def test_fixture_is_the_friends_dialog_without_player_id():
    text = FIXTURE.read_text(encoding='utf-8')
    assert 'UID' not in text.upper() and '已隐藏' not in text
    assert (FRIEND_WEAK.text, FRIEND_WEAK.box, FRIEND_WEAK.score) == ('刷取次数 22', COUNT_BOX, .877224)
    assert {w.text for w in COUNT_22} >= {'22022', '24', '608/1000', '245/300'}


def test_friends_weak_frame_after_the_click_to_22_is_read_again_and_all_24_run():
    game = Game(weak={22: 1})
    done, log = run(game)
    assert done == 24 and game.clicks == ['快速刷取'] + ['次数加'] * 23 + ['确认', '关闭']
    assert (game.tickets, game.power) == (584, 5)
    assert 'quick-farm-attention' not in game.evidences
    assert '券 608 → 584' in log.call_args.args[0]


def test_count_redrawn_late_after_a_click_is_waited_out_without_another_click():
    game = Game(hold={22: 2})
    assert run(game)[0] == 24 and game.clicks.count('次数加') == 23


def test_click_not_taken_is_clicked_once_more_and_each_click_still_read_back():
    game = Game(swallow={23})
    assert run(game)[0] == 24
    assert game.clicks.count('次数加') == 24 and 'quick-farm-unchanged-1' in game.evidences


def test_click_shown_only_late_jumps_by_two_and_cancels_without_confirm():
    game = Game(swallow={23}, late=True)
    with pytest.raises(Attention, match='从 22 变成 24'):
        run(game)
    assert '确认' not in game.clicks and game.clicks[-1] == '取消' and game.screen == 'challenge'


def test_count_never_surely_read_cancels_without_confirm():
    game = Game(weak={22: 99})
    with pytest.raises(Attention, match='无法读取'):
        run(game)
    # The fixed anchors still confirm the dialog, so 取消 is clicked although the count stays unreadable.
    assert '确认' not in game.clicks and game.clicks[-1] == '取消' and game.screen == 'challenge'


def test_weak_count_confirmed_by_a_wider_crop_with_the_same_number():
    game = Game(weak={n: 99 for n in range(2, 25)}, weak_score=.93, crop=lambda n: (f'刷取次数{n}', .998))
    assert run(game)[0] == 24 and game.clicks.count('次数加') == 23


def test_weak_count_with_a_crop_reading_another_number_is_not_confirmed():
    game = Game(weak={22: 99}, weak_score=.93, crop=lambda n: (f'刷取次数{n + 1}', .998))
    with pytest.raises(Attention, match='无法读取'):
        run(game)
    assert '确认' not in game.clicks


def test_final_check_reads_fresh_frames_before_confirm():
    # The selection's last read-back is sure; the next frame is weak again, the one after it sure.
    game = Game(weak={24: 0})
    original = game.dialog_words
    calls = {'n': 0}

    def words_after_24():
        if game.shown == 24:
            calls['n'] += 1
            if calls['n'] == 2:
                game.weak[24] = 1
        return original()
    game.dialog_words = words_after_24
    assert run(game)[0] == 24 and game.clicks[-2:] == ['确认', '关闭']
