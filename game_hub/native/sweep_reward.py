"""S drive discs of one battery sweep (以太电池自动战斗), marked in the 获得 window's own DETAIL panel.

The window lists one '第1次使用获得：' section per sweep; the platform sweeps one battery at a time so the
whole section is visible. Never opens the inventory."""
import json
import re

from .disc_reader import SWEEP_LAYOUT, clean, parse_disc, stat_names
from .session import Attention, Unreadable, Word
from .ui import inside

GRID_X = (452, 560, 667, 774, 881, 988)
GRID_Y = (420, 555, 690)
CELLS = [(x, y) for y in GRID_Y for x in GRID_X]
# Captions under the window: 'R 弃置' / 'T 锁定', '解除…' once marked.
CAPTIONS = {'discard': ('弃置', (840, 945, 1000, 995)), 'lock': ('锁定', (990, 945, 1180, 995))}


class SweepRewards:
    def __init__(self, port, batch):
        self.p, self.u, self.s = port, port.u, port.s
        self.batch = batch
        self.cards = []
        self.current = None
        self.visited = set()
        self.boundary = False
        self.last_item = None
        self.fingerprints = {}

    def capture(self, name):
        self.s.evidence(f'{name}-sweep-{self.batch:02d}')

    def assert_settlement(self):
        self.u.read()
        if not self.p.sweep_result():
            raise Attention('自动战斗获得窗口不在，停止')

    def selected(self, cell):
        """The yellow frame the game draws above the selected cell."""
        import cv2
        x, y = cell
        best = 0.0
        for top in range(y-50, y-35, 3):
            h, sat, v = cv2.split(cv2.cvtColor(self.s.image[top:top+3, x-30:x+30], cv2.COLOR_BGR2HSV))
            best = max(best, float(((h >= 20) & (h <= 35) & (sat >= 150) & (v >= 180)).mean()))
        return best > .8

    def labelled(self, cell):
        """An occupied cell has a lit rarity strip under its icon (V 147+ on the live frame); an empty one is
        background (V about 3). OCR misses the single-digit counts, so the strip decides."""
        import cv2
        x, y = cell
        return float(cv2.cvtColor(self.s.image[y+31:y+41, x-35:x+35], cv2.COLOR_BGR2HSV)[:, :, 2].mean()) > 60

    def item_ids(self):
        self.assert_settlement()
        sections = self.u.targets(r'第\d{1,2}次使用获得[：:]', (395, 320, 600, 370))
        if len(sections) != 1 or not clean(sections[0].text).startswith('第1次'):
            raise Attention('获得窗口不是单次自动战斗，未标记')
        gold = self.p.sweep_gold()
        indexes = [CELLS.index((w.box[0]+25, w.box[1]+25)) for w in gold]
        # Rewards are sorted by kind and rarity: the S discs are one run, and the cell after it is a
        # visible non-S reward, so nothing further down can be an S disc.
        if indexes and indexes != list(range(indexes[0], indexes[0]+len(indexes))):
            raise Attention('获得窗口S盘位置不连续，未标记')
        if indexes and (indexes[-1]+1 >= len(CELLS) or not self.labelled(CELLS[indexes[-1]+1])):
            raise Attention('获得窗口S盘之后的格子不可见，未当作全部')
        self.cards = [CELLS[i] for i in indexes]
        self.boundary = True
        self.capture('zzz-sweep-enumeration')
        return list(range(len(self.cards)))

    def detail(self):
        sets_ok = [w for w in self.u.targets(r'.+\[[1-6]\]', SWEEP_LAYOUT['title'])]
        return (len(sets_ok) == 1 and
                len(self.u.targets('等级00/15', SWEEP_LAYOUT['level'])) == 1 and
                all(len([w for w in self.u.words if inside(w, rect) and word in clean(w.text)]) == 1
                    for word, rect in CAPTIONS.values()))

    def open_item(self, item_id):
        if item_id not in range(len(self.cards)):
            raise Attention('驱动盘索引不属于本次自动战斗')
        self.assert_settlement()
        if [CELLS.index((w.box[0]+25, w.box[1]+25)) for w in self.p.sweep_gold()] != \
                [CELLS.index(cell) for cell in self.cards]:
            raise Attention('获得窗口S盘位置发生变化，不打开')
        x, y = self.cards[item_id]
        self.s.click(Word('S驱动盘', (x-25, y-25, 50, 50), 1))
        self.u.wait(lambda: self.selected(self.cards[item_id]) and self.detail(), '本次S盘详情')
        self.current = item_id

    def caption_state(self, kind):
        """True (解除…), False (plain caption), None when unreadable or ambiguous."""
        word, rect = CAPTIONS[kind]
        found = ['解除' in clean(w.text) for w in self.u.words
                 if w.score >= .9 and inside(w, rect) and word in clean(w.text)]
        return found[0] if len(found) == 1 else None

    def read_item(self):
        for attempt in range(3):
            try:
                return self._read_item_once()
            except Attention as exc:
                if attempt == 2 or '未完整可靠识别' not in str(exc) and '标题未唯一识别' not in str(exc):
                    raise
                self.u.log('驱动盘本帧读取不完整，重新截屏核对；未发送标记')
                self.s.sleep(.6)

    def _read_item_once(self):
        self.u.wait(lambda: self.selected(self.cards[self.current]) and self.detail(), '驱动盘详情稳定后读取', timeout=6)
        words = list(self.u.words)
        # The stylized title can read just under .95; accept only an identical tight re-read at .95+.
        titles = [w for w in words if inside(w, SWEEP_LAYOUT['title']) and re.fullmatch(r'.+\[[1-6]\]', clean(w.text))]
        if len(titles) == 1 and titles[0].score < .95:
            again = [c for c in self.s.ocr_region(SWEEP_LAYOUT['title']) if c.score >= .95 and
                     clean(c.text) == clean(titles[0].text)]
            if len(again) == 1:
                words = [w for w in words if w is not titles[0]] + [Word(titles[0].text, titles[0].box, again[0].score)]
        words = [self.reread_field(w) for w in words]
        locked, discarded = self.caption_state('lock'), self.caption_state('discard')
        reliable = locked is not None and discarded is not None
        item = parse_disc(words, locked=True if locked is None else locked,
                          discarded=bool(discarded), states_reliable=reliable, layout=SWEEP_LAYOUT)
        self.capture(f'zzz-sweep-item-{self.current}')
        path = self.s.directory/f'zzz-sweep-{self.batch:02d}-item-{self.current}.parsed.json'
        path.write_text(json.dumps(item.model_dump(), ensure_ascii=False, indent=2), encoding='utf-8')
        if not item.complete or item.confidence < .95:
            raise Unreadable('驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续扫荡',
                             name=item.set_name, slot=item.slot)
        self.last_item = item
        self.fingerprints[str(self.current)] = item.fingerprint
        return item

    def reread_field(self, word):
        """A stat name or value just under .95 in the DETAIL rows: one tight re-read of its own box, used only when
        every sure reading equals the original text (friend 2026-11-08 '9' .901, 2026-11-09 '防御力' .92; both
        read 1.0 tight). Never turns a re-read into new information."""
        if word.score >= .95 or not any(inside(word, rect) for rect in (SWEEP_LAYOUT['main'], *SWEEP_LAYOUT['subs'])):
            return word
        text = clean(word.text)
        if not (text in stat_names() or re.fullmatch(r'\d{1,5}(?:\.\d{1,2})?%?', text)):
            return word
        x, y, w, h = word.box
        again = [c for c in self.s.ocr_region((x, y + 1, x + w, y + h - 1)) if c.score >= .95]
        if again and all(clean(c.text) == text for c in again):
            return Word(word.text, word.box, max(c.score for c in again))
        return word

    def mark(self, action):
        if action not in ('lock', 'discard') or not self.detail():
            raise Attention('驱动盘标记动作或详情无效')
        expected = self.last_item
        current = self.read_item()
        if expected is None or current.model_dump(exclude={'confidence'}) != expected.model_dump(exclude={'confidence'}):
            raise Attention('驱动盘标记前再次读回发生变化，未发送标记')
        if (action == 'lock' and current.locked) or (action == 'discard' and current.discarded):
            return
        if current.locked or current.discarded:
            raise Attention('本件已有相反标记，未切换原标记')
        self.s.key(0x54 if action == 'lock' else 0x52)
        self.s.sleep(.6)
        self.u.read()
        self.capture(f'zzz-sweep-mark-{action}-{self.current}')

    def verify(self, fingerprint, action):
        for _ in range(2):
            current = self.read_item()
            if current.fingerprint != fingerprint or not (current.locked if action == 'lock' else current.discarded):
                return False
            self.s.sleep(.3)
        self.capture(f'zzz-sweep-mark-verified-{self.current}')
        return True

    def close_item(self):
        self.visited.add(self.current)
        self.current = None

    def enumeration_complete(self):
        return self.boundary and self.visited == set(range(len(self.cards)))
