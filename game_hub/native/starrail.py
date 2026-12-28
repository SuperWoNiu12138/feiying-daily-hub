"""Star Rail menu navigation and daily claims; no upstream runtime imports."""
import re

from . import pass_season
from .colour import hue_share
from .session import Attention, WindowContested, WindowTaken
from .ui import inside
from .stages import confirmed_challenge, stage_target
from .navigation import Navigation

# Per-row tags, or the status sentence beside the reward panel when the shown
# tab has no dispatched row ("委托派遣中，每小时可持续获得奖励帕！").
DISPATCHED = '委托派遣中|派遣中|进行中|委托派遣中[，,].+|委托正在进行中[，,].+'
# Status-only phrases (never clicked) may sit inside a longer sentence.
# An empty mailbox (0/N) has no claim button at all, only "没有新邮件" (friend, 2026-10-29).
MAIL_EMPTY = '.*(?:暂无邮件|没有邮件|没有新邮件|暂无新邮件|暂无可领取奖励|全部奖励已领取|无可领取附件|暂无附件可领取).*'
TRAINING_DONE = '.*(?:今日奖励已全部领取|今日实训已完成).*'
# Task card buttons of unfinished trainings (friend's 2026-11-12 frame: 前往 (406,810), 进行中 (712,806)).
TRAINING_OPEN_RECT = (250,770,1750,870)
# The 「使用1次「万能合成机」」 card text (2026-12-05 frame: (1306,480); the user's 2026-12-08 screenshot: (639,496)).
SYNTH_CARD = '使用1次.?万能合成.*'
SYNTH_CARD_RECT = (250,450,1750,580)


class TrainingNotFull(Attention):
    """每日实训 positively not full after claiming (user, 2026-11-13): not complete, no pause, the run goes on."""


class EquipmentLeft(Attention):
    """A farming item ran to its end but left settlement items as they are (user, 2026-11-17): not complete,
    no pause, the run goes on. Shared by StarRail relics and ZZZ discs."""


class StarRail:
    def __init__(self, ui):
        self.u, self.s = ui, ui.s

    def phone_open(self):
        return bool(self.u.targets('开拓等级|均衡等级') and not self.u.world())

    def phone(self):
        # A page opened from the phone (委托, 邮箱, 指南, 无名勋礼) returns to it on Escape: stop there instead of
        # closing the menu to the world and opening it again. From the world (the user went back, or a page
        # closed straight to it) the menu is opened as before.
        self.u.read()
        if self.phone_open():
            return
        self.u.back_world(until=self.phone_open)
        if self.phone_open():
            return
        self.s.key(0x1B)
        self.u.wait(lambda: self.u.targets('开拓等级|均衡等级'), '手机菜单')

    def _phone_targets(self, task):
        names = {'email':'sr_email', 'assignments':'sr_assignments', 'daily':'sr_guide', 'pass':'sr_pass'}
        labels={'assignments':'委托','daily':'指南','pass':'无名勋礼'}
        targets=([word for word in self.u.navigation_targets(labels[task],(1250,300,1810,1000),threshold=.95) if word.score>=.95]
                 if task in labels else [])
        if not targets:
            targets = self.s.template(names[task],(1800,190,1915,340)) if task=='email' else self.s.template(names[task])
        if task=='email' and not targets:
            targets=self.s.white_symbol('sr_email_phone_glyph',(1820,200,1910,330),threshold=.96)
        if task=='email' and not targets:
            # Colored phone themes tint the envelope, while retaining its
            # calibrated outline and position. Keep the same tight scope.
            targets=self.s.template('sr_email_phone_glyph',(1820,200,1910,330),threshold=.95)
        if task=='email' and not targets and hasattr(self.s,'outline_symbol'):
            # A red unread badge covers the envelope's corner on any theme;
            # the remaining strokes still match (>=.88 down to 1366 wide,
            # anything else in this slot <=.41 on 2026-10-28 replay).
            targets=self.s.outline_symbol('sr_email_phone_glyph',(1820,200,1910,330))
        return targets

    def phone_entry(self, task):
        targets = self._phone_targets(task)
        if not targets:
            def locate():
                if not self.u.targets('开拓等级|均衡等级'):
                    return None
                candidates = self._phone_targets(task)
                if len(candidates) > 1:
                    raise Attention('手机菜单入口无法唯一定位：'+task)
                return candidates
            targets = self.u.observe(locate)
        if not targets and task == 'pass':
            self.pass_season_check()
        if not targets or len(targets) != 1:
            raise Attention('手机菜单入口无法唯一定位：'+task)
        return targets[0]

    def pass_season_check(self):
        """No 无名勋礼 entry in a freshly confirmed phone menu after the recorded season end: not run."""
        ends = pass_season.ended(self.s, 'starrail')
        if ends is None:
            return
        self.u.read()
        if self.phone_open() and not self._phone_targets('pass'):
            pass_season.skip('starrail', ends)

    def _claim_frame(self, task):
        # Reward overlays are handled by the existing, separate dismiss path.
        if self.u.targets('获得奖励|获得物品|领取成功|获取奖励|获得道具'):
            return True
        title = {'assignments':'委托', 'email':'邮箱|邮件', 'daily':'每日实训'}[task]
        if len(self.u.navigation_targets(title, (0,0,1200,220))) != 1:
            return False
        if task == 'assignments':
            return bool(self.u.targets('再次派遣|重新派遣|再次委托|一键再次派遣|'+DISPATCHED) or
                        self.u.targets(r'(?:\+|＋)?(?:一键领取|领取奖励|领取)', (500,200,1920,1080)))
        if task == 'email':
            return bool(self.u.targets(MAIL_EMPTY) or
                        self.u.targets('全部领取|一键领取', (200,850,1920,1080)) or
                        self.u.targets('已领取', (500,180,1920,1080)))
        return bool(self.u.targets('领取', (250,400,1750,1000)) or
                    self.u.targets(TRAINING_DONE) or
                    self.s.template('sr_training_reward_gift', (350,250,1750,450)) or
                    self.s.template('sr_training_reward_completed', (350,250,1750,450)))

    def read_claim_frame(self, task):
        if not self.u.observe(lambda:self._claim_frame(task)):
            raise Attention('领奖页面或结果持续未确认：'+task+'；未重复领取')

    def enter(self, task):
        title = {'email':'邮箱|邮件', 'assignments':'委托', 'daily':'每日实训', 'pass':'无名勋礼'}[task]
        self.u.read()
        if self.u.text(title, (0, 0, 900, 180)):
            return
        self.phone()
        self.s.click(self.phone_entry(task))
        if task == 'daily':
            self.u.wait(lambda: self.u.text('(?:星际和平)?指南', (0,0,700,140)), '指南')
            # A red badge on the tab costs the whole icon ~.02; its lower part is
            # badge-free (2026-10-28 replay: tabs >=.937 down to 1366 wide, others <=.49).
            tabs = self.u.wait(lambda:self.u.text(title,(0,0,1200,220)) or
                               self.s.template('sr_daily_training', (250, 120, 1100, 280)) or
                               self.s.template('sr_daily_training_lower', (250, 120, 1100, 280), threshold=.9),
                               '每日实训页签加载')
            # Opening the guide may already select daily training. Its active
            # black icon differs from the inactive reference; trust its exact
            # page title rather than waiting forever for an inactive icon.
            if not self.u.text(title,(0,0,1200,220)):
                if not isinstance(tabs,list) or len(tabs)!=1:
                    raise Attention('未识别到每日实训页签')
                self.s.click(tabs[0])
        self.u.wait(lambda: self.u.text(title, (0, 0, 1200, 220)), title)

    def assignments(self):
        self.enter('assignments')
        self.s.evidence('assignments-before')
        probed=set()
        for step in range(12):
            self.read_claim_frame('assignments')
            if self.u.reward_popup():
                continue
            again = self.u.text('再次派遣|重新派遣|再次委托|一键再次派遣')
            if again:
                self.s.evidence(f'assignments-redispatch-{step}')
                self.u.log('已确认再次派遣入口，沿用原委托选择')
                self.s.click(again)
                continue
            claims = self.u.targets(r'(?:\+|＋)?(?:一键领取|领取奖励|领取)', (500, 200, 1920, 1080))
            if claims:
                claim = sorted(claims, key=lambda w: w.box[1])[0]
                if not self.claim_ready(claim, probed, '委托'):
                    if self.u.targets(DISPATCHED):
                        self.s.evidence('assignments-no-mature-reward')
                        return '当前委托仍在派遣，暂无可领取奖励；保留原派遣选择'
                    raise Attention('委托领取按钮已禁用，但没有确认派遣中状态')
                self.s.evidence(f'assignments-claim-{step}')
                self.u.log('已确认委托领取入口，执行领取')
                self.s.click(claim)
                continue
            if self.u.targets(DISPATCHED):
                self.s.evidence('assignments-complete')
                return '委托领取已核对，保留原派遣选择；当前委托在派遣中'
            raise Attention('委托页没有明确的领奖或派遣中状态，未更换任务与角色')
        raise Attention('委托操作超过预期次数')

    def email(self):
        self.enter('email')
        self.s.evidence('email-before')
        probed=set()
        for step in range(6):
            self.read_claim_frame('email')
            if self.u.reward_popup():
                continue
            if self.u.targets(MAIL_EMPTY):
                self.s.evidence('email-complete')
                return '邮件没有可领取附件，未删除邮件'
            claim = self.u.text('全部领取|一键领取', (200, 850, 1920, 1080))
            if claim:
                if not self.claim_ready(claim, probed, '邮箱'):
                    self.s.evidence('email-already-done')
                    if '邮箱' in probed:
                        return '邮箱全部领取按钮颜色不确定，点击一次后没有附件奖励，按没有可领取附件处理；未删除邮件'
                    return '邮箱全部领取按钮已禁用，没有可领取附件；未删除邮件'
                self.s.evidence(f'email-claim-{step}')
                self.u.log('已确认邮箱全部领取可用，执行领取附件')
                self.s.click(claim)
                continue
            if self.u.targets('已领取', (500, 180, 1920, 1080)):
                return '已确认邮件附件已领取'
            raise Attention('邮件页没有可领取按钮或明确的已领取状态')
        raise Attention('邮件领取后未取得稳定的完成状态')

    def daily(self):
        self.enter('daily')
        self.s.evidence('daily-before')
        for step in range(16):
            self.read_claim_frame('daily')
            if self.u.reward_popup():
                continue
            if len(self.u.navigation_targets('每日实训',(0,0,1200,220)))!=1:
                raise Attention('已离开每日实训页，停止领奖')
            claims = self.u.targets('领取', (250, 400, 1750, 1000))
            if claims:
                self.s.evidence(f'daily-claim-{step}')
                self.u.log('已确认实训任务领取入口，执行领取')
                self.s.click(sorted(claims, key=lambda w:w.box[1])[0])
                continue
            gifts = self.s.template('sr_training_reward_gift', (350, 250, 1750, 450))
            completed = self.s.template('sr_training_reward_completed', (350, 250, 1750, 450))
            if len(completed) >= 5 or self.u.targets(TRAINING_DONE):
                self.s.evidence('daily-complete')
                return '每日实训奖励已全部领取'
            if gifts:
                self.s.evidence(f'daily-gift-{step}')
                self.u.log('已确认实训奖励图标，执行领取已达成奖励')
                self.s.click(max(gifts, key=lambda w:w.box[0]))
                continue
            # Same read: page anchor confirmed above, nothing claimable, fewer than five rewards completed.
            if not getattr(self, '_synth_tried', False) and self.synthesis_open():
                # User 2026-12-08: 铁那边 加一个合成任意东西吧. Tried once per run, whatever the outcome.
                self._synth_tried = True
                try:
                    self.u.log(self.synthesize())
                except (WindowTaken, WindowContested):
                    raise
                except Attention as exc:
                    # Not synthesized (or not verified): the training stays short and is reported as such.
                    self.s.evidence('sr-synth-not-done')
                    self.u.log('万能合成机未完成：' + str(exc))
                self.enter('daily')
                continue
            if self.u.targets('前往|进行中', TRAINING_OPEN_RECT):
                self.s.evidence('daily-not-full')
                raise TrainingNotFull('每日实训活跃度未满；已领取可领取的奖励')
            raise Attention('每日实训活跃度未满，或奖励状态尚无法确认；未报告日常完成')
        raise Attention('每日实训领取超过预期次数')

    def synthesis_open(self):
        """The 万能合成机 training card with its own 前往 button below it."""
        cards = self.u.targets(SYNTH_CARD, SYNTH_CARD_RECT)
        if len(cards) != 1:
            return False
        x = cards[0].box[0]
        return any(x - 40 <= b.box[0] + b.box[2] / 2 <= x + 320 for b in self.u.targets('前往', TRAINING_OPEN_RECT))

    # 万能合成机 消耗品合成 page, confirmation and result (the user's 2026-12-08 screenshots, 2000x1125 scaled to 1920).
    def synth_page(self):
        return (len(self.u.targets('消耗品合成', (60, 40, 420, 120))) == 1 and
                len(self.u.targets('所需材料', (1050, 555, 1350, 610))) == 1)

    def _line(self, rect, score=.8):
        words = [w for w in self.u.words if inside(w, rect) and w.score >= score]
        return ''.join(re.sub(r'\s+', '', w.text) for w in sorted(words, key=lambda w: w.box[0]))

    def synth_item(self):
        return self._line((1000, 150, 1750, 225)) or None

    def synth_held(self):
        match = re.search(r'当前持有[:：]?(\d+)', self._line((700, 480, 1000, 550)))
        return int(match.group(1)) if match else None

    def synth_confirm(self):
        return (len(self.u.targets('确认合成', (850, 350, 1100, 420))) == 1 and
                len(self.u.targets('确认', (1100, 670, 1300, 730))) == 1)

    def synth_amount(self):
        """The quantity in the confirmation line (「…合成一瞬间的幸福 x 1吗？」), or None when it is not read."""
        match = re.search(r'[xX×](\d+)吗', self._line((650, 585, 1260, 645)))
        return int(match.group(1)) if match else None

    def synthesize(self):
        """One of the consumable the 万能合成机 shows selected, from the phone menu's 合成 (user 2026-12-08: 这一步没有
        那么危险 可以不用查的那么严格). Only a quantity read as other than 1, on the page or in the confirmation,
        stops it; the item name and held count are logged when read."""
        self.phone()
        entries = self.u.navigation_targets('合成', (1250, 300, 1810, 1000))
        if len(entries) != 1:
            raise Attention('手机菜单中没有唯一的「合成」入口，未合成')
        self.s.click(entries[0])
        self.u.wait(self.synth_page, '万能合成机消耗品合成页')
        self.s.evidence('sr-synth-page')
        name, held = self.synth_item(), self.synth_held()
        count = re.search(r'合成数量[:：]?(\d+)', self._line((1050, 820, 1300, 870)))
        if count and count.group(1) != '1':
            raise Attention(f'合成数量是{count.group(1)}，未合成')
        button = self.u.targets('合成', (1000, 950, 1380, 1020))
        if len(button) != 1:
            raise Attention('没有找到唯一的「合成」按钮，未合成')
        self.s.click(button[0])
        self.u.wait(self.synth_confirm, '确认合成', timeout=10)
        self.s.evidence('sr-synth-confirm')
        amount = self.synth_amount()
        if amount not in (None, 1):
            self.u.click('取消', (650, 670, 950, 730))
            raise Attention(f'确认框里的数量是{amount}，已取消')
        self.u.click('确认', (1100, 670, 1300, 730))
        self.u.wait(lambda: self.u.targets('获得物品', (850, 140, 1100, 200)), '获得物品')
        self.s.evidence('sr-synth-reward')
        self.u.reward_popup()
        self.u.wait(self.synth_page, '合成后返回合成页')
        after = self.synth_held()
        self.s.evidence('sr-synth-done')
        self.s.key(0x1B)
        self.u.wait(self.phone_open, '返回手机菜单')
        held_note = f'（持有 {held}→{after}）' if held is not None and after is not None else ''
        return f'已用万能合成机合成{name or "选中的消耗品"} x1{held_note}'

    def battle_pass(self):
        self.enter('pass')
        for tab, number in [('任务',2), ('奖励',1)]:
            self.u.read()
            if self.u.text('自选|选择奖励|选择.*光锥'):
                raise Attention('无名勋礼存在自选奖励，请自行选择')
            if not self.u.text(tab,(0,50,400,130)):
                def tab_targets():
                    found=self.s.template(f'sr_pass_tab_{number}',(750,0,1150,150),threshold=.85)
                    if not found and self.u.text('无名勋礼',(0,0,400,90)):
                        # The lower half avoids the red badge; .967 on a badged tab, others <=.78.
                        found=self.s.template(f'sr_pass_tab_{number}_lower',(750,0,1150,150),threshold=.93)
                    return found
                targets=self.u.wait(tab_targets,'无名勋礼'+tab+'页签')
                if len(targets)!=1:
                    raise Attention('无名勋礼页签不唯一')
                self.s.click(targets[0])
            self.u.wait(lambda:self.u.text(tab,(0,50,400,130)), '无名勋礼'+tab+'页')
            self.s.evidence(f'pass-tab-{number}-before')
            if number==1:
                pass_season.record(self.s,'starrail',self.u.words,(300,200,700,270))
            probed=set()
            for step in range(5):
                self.u.read()
                if self.u.reward_popup():
                    continue
                if self.u.text('自选|选择奖励|选择.*光锥'):
                    raise Attention('无名勋礼存在自选奖励，未擅自选择')
                claim = self.u.text('一?键领取|全部领取', (500, 650, 1920, 1080))
                if claim:
                    if not self.claim_ready(claim, probed, '无名勋礼'+tab+'页'):
                        break
                    self.s.evidence(f'pass-tab-{number}-claim-{step}')
                    self.u.log('已确认无名勋礼'+tab+'页领取入口，执行领取')
                    self.s.click(claim)
                    continue
                if tab=='任务' and self.u.targets('领取',(1500,300,1870,850)):
                    raise Attention('勋礼任务仍有领取按钮，但一键入口未可靠确认，未报告完成')
                known_done=(bool(self.u.targets('追踪|已领取|已完成|暂无任务',(400,300,1900,850))) if tab=='任务' else
                            bool(self.u.text('(?:解锁|查看)无名客的(?:荣勋|荣耀)|已全部领取',(1300,800,1920,1080))))
                if self.u.text(tab,(0,50,400,130)) and known_done:
                    break
                raise Attention('无名勋礼领奖后画面无法确认')
            else:
                raise Attention('无名勋礼领取按钮仍可点击，未确认完成')
            self.s.evidence(f'pass-tab-{number}-complete')
        self.s.evidence('pass-complete')
        return '已核对无名勋礼任务与奖励页，无购买等级或自选奖励操作'

    def button_state(self, word):
        """(True active white/gold | False disabled | None unclear, measured values for the log)."""
        import numpy as np
        x,y,w,h=word.box
        crop=self.s.image[y:y+h,x:x+w]
        if crop.size == 0:
            raise Attention('无法读取领奖按钮状态')
        b,g,r=[crop[:,:,i].astype(int) for i in range(3)]
        gold=float(np.mean((r>180)&(g>120)&(b<180)&(r-b>50)))
        # The disabled 领取奖励 bar has the same gold hue, only dim (V ~100 vs 255): count bright gold.
        # Replay: active >=178 even at 70% brightness, disabled <=134 even washed out.
        bright_gold=hue_share(crop,[(16,26)],100,150)  # live labels: hue 19-20
        median=float(np.median(crop.mean(axis=2)))
        saturation=crop.max(axis=2).astype(int)-crop.min(axis=2)
        note=f'金色{gold:.2f}/亮金{bright_gold:.2f}（可领需≥.25），亮度中位{median:.0f}，最大饱和{int(saturation.max())}'
        if gold>=.25 or bright_gold>=.25 or median>=170:
            return True,note
        # Disabled labels inherit a slight purple tint from the mailbox panel.
        if float(np.mean(saturation<35))>=.80:
            return False,note
        # Over bright scenery the translucent disabled label picks up a faint tint
        # (live max 46); an active label always has saturated gold or white (166, median 181).
        if gold<.01 and median<160 and int(saturation.max())<60:
            return False,note
        return None,note

    def button_enabled(self, word):
        state,note=self.button_state(word)
        if state is None:
            raise Attention('领取按钮颜色状态无法确认（'+note+'），未按禁用或完成处理')
        return state

    def claim_ready(self, word, probed, label):
        """button_enabled, except an unclear colour is settled by one click and the result: a claim
        button pressed with nothing to claim does nothing. A second unclear reading counts as disabled."""
        try:
            return self.button_enabled(word)
        except Attention as exc:
            if '颜色状态无法确认' not in str(exc):
                raise
            if label in probed:
                return False
            probed.add(label)
            self.u.log(label+'领取按钮颜色不确定，点一次并核对结果：'+str(exc))
            return True

    def navigate_stage(self, value):
        from .stages import clear_stage_binding
        clear_stage_binding()
        target=stage_target(value)
        navigation=Navigation(self.u,'starrail',target)
        with navigation.step('locate','核对当前页面与所选目标') as step:
            self.u.read()
            if confirmed_challenge(self.u,target):
                step['branch']='already-at-target'
                return
        with navigation.step('guide','前往指南生存索引'):
            self._open_survival_index()
        with navigation.step('category','选择副本类别：'+target['category']):
            self._select_navigation_category(target)
        with navigation.step('destination','进入并核对所选副本：'+target['name']):
            self._enter_navigation_target(target)

    def _open_survival_index(self):
        if (self.u.targets('.*(?:侵蚀隧洞|凝滞虚影|拟造花萼|饰品提取).*',(0,0,1200,250)) and
                self.u.text('挑战|开始挑战',(1300,900,1920,1080))):
            self.s.key(0x1B)
            self.u.wait(lambda:self.u.world() or self.u.text('(?:星际和平)?指南',(0,0,700,140)),
                        '关闭挑战页并返回指南或世界')
        if not self.u.text('(?:星际和平)?指南',(0,0,700,140)):
            self.phone()
            self.s.click(self.phone_entry('daily'))
            self.u.wait(lambda:self.u.text('(?:星际和平)?指南', (0,0,700,140)), '指南')
        tabs=self.u.wait(lambda:self.u.text('生存索引',(0,50,700,140)) or
                         self.s.template('sr_survival_index',(250,120,1100,280)) or
                         self.s.template('sr_survival_index_lower',(250,120,1100,280),threshold=.9), '生存索引页签加载')
        if not self.u.text('生存索引',(0,50,700,140)):
            if not isinstance(tabs,list) or len(tabs)!=1:
                raise Attention('无法识别生存索引页签')
            self.s.click(tabs[0])
        self.u.wait(lambda:self.u.text('生存索引'), '生存索引')

    def _select_navigation_category(self, target):
        # Category and mission lists scroll separately. Search both directions
        # with fixed bounds; never pick another mission as a fallback.
        category_pattern=re.escape(target['category']).replace('（',r'[（(]').replace('）',r'[）)]')
        for n in range(10):
            self.u.read()
            category=self.u.text(category_pattern, (200,260,700,970))
            if category:
                self.s.click(category)
                break
            self.s.swipe((460,760 if n<5 else 400),(460,400 if n<5 else 760))
        else:
            raise Attention('没有找到副本分类：'+target['category'])

    def _enter_navigation_target(self, target):
        scan_trace = []
        for n in range(28):
            self.u.read()
            scan_trace.append([{'text': w.text, 'box': w.box, 'score': w.score} for w in self.u.words])
            names=self.u.targets(re.escape(target['name']), (650,260,1500,970))
            if not names:
                from .stages import stage_name_seen
                from .ui import inside
                names=[w for w in self.u.words if w.score>=.8 and inside(w,(650,260,1500,970))
                       and stage_name_seen(w.text,target['name'])]
                if names:
                    self.u.log('副本名称存在单字OCR偏差，按目录唯一匹配：'+'、'.join(w.text for w in names))
            from .stages import stage_catalog, row_region_owner, bind_stage, clear_stage_binding
            catalog_names={s['name'] for s in stage_catalog()['stages']}
            duplicated=sum(s['name']==target['name'] for s in stage_catalog()['stages'])>1
            titles=[w for w in self.u.targets('.+',(650,260,1500,970))
                    if any(n in re.sub(r'\s+','',w.text) for n in catalog_names)]
            for name in names:
                # A readable edge title can still have its button hidden by the footer.
                if not 285 <= name.box[1] <= 800:
                    continue
                if len(names)>1 or duplicated:
                    # The region label must belong to this title, not a neighbour row.
                    pool={t.box:t for t in titles+[name]}
                    owners=[title for _,title in row_region_owner(self.u.words,target,list(pool.values()))]
                    if not any(owner.box==name.box for owner in owners):
                        continue
                buttons=self.u.targets('传送|进入|前往',(1200,max(200,name.box[1]-35),1900,min(1000,name.box[1]+130)))
                if len(buttons)!=1:
                    raise Attention('副本所在行没有唯一的进入按钮')
                if hasattr(self.s,'evidence'):
                    self.s.evidence('navigation-row-'+target['value'].removeprefix('sr:'))
                if duplicated:
                    self.u.log(f'同名副本按所在行区域绑定：{target["name"]} · {target["region"]}')
                    bind_stage(target)
                self.s.click(buttons[0])
                try:
                    self.u.wait(lambda:confirmed_challenge(self.u,target), '所选副本挑战页', timeout=60)
                except BaseException:
                    clear_stage_binding()
                    raise
                return
            # Keep full-row search viewports overlapping despite scroll inertia.
            self.s.swipe((1300,740 if n<14 else 440),(1300,440 if n<14 else 740))
        import json
        (self.s.directory / 'navigation-scan.json').write_text(
            json.dumps(scan_trace, ensure_ascii=False, indent=2), encoding='utf-8')
        raise Attention('未在生存索引找到所选副本／区域，未开始挑战')
