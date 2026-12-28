"""Screen-scoped navigation shared by the independent game operations."""
from __future__ import annotations

import json
import re
import time
from functools import lru_cache

from .session import ASSETS, Attention, Word, find, match_word, text_forms


@lru_cache(maxsize=1)
def screens():
    return json.loads((ASSETS / 'screens.json').read_text(encoding='utf-8'))


def inside(word, rect):
    x, y, w, h = word.box
    return rect[0] <= x+w/2 <= rect[2] and rect[1] <= y+h/2 <= rect[3]


class UI:
    def __init__(self, session, game, log):
        self.s, self.game, self.log = session, game, log
        self.words = []

    def read(self):
        self.words = self.s.read()
        note = self.s.__dict__.pop('reread_note', None)
        if note:
            self.log(note)
        return self.words

    def text(self, pattern, rect=None):
        return find(self.words, pattern, rect)

    def targets(self, pattern, rect=None):
        matched = [match_word(w, pattern) for w in self.words
                   if w.score >= .9 and (rect is None or inside(w, rect))]
        return [w for w in matched if w is not None]

    def reread_targets(self, pattern, rect, tight):
        """targets(), else one bounded re-read of the calibrated tight field (>= .95, exact pattern).

        Decorations near a label (sparkles, spacing) can lower or break the whole-screen
        reading although the glyphs are clear; never relaxes the pattern or ambiguity."""
        found = self.targets(pattern, rect)
        if len(found) > 1 or (found and found[0].score >= .95) or not hasattr(self.s, 'ocr_region'):
            return found
        again = [w for w in (match_word(c, pattern) for c in self.s.ocr_region(tight) if c.score >= .95)
                 if w is not None]
        return again if len(again) == 1 else found

    # Agreeing re-reads (user 2026-11-11: 一次性就在95以上就过，不在就多看几次). A page anchor or fixed button
    # label read below .95 is read again in crops a few pixels apart around its own box; it counts when at
    # least SURE_AGREE readings (the original included) give its text at >= .85 and none at >= .8 gives other
    # text. Only for text known in advance: never for equipment, amounts or other values.
    SURE_AGREE = 3
    SURE_CROPS = ((-2, -2, 2, 2), (-6, -4, 6, 4), (1, 1, -1, -1), (-4, 0, 4, 0))

    def sure(self, word):
        """Is this matched label sure: one reading at .95, or agreeing crops (see SURE_CROPS)?"""
        if word is None:
            return False
        if word.score >= .95:
            return True
        if word.score < .85 or not hasattr(self.s, 'ocr_region'):
            return False
        cache = getattr(self, '_sure_cache', None)
        if cache is None or cache[0] is not self.words:
            cache = self._sure_cache = (self.words, {})
        key = (tuple(word.box), word.text)
        if key not in cache[1]:
            expected = set(text_forms(word.text))
            x, y, w, h = word.box
            agree, conflict = 1, False
            for dx1, dy1, dx2, dy2 in self.SURE_CROPS:
                rect = (max(0, x+dx1), max(0, y+dy1), min(1920, x+w+dx2), min(1080, y+h+dy2))
                for again in self.s.ocr_region(rect, threshold=.8):
                    if not again.text.strip():
                        continue
                    if expected & set(text_forms(again.text)):
                        agree += again.score >= .85
                    else:
                        conflict = True
            cache[1][key] = agree >= self.SURE_AGREE and not conflict
        return cache[1][key]

    # Crops around a value's own box, tight first (x, y margin in px).
    CONFIRM_MARGINS = ((6, 3), (10, 6), (14, 8), (20, 10))

    def confirmed(self, word, pattern, value=None):
        """Is this value (a `targets(pattern)` match) sure: one reading at .95, or a re-read that equals it?

        The .95 gate and "a re-read must equal the original reading" are unchanged from the single tight
        re-read; only the number of crops tried grew (friend 2026-11-16, 2560x1440: crafting title
        '以太电池× 71' .947, tight crop borderline and live under .95, wider crops .998 with the same number;
        25/25 historical crafting-title and sweep-dialog readings agree at every margin). Every crop is read:
        any reading matching `pattern` with another value refuses; one at .95 with the same value confirms;
        readings not matching the pattern neither confirm nor conflict. Not `sure()`: never an agreement at .85."""
        if value is None:
            value = lambda text: re.sub(r'\s+', '', text)
        if word.score >= .95:
            return True
        if not hasattr(self.s, 'ocr_region'):
            return False
        expected = value(word.text)
        x, y, w, h = word.box
        agree = False
        for mx, my in self.CONFIRM_MARGINS:
            rect = (max(0, x-mx), max(0, y-my), min(1920, x+w+mx), min(1080, y+h+my))
            for again in self.s.ocr_region(rect, threshold=.8):
                matched = match_word(again, pattern)
                if matched is None:
                    continue
                if value(matched.text) != expected:
                    return False
                agree = agree or matched.score >= .95
        return agree

    def navigation_targets(self, pattern, rect, threshold=.9):
        from .observation import navigation_labels
        return navigation_labels(self.words, pattern, rect, threshold)

    def observe(self, predicate, *, attempts=4, stable_reads=1):
        """Bounded fresh reads only. Never swallow ambiguity/cancellation/input errors."""
        if not 1 <= stable_reads <= attempts <= 10:
            raise ValueError('Invalid observation budget')
        consecutive = 0
        for attempt in range(attempts):
            if attempt:
                self.s.sleep(.4)
            self.read()
            value = predicate()
            consecutive = consecutive + 1 if value else 0
            if consecutive >= stable_reads:
                return value
        return None

    def area(self, screen, name):
        return screens()[f'{"sr" if self.game == "starrail" else "zzz"}/{screen}/{name}']

    def locate(self, screen, name):
        area = self.area(screen, name)
        if area['text']:
            return self.text(re.escape(area['text']), area['rect'])
        if area.get('template'):
            matches = self.s.template(area['template'], area['rect'], threshold=area.get('threshold', .88))
            if len(matches) > 1:
                raise Attention('入口不唯一：' + name)
            return matches[0] if matches else None
        return None

    def area_click(self, screen, name, *, anchored=False):
        word = self.locate(screen, name)
        if not word and anchored:
            # Fixed hitboxes are only used after a caller verifies the owning
            # screen. A missing text/template must never fall back to a click.
            area = self.area(screen, name)
            if not area['text'] and not area.get('template'):
                x1, y1, x2, y2 = area['rect']
                word = Word(name, (x1, y1, x2-x1, y2-y1))
        if not word:
            raise Attention(f'当前画面未识别到 {screen} / {name}')
        self.s.click(word)

    def click(self, pattern, rect=None, *, navigation_guard=None):
        target = self.text(pattern, rect) if navigation_guard is None or navigation_guard() else None
        # Only explicitly scoped, reversible navigation may reobserve a missing
        # label. Never retry a purchase/claim or carry an old page guard forward.
        if not target and navigation_guard is not None:
            for _ in range(3):
                self.s.sleep(.4)
                self.read()
                if not navigation_guard():
                    continue
                target = self.text(pattern, rect)
                if target:
                    break
        if not target:
            raise Attention('当前画面没有找到按钮：' + pattern)
        self.s.click(target)

    def wait(self, predicate, label, timeout=20, *, stable_reads=1):
        if not 1 <= stable_reads <= 10:
            raise ValueError('Invalid stable observation count')
        self.log('等待：'+label)
        until = time.monotonic() + timeout
        notice_closed = 0
        consecutive = 0
        while time.monotonic() < until:
            self.read()
            if self.game == 'zzz':
                from .zzz_daily import retry_network_error
                if retry_network_error(self):
                    consecutive = 0
                    continue
            if self.game == 'zzz' and notice_closed < 3:
                from .zzz_daily import dismiss_auto_dismantle_notice, dismiss_training_update
                if dismiss_training_update(self) or dismiss_auto_dismantle_notice(self):
                    notice_closed += 1
                    consecutive = 0
                    self.s.sleep(.4)
                    continue
            value = predicate()
            if not value and self.game == 'zzz' and notice_closed < 3:
                # After the awaited screen: a step waiting for its own reward window still sees it first.
                from .zzz_daily import dismiss_event_reward
                if dismiss_event_reward(self):
                    notice_closed += 1
                    consecutive = 0
                    self.s.sleep(.4)
                    continue
            consecutive = consecutive + 1 if value else 0
            if consecutive >= stable_reads:
                return value
            self.s.sleep(.4)
        self.log('画面未在时限内稳定：'+label+'；未重复输入')
        raise Attention('等待画面超时：' + label)

    def reward_popup(self):
        if not self.targets('获得奖励|获得物品|领取成功|获取奖励|获得道具'):
            return False
        target = self.text('确认|确定|点击.*关闭|点击.*继续', (300, 500, 1700, 1080))
        if target:
            self.s.click(target)
        else:
            # Escape only dismisses a positively identified reward popup.
            self.s.key(0x1B)
        return True

    def world(self):
        if self.game == 'starrail':
            return bool(self.targets('导航|任务|角色|手机', (0, 0, 1910, 250)) or
                        self.s.white_symbol('sr_normal_world_ui_icon_01', (1800, 0, 1910, 110), threshold=.85))
        return bool(self.locate('normal_world_basic', '功能导览'))

    def team(self):
        return (self.game=='starrail' and self.text('队伍',(0,0,450,160)) and
                self.text('快速编队',(1000,850,1600,1080)) and
                self.text('开始挑战',(1300,900,1920,1080)))

    # Bounded Esc on an unknown startup screen (user 2026-11-12: 可以加上这个限次的esc, after new event pages
    # stopped runs): only after STARTUP_ESC_AFTER seconds of a readable screen nothing else recognizes, at most
    # STARTUP_ESC_LIMIT presses per run, STARTUP_ESC_GAP apart; never a click, and never on a screen that may be
    # loading, updating, connecting, asking for an account or offering to quit.
    STARTUP_ESC_AFTER = 10
    STARTUP_ESC_GAP = 2
    STARTUP_ESC_LIMIT = 5
    # Words about versions, updates and downloads no longer hold the press back (user 2026-11-21: 不管是不是版本相关
    # 都跳, after "距离3.4版本上线还有10天" on the sign-in event page stopped run 0ccd7659 without one).
    STARTUP_NO_ESC = r'.*(加载|载入|正在|重启|修复|网络|连接|%|验证|账号|密码|协议|退出|适龄|CADPA).*'
    # ZZZ's loading screen is a television between shelves of video tapes and says nothing about loading; the
    # tape labels OCR as these words (2026-11-20: run e671e1af spent all five presses on it, then stopped on the
    # sign-in event page that followed; none of the labels appears on any of 7149 other recorded frames).
    ZZZ_LOADING_LABELS = frozenset({'[015]', '9E-1', 'oxo', '012', '120!'})

    def startup_loading(self):
        """A startup screen that is still loading: not unknown, so it neither starts the wait nor gets an Esc."""
        sure = {re.sub(r'\s+', '', w.text) for w in self.words if w.score >= .9}
        if self.game == 'starrail':
            # Entering the world: the client version followed by the UID in one line, above a progress bar.
            return any(re.fullmatch(r'CNPR[O0]DWin.*UID[:：]?\d+', text) for text in sure)
        return self.game == 'zzz' and bool(sure & self.ZZZ_LOADING_LABELS)

    STARTUP_BATTLE_WAITS = 240   # of at least 2 seconds each, per run

    def startup_battle(self):
        """A battle that is already running when the run starts: enemies attack a character left standing next to them
        (2026-12-27 run df817d82: every item failed on it for 14 minutes). Turn the game's own auto battle on and wait
        it out; it costs nothing. True while it lasts."""
        if self.game != 'starrail' or getattr(self.s, 'readonly', False) or getattr(self.s, 'image', None) is None:
            return False
        from .battle import AutoBattle, auto_state
        resume = self.targets('继续战斗', (1430, 930, 1830, 1030))
        if len(resume) == 1 and self.targets('战斗暂停', (80, 20, 320, 75)):
            self.log('登录后处于战斗暂停页，点击继续战斗')
            self.s.click(resume[0])
            self.s.sleep(2)
            return True
        state = auto_state(self.s.image)
        if state is None:
            return False
        waits = self.s._startup_battle_waits = getattr(self.s, '_startup_battle_waits', 0) + 1
        if waits == 1:
            self.log('登录后已在战斗中，开启自动战斗并等待结束')
        if waits > self.STARTUP_BATTLE_WAITS:
            raise Attention('登录后遇到的战斗长时间没有结束')
        if state is False:
            AutoBattle(self.s, self.log).ensure()
        self.s.sleep(2)
        return True

    def startup_esc_allowed(self):
        sure = [w for w in self.words if w.score >= .9 and w.text.strip()]
        return len(sure) >= 2 and not any(re.fullmatch(self.STARTUP_NO_ESC, re.sub(r'\s+', '', w.text)) for w in sure)

    def ready(self):
        """Only advances the recognized title screen; a login page goes to self.login (multi-account only, never typed)."""
        unknown_since = None
        waited = 0
        while waited < 120:
            waited += 1
            streak, unknown_since = unknown_since, None   # any recognized or handled screen restarts the wait
            self.read()
            if self.game=='zzz':
                from .zzz_daily import dismiss_auto_dismantle_notice, dismiss_event_reward, dismiss_overflow_notice, retry_network_error
                if (retry_network_error(self) or dismiss_auto_dismantle_notice(self) or dismiss_overflow_notice(self)
                        or dismiss_event_reward(self)
                        or self.decline_pass_gift()):
                    continue
            # UID is present on login rewards and loading screens too. It is
            # not proof that the world/menu can be operated.
            if self.login_reward():
                continue
            if self.game=='starrail':
                challenge=(self.targets('侵蚀隧洞|凝滞虚影|拟造花萼.*|(?:位面)?饰品提取',(0,0,1200,250)) and
                           self.text('挑战|开始挑战',(1300,900,1920,1080)))
                settlement=(self.text('挑战成功|挑战完成',(600,150,1300,330)) and
                            self.text('退出关卡',(350,800,1050,1080)))
                if challenge or settlement or self.sr_reward_detail():
                    return
            if self.reward_popup():
                continue
            if self.zzz_leftover_settlement() is not None:
                return
            if (self.world() or self.team() or self.zzz_team_page() or self.zzz_pass_page()
                    or self.targets('开拓等级|(?:星际和平)?指南|经营状况|每日实训|委托|邮箱|邮件|无名勋礼|丽都城募|快捷手册')):
                return
            if self.targets('.*(验证码|账号密码|输入密码|扫码登录|用户协议|隐私政策).*'):
                # A multi-account run marks that account's saved login expired (accounts.login_expired).
                login = getattr(self, 'login', None)
                if login is None:
                    raise Attention('游戏需要登录或确认协议，请在游戏中完成后重新开始')
                login()
                continue
            enter = self.text('点击进入|点击开始|开始游戏|进入游戏|点击任意处进入游戏|点击进入游戏')
            if enter:
                self.s.click(enter)
                self.s.sleep(3)
                continue
            if self.startup_loading():
                self.s.sleep(1)
                continue
            if self.startup_battle():
                waited -= 1   # has its own limit
                continue
            now = time.monotonic()
            unknown_since = streak or now
            pressed = getattr(self.s, '_startup_escapes', 0)
            if (pressed < self.STARTUP_ESC_LIMIT and self.startup_esc_allowed() and
                    now - unknown_since >= (self.STARTUP_ESC_GAP if pressed else self.STARTUP_ESC_AFTER)):
                pressed += 1
                self.s._startup_escapes = pressed
                self.s.evidence(f'startup-unknown-esc-{pressed}')
                self.log(f'开局画面未识别，按 Esc 返回（第 {pressed}/{self.STARTUP_ESC_LIMIT} 次，未点击）')
                self.s.key(0x1B)
                unknown_since = time.monotonic()
                self.s.sleep(1)
                continue
            self.s.sleep(1)
        raise Attention('游戏未进入可操作画面，请检查登录、更新或网络提示')

    def zzz_pass_page(self):
        if self.game!='zzz':
            return False
        from .zzz_daily import ZZZDailies
        return ZZZDailies(self,None).battle_pass_page()

    def decline_pass_gift(self):
        """Only 取消 on '城募赠礼已解锁，是否立即前往？'; never travel to the gift page."""
        from .zzz_daily import ZZZDailies
        cancel=ZZZDailies(self,None).bp_gift_prompt()
        if cancel is None:
            return False
        self.s.evidence('zzz-battle-pass-gift-prompt')
        self.log('城募赠礼解锁提示：只点击取消，不前往赠礼页')
        self.s.click(cancel)
        return True

    def login_reward(self):
        """Claim the entitled daily login reward (monthly card / supply). True when an input was sent.

        After a cold game start it can appear late, in the middle of navigation."""
        if self.game=='zzz':
            from .zzz_daily import dismiss_monthly_card, dismiss_login_bonus
            return bool(dismiss_login_bonus(self) or dismiss_monthly_card(self))
        if self.game=='starrail' and self.text('列车补给',(600,0,1300,200)):
            claim=self.text('点击领取今日补给',(500,750,1450,1050))
            if claim:
                self.s.evidence('startup-supply-before')
                self.s.click(claim)
                return True
        return False

    def zzz_leftover_settlement(self):
        """The 挑战结果 page with its 完成 button, or None. Never matched without all three anchors."""
        if self.game!='zzz':
            return None
        result=self.zzz_result_title()
        leave=self.text('完成',(1560,990,1850,1065))
        again=self.text('再来一次',(1200,990,1530,1065))
        if all(self.sure(word) for word in (result,leave,again)):
            return leave
        return None

    def zzz_result_title(self):
        """The decorative 挑战结果 heading, confirmed by a tight re-read when the screen read is weak."""
        title=self.text('挑战结果',(700,130,1250,300))
        if title is None or title.score<.95:
            again=self.reread_targets('挑战结果',(700,130,1250,300),(724,160,1192,277))
            title=again[0] if len(again)==1 else title
        return title

    def zzz_failed_result_exit(self):
        """The 退出 button of a failed battle's result page (title present, no success buttons), or None."""
        if self.game!='zzz' or not self.zzz_result_title():
            return None
        if self.targets('完成',(1560,990,1850,1065)) or self.targets('再来一次',(1200,990,1530,1065)):
            return None
        found=[w for w in self.targets('退出',(1560,990,1900,1075)) if self.sure(w)]
        return found[0] if len(found)==1 else None

    def zzz_team_page(self):
        return (self.game=='zzz' and len(self.targets('战斗设置',(100,970,330,1060)))==1 and
                len(self.targets('预备编队',(340,970,620,1060)))==1 and
                len(self.targets('出战',(1600,970,1880,1060)))==1)

    def zzz_disc_entry(self):
        if self.game!='zzz':return False
        anchors=[self.targets('奖励详情',(810,470,1050,540)),
                 self.reread_targets('等级Lv[.]60',(1550,15,1770,90),(1580,30,1725,72)),
                 self.targets('自动拆解',(130,990,330,1065)),self.targets('下一步',(1570,990,1820,1065))]
        return all(len(words)==1 and self.sure(words[0]) for words in anchors)

    def sr_challenge_page(self):
        return bool(self.game=='starrail' and self.text('挑战',(1300,900,1920,1080)) and
                    self.targets('.*(?:侵蚀隧洞|拟造花萼|凝滞虚影|饰品提取).*',(0,0,1200,250)))

    def sr_reward_detail(self):
        """A settlement reward tooltip: exactly one known relic/credit title in its header."""
        if self.game!='starrail':
            return False
        from .relic_reader import pieces
        titles=[w for w in self.words if 780<=w.box[0]<=1485 and 315<=w.box[1]<=380 and w.score>=.95
                and (w.text.strip() in pieces() or w.text.strip()=='信用点')]
        return len(titles)==1

    def back_world(self, until=None):
        """Leave known pages until the open world shows, or earlier once `until()` holds on a fresh read."""
        unknown_frames = 0
        settle_until = 0
        attempts = 0
        while attempts < 8:
            attempts += 1
            self.read()
            if self.world() or (until is not None and until()):
                return
            if self.sr_reward_detail():
                # Closing the tooltip only returns to the verified settlement;
                # it never marks equipment or starts another challenge.
                self.s.evidence('sr-leave-settlement-detail')
                self.s.click(Word('关闭结算物品详情',(1838,42,50,50)))
                self.wait(lambda:not self.sr_reward_detail() and bool(
                              self.world() or self.text('挑战成功|挑战完成',(600,150,1300,330))),
                          '关闭结算物品详情并返回结算')
                continue
            if self.login_reward():
                continue
            if self.game=='zzz':
                from .zzz_daily import dismiss_auto_dismantle_notice, dismiss_event_reward, dismiss_overflow_notice, retry_network_error
                if (retry_network_error(self) or dismiss_auto_dismantle_notice(self) or dismiss_overflow_notice(self)
                        or dismiss_event_reward(self)
                        or self.decline_pass_gift()):
                    continue
                leave=self.zzz_leftover_settlement()
                if leave is None:
                    # A failed battle's result page has only 退出 (no 再来一次/完成).
                    failed=self.zzz_failed_result_exit()
                    if failed is not None:
                        self.s.evidence('zzz-leave-failed-result')
                        self.log('绝区零战斗失败结果页，仅点击退出离开')
                        self.s.click(failed)
                        self.wait(lambda:not self.text('挑战结果',(700,130,1250,300)),'离开战斗失败结果页')
                        settle_until=time.monotonic()+45
                        continue
                if leave is not None:
                    # A leftover settlement (e.g. after a manual takeover) is only
                    # left via "完成"; never "再来一次", and no disc is touched.
                    self.s.evidence('zzz-leave-unprocessed-settlement')
                    self.log('绝区零结算页未经平台处理，仅点击完成离开；未标记装备、未再来一次')
                    self.s.click(leave)
                    self.wait(lambda:not self.text('挑战结果',(700,130,1250,300)),'离开已确认的结算页')
                    settle_until=time.monotonic()+45
                    continue
                from .zzz_daily import ZZZDailies
                daily=ZZZDailies(self,None)
                if daily.shortcuts_page() or daily.map_page():
                    self.s.key(0x1B)
                    continue
            if self.zzz_team_page():
                # Leaving the pre-battle team page never fights; it returns to the entry page.
                self.s.evidence('zzz-daily-leave-team-page')
                self.s.key(0x1B)
                self.wait(lambda:not self.zzz_team_page(),'离开未出战的队伍页')
                continue
            if self.game=='zzz':
                from .zzz_battery import sweep_dialog_open, sweep_result_window
                if sweep_result_window(self):
                    # A battery sweep's 获得 window left open by a stopped or paused run (friend's
                    # v1.0.73 diagnostics, 2026-11-06): closing it spends nothing and keeps any marks.
                    self.s.evidence('zzz-daily-leave-sweep-result')
                    self.s.key(0x1B)
                    self.wait(lambda:not sweep_result_window(self),'关闭自动战斗获得窗口')
                    continue
                if sweep_dialog_open(self):
                    # The 自动战斗 dialog, where the crafting page's back button lands (friend's v1.0.90
                    # diagnostics, 2026-11-16): closing it spends nothing (the same Esc close_to_entry uses,
                    # live evidence zzz-craft-close-esc-*). An Esc is sometimes swallowed: the loop's own
                    # budget bounds the presses. Nothing in the dialog is clicked.
                    self.s.evidence('zzz-daily-leave-sweep-dialog')
                    self.s.key(0x1B)
                    self.s.sleep(1.2)
                    continue
            if self.zzz_disc_entry():
                self.s.evidence('zzz-daily-leave-disc-entry')
                self.s.key(0x1B)
                self.wait(lambda:self.world() or len(self.targets('日常|训练|作战',(600,120,1800,230)))>=2,
                          '离开已确认驱动盘入口返回街区或手册')
                continue
            if self.reward_popup():
                continue
            if self.team():
                self.s.key(0x1B)
                self.wait(lambda:self.world() or
                          (self.targets('.*(?:侵蚀隧洞|拟造花萼|凝滞虚影|饰品提取).*',(0,0,1200,250)) and
                           self.text('挑战|开始挑战',(1300,900,1920,1080))),
                          '关闭队伍并返回副本入口')
                continue
            if self.game=='starrail' and self.sr_challenge_page():
                # The page animates in after leaving a settlement and swallows
                # an early Escape. Require two stable frames, then re-press
                # only while the same challenge page is still positively shown.
                if not self.observe(self.sr_challenge_page, attempts=6, stable_reads=2):
                    continue
                for attempt in range(3):
                    self.s.key(0x1B)
                    try:
                        # A challenge entered from the guide closes back to that guide;
                        # the loop then leaves the known guide menu as usual.
                        self.wait(lambda:self.world() or len(self.targets('星际和平指南',(0,0,400,120)))==1,
                                  '关闭副本并等待主界面加载',timeout=20 if attempt==2 else 6)
                        break
                    except Attention:
                        self.read()
                        if attempt==2 or not self.sr_challenge_page():
                            raise
                        self.log('副本页仍在且已稳定，再次关闭（只读确认后）')
                continue
            if self.game=='starrail':
                settled=self.text('挑战成功|挑战完成',(600,150,1300,330))
                leave=self.text('退出关卡',(400,850,1000,1080))
                again=self.text('再来一次|再次挑战',(1050,850,1500,1080))
                if all(self.sure(word) for word in (settled,leave,again)):
                    # A settlement-only recovery deliberately leaves this page.
                    # Subsequent claims may exit it, but must never repeat battle.
                    self.s.click(leave)
                    self.wait(lambda:self.world() or
                              (self.targets('.*(?:侵蚀隧洞|拟造花萼|凝滞虚影|饰品提取).*',(0,0,1200,250)) and
                               self.text('挑战|开始挑战',(1300,900,1920,1080))),
                              '离开已确认结算并返回副本入口或世界')
                    continue
            # Only leave known non-battle menus. Never Escape out of a fight,
            # a selection reward or a purchase dialog by guessing.
            if self.targets('开拓等级|(?:星际和平)?指南|每日实训|委托|邮箱|邮件|无名勋礼|经营状况|丽都城募|快捷手册|训练|日常|地图|录像带|选择宣传员|更多功能'):
                self.s.key(0x1B)
                continue
            back = self.text('返回', (0, 0, 400, 200))
            if back:
                self.s.click(back)
                continue
            if self.game == 'zzz' and self.locate('menu', '按钮-返回'):
                self.area_click('menu', '按钮-返回')
                continue
            # A transition can temporarily hide every menu anchor. Observe
            # fresh frames before stopping; never use Escape on that unknown
            # screen. Keep a total budget so alternating screens cannot loop.
            if self.game == 'zzz' and time.monotonic() < settle_until:
                # Leaving a result page runs a loading screen that hides every anchor.
                attempts -= 1
                self.s.sleep(1)
                continue
            if unknown_frames < 3:
                unknown_frames += 1
                self.log(f'返回导航暂未识别页面，只读复核 {unknown_frames}/3')
                self.s.sleep(.4)
                continue
            raise Attention('无法确认当前属于可返回的日常菜单，已停止导航')
        raise Attention('返回游戏主画面超过预期次数')
