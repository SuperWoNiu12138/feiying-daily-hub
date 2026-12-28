"""Screen-bound ZZZ daily operations; unknown states stop with evidence."""
import re

from . import pass_season
from .session import Attention, Word
from .colour import hue_mask, hue_share, label_contrast
from .zzz import ZZZ


def yellow_text_share(crop):
    """Share of saturated yellow pixels (HSV hue 18-35) in a BGR button crop.

    Dimmer captures render the yellow claim label near RGB 232/208/0 with soft edges, which the
    fixed r,g>180 rule undercounts (friend 2026-10-29: .22). Replay of 28 claim buttons: enabled
    .30-.47, grey disabled 0.0; holds under darker/gamma/washed/desaturated tone simulations."""
    return hue_share(crop,[(18,35)])


def login_bonus_page(ui):
    """The startup cumulative-login event page (DAY cards, '累计登录N天' and '剩余N天'), whatever its title and
    reward: 全新放送/加密母带 2026-10, 「嗯呢」从天降/邦布券 2026-11-12 (friend stuck on it). Never a claim."""
    description=ui.targets(r'.*累计登录\d+天.*',(1200,230,1900,310))
    remaining=ui.targets(r'剩余\d+天',(1550,300,1900,380))
    rewards=ui.targets('REWARD',(600,440,1850,520))
    return (len(description)==len(remaining)==1 and ui.sure(description[0]) and
            ui.sure(remaining[0]) and len([w for w in rewards if ui.sure(w)])>=3)


def dismiss_login_bonus(ui):
    if not login_bonus_page(ui):
        return False
    ui.s.evidence('zzz-login-bonus-dismiss-before')
    ui.s.key(0x1B)
    ui.wait(lambda:not login_bonus_page(ui), '关闭开局登录活动展示')
    ui.log('已关闭开局累计登录活动展示，未点击领取')
    return True


def dismiss_auto_dismantle_notice(ui):
    """Acknowledge the settlement's informational "该驱动盘已自动拆解" popup; it touches no disc."""
    anchors=[ui.targets(pattern,rect) for pattern,rect in (
        ('该驱动盘已自动拆解',(760,490,1160,550)),
        ('确认',(900,590,1060,650)))]
    if not all(len(words)==1 and ui.sure(words[0]) for words in anchors):
        return False
    ui.s.evidence('zzz-auto-dismantle-notice')
    ui.s.click(anchors[-1][0])
    ui.log('已确认“该驱动盘已自动拆解”提示，未处理任何驱动盘')
    return True


def overflow_notice(ui):
    """The 确定 button of the game's "部分物品溢出，请清理背包后再领取" notice (inventory full), else None.

    OCR reads its line whole or in two parts (2026-12-08 run 4cf50176: e-mail 全部领取 with a full inventory)."""
    from .ui import inside
    line=''.join(re.sub(r'\s+','',w.text) for w in sorted(ui.words,key=lambda w:w.box[0])
                 if w.score>=.9 and inside(w,(700,490,1220,550)))
    buttons=ui.targets('确定',(900,590,1060,660))
    if '物品溢出' in line and '清理背包' in line and len(buttons)==1 and ui.sure(buttons[0]):
        return buttons[0]
    return None


def event_reward_popup(ui):
    """An event item's 获得 popup with 前往 and 确认 (2026-12-17 run b71d3618: 「获得 心意卡」 over the 区域巡防 entry
    page after spending power during a power event; the next six items could not get past it): its 确认, or None."""
    anchors=[ui.targets(pattern,rect) for pattern,rect in (
        ('获得',(860,385,1060,455)),('前往',(690,690,950,770)),('确认',(1000,690,1260,770)))]
    if all(len(words)==1 and ui.sure(words[0]) for words in anchors):
        return anchors[2][0]
    return None


def dismiss_event_reward(ui):
    """Close that popup with 确认 (never 前往); the item is already in the bag."""
    button=event_reward_popup(ui)
    if button is None:
        return False
    ui.s.evidence('zzz-event-reward-popup')
    ui.s.click(button)
    ui.log('已点确认关闭活动道具“获得”提示，未点前往')
    return True


def dismiss_overflow_notice(ui):
    """Acknowledge the inventory-full notice; it claims, spends and discards nothing."""
    button=overflow_notice(ui)
    if button is None:
        return False
    ui.s.evidence('zzz-overflow-notice')
    ui.s.click(button)
    ui.log('已确认“部分物品溢出，请清理背包后再领取”提示，未处理任何物品')
    return True


NETWORK_RETRY_LIMIT = 6

# Mean grey a street frame must reach before F is sent. Arrival fades in from black, and its names and F prompt can
# already be read while the game still ignores input (2026-12-05 run c9bc509a: 4.4, the bakery dialog never came).
# 2026-12-05 replay of 112 street-HUD frames: two arrivals still fading in at 4.4 and 5.0, all others 18.5-127.
ARRIVAL_MIN_BRIGHTNESS = 12


def lit(image):
    import cv2
    return image is not None and float(cv2.cvtColor(image,cv2.COLOR_BGR2GRAY).mean())>=ARRIVAL_MIN_BRIGHTNESS


def retry_network_error(ui):
    """Press only 重试 on a centred network/connection error dialog; bounded per run."""
    buttons=[w for w in ui.targets('重试',(760,570,1160,690)) if ui.sure(w)]
    if len(buttons)!=1:
        return False
    message=[w for w in ui.targets('.*(?:网络|连接|超时|服务器|断开).*',(480,380,1440,600)) if w.score>=.9]
    if not message:
        return False
    count=getattr(ui.s,'_network_retries',0)+1
    if count>NETWORK_RETRY_LIMIT:
        raise Attention('网络持续异常，已点击重试 '+str(NETWORK_RETRY_LIMIT)+' 次仍未恢复；请检查网络后继续')
    ui.s._network_retries=count
    ui.s.evidence('zzz-network-retry-'+str(count))
    ui.s.click(buttons[0])
    ui.log('网络异常提示「'+message[0].text+'」，已点击重试（本次第 '+str(count)+' 次）')
    ui.s.sleep(2)
    return True


def dismiss_training_update(ui):
    """Acknowledge the guide's informational update, never edit its plans."""
    anchors=[ui.targets(pattern,rect) for pattern,rect in (
        ('.{1,20}的特训方案有以下更新[：:]',(650,420,1280,500)),
        ('代理人方案[：:].+',(780,490,1200,545)),
        ('技能方案[：:].+',(780,530,1200,575)),
        ('驱动盘方案[：:]',(780,560,1000,615)),
        ('系统推荐',(960,560,1200,615)),
        ('确认',(880,630,1080,730))) ]
    if not all(len(words)==1 and ui.sure(words[0]) for words in anchors):
        return False
    ui.s.evidence('zzz-training-update-dismiss-before')
    ui.s.click(anchors[-1][0])
    ui.log('已关闭特训方案更新通知，未编辑方案')
    return True


def dismiss_monthly_card(ui, evidence='zzz-monthly-card-ready'):
    """Recognize the entitled login reward only, including late cold-start popups."""
    monthly=ui.targets(r'月卡剩余\d+天',(650,520,1050,680))
    from .ui import inside
    title=[word for word in ui.words if word.score>=.85
           and re.fullmatch(r'[+＋]?今日到账',re.sub(r'\s+','',word.text))
           and inside(word,(650,350,1050,500))]
    amount=ui.targets(r'\S?[×xX]90',(650,560,1000,720))
    # The decorative '+' lowers whole-label confidence; preserve the existing
    # exact title match and require both independent amount/days anchors >= .95.
    if (len(monthly)==len(title)==len(amount)==1 and monthly[0].score>=.95 and amount[0].score>=.95):
        ui.s.evidence(evidence)
        ui.s.click(monthly[0])
        return True
    return False



def drink_name(text):
    """The drink in a coffee option reading ('来杯「汀曼特调」！' -> '汀曼特调'), or None when unreadable."""
    match=re.search(r'来杯[「『r]?(.+?)[」』]?[！!]',re.sub(r'\s+','',text))
    return match[1] if match else None

class ZZZDailies:
    def __init__(self,ui,config):
        self.u,self.s,self.c=ui,ui.s,config
        self.route=ZZZ(ui)

    def prepare(self):
        for step in range(3):
            self.u.read()
            if dismiss_training_update(self.u):
                continue
            if dismiss_login_bonus(self.u):
                continue
            if dismiss_monthly_card(self.u,f'zzz-monthly-card-{step}'):
                continue
            break
        if self.reward() or self.snack_card():
            return
        if self.coffee_dialog() or self.coffee_menu():
            return
        if self.shop_teleport_dialog():
            self.u.click('取消',(700,580,980,680))
            self.u.wait(self.shortcuts_page,'取消旧传送提示并重新核对经营目标')
            return
        if (len(self.u.targets('奖励预览',(450,200,800,310)))==1 and
                self.u.targets(r'活跃度\d+奖励',(480,340,800,850))):
            self.s.evidence('zzz-daily-existing-preview')
            self.s.key(0x1B)
            self.u.wait(lambda:bool(self.u.targets('今日最大活跃度',(350,220,1200,400))),
                        '关闭只读奖励预览返回日常页')
            return
        if self.map_page() or self.shortcuts_page():return
        if (self.shop_dialog() or self.shop_ledger() or self.shop_page() or self.shop_running() or
                self.promoter_page() or self.tape_page() or self.shop_confirm() or self.shop_success()):
            return
        if self.snack_page() or self.snack_reveal():
            return
        if (len(self.u.targets('日常|训练|作战',(600,120,1800,230)))==3 and
                len(self.u.targets('实战模拟室|区域巡防|专业挑战室',(180,250,450,950)))>=2):
            return
        if (len(self.u.targets('日常|训练|作战',(600,120,1800,230)))>=2 and
                self.u.targets('今日最大活跃度',(350,220,1200,400))):
            return
        if self.u.zzz_disc_entry():
            self.u.back_world()
            return
        if (self.u.targets('更多功能',(500,180,750,290)) or
                (self.u.targets('仓库',(100,900,1800,1080)) and self.u.targets('绳网',(100,900,1800,1080)))):
            self.u.back_world()
            return
        if (self.u.targets('随机敌人',(300,970,650,1060)) and
                self.u.targets(r'\d{1,4}/60',(1400,970,1620,1060))):
            self.route._return_world()
        else:
            self.u.ready()

    def guide(self):
        self.u.read()
        if len(self.u.targets('日常|训练|作战',(600,120,1800,230)))<2:
            if not self.u.world():
                self.u.back_world()
            self.route._open_guide()
        self.u.click('日常',(600,120,1800,230), navigation_guard=lambda:
                     len(self.u.targets('日常|训练|作战',(600,120,1800,230)))>=2)
        self.u.wait(lambda:bool(self.u.targets('今日最大活跃度|活跃度|日常活跃',(350,220,1200,400))),
                    '快捷手册日常页')
        self.s.evidence('zzz-daily-guide')

    def signin(self):
        if self.snack_card():
            return self.finish_snack_card()
        if self.reward():
            return self.finish_snack_reward()
        if self.snack_reveal():
            return self.reveal_snack()
        if self.snack_page():
            return self.claim_snack()
        if self.go_card('signin'):
            return '已核对刮刮卡日常进度1/1，今日此前已完成；本次未重复操作或新领取'
        self.u.wait(lambda:bool(self.u.targets('刮刮卡|嗷呜|是否立即传送.*|前往.*报刊亭.*') or
                               self.snack_destination()),
                    '签到目的地或本次传送提示',timeout=45)
        self.s.evidence('zzz-signin-destination')
        if self.snack_destination():
            self.interact('吼吼先生',(800,0,1150,150),label_rect=(990,80,1076,104))
            self.u.wait(lambda:bool(self.snack_page() or self.u.targets('吼吼先生',(700,750,1200,900))),
                        '饼铺签到对话')
            self.s.evidence('zzz-signin-dialog')
        if self.snack_page():
            return self.claim_snack()
        raise Attention('已打开签到目的地；奖励或免费选项待核对，未确认花费')

    def snack_destination(self):
        if not self.u.world():
            return False
        names=self.u.targets('吼吼先生',(800,0,1150,150))
        if not names:
            names=[w for w in self.s.ocr_region((990,80,1076,104))
                   if w.score>=.95 and re.fullmatch('吼吼先生',re.sub(r'\s+','',w.text))]
        checkin=self.u.targets('CHECK(?:I?N)?',(1150,120,1520,260))
        if not checkin:
            checkin=[w for w in self.s.ocr_region((1262,168,1498,216))
                     if w.score>=.9 and re.fullmatch('CHECK(?:I?N)?',re.sub(r'\s+','',w.text))]
        return len(names)==len(checkin)==1

    def snack_page(self):
        return (len(self.u.targets('每日可领取一次[「]?零食盲盒[」]?',(1100,920,1660,1040)))==1 and
                len(self.u.targets('集卡兑换',(1200,840,1540,930)))==1)

    def snack_reveal(self):
        return len(self.u.targets('点击盲盒[，,]查看今天的.*卡片.*',(750,930,1190,1020)))==1

    def reveal_snack(self):
        if not self.snack_reveal():
            raise Attention('未确认免费盲盒的翻卡提示，未点击')
        for index in range(3):
            self.s.evidence(f'zzz-signin-before-reveal-{index+1}')
            self.s.click(Word('当前免费盲盒翻卡',(800,350,320,350)))
            self.s.sleep(1.5)
            self.u.read()
            if not self.snack_reveal():
                break
        else:
            raise Attention('免费盲盒三次翻卡后仍未结束，未继续点击')
        self.s.evidence('zzz-signin-revealed-card')
        # The reward popup fades in; observe fresh frames before deciding.
        state = self.u.observe(lambda: 'reward' if self.reward() else 'card' if self.snack_card() else None,
                               attempts=8)
        if state == 'reward':
            return self.finish_snack_reward()
        if state == 'card':
            return self.finish_snack_card()
        raise Attention('已翻开每日免费盲盒，卡片与关闭提示待读回，未进入兑换')

    def reward(self):
        return (len(self.u.targets('获得|获得奖励|获得物品',(650,300,1300,480)))==1 and
                len(self.u.targets('确认',(800,690,1150,790)))==1)

    def close_reward(self):
        if not self.reward():
            raise Attention('奖励弹窗标题或确认按钮不唯一，未关闭')
        self.s.evidence('zzz-daily-reward')
        self.u.click('确认',(800,690,1150,790))
        self.u.wait(lambda:not self.reward(),'奖励确认后页面')

    def finish_snack_reward(self):
        self.close_reward()
        self.u.wait(self.snack_card,'已领取的每日卡片')
        self.s.evidence('zzz-signin-after-reward')
        return self.finish_snack_card()

    def snack_card(self):
        return (len(self.u.targets("Roarin['’]?",(900,680,1140,790)))==1 and
                len(self.u.targets('确定',(800,820,1130,920)))==1 and
                len(self.u.targets('分享',(1750,880,1920,1020)))==1)

    def finish_snack_card(self):
        if not self.snack_card():
            raise Attention('已领卡片与确定按钮无法唯一核对，未关闭或分享')
        self.s.evidence('zzz-signin-card-confirm')
        try:
            self.u.click('确定',(800,820,1130,920))
            self.u.wait(lambda:bool(self.u.targets('集卡兑换',(1200,840,1540,930))),
                        '返回已领取的饼铺界面')
            self.s.key(0x1B)
            self.u.wait(self.u.world,'退出饼铺回街区')
        except Attention as exc:
            message='已确认每日免费盲盒卡片；返回页面待处理：'+str(exc)+'；不得重复领取'
            self.u.log(message)
            return message
        self.s.evidence('zzz-signin-completed')
        return '每日免费盲盒卡片已确认，已返回街区；未分享、未集卡兑换或购买'

    def claim_snack(self):
        if not self.snack_page():
            raise Attention('未确认每日免费盲盒页面，未领取或进入兑换')
        self.s.evidence('zzz-signin-before-free-box')
        self.s.click(Word('已核对的首个每日免费盲盒',(1090,410,180,180)))
        self.u.wait(lambda:bool(self.snack_reveal() or self.u.targets('获得|获得奖励|获得物品',(600,250,1320,520)) or
                               self.u.targets('.*(?:今日已领取|明天再来).*')),'每日免费盲盒领取结果')
        self.s.evidence('zzz-signin-free-box-result')
        if self.snack_reveal():
            return self.reveal_snack()
        if self.reward():
            return self.finish_snack_reward()
        raise Attention('免费盲盒已选择；领取结果与日常完成进度待读回，未操作集卡兑换')

    def interact(self,npc,rect,*,label_rect=None):
        def names_here():
            names=self.u.targets(npc,rect)
            if not names and label_rect is not None:
                names=[w for w in self.s.ocr_region(label_rect)
                       if w.score>=.95 and re.fullmatch(npc,re.sub(r'\s+','',w.text))]
            if len(names)>1:
                raise Attention('交互对象或街区画面不唯一，未发送F')
            return names if self.u.world() and names else None

        def prompt_here():
            prompt=self.s.ocr_region((1440,1020,1474,1055))
            ocr=(len(prompt)==1 and prompt[0].text.strip().upper()=='F' and prompt[0].score>=.95)
            return ocr or len(self.s.template('zzz_world_f_prompt',(1420,1010,1490,1065),threshold=.96))==1

        ready=lambda:names_here() and prompt_here() and lit(getattr(self.s,'image',None))
        # Arrival fades in from black, and dim frames misread names (汀→打).
        # Re-observe fresh frames only; nothing is pressed until the unique NPC,
        # the F prompt and a lit screen are confirmed on the same frame.
        if not ready() and not self.u.observe(ready,attempts=8):
            if not names_here():
                raise Attention('没有找到「'+npc+'」，未发送F')
            if not lit(getattr(self.s,'image',None)):
                raise Attention('到达画面仍未亮起，未发送F')
            raise Attention('F交互提示无法唯一确认，未盲按')
        self.s.evidence('zzz-daily-before-interact')
        self.s.key(0x46)

    def go_card(self,task):
        self.guide()
        x,done=self.card_state(task)
        if done:
            self.s.evidence('zzz-'+task+'-previously-completed')
            return True
        buttons=self.u.targets('前往',(x-40,820,min(x+260,1690),910))
        if (not buttons and self.u.targets('今日最大活跃度',(350,220,1200,400)) and
                self.u.targets('400',(400,290,650,350))):
            buttons=self.s.template('zzz_daily_go_arrow',(x+170,820,min(x+270,1720),930),threshold=.96)
        if len(buttons)!=1:
            raise Attention('日常目标卡片中没有唯一前往按钮，未猜选其他卡片')
        self.s.evidence('zzz-'+task+'-before-go')
        self.s.click(buttons[0])
        return False

    def card_state(self,task):
        pattern={'signin':r'进行一次刮刮乐.*','coffee':r'品尝1次咖啡',
                 'shop':r'开启今日录像店经.*'}[task]
        titles=self.u.targets(pattern,(800,460,1690,580))
        if len(titles)!=1:
            shown='、'.join(w.text for w in self.u.words if 800<=w.box[0]<=1690 and 460<=w.box[1]<=580)
            raise Attention('日常目标卡片不唯一，未选择前往：'+task+f'（找到{len(titles)}张；画面上的卡片：{shown or "无"}；'
                            '已完成的卡片会排到列表最后，可能不在画面内）')
        x=titles[0].box[0]
        rect=(x-40,420,min(x+260,1690),470)
        progress=self.u.targets(r'进度[：:]?[01]/1',rect)
        if len(progress)!=1:
            raise Attention('日常卡片进度无法唯一核对，未前往：'+task)
        return x,progress[0].text.endswith('1/1')

    def coffee(self):
        if self.coffee_reward():
            return self.finish_coffee()
        if self.coffee_dialog() or self.coffee_menu():
            return self.order_coffee()
        if self.go_card('coffee'):
            return '已核对咖啡日常进度1/1，此前已饮用；本次未购买或重复操作'
        self.u.wait(self.u.world,'咖啡目的地街区',timeout=45)
        self.s.evidence('zzz-coffee-destination')
        self.meet_tin_master()
        self.u.wait(lambda:bool(self.u.targets('点单') or
                               self.u.targets('汀曼大师',(750,750,1200,920))),
                    '咖啡点单或店员对话')
        self.s.evidence('zzz-coffee-dialog')
        return self.order_coffee()

    def coffee_dialog(self):
        return len(self.u.targets('汀曼大师',(750,750,1200,920)))==1

    def talk_to_tin_master(self):
        self.interact('汀曼大师',(800,100,1150,300),label_rect=(880,198,964,224))

    def meet_tin_master(self):
        """F to 汀曼大师; when the counter is positively empty, take the map's 快捷导航 to 片刻闲 once and try there
        (friend 2026-12-08: a character's story (挽昼's affection quest) keeps him away from the shop the guide
        leads to; 六分街's still serves; 2026-12-05 runs c9bc509a and 2331e2d0 stopped at that empty counter)."""
        try:
            return self.talk_to_tin_master()
        except Attention as exc:
            if not self.u.observe(self.coffee_counter_empty,attempts=4,stable_reads=3):
                raise
            first=str(exc)
        self.s.evidence('zzz-coffee-counter-empty')
        self.u.log(first+'；柜台后没有人，改用地图快捷导航前往片刻闲')
        self.coffee_via_map()
        try:
            self.talk_to_tin_master()
        except Attention as exc:
            raise Attention('地图快捷导航的片刻闲：'+str(exc)) from exc

    # The tea board behind the counter, in view on arrival with or without 汀曼大师 in front of it.
    COFFEE_BOARD=(('Herbal ?Tea',(740,190,880,310)),('Black ?Tea',(740,190,880,310)),('TEA ?FIRST[.。]?',(740,190,880,310)))

    def coffee_counter_empty(self):
        """The shop's own board, a lit street view and no part of 汀曼大师's name above the counter or in his
        calibrated label field."""
        from .ui import inside
        board=sum(len(self.u.targets(pattern,rect))==1 for pattern,rect in self.COFFEE_BOARD)
        if board<2 or not self.u.world() or not lit(getattr(self.s,'image',None)):
            return False
        name=lambda w:re.search('[汀曼]|大师|Tin ?Master$',re.sub(r'\s+',' ',w.text).strip())
        if any(name(w) for w in self.u.words if w.score>=.5 and inside(w,(700,60,1250,340))):
            return False
        return not any(name(w) for w in self.s.ocr_region((860,190,990,232)) if w.score>=.5)

    def coffee_via_map(self):
        self.open_map_shortcuts('片刻闲')
        self.s.evidence('zzz-coffee-map-shortcuts')
        choices=self.u.targets('片刻闲',(650,1000,970,1080))
        if len(choices)!=1 or not self.u.sure(choices[0]):
            raise Attention('快捷导航中没有唯一的「片刻闲」，未传送')
        self.map_teleport(choices[0],'片刻闲')
        self.s.evidence('zzz-coffee-map-destination')

    def coffee_menu(self):
        # The "不喝了" row is often OCR'd with a stray leading mark and a low score,
        # so the menu is recognised by its drink options next to the speaker's dialogue.
        return (self.coffee_dialog() and
                bool(self.u.targets('[>×xX]?来杯.*[！!].{0,2}',(1400,550,1900,800))))

    def coffee_reward(self):
        return (self.reward() and len(self.u.targets('电量',(900,600,1020,660)))==1 and
                len(self.u.targets('80',(900,570,1020,615)))==1)

    def finish_coffee(self):
        if not self.coffee_reward():
            raise Attention('未确认本次饮品的80电量奖励，未关闭或重复点单')
        self.s.evidence('zzz-coffee-battery-reward')
        try:
            self.close_reward()
            self.u.wait(self.u.world,'饮用后返回街区')
        except Attention as exc:
            message = '已确认饮品80电量奖励；返回页面待处理：'+str(exc)+'；不得重复购买'
            self.u.log(message)
            return message
        self.s.evidence('zzz-coffee-completed')
        return '已确认饮品80电量奖励并返回街区；未重复点单，未进入战斗'

    # Drink option rows: the whole-screen band and the crops that isolate each label from the
    # "ORDER HERE" sign behind it (friend 2026-10-29: .937 tight, .967/.995 padded; friend 2026-11-11:
    # .866 whole screen, .925-.973 for crops a few pixels apart).
    DRINK_ROWS=(((1400,550,1900,620),((1480,575,1670,605),(1470,566,1680,606),(1478,570,1670,604),(1478,573,1670,607))),
                ((1400,630,1900,700),((1480,652,1670,682),(1470,644,1680,684),(1478,647,1670,681),(1478,650,1670,684))))
    DRINK_AGREE=3

    def drink_choice(self):
        """The option(s) showing the saved drink: one sure reading (>= .95, exact option text) on the whole
        screen, else in the tight then the padded crops. Without one, a row counts when the whole-screen
        reading and its crops give the saved name at least DRINK_AGREE times at >= .85 and no reading at
        >= .8 gives another drink (user 2026-11-11: fewer stops on a clearly shown drink; a purchase still
        needs agreeing readings, never one weak guess)."""
        from .ui import inside
        pattern='[>]?来杯[「]?'+re.escape(self.c.coffee)+'[」]?[！!]'
        choices=[w for w in self.u.targets(pattern,(1400,550,1900,720)) if w.score>=.95]
        for rects in (tuple(crops[0] for _,crops in self.DRINK_ROWS),tuple(crops[1] for _,crops in self.DRINK_ROWS)):
            if choices:
                return choices
            choices=[word for rect in rects
                     for word in self.s.ocr_region(rect)
                     if word.score>=.95 and re.fullmatch(pattern,re.sub(r'\s+','',word.text))]
        if choices:
            return choices
        rows=[]
        for band,crops in self.DRINK_ROWS:
            readings=[w for w in self.u.words if w.score>=.8 and '来杯' in w.text and inside(w,band)]
            for rect in crops:
                readings+=[w for w in self.s.ocr_region(rect,threshold=.8) if '来杯' in w.text]
            names=[(drink_name(w.text),w) for w in readings]
            agree=[w for name,w in names if name==self.c.coffee and w.score>=.85]
            if len(agree)>=self.DRINK_AGREE and all(name in (None,self.c.coffee) for name,_ in names):
                rows.append(max(agree,key=lambda w:w.score))
        return rows

    def order_coffee(self):
        if not self.c.coffee or not self.c.allow_coffee_purchase:
            raise Attention('未保存咖啡或未许可购买，未选择饮品')
        for _ in range(4):
            self.u.observe(lambda:self.coffee_menu() or (self.coffee_dialog() and
                           any(w.score>=.95 for w in self.u.targets('.+',(450,850,1450,975)))))
            if self.coffee_menu():
                break
            # The greeting varies by game time and is rendered progressively.
            # Its content is irrelevant: advance only the known speaker's
            # dialogue body, then require the exact saved purchase option.
            dialogue=[word for word in self.u.targets('.+',(450,850,1450,975))
                      if word.score>=.95]
            if self.coffee_dialog() and dialogue:
                self.s.click(min(dialogue,key=lambda word:word.box[1]))
                self.s.sleep(.7)
                continue
            self.s.evidence('zzz-coffee-dialog-options')
            raise Attention('咖啡店员对话选项未校准，未猜选或购买')
        else:
            raise Attention('咖啡问候对话未结束，未选择饮品')
        self.s.evidence('zzz-coffee-menu')
        choices=self.drink_choice()
        if len(choices)!=1:
            seen='、'.join(f'{w.text}({w.score:.2f})' for w in self.u.words
                          if '来杯' in w.text and 1400<=w.box[0]<=1900 and 550<=w.box[1]<=720)
            raise Attention('保存饮品与当前唯一选项不一致，未替换或购买'+
                            (f'（保存：{self.c.coffee}；读到：{seen}；需≥0.95）' if seen else f'（保存：{self.c.coffee}；未读到饮品选项）'))
        self.s.click(choices[0])
        self.u.wait(self.coffee_reward,'保存饮品的80电量奖励',timeout=45)
        self.s.evidence('zzz-coffee-after-saved-choice')
        return self.finish_coffee()

    def shop(self):
        if self.map_page() or self.shortcuts_page():return self.shop_via_map()
        if self.shop_running():return self.confirm_shop_running()
        if self.shop_success():
            return self.finish_shop()
        if self.shop_confirm():
            return self.confirm_shop()
        if self.tape_page():
            return self.recommend_tapes()
        if self.promoter_page():
            return self.select_first_promoter()
        if self.shop_ledger() or self.shop_page():
            return self.manage_shop()
        if self.shop_dialog():
            return self.open_shop()
        self.guide()
        if not self.u.targets(r'开启今日录像店经.*',(800,460,1690,580)):
            return self.shop_via_map()
        if self.go_card('shop'):
            return '已核对录像店日常进度1/1，此前已开启营业；本次未更换经营方案'
        self.u.wait(self.u.world,'录像店目的地街区',timeout=45)
        self.s.evidence('zzz-shop-destination')
        self.open_shop_dialog()
        self.s.evidence('zzz-shop-dialog')
        return self.open_shop()

    def open_shop_dialog(self):
        """F pressed during the arrival fade-in can be swallowed; retry once on fresh, re-confirmed frames."""
        ready=lambda:bool(self.shop_dialog() or self.shop_ledger() or self.shop_page() or
                          self.u.targets('经营状况|开始营业'))
        for attempt in range(2):
            self.interact('[>]?阿玖[<]?',(800,300,1000,420))
            try:
                self.u.wait(ready,'录像店经营对话',timeout=8 if attempt==0 else 20)
                return
            except Attention:
                if attempt or not self.u.world():
                    raise

    def map_page(self):
        return (len(self.u.targets('快捷导航',(1450,0,1690,100)))==1 and
                len(self.u.targets('区域信息',(1350,100,1650,210)))==1)

    def shortcuts_page(self):
        # The district cards above scroll and grow (2026-12-28 run db732fb2: 宁息屿 pushed 六分街 to the next page);
        # the row of places at the bottom stays: both targets plus two of its other entries.
        others=sum(len(self.u.targets(pattern,rect))==1 for pattern,rect in (
            ('未来邦布研究室',(110,1000,320,1080)),('吼吼饼铺',(420,1000,610,1080)),('齿轮街',(1640,1000,1790,1080))))
        return (len(self.u.targets('录像店营业点',(980,1000,1280,1080)))==1 and
                len(self.u.targets('片刻闲',(650,1000,970,1080)))==1 and
                (others>=2 or len(self.u.targets('六分街',(1700,820,1910,940)))==1)) or self.shortcuts_grid()

    def shortcuts_grid(self):
        anchors=[self.u.targets(pattern,rect) for pattern,rect in (
            ('六分街',(1700,290,1910,365)),('录像店',(1100,840,1280,925)),
            ('HIA俱乐部',(1700,840,1910,925)),('报刊亭',(130,1000,300,1080)))]
        return all(len(words)==1 and self.u.sure(words[0]) for words in anchors)

    def shop_teleport_dialog(self):
        anchors=[self.u.targets(pattern,rect) for pattern,rect in (
            ('是否传送至该地点[？?]',(750,450,1170,580)),
            ('取消',(700,580,980,680)),('确认',(1000,580,1300,680)))]
        return all(len(words)==1 and self.u.sure(words[0]) for words in anchors)

    def open_map_shortcuts(self,target):
        if not self.map_page() and not self.shortcuts_page():
            self.u.back_world()
            if not self.u.world():raise Attention('未确认街区，未打开地图前往'+target)
            self.s.key(0x4D)
            self.u.wait(self.map_page,'非战斗快捷导航地图')
        if not self.shortcuts_page():
            self.u.click('快捷导航',(1450,0,1690,100))
            self.u.wait(self.shortcuts_page,'地图快捷导航日常入口')

    def map_teleport(self,choice,target):
        self.s.click(choice)
        self.u.wait(lambda:self.u.world() or self.shop_teleport_dialog(),'已选'+target+'目标的传送确认',timeout=10)
        if self.shop_teleport_dialog():
            self.s.evidence('zzz-map-teleport-confirm')
            self.u.click('确认',(1000,580,1300,680))
        self.u.wait(self.u.world,target+'传送后街区',timeout=60)

    def shop_via_map(self):
        self.open_map_shortcuts('录像店')
        self.s.evidence('zzz-shop-map-shortcuts')
        choices=self.u.targets('录像店营业点',(980,1000,1280,1080))
        if not choices and self.shortcuts_grid():
            choices=self.u.targets('录像店',(1100,840,1280,925))
        if len(choices)!=1 or not self.u.sure(choices[0]):
            raise Attention('录像店快捷导航目标不唯一，未传送')
        self.map_teleport(choices[0],'录像店营业点')
        self.s.evidence('zzz-shop-direct-destination')
        self.open_shop_dialog()
        return self.open_shop() if self.shop_dialog() else self.manage_shop()

    def shop_dialog(self):
        return len(self.u.targets('阿玖',(750,750,1200,920)))==1

    def shop_ledger(self):
        return (len(self.u.targets('昨日账本',(450,170,900,300)))==1 and
                len(self.u.targets('昨日总收益',(500,630,900,720)))==1)

    def shop_page(self):
        return (len(self.u.targets('经营状况',(1250,0,1550,120)))==1 and
                len(self.u.targets('开始营业',(1500,920,1840,1020)))==1)

    def shop_running(self):
        anchors=[self.u.targets(pattern,rect) for pattern,rect in (
            ('经营状况',(1250,0,1550,120)),('正在营业|营业中',(1500,920,1840,1020)),
            ('留言信息',(750,370,1050,450)))]
        return all(len(words)==1 and self.u.sure(words[0]) for words in anchors)

    def confirm_shop_running(self):
        self.u.wait(self.shop_running,'录像店已营业状态复核')
        self.s.evidence('zzz-shop-already-running')
        self.u.back_world()
        return '已核对录像店正在营业并返回街区；未重新开业、更换宣传员或录像带'

    def promoter_page(self):
        return (len(self.u.targets('选择宣传员',(40,990,300,1060)))==1 and
                len(self.u.targets('宣传风格',(40,220,300,280)))==1 and
                len(self.u.targets('确定|换下',(1600,990,1800,1060)))==1)

    def select_first_promoter(self):
        if not self.promoter_page():
            raise Attention('未确认宣传员选择页，未选人')
        first=self.u.targets(r'[\u4e00-\u9fff·]{1,20}',(540,380,710,435))
        if len(first)!=1:
            raise Attention('第一位宣传员名称无法唯一读回，未选择')
        if (len(self.u.targets(re.escape(first[0].text),(40,120,460,185)))==1 and
                len(self.u.targets('换下',(1600,990,1800,1060)))==1):
            self.s.evidence('zzz-shop-first-promoter-already-selected')
            self.s.key(0x1B)
        else:
            self.s.click(first[0])
            self.u.wait(lambda:len(self.u.targets(re.escape(first[0].text),(40,120,460,185)))==1,
                        '第一位宣传员名称读回')
            self.s.evidence('zzz-shop-first-promoter')
            if len(self.u.targets('确定',(1600,990,1800,1060)))!=1:
                raise Attention('第一位宣传员确认按钮不唯一，未换下已选角色')
            self.u.click('确定',(1600,990,1800,1060))
        self.u.wait(self.shop_page,'宣传员确认后经营页')
        self.s.evidence('zzz-shop-promoter-confirmed')
        return self.open_tapes()

    def open_tapes(self):
        if not self.shop_page():
            raise Attention('未确认经营页，未打开录像带配置')
        self.s.click(Word('经营页第一格录像带',(1100,615,170,280)))
        self.u.wait(self.tape_page,'录像带选择页加载')
        self.s.evidence('zzz-shop-tape-list')
        return self.recommend_tapes()

    def tape_page(self):
        return (len(self.u.targets('选择匹配的录像带',(40,990,350,1060)))==1 and
                len(self.u.targets('推荐上架',(1300,990,1510,1060)))==1 and
                len(self.u.targets('上架',(1600,990,1800,1060)))==1)

    def recommend_tapes(self):
        if not self.tape_page():
            raise Attention('推荐上架页无法确认，未替换录像带')
        self.s.evidence('zzz-shop-before-recommend')
        self.u.click('推荐上架',(1300,990,1510,1060))
        self.s.sleep(.7)
        self.u.read()
        self.s.evidence('zzz-shop-after-recommend')
        self.u.wait(self.shop_page,'推荐上架后经营页')
        return self.start_shop()

    def start_shop(self):
        if not self.shop_page():
            raise Attention('未确认经营页，未开始营业')
        for left,right in ((1060,1280),(1300,1530),(1560,1810)):
            names=self.u.targets(r'[\u4e00-\u9fff·！!]{1,30}',(left,540,right,620))
            if len(names)!=1 or names[0].text=='选择宣传员':
                raise Attention('推荐上架的三格录像带未完整读回，未开始营业')
        self.s.evidence('zzz-shop-before-start')
        self.u.click('开始营业',(1500,920,1840,1020))
        self.u.wait(self.shop_confirm,'准备营业确认')
        self.s.evidence('zzz-shop-after-start')
        return self.confirm_shop()

    def shop_confirm(self):
        return (len(self.u.targets('是否准备营业[？?]',(750,460,1150,570)))==1 and
                len(self.u.targets('确认',(1000,580,1250,680)))==1 and
                len(self.u.targets('取消',(700,580,950,680)))==1)

    def confirm_shop(self):
        if not self.shop_confirm():
            raise Attention('营业确认标题或控件无法唯一绑定，未确认')
        self.s.evidence('zzz-shop-before-confirm')
        self.u.click('确认',(1000,580,1250,680))
        self.u.wait(self.shop_success,'本次营业成功提示')
        self.s.evidence('zzz-shop-after-confirm')
        return self.finish_shop()

    def shop_success(self):
        rect=(750,460,1160,570)
        # The opening greeting is random (诚信经营，丁尼为本！/ 丁尼广进，生意兴隆！/
        # 开店大吉，丁尼遍地！...). Accept one short banner line about Dennies,
        # possibly split into OCR boxes, together with its unique confirm button.
        from .ui import inside
        line=sorted([w for w in self.u.words if w.score>=.9 and inside(w,rect)],key=lambda w:w.box[0])
        text=re.sub(r'\s+','',''.join(w.text for w in line))
        greeting=bool(re.fullmatch(r'[^，,！!]{2,8}[，,]?[^，,！!]{0,8}[！!]',text)) and '丁尼' in text
        return greeting and len(self.u.targets('确认',(850,580,1100,680)))==1

    def finish_shop(self):
        if not self.shop_success():
            raise Attention('未确认营业成功提示，未重复开始营业')
        self.s.evidence('zzz-shop-success')
        try:
            self.u.click('确认',(850,580,1100,680))
            self.u.wait(lambda:bool(self.u.world() or
                                   self.u.targets('正在营业|营业中',(1500,920,1840,1020))),
                        '营业成功后返回街区或营业中状态')
        except Attention as exc:
            message = '已确认录像店开始营业；返回页面待处理：'+str(exc)+'；不得重复开店'
            self.u.log(message)
            return message
        self.s.evidence('zzz-shop-running')
        return '已确认录像店开始营业；第一位宣传员、推荐上架，未购买物品'

    def manage_shop(self):
        if self.shop_running():return self.confirm_shop_running()
        if self.shop_ledger():
            self.s.evidence('zzz-shop-yesterday-ledger')
            self.s.key(0x1B)
            self.u.wait(self.shop_page,'关闭昨日账本并返回经营页')
        self.s.evidence('zzz-shop-current-plan')
        if self.shop_page():
            self.s.click(Word('经营页宣传员选择栏',(805,615,200,280)))
            self.u.wait(self.promoter_page,'宣传员选择页')
            self.s.evidence('zzz-shop-promoter-list')
            return self.select_first_promoter()
        raise Attention('经营页面无法确认，未改动方案或营业')

    def open_shop(self):
        for _ in range(4):
            self.u.read()
            options=self.u.targets('[>]?查看经营状况',(1400,550,1900,750))
            if options:break
            if not self.shop_dialog():break
            self.u.wait(lambda:bool(self.u.targets('[>]?查看经营状况',(1400,550,1900,750)) or
                                   self.u.targets('.+',(450,850,1450,975))),
                        '店员对白或经营选项加载',timeout=8)
            options=self.u.targets('[>]?查看经营状况',(1400,550,1900,750))
            if options:break
            dialogue=self.u.targets('.+',(450,850,1450,975))
            if not self.shop_dialog() or not dialogue:break
            self.s.click(min(dialogue,key=lambda word:word.box[1]))
            self.s.sleep(.7)
        self.s.evidence('zzz-shop-options')
        if self.shop_dialog() and len(options)==1:
            self.s.click(options[0])
            self.u.wait(lambda:bool(self.shop_ledger() or self.shop_page() or self.shop_running()),'录像店现有经营方案')
            self.s.evidence('zzz-shop-management')
            return self.manage_shop()
        raise Attention('已打开录像店经营选项；方案与营业按钮待读回，未更换配置')

    def daily(self):
        if self.daily_reward():
            return self.finish_daily()
        self.guide()
        level=self.u.reread_targets('400',(1450,300,1650,360),(1535,310,1605,350))
        if (len(self.u.targets('今日最大活跃度',(350,220,1200,400)))!=1 or
                len(self.u.targets('400',(400,290,650,350)))!=1 or len(level)!=1):
            raise Attention('尚未确认400活跃度与同栏奖励节点，未领取')
        if self.daily_claimed():
            self.u.wait(self.daily_claimed,'四档日常奖励已领取状态复核')
            self.s.evidence('zzz-daily-already-claimed')
            return '已核对400活跃度及四档奖励已领取；本次未重复领奖或执行额外任务'
        x,y,w,_=level[0].box
        self.s.evidence('zzz-daily-before-400-reward')
        self.s.click(Word('400活跃度所属奖励节点',(x-10,y-55,w+20,55)))
        self.u.wait(self.daily_reward,'400活跃度对应实际奖励')
        self.s.evidence('zzz-daily-reward-state')
        return self.finish_daily()

    def daily_claimed(self):
        for value in ('100','200','300','400'):
            labels=self.u.targets(value,(680,300,1620,360))
            if len(labels)!=1 or labels[0].score<.95:return False
            x,y,w,h=labels[0].box
            center=x+w//2
            if len(self.s.template('zzz_daily_reward_claimed',
                                  (center-40,250,center+40,325),threshold=.96))!=1:return False
        return True

    def daily_reward(self):
        return (self.reward() and len(self.u.targets('绳网信用',(500,600,700,660)))==1 and
                len(self.u.targets('菲林',(700,600,800,660)))==1 and
                len(self.u.targets('60',(700,570,800,615)))==1)

    def finish_daily(self):
        if not self.daily_reward():
            raise Attention('活跃度实际奖励无法确认，未关闭或重复领取')
        self.s.evidence('zzz-daily-claimed')
        try:
            self.close_reward()
        except Attention as exc:
            message='已确认400日常活跃度奖励（含60菲林）；返回页面待处理：'+str(exc)+'；不得重复领取'
            self.u.log(message)
            return message
        self.s.evidence('zzz-daily-completed')
        return '已确认400日常活跃度奖励（含60菲林）；未执行额外任务'

    # 丽都周纪 (the 日常 page's leftmost card). Geometry from the user's 2026-10-28
    # screenshot and OneDragon's ridu_weekly screen; not yet confirmed on a live run.
    WEEKLY_GRID = (150, 250, 1110, 960)
    WEEKLY_DETAIL_CLAIM = (1110, 850, 1470, 940)
    WEEKLY_MILESTONES = (1500, 230, 1660, 830)
    WEEKLY_MILESTONE_ICONS = (1650, 1850)

    def weekly_board(self):
        anchors = (self.u.targets('三格连线额外奖励.*', (150,150,800,240)),
                   self.u.targets('积分特赏', (1500,150,1860,250)),
                   self.u.targets('累计获取积分.*', (1450,870,1880,950)))
        return sum(len(found) == 1 for found in anchors) >= 2

    def weekly_total(self):
        words = [w for w in self.u.targets(r'累计获取积分\s*\d+|\d+', (1450,870,1900,950)) if w.score >= .95]
        values = [int(re.sub(r'\D', '', w.text)) for w in words if re.search(r'\d', w.text)]
        if len(values) != 1:
            raise Attention('丽都周纪累计积分未唯一识别，未领取积分特赏')
        return values[0]

    def green_pixels(self, rect):
        import numpy as np
        x1, y1, x2, y2 = rect
        crop = self.s.image[max(0,y1):y2, max(0,x1):x2].astype(int)
        b, g, r = crop[:,:,0], crop[:,:,1], crop[:,:,2]
        # Green by hue as well: the claimed tick drops below g>170 on darker captures.
        return int((((g > 170) & (r < 120) & (b < 120) & (g-r > 80)) | hue_mask(crop, [(40,85)], 150, 120)).sum())

    def weekly_cells(self):
        """Completed cells with their bottom label: ticket amount (unclaimed) or 完成 (claimed)."""
        cells = []
        for progress in self.u.targets(r'\d+\s*/\s*\d+', self.WEEKLY_GRID):
            done, goal = map(int, re.findall(r'\d+', progress.text))
            if goal <= 0 or done < goal:
                continue
            x, y, w, h = progress.box
            cx = x + w//2
            below = (cx-170, y+h+20, cx+170, y+h+130)
            claimed = self.u.targets('完成', below)
            amount = self.u.targets(r'\d{2,4}', below)
            if len(claimed) + len(amount) != 1:
                raise Attention('丽都周纪已完成格子的领取状态未确认，未点击')
            cells.append((progress, amount[0] if amount else None))
        return cells

    def weekly_milestones(self):
        rows = []
        for label in self.u.targets(r'\d{3,4}', self.WEEKLY_MILESTONES):
            if label.score < .95:
                continue
            x, y, w, h = label.box
            cy = y + h//2
            # The ticks sit ~55 px above the label; cy-50 caught only their lower edge (claimed rows
            # 52-145, live 1100 row 2026-11-06 read 52 < 60). From cy-80: claimed 221-412, unclaimed 0
            # on all 30 historical weekly frames.
            icons = self.green_pixels((self.WEEKLY_MILESTONE_ICONS[0], cy-80, self.WEEKLY_MILESTONE_ICONS[1], cy+50))
            rows.append((int(label.text), label, icons >= 60))
        return sorted(rows, key=lambda row: row[1].box[1])

    def weekly(self):
        self.guide()
        self.u.read()
        entry = [w for w in self.u.targets('丽都周纪', (380,820,650,920)) if self.u.sure(w)]
        if len(entry) != 1:
            raise Attention('日常页未唯一确认丽都周纪入口，未点击')
        self.s.click(entry[0])
        self.u.wait(self.weekly_board, '丽都周纪任务板')
        self.s.evidence('zzz-weekly-board')
        claimed = 0
        for step in range(12):
            self.u.read()
            if self.reward():
                self.close_reward()
                continue
            pending = [cell for cell in self.weekly_cells() if cell[1] is not None]
            if not pending:
                break
            progress, amount = pending[0]
            self.s.evidence(f'zzz-weekly-cell-{step}')
            self.u.log('已确认周纪格子已完成且未领取：'+progress.text+'，领取积分')
            self.s.click(amount)
            def settled():
                if self.reward():
                    return 'reward'
                button = [w for w in self.u.targets('领取', self.WEEKLY_DETAIL_CLAIM) if self.u.sure(w)]
                if len(button) == 1:
                    return button[0]
                return 'claimed' if not any(cell[0].box == progress.box and cell[1] is not None
                                            for cell in self.weekly_cells()) else None
            result = self.u.wait(settled, '周纪格子领取结果', timeout=8)
            if isinstance(result, Word):
                # The cell was only selected; its own detail button claims it.
                self.s.click(result)
                result = self.u.wait(lambda: 'reward' if self.reward() else settled(), '周纪积分领取结果', timeout=8)
                if isinstance(result, Word):
                    raise Attention('周纪领取按钮点击后仍可领取，未重复点击')
            if result == 'reward':
                self.close_reward()
            self.u.wait(lambda: self.weekly_board() and not any(
                cell[0].box == progress.box and cell[1] is not None for cell in self.weekly_cells()),
                '周纪格子显示完成')
            claimed += 1
        else:
            raise Attention('周纪格子领取超过预期次数')
        total = self.weekly_total()
        rewards = 0
        for step in range(8):
            self.u.read()
            if self.reward():
                self.close_reward()
                continue
            rows = self.weekly_milestones()
            if not rows:
                raise Attention('积分特赏档位未识别，未领取')
            open_rows = [row for row in rows if row[0] <= total and not row[2]]
            if not open_rows:
                break
            points, label, _ = open_rows[0]
            self.s.evidence(f'zzz-weekly-milestone-{step}')
            self.u.log(f'积分特赏{points}已达成（累计{total}）且未见领取标记，领取')
            self.s.click(label)
            self.u.wait(self.reward, f'积分特赏{points}奖励结果', timeout=8)
            self.close_reward()
            self.u.wait(lambda: any(row[0] == points and row[2] for row in self.weekly_milestones()),
                        f'积分特赏{points}领取标记')
            rewards += 1
        else:
            raise Attention('积分特赏领取超过预期次数')
        self.s.evidence('zzz-weekly-complete')
        self.s.key(0x1B)
        self.u.wait(lambda: bool(self.u.targets('今日最大活跃度', (350,220,1200,400))), '关闭周纪返回日常页')
        return (f'丽都周纪：领取 {claimed} 个已完成格子、{rewards} 档积分特赏（累计积分 {total}）；'
                '未完成格子与未达成档位未点击')

    def menu(self):
        self.u.back_world()
        if not self.u.world():
            raise Attention('未确认街区，未打开菜单')
        self.s.sleep(1)
        self.u.read()
        if not self.u.world():
            raise Attention('街区画面在打开菜单前变化，未输入')
        self.s.key(0x1B)
        self.u.wait(lambda:bool(self.u.targets('仓库',(100,900,1800,1080)) and
                               self.u.targets('绳网',(100,900,1800,1080))),'绝区零菜单')
        self.s.evidence('zzz-daily-menu')

    def email(self):
        if not self.u.targets('邮件',(100,0,400,120)):
            self.menu()
            self.u.click('邮件',(100,900,1800,1080))
        self.u.wait(lambda:bool(self.u.targets('邮件',(100,0,400,120))),'邮件列表')
        self.s.evidence('zzz-email-list')
        if (len(self.u.targets('全部领取',(50,980,350,1060)))!=1 or
                len(self.u.targets('删除已读',(350,980,650,1060)))!=1):
            raise Attention('邮件列表与全部领取按钮无法唯一绑定，未删除或领取')
        claim=self.u.targets('全部领取',(50,980,350,1060))[0]
        try:
            state,note=self.email_claim_enabled(claim),''
        except Attention as exc:
            if '颜色无法确认' not in str(exc):
                raise
            state,note=None,str(exc)
        if state is False:
            self.s.evidence('zzz-email-no-claimable-attachments')
            return '邮箱全部领取已确认为灰色禁用，没有可领取附件；未点击领取或删除邮件'
        if state is None:
            # 全部领取 with nothing to claim does nothing: settle an unclear colour by the result.
            self.u.log('邮件全部领取按钮颜色不确定，点一次并核对是否出现附件奖励：'+note)
            self.s.evidence('zzz-email-probe-claim')
            self.s.click(claim)
            if not self.u.observe(self.reward,attempts=8):
                self.s.evidence('zzz-email-probe-no-reward')
                return '点击全部领取后没有出现附件奖励，按没有可领取附件处理；未删除邮件'
        else:
            self.u.click('全部领取',(50,980,350,1060))
            self.u.wait(lambda:self.reward() or overflow_notice(self.u) is not None,'邮件附件奖励')
            if overflow_notice(self.u) is not None:
                return self.email_overflow()
        self.s.evidence('zzz-email-claimed-reward')
        try:
            self.close_reward()
            self.u.wait(lambda:bool(self.u.targets('邮件',(100,0,400,120))),'附件领取后邮件列表')
        except Attention as exc:
            message='已确认邮件附件奖励；返回页面待处理：'+str(exc)+'；不得重复领取'
            self.u.log(message)
            return message
        self.s.evidence('zzz-email-after-claim')
        return '已确认邮件附件奖励并返回邮件列表；未删除、取消收藏或修改邮件'

    def email_overflow(self):
        """Inventory full: close the notice and any reward for what did fit, back to the list, then report it."""
        dismiss_overflow_notice(self.u)
        if self.u.observe(self.reward,attempts=4):
            self.close_reward()
        self.u.wait(lambda:bool(self.u.targets('邮件',(100,0,400,120))),'溢出提示后邮件列表')
        self.s.evidence('zzz-email-overflow-list')
        raise Attention('背包已满，部分邮件附件未领取；清理背包后再领取')

    def email_claim_state(self,word):
        """(True enabled | False grey disabled | None unclear, measured values for the log)."""
        import numpy as np
        x,y,w,h=word.box
        image=self.s.image
        if (x<0 or y<0 or w<=0 or h<=0 or
                x+w>image.shape[1] or y+h>image.shape[0]):
            raise Attention('邮件领取按钮区域无效，未判定完成或点击')
        crop=image[y:y+h,x:x+w].astype(int)
        b,g,r=[crop[:,:,i] for i in range(3)]
        yellow=float(np.mean((r>180)&(g>180)&(b<100)))
        hue=yellow_text_share(crop)
        # Lime-green enabled style (live 2026-10-24: about RGB 148,189,0).
        lime=float(np.mean((g>=170)&(r>=100)&(r<=210)&(b<=60)&(g-r>=20)))
        neutral=float(np.mean(crop.max(axis=2)-crop.min(axis=2)<20))
        gray=float(np.mean((crop.min(axis=2)>=80)&(crop.max(axis=2)<=140)))
        contrast=label_contrast(crop)
        note=(f'黄色{yellow:.2f}/色相{hue:.2f}（可领需≥.25/≥.15），绿色{lime:.2f}，'
              f'无彩色{neutral:.2f}，最亮{int(crop.max())}，字与底对比{contrast}')
        if yellow>=.25 or hue>=.15 or lime>=.25:
            return True,note
        # A grey label on the dark bar; darker captures put it below 80 but it still stands out.
        if neutral>=.90 and crop.max()<=150 and (gray>=.25 or contrast>=20):
            return False,note
        return None,note

    def email_claim_enabled(self,word):
        state,note=self.email_claim_state(word)
        if state is None:
            raise Attention('邮件领取按钮颜色无法确认（'+note+'），未判定无附件或继续点击')
        return state

    # Live layout 2026-10-18/23 (1920x1080): five tabs, the active one is
    # yellow. 成长任务 claims first because its EXP can raise the level.
    BP_TABS={'等级回馈':(1150,0,1420,100),'成长任务':(1420,0,1640,100),'城募赠礼':(1640,0,1880,100)}
    BP_CLAIM={'成长任务':(1560,960,1880,1075),'等级回馈':(1200,960,1540,1080)}

    def battle_pass_page(self):
        anchors=[self.u.targets(name,rect) for name,rect in self.BP_TABS.items()]
        anchors+=[self.u.targets('选择奖励',(180,0,420,100)),self.u.targets('兑换商店',(400,0,640,100))]
        return all(len(words)==1 and self.u.sure(words[0]) for words in anchors)

    def _color(self,rect):
        import numpy as np
        x1,y1,x2,y2=rect
        crop=self.s.image[max(0,y1):y2,max(0,x1):x2].astype(int)
        if crop.size==0:
            raise Attention('丽都城募识别区域无效，未点击')
        b,g,r=crop[...,0],crop[...,1],crop[...,2]
        # The yellow tab fill keeps its hue (.78-.80) when darkened, unlike r,g>180 (0 at 85% brightness).
        return (max(float(np.mean((r>180)&(g>180)&(b<100))),yellow_text_share(crop)),
                float(np.mean(crop.max(axis=2)-crop.min(axis=2)<20)),crop)

    def bp_active_tab(self):
        if not self.battle_pass_page():
            return None
        active=[]
        for name,rect in self.BP_TABS.items():
            x,y,w,h=self.u.targets(name,rect)[0].box
            yellow,neutral,_=self._color((x-30,y-8,x+w+30,y+h+8))
            if yellow>=.5:
                active.append(name)
            elif neutral<.8:
                return None  # Mid-transition highlight; observe again.
        return active[0] if len(active)==1 else None

    def bp_red_dot(self):
        import numpy as np
        _,_,crop=self._color((1405,10,1450,45))
        b,g,r=crop[...,0],crop[...,1],crop[...,2]
        return (float(np.mean((r>180)&(g<80)&(b<80)))>=.05 or
                hue_share(crop,[(0,8),(172,180)],150,120)>=.05)

    def bp_loaded(self,tab):
        if self.bp_active_tab()!=tab:
            return False
        if self.u.targets('全部领取|一键领取',self.BP_CLAIM[tab]):
            return True
        if tab=='等级回馈':
            # The level cards render after the tab; the left column already
            # shows REWARDS/基础方案 while the grid is still blank.
            return bool(self.u.targets(r'LEVEL|LV[.]?\d+',(560,100,1920,960)))
        groups={re.sub('任务','',w.text) for w in self.u.targets('(?:今日|本周|本期)(?:任务)?',(0,90,1920,1000))}
        return len(groups)>=2

    def bp_claim_state(self,tab):
        """True enabled, False disabled/absent, None unknown appearance."""
        buttons=self.u.targets('全部领取|一键领取',self.BP_CLAIM[tab])
        if not buttons:
            return False,None
        if len(buttons)>1:
            raise Attention('丽都城募全部领取按钮不唯一，未点击')
        x,y,w,h=buttons[0].box
        yellow,neutral,crop=self._color((x,y,x+w,y+h))
        hue=yellow_text_share(crop)
        self.bp_note=f'黄色{yellow:.2f}/色相{hue:.2f}（可领需≥.25/≥.15），无彩色{neutral:.2f}，最亮{int(crop.max())}'
        if yellow>=.25 or hue>=.15:
            return True,buttons[0]
        if neutral>=.9 and crop.max()<=150:
            return False,buttons[0]
        return None,buttons[0]

    def bp_reward(self):
        return (len(self.u.targets('获得|获得奖励|获得物品|领取成功',(500,150,1420,520)))==1 and
                len(self.u.targets('确认|确定',(760,560,1160,900)))==1)

    def bp_gift_prompt(self):
        """'城募赠礼已解锁，是否立即前往？' after a level-up; returns its 取消 button or None."""
        anchors=[self.u.targets('城募赠礼已解锁[，,]?',(600,470,1000,560)),
                 self.u.targets('是否立即前往[？?]',(940,470,1320,560)),
                 self.u.targets('取消',(700,580,960,660)),self.u.targets('确认',(1000,580,1260,660))]
        if all(len(words)==1 and self.u.sure(words[0]) for words in anchors):
            return anchors[2][0]
        return None

    def bp_open_tab(self,tab):
        if self.bp_active_tab()!=tab:
            self.u.click(tab,self.BP_TABS[tab])
        if not self.u.observe(lambda:self.bp_loaded(tab),attempts=10,stable_reads=2):
            self.u.wait(lambda:self.bp_loaded(tab),'丽都城募'+tab+'内容加载',timeout=20,stable_reads=2)
        self.s.evidence('zzz-battle-pass-'+('tasks' if tab=='成长任务' else 'levels'))

    def bp_claim(self,tab):
        self.bp_open_tab(tab)
        claimed=0
        probed=False
        for _ in range(3):
            enabled,button=self.bp_claim_state(tab)
            if enabled is False or (enabled is None and probed):
                break
            if enabled is None:
                # 全部领取 with nothing to claim does nothing: settle an unclear colour by one click.
                probed=True
                self.s.evidence('zzz-battle-pass-unknown-button')
                self.u.log('丽都城募'+tab+'全部领取按钮颜色不确定（'+self.bp_note+'），点一次并核对是否出现奖励')
                self.s.click(button)
                if not self.u.observe(self.bp_reward,attempts=8):
                    self.s.evidence('zzz-battle-pass-probe-no-reward')
                    return f'{tab}无可领取（按钮颜色不确定，点击后没有出现奖励）' if not claimed else f'{tab}已领取（{claimed}次全部领取）'
                result='reward'
            else:
                self.s.evidence('zzz-battle-pass-before-claim')
                self.s.click(button)

                def settled():
                    if self.bp_reward():
                        return 'reward'
                    state,_=self.bp_claim_state(tab)
                    return 'done' if self.bp_active_tab()==tab and state is False else None
                result=self.u.wait(settled,'丽都城募'+tab+'领取结果',timeout=20,stable_reads=2)
            claimed+=1
            if result=='reward':
                self.s.evidence('zzz-battle-pass-reward')
                self.u.click('确认|确定',(760,560,1160,900))
                back=self.u.wait(lambda:'gift' if self.bp_gift_prompt() else
                                 (not self.bp_reward() and self.bp_active_tab()==tab),
                                 '丽都城募奖励确认后返回'+tab)
                if back=='gift':
                    # Never travel to the gift page (it sells paid tiers); only decline.
                    self.u.decline_pass_gift()
                    self.u.wait(lambda:not self.bp_gift_prompt() and self.bp_active_tab()==tab,
                                '关闭城募赠礼提示返回'+tab)
            self.u.observe(lambda:self.bp_loaded(tab) and self.bp_claim_state(tab)[0] is not True,
                           attempts=6,stable_reads=2)
        else:
            raise Attention('丽都城募'+tab+'领取三次后按钮仍可用，停止重复点击')
        return (f'{tab}已领取（{claimed}次全部领取）' if claimed else f'{tab}无可领取')

    def battle_pass(self):
        if not self.battle_pass_page():
            self.menu()
            self.s.evidence('zzz-battle-pass-menu')
            choices=self.u.targets('丽都城募',(100,900,1800,1080)) or self.u.targets('丽都城募')
            ends=None if choices else pass_season.ended(self.s,'zzz')
            if ends is not None:
                # A fresh look: still the menu (both anchors) and still no entry anywhere.
                self.u.read()
                if (self.u.targets('仓库',(100,900,1800,1080)) and self.u.targets('绳网',(100,900,1800,1080))
                        and not self.u.targets('丽都城募')):
                    pass_season.skip('zzz',ends)
            if len(choices)!=1:
                raise Attention('当前游戏菜单未提供唯一丽都城募入口，未操作或报告奖励已领取')
            self.s.click(choices[0])
            self.u.wait(self.battle_pass_page,'丽都城募',stable_reads=2)
        self.s.evidence('zzz-battle-pass')
        pass_season.record(self.s,'zzz',self.u.words,(60,980,500,1050))
        results=[self.bp_claim('成长任务'),self.bp_claim('等级回馈')]
        self.u.read()
        if self.battle_pass_page() and self.bp_red_dot():
            self.s.evidence('zzz-battle-pass-red-dot-remains')
            raise Attention('；'.join(results)+'；但成长任务页签红点仍在，可能还有未领取项，未猜点其他按钮')
        message='丽都城募：'+'；'.join(results)+'；未购买等级或选择付费奖励'
        try:
            self.u.back_world()
        except Attention as exc:
            message+='；返回街区待处理：'+str(exc)
        return message
