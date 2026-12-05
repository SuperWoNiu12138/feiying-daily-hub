"""Regular simulation-room battles using saved targets and a fixed battery budget."""
import json
import re
import time

from .session import Attention, Word
from .zzz import ZZZ, material_battery, selected_preset
from .zzz_power import ATTACK_DELAY_SECONDS, BatteryState, stage_target, MATERIAL_CATEGORIES
from .zzz_combat import GenericCombat
from .zzz_battery import BatterySweep

# Entering a battle loads for ~12s; the pause-icon check below ends the wait as soon as it is shown.
BATTLE_ENTER_TIMEOUT_SECONDS = 90
HOLD_SECONDS = 6
MAX_ATTACK_HOLDS = 60
RESULT_PAGE_GRACE_SECONDS = 8
BATTLE_TIMEOUT_SECONDS = 300
# The generic loop clears slower than a tuned 蕾米埃尔 hold.
GENERIC_BATTLE_TIMEOUT_SECONDS = 480


class MaterialPort(BatterySweep):
    ENTRY_LABEL='材料页'
    # Live frames 2026-10: the count's OCR box takes in the battery icon (.83-.97); the digits alone read 1.0.
    SWEEP_BUTTON_RECT=(1200,990,1450,1065)
    BATTERY_COUNT_RECT=(1095,995,1210,1060)
    BATTERY_TIGHT_RECT=(1142,1008,1205,1050)

    def __init__(self, ui, config):
        self.u, self.s, self.c = ui, ui.s, config
        self.target = stage_target(config.stage)
        if self.target['category'] not in MATERIAL_CATEGORIES:
            raise Attention('材料战斗端口不接收驱动盘、周常或高难目标')
        self.proof = {'stage':config.stage,'battles':[]}
        self.current = None
        self.hold_started = None
        self.battle_setup()

    def battle_setup(self):
        self.generic = self.c.zzz_battle_mode == 'generic'
        self.combat = None
        self.preset_applied = False

    def save(self):
        (self.s.directory/'zzz-material-result.json').write_text(
            json.dumps(self.proof, ensure_ascii=False, indent=2), encoding='utf-8')

    def capture(self,name):
        self.s.evidence(f'{name}-{len(self.proof["battles"]):02d}')

    def team(self):
        return (len(self.u.targets('战斗设置',(100,970,330,1060)))==1 and
                len(self.u.targets('预备编队',(340,970,620,1060)))==1 and
                len(self.u.targets('出战',(1600,970,1880,1060)))==1)

    def next_button(self):
        rect=(1680,1005,1790,1050)
        words=self.u.targets('下一步',rect)
        if not words:
            words=[w for w in self.s.ocr_region(rect)
                   if w.score>=.95 and re.fullmatch('下一步',re.sub(r'\s+','',w.text))]
        if len(words)!=1:
            raise Attention('材料页下一步按钮无法唯一确认，未进入队伍')
        return words[0]

    def food_popup(self):
        return (len(self.u.targets('获得',(850,370,1080,460)))==1 and
                len(self.u.targets('食物',(850,590,1080,660)))==1 and
                len(self.u.targets('确认',(1050,690,1220,770)))==1 and
                len(self.u.targets('前往',(750,690,920,770)))==1)

    def returned(self):
        if self.food_popup():
            self.capture('zzz-material-food-popup')
            self.u.click('确认',(1050,690,1220,770))
            return False
        return bool(self.u.targets('随机敌人',(300,970,650,1060)))

    def reconcile_trial(self, proof):
        self.u.read()
        if self.settlement():
            self.u.click('完成',(1560,990,1850,1065))
        self.u.wait(self.returned,'核对原单场校准的返回画面',timeout=30)
        after=self.read_battery()
        before=proof['battles'][0]['before']
        if not before-60 <= after.available <= before-59:
            raise Attention('原校准后电量不符合单场60消耗，未追加或重建预算')
        self.proof['source_trial']=proof['source_run']
        self.proof['prior_initial_available']=proof['initial_available']
        self.proof['prior_completed']=1
        self.proof['reconciled_available']=after.available
        self.save()
        self.capture('zzz-trial-reconciled')

    def navigate(self):
        self.u.read()
        if self.team():
            self.capture('zzz-team-before-back')
            self.s.key(0x1B)
            self.u.wait(self.returned,
                        '返回材料预设，不开始挑战')
        ZZZ(self.u).navigate_power(self.c.stage)
        self.proof['initial_available'] = self.read_battery().available
        self.save()

    def entry(self):
        """The saved target's one-round material page."""
        return bool(self.u.targets('随机敌人',(300,970,650,1060)) and
                    self.u.targets('共计[「]?1[」]?轮敌袭',(650,100,1250,220)) and
                    selected_preset(self.s.image,self.u.words)==self.target['name'])

    def battery_navigate(self):
        self.navigate()

    def read_battery(self):
        self.u.read()
        if not self.entry():
            raise Attention('保存目标的单轮材料页无法确认，未继续挑战')
        available,cost=material_battery(self.u.words)
        state=BatteryState(self.c.stage,available,cost)
        state.validate(self.target)
        return state

    def start(self):
        state=self.read_battery()
        if state.available < state.cost:
            raise Attention('当前电量不足60，未开始挑战或补充电量')
        self.capture('zzz-material-before-team')
        self.s.click(self.next_button())
        self.u.wait(self.team,'保存材料目标的出战队伍')
        if self.generic:
            self.apply_preset()
        elif len(self.u.targets('蕾米埃尔',(200,860,400,940)))!=1:
            raise Attention('未确认1号位蕾米埃尔，未点击出战')
        available,cost=material_battery(self.u.words)
        if cost!=60 or not state.available <= available <= state.available+1:
            raise Attention('队伍页电量与已核对的材料页不一致，未出战')
        self.current={'before':available,'cost':cost,'state':'starting','attacks':0,'restarts':0}
        self.proof['battles'].append(self.current)
        self.save()
        self.capture('zzz-verified-team')
        self.u.click('出战',(1600,970,1880,1060))

    def in_battle(self):
        """Battle screen check by the pause icon alone: real battle frames score .85-1.0, every other
        screen <=.58, so one anchor separates them reliably (stacking more anchors made it brittle)."""
        return bool(self.s.template('zzz_battle_pause',(60,40,140,115),threshold=.75))

    def wait_battle_ready(self):
        """Poll until the battle screen is really shown (loading takes ~12s), then the caller waits 1s and holds."""
        stable=0
        until=time.monotonic()+BATTLE_ENTER_TIMEOUT_SECONDS
        while time.monotonic()<until:
            self.u.read()
            stable=stable+1 if self.in_battle() else 0
            if stable>=2:
                self.capture('zzz-battle-ready')
                self.current['state']='hud_ready'
                self.save()
                return
            self.s.sleep(.5)
        self.capture('zzz-battle-enter-timeout')
        raise Attention('入场后未确认进入战斗画面，未按住左键')

    def assert_battle(self):
        self.u.read()
        if not self.in_battle():
            raise Attention('等待1秒后战斗画面消失，未按住左键')
        self.capture('zzz-battle-before-attack')

    # Live 2026-10-24 (1920x1080 preset list): two card columns, three rows per page; each card's
    # member counter ("3/3") sits at x~776 / ~1592 on the team-name row.
    PRESET_1P_X=(153,968)

    def preset_page(self):
        return (len(self.u.targets('预备出战',(1600,990,1880,1070)))==1 and
                not self.u.targets('战斗设置',(100,970,330,1060)))

    def preset_confirm_enabled(self):
        import numpy as np
        region=self.s.image[1010:1050,1680:1790]
        return float(np.mean(region.min(axis=2)>=235))>=.02

    def preset_cards(self):
        """Member counters of the preset cards on screen, in game order (row by row, left then right)."""
        counters=[w for w in self.u.targets(r'[0-3]/3',(700,100,1750,980)) if w.score>=.8]
        cards=[w for w in counters if abs(w.box[0]-776)<=40 or abs(w.box[0]-1592)<=40]
        rows=sorted({round(w.box[1]/60) for w in cards})
        return sorted(cards,key=lambda w:(rows.index(round(w.box[1]/60)),w.box[0]))

    def apply_preset(self):
        """Generic mode: select the saved preset card number once per run; 0 keeps the current team.

        Presets are only selected, never edited; an unclear page stops before 出战."""
        number=self.c.zzz_preset_team
        if not number or self.preset_applied:
            return
        self.u.click('预备编队',(340,970,620,1060))
        self.u.wait(self.preset_page,'预备编队列表',timeout=15)
        self.u.read()
        self.s.evidence('zzz-preset-page')
        cards=self.preset_cards()
        rows={round(w.box[1]/60) for w in cards}
        if len(cards)<number or len(rows)>3:
            self.s.key(0x1B)
            self.u.wait(self.team,'关闭预备编队返回队伍页',timeout=15)
            raise Attention(f'预备编队第一页没有确认到第 {number} 支队伍，已终止；未更换队伍、未出战')
        x,y,w,h=cards[number-1].box
        # The card header (team name row) is the selectable area; left of the counter, clear of the name's icons.
        header=Word('预备编队卡片',(x-355,y+h//2-15,30,30))
        self.s.click(header)
        self.s.sleep(.8)
        self.u.read()
        self.s.evidence('zzz-preset-selected')
        if not self.preset_confirm_enabled():
            raise Attention('点击预备编队卡片后预备出战未变为可用，未确认选队')
        self.u.click('预备出战',(1600,990,1880,1070))
        self.u.wait(self.team,'预备编队确认后的队伍页',timeout=20)
        self.s.evidence('zzz-preset-applied')
        self.preset_applied=True
        self.u.log(f'已选用预备编队第 {number} 支队伍（只选择，未编辑编队）')

    def press_attack(self):
        if self.generic:
            # No held button: the generic loop sends separate taps from wait_settlement.
            self.combat=GenericCombat(self.s)
            self.current['attacks']+=1
            self.current['state']='attacking'
            self.save()
            return
        if self.current['attacks']>=MAX_ATTACK_HOLDS:
            raise Attention('当前一场长按次数已达上限，未追加攻击')
        self.s.press_left(1454,967)
        self.hold_started=time.monotonic()
        self.current['attacks']+=1
        self.current['state']='attacking'
        self.save()

    def repeat_attack(self):
        # Mid-battle re-press: effects/cutscenes may hide the HUD, so no screen check here.
        self.press_attack()

    def settlement(self):
        return (len(self.u.targets('完成',(1560,990,1850,1065)))==1 and
                len(self.u.targets('再来一次',(1200,990,1530,1065)))==1)

    def battle_failed(self, result_since):
        """(failed, result_since): a failure prompt, or a result page that stays without success buttons."""
        # The success page shows its title before its buttons; only a result page
        # that stays without them is a failed battle.
        if self.u.targets('挑战结果',(700,130,1250,300)):
            result_since=result_since or time.monotonic()
        else:
            result_since=None
        failed=bool(self.u.targets('撤退|挑战失败|战斗失败|重试') or
                    (result_since is not None and time.monotonic()-result_since>=RESULT_PAGE_GRACE_SECONDS))
        return failed, result_since

    def wait_generic_settlement(self):
        """Generic loop: bursts of attack/E/Q taps between screen reads until the success page."""
        if self.combat is None:
            self.combat=GenericCombat(self.s)
        until=time.monotonic()+GENERIC_BATTLE_TIMEOUT_SECONDS
        result_since=None
        while time.monotonic()<until:
            self.u.read()
            if self.settlement():
                self.current['inputs']=self.combat.summary()
                self.capture('zzz-material-settlement')
                return
            failed,result_since=self.battle_failed(result_since)
            if failed:
                self.capture('zzz-battle-failed')
                raise Attention('战斗未取得成功结算（出现失败/无再来一次的结果页），已停止按键，不自动重开')
            if result_since is None:
                self.combat.burst()
            else:
                self.s.sleep(.3)
        raise Attention('单场战斗超时；已停止按键，不自动重开')

    def wait_settlement(self):
        """Hold the attack, re-pressing every few seconds, until the success page; fixed flow, no HUD checks."""
        if self.generic:
            return self.wait_generic_settlement()
        until=time.monotonic()+BATTLE_TIMEOUT_SECONDS
        result_since=None
        while time.monotonic()<until:
            self.u.read()
            if self.settlement():
                self.s.release_left()
                self.capture('zzz-material-settlement')
                return
            failed,result_since=self.battle_failed(result_since)
            if failed:
                self.s.release_left()
                self.capture('zzz-battle-failed')
                raise Attention('战斗未取得成功结算（出现失败/无再来一次的结果页），已松开左键，不自动重开')
            if self.hold_started is not None and time.monotonic()-self.hold_started>=HOLD_SECONDS:
                self.s.release_left()
                self.s.sleep(ATTACK_DELAY_SECONDS)
                self.u.read()
                if self.settlement():
                    self.capture('zzz-material-settlement')
                    return
                self.repeat_attack()
                self.u.log('原场尚未结算，松键间隔1秒后再次长按；未切人或新开挑战')
            self.s.sleep(.3)
        raise Attention('单场战斗超时；已停止，不自动重开')

    def recover(self,proof):
        self.current={'attacks':1,'restarts':0,**proof['battles'][-1]}
        self.proof.update({'battles':[self.current],'source_trial':proof['source_run'],
                           'prior_initial_available':proof['prior_initial_available'],
                           'prior_completed':proof['prior_completed']+len(proof['battles'])-1})
        self.save()
        self.u.read()
        if not self.settlement():
            try:
                # The battle is already running: no HUD recognition, keep attacking until the result page.
                self.s.sleep(ATTACK_DELAY_SECONDS)
                self.repeat_attack()
                self.wait_settlement()
            finally:
                self.s.release_left()
        self.assert_settlement()
        self.return_to_challenge()
        after=self.read_battery()
        if not self.current['before']-60 <= after.available <= self.current['before']-59:
            raise Attention('接续战斗后的60电量消耗无法确认，不新开挑战')
        return '已接续并确认原场成功结算、松键与60电量消耗；未新开挑战或补充电量'

    def assert_settlement(self):
        self.u.read()
        if not self.settlement():
            raise Attention('材料成功结算按钮不唯一，未继续挑战')
        self.current['state']='settlement'
        self.save()

    def return_to_challenge(self):
        self.assert_settlement()
        self.u.click('完成',(1560,990,1850,1065))
        self.u.wait(self.returned,
                    '返回保存材料目标配置页',timeout=90)
        after=self.read_battery()
        self.current['after']=after.available
        self.current['state']='returned'
        self.capture('zzz-material-after')
        self.save()
