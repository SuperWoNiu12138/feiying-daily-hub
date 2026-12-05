"""Regular drive-disc farming and bounded calibration/recovery on the shared worker."""
import re
import json

from .session import Attention, Word
from .zzz_material import MaterialPort
from .zzz_power import ATTACK_DELAY_SECONDS, BatteryState
from .zzz import ZZZ
from .zzz_power import stage_target

# Tight re-read field of the '等级Lv.60' header when the whole-screen read is weak.
LEVEL_FIELD=(1580,30,1725,72)


def load_disc_trial(store,trial_id,profile_id,config,*,mode='settlement'):
    if not isinstance(trial_id,str) or not re.fullmatch('[0-9a-f]{32}',trial_id):
        raise ValueError('驱动盘原场校准编号无效')
    source=store.run(trial_id,internal=True)
    snapshot=source['snapshot']
    if (source['profile_id']!=profile_id or source['status']!='needs_attention' or
            snapshot.get('zzz_disc_check')!='single' or snapshot.get('config')!=config):
        raise ValueError('驱动盘原场配置或状态不一致，未认领结算')
    path=store.directory/'native-runs'/trial_id/'zzz-disc-result.json'
    if not path.is_file():
        raise ValueError('缺少原驱动盘单场证据')
    proof=json.loads(path.read_text(encoding='utf-8'))
    battles=proof.get('battles',[])
    initial=proof.get('initial_available')
    if (proof.get('stage')!=config['stage'] or type(initial) is not int or initial<60 or
            len(battles)!=1 or battles[0].get('before')!=initial or battles[0].get('cost')!=60 or
            battles[0].get('state')!='settlement' or proof.get('continuation_run')):
        raise ValueError('原驱动盘单场未证明唯一成功结算或已经继续，未认领')
    if mode=='remaining':
        applied=proof.get('settlement_applied_run')
        if not isinstance(applied,str) or not re.fullmatch('[0-9a-f]{32}',applied):
            raise ValueError('原场S盘筛选尚未验证完成，不能继续剩余预算')
        result=store.run(applied,internal=True)
        if (result['status']!='succeeded' or result['profile_id']!=profile_id or
                result['snapshot'].get('zzz_disc_check')!='settlement' or
                result['snapshot'].get('zzz_trial_id')!=trial_id or result['snapshot'].get('config')!=config):
            raise ValueError('原场S盘筛选记录不一致，不能继续剩余预算')
    elif mode!='settlement':
        raise ValueError('未知驱动盘原场引用模式')
    return {**proof,'source_run':trial_id}


def load_disc_recovery(store,run_id,profile_id,config):
    if not isinstance(run_id,str) or not re.fullmatch('[0-9a-f]{32}',run_id):
        raise ValueError('驱动盘接续编号无效')
    source=store.run(run_id,internal=True)
    snapshot=source['snapshot']
    saved_config=snapshot.get('config')
    # Recovery uses the currently saved keep rules for unprocessed equipment.
    # Execution settings and discard permissions remain bound to the original
    # run, whose immutable snapshot and fixed resource proof are not rewritten.
    same_execution=(isinstance(saved_config,dict) and
                    {k:v for k,v in saved_config.items() if k!='rules'}==
                    {k:v for k,v in config.items() if k!='rules'})
    regular=(snapshot.get('zzz_disc_check') is None and snapshot.get('engine')=='native'
             and 'power' in snapshot.get('selected_tasks',snapshot.get('config',{}).get('tasks',[]))
             and not any(snapshot.get(key) for key in ('navigation_only','settlement_inspect',
                 'settlement_apply','battle_check','zzz_material_check','zzz_trial_id')))
    if (source['status']!='needs_attention' or source['profile_id']!=profile_id or
            (not regular and snapshot.get('zzz_disc_check') not in ('remaining','recover')) or not same_execution):
        raise ValueError('原驱动盘接续配置或状态不一致')
    path=store.directory/'native-runs'/run_id/'zzz-disc-result.json'
    if not path.is_file():
        raise ValueError('原驱动盘接续缺少场次证明')
    proof=json.loads(path.read_text(encoding='utf-8'))
    battles=proof.get('battles',[])
    initial=proof.get('initial_available')
    root_id=proof.get('source_trial',run_id if regular else '')
    if (not re.fullmatch('[0-9a-f]{32}',root_id) or proof.get('stage')!=config['stage'] or
            type(initial) is not int or initial<60 or proof.get('total_budget')!=initial//60 or
            not 1<=len(battles)<=proof['total_budget'] or proof.get('recovery_run') or
            any(b.get('cost')!=60 or type(b.get('before')) is not int for b in battles) or
            any(b.get('state')!='returned' for b in battles[:-1]) or
            battles[-1].get('state') not in ('filtered','returned','settlement')):
        raise ValueError('原驱动盘场次/筛选证明不足或已接续，未新建预算')
    if regular:
        if battles[0]['before']!=initial or proof.get('source_trial') or proof.get('continuation_run'):
            raise ValueError('普通驱动盘原始预算归属不一致')
        return {**proof,'source_run':run_id}
    parent_id=snapshot.get('zzz_trial_id')
    if not isinstance(parent_id,str) or not re.fullmatch('[0-9a-f]{32}',parent_id):
        raise ValueError('原驱动盘预算归属无效')
    parent_path=store.directory/'native-runs'/parent_id/'zzz-disc-result.json'
    if not parent_path.is_file():
        raise ValueError('原驱动盘父预算证据缺失')
    parent=json.loads(parent_path.read_text(encoding='utf-8'))
    ownership='continuation_run' if snapshot['zzz_disc_check']=='remaining' else 'recovery_run'
    if parent.get(ownership)!=run_id or parent.get('initial_available')!=initial:
        raise ValueError('原驱动盘预算所有者不一致，未重复接续')
    return {**proof,'source_run':run_id}



def refill_prompt(ui):
    return (len(ui.targets('恢复电量',(780,330,1140,410)))==1 and
            len(ui.targets('取出等量储备电量',(780,400,1140,450)))==1 and
            len(ui.targets('取消',(680,740,960,820)))==1)


def cancel_refill_prompt(ui):
    """Never refill: a positively identified battery prompt is only ever cancelled."""
    if not refill_prompt(ui):
        return False
    ui.s.evidence('zzz-disc-refill-cancel')
    ui.click('取消',(680,740,960,820))
    ui.wait(lambda:not refill_prompt(ui),'取消恢复电量提示')
    return True


class DiscPort(MaterialPort):
    def __init__(self,ui,config,left=None):
        self.u,self.s,self.c=ui,ui.s,config
        # Regular farming only: discs left as they are (skip_unreadable_equipment). None keeps the old stop.
        self.left=left
        self.done=""
        self.target=stage_target(config.stage)
        if config.game!='zzz' or self.target['category']!='驱动盘':
            raise Attention('保存目标不是绝区零驱动盘，未发送输入')
        self.proof={'stage':config.stage,'battles':[]}
        self.current=None
        self.hold_started=None
        self.battle_setup()

    def save(self):
        (self.s.directory/'zzz-disc-result.json').write_text(
            json.dumps(self.proof,ensure_ascii=False,indent=2),encoding='utf-8')

    def refill_prompt(self):
        return refill_prompt(self.u)

    def verified_entry(self):
        self.s.evidence('zzz-disc-entry-verified')
        return '已定位并选中'+self.target['name']+'，核对自动拆解设置；未打开队伍、未出战、未消耗电量'

    ENTRY_LABEL='驱动盘入口'
    SWEEP_BUTTON_RECT=(1100,990,1380,1065)
    BATTERY_COUNT_RECT=(990,995,1100,1060)
    BATTERY_TIGHT_RECT=(1030,1008,1095,1050)
    SWEEP_ONCE_NOTE='；S盘已按保存规则处理'

    def battery_navigate(self):
        self.navigate(open_team=False)

    def sweep_rewards(self,index,sweep):
        """The sweep's S discs are filtered in the 获得 window's DETAIL panel (user, 2026-11-05)."""
        if not self.c.filter_equipment:
            return
        from .sweep_reward import SweepRewards
        rewards=SweepRewards(self,index)
        decisions=self.settle(rewards)
        sweep.update(decisions=decisions,fingerprints=rewards.fingerprints,state='filtered')
        self.save()

    def settle(self,rewards):
        """process_settlement for this port: regular farming re-reads and may leave discs as they are."""
        from .settlement import left_items,process_settlement
        farming=self.left is not None
        decisions=process_settlement(rewards,self.c.rules,self.c.allow_partial_discard,self.u.log,
                                     self.s.stopping,self.c.discard_unconfigured_sets,game='zzz',
                                     skip_unreadable=farming and self.c.skip_unreadable_equipment,
                                     reread_seconds=self.c.equipment_reread_seconds if farming else 0)
        if farming:
            self.left.extend(left_items(decisions))
        return decisions

    def navigate(self, open_team=True):
        self.u.read()
        cancel_refill_prompt(self.u)
        if self.settings_page():
            self.check_settings()
            self.u.click('确认',(800,690,1120,780))
            self.u.wait(self.entry,'返回原驱动盘入口')
        if self.team():
            self.s.key(0x1B)
            self.u.wait(self.disc_list,'从预先打开队伍返回核对保存驱动盘目标')
        if self.disc_list():
            self.select_saved()
            self.observe_settings()
            return self.open_team() if open_team else self.verified_entry()
        if self.teleport_dialog():
            self.s.evidence('zzz-disc-preexisting-teleport-cancel')
            self.u.click('取消',(650,580,940,720))
            self.u.wait(lambda:self.u.targets('驱动盘',(470,235,700,305)),
                        '取消未认领传送，重新核对保存目标')
        self.u.back_world()
        route=ZZZ(self.u)
        route._open_guide()
        tabs=self.u.targets('训练',(600,120,1800,230))
        if len(tabs)!=1:
            raise Attention('训练页签无法唯一确认，未选择区域巡防')
        self.s.click(tabs[0])
        self.u.wait(lambda:len(self.u.targets('区域巡防',(180,250,450,950)))==1,'驱动盘区域巡防分类')
        self.u.click('区域巡防',(180,250,450,950))
        self.s.sleep(1)
        self.u.read()
        self.s.evidence('zzz-disc-category-observed')
        if len(self.u.targets('驱动盘',(470,235,700,305)))!=1:
            raise Attention('未确认区域巡防驱动盘列表，未点击前往')
        # A readable title at the viewport edge does not expose its own button.
        # Keep scrolling until the complete target row can fit below its title.
        def visible_cards():
            return [w for w in self.u.targets(re.escape(self.target['name']),(510,340,1120,920))
                    if w.box[1]+w.box[3]/2<=800]
        cards=visible_cards()
        if not cards:
            for start,end in (((1100,830),(1100,450)),((1100,450),(1100,830))):
                for _ in range(10):
                    if len(self.u.targets('驱动盘',(470,235,700,305)))!=1:
                        raise Attention('区域巡防列表锚点丢失，未继续滚动')
                    self.s.swipe(start,end,500)
                    self.u.read()
                    cards=visible_cards()
                    if cards:
                        break
                if cards:
                    break
        # UI.targets already requires an exact saved name at >= .90. This is
        # reversible navigation; cost/button and the destination are separately
        # verified before any resource-consuming action.
        if len(cards)!=1:
            raise Attention('保存驱动盘目标卡片未唯一可见，未猜点或滚动')
        cy=cards[0].box[1]+cards[0].box[3]/2
        costs=self.u.targets('60',(1400,cy-35,1540,cy+45))
        go=self.u.targets('前往',(1370,cy+45,1620,cy+120))
        if len(costs)!=1 or len(go)!=1 or min(costs[0].score,go[0].score)<.95:
            raise Attention('目标卡片的60电量及前往入口无法唯一确认')
        self.s.click(go[0])
        self.u.wait(self.teleport_dialog,'区域巡防传送确认')
        self.s.evidence('zzz-disc-teleport-observed')
        self.u.click('确认',(1000,580,1300,720))
        self.u.wait(lambda:self.u.targets('下一步|出战|挑战',(1300,900,1900,1080)),
                    '保存驱动盘目标传送后入口',timeout=45)
        self.s.evidence('zzz-disc-entry-observed')
        self.read_battery()
        self.observe_settings()
        return self.open_team() if open_team else self.verified_entry()

    def sweep_resume(self):
        """An open 获得 window left by a stopped sweep: filter its S discs (marked ones stay as they are), Esc back."""
        self.u.read()
        if not self.sweep_result():
            raise Attention('当前不是自动战斗获得窗口，未点击')
        from .settlement import process_settlement
        from .sweep_reward import SweepRewards
        rewards=SweepRewards(self,1)
        decisions=process_settlement(rewards,self.c.rules,self.c.allow_partial_discard,self.u.log,
                                     self.s.stopping,self.c.discard_unconfigured_sets,game='zzz')
        self.proof['sweep_resume']={'decisions':decisions,'fingerprints':rewards.fingerprints}
        self.save()
        self.close_to_entry('zzz-sweep-resume-close')
        return f'获得窗口{len(decisions)}张S盘已按保存规则处理并返回入口'

    SWEEP_GRID_X=(452,560,667,774,881,988)
    SWEEP_GRID_Y=(420,555,690)

    def sweep_gold(self):
        """S-rank cells of the first visible sweep section, by the gold strip under each icon. The yellow 双倍
        tag sits at an icon's lower left and can cover the strip there, so the right part must be gold too."""
        import cv2
        image=self.s.image
        found=[]
        for y in self.SWEEP_GRID_Y:
            for x in self.SWEEP_GRID_X:
                h,sat,v=cv2.split(cv2.cvtColor(image[y+31:y+41,x-35:x+35],cv2.COLOR_BGR2HSV))
                gold=(h>=14)&(h<=28)&(sat>=120)&(v>=150)
                if float(gold.mean())>.7 and float(gold[:,40:].mean())>.8:
                    found.append(Word('S驱动盘',(x-25,y-25,50,50),1))
        return found

    def sweep_detail_probe(self):
        """Calibration only, on an open sweep result: select the first S disc, capture its DETAIL, Esc back."""
        self.u.read()
        if not self.sweep_result():
            raise Attention('当前不是自动战斗获得窗口，未点击')
        gold=self.sweep_gold()
        self.s.evidence('zzz-sweep-detail-before')
        if not gold:
            raise Attention('获得窗口里没有S驱动盘，未点击')
        self.s.click(gold[0])
        self.s.sleep(1)
        self.u.read()
        self.s.evidence('zzz-sweep-detail-selected')
        self.close_to_entry('zzz-sweep-detail-close')
        return f'获得窗口有{len(gold)}张S驱动盘；已选中第1张截图后关闭，未锁定或弃置'

    def entry(self):
        return (len(self.u.targets(re.escape(self.target['name']),(810,165,1300,250)))==1 and
                len(self.u.reread_targets('等级Lv[.]60',(1550,15,1770,90),LEVEL_FIELD))==1 and
                len(self.u.targets('自动拆解',(130,990,330,1065)))==1 and
                len(self.u.targets('下一步',(1570,990,1820,1065)))==1)

    def disc_list(self):
        return (len(self.u.targets('奖励详情',(810,470,1050,540)))==1 and
                len(self.u.reread_targets('等级Lv[.]60',(1550,15,1770,90),LEVEL_FIELD))==1 and
                len(self.u.targets('自动拆解',(130,990,330,1065)))==1 and
                len(self.u.targets('下一步',(1570,990,1820,1065)))==1)

    def select_saved(self):
        self.u.wait(self.disc_list,'区域巡防Lv60入口稳定',timeout=15)
        if not self.entry():
            cards=self.u.targets(re.escape(self.target['name']),(130,710,1800,785))
            if not cards:
                for start,end in (((1660,780),(400,780)),((400,780),(1660,780))):
                    for _ in range(8):
                        if not self.disc_list():
                            raise Attention('区域巡防卡片列表丢失，未继续滚动')
                        self.s.swipe(start,end,500)
                        self.u.read()
                        cards=self.u.targets(re.escape(self.target['name']),(130,710,1800,785))
                        if cards:
                            break
                    if cards:
                        break
            if len(cards)!=1 or cards[0].score<.95:
                raise Attention('返回后保存驱动盘卡片不可唯一见，未挑战其他本')
            self.s.click(cards[0])
            self.u.wait(self.entry,'重新选中保存驱动盘目标')

    def read_battery(self):
        self.u.read()
        if not self.entry():
            raise Attention('保存驱动盘Lv60入口无法确认，未挑战')
        return self.battery_state()

    def battery_state(self):
        from .ui import inside
        words=[word for word in self.u.words if inside(word,(1400,990,1620,1065)) and
               re.fullmatch(r'\d{1,4}/60',re.sub(r'\s+','',word.text))]
        if len(words)!=1:
            raise Attention('驱动盘入口电量与60消耗无法唯一确认')
        if words[0].score<.95:
            word=words[0]
            x,y,w,h=word.box
            rects=[(x,y+1,x+w,y+h-1)]
            if x<1450 and len(re.sub(r'\s+','',word.text).split('/')[0])==2:
                rects.append((1460,1010,1548,1046))
            candidates=[]
            for rect in rects:
                readings=[candidate for candidate in self.s.ocr_region(rect)
                          if candidate.score>=.95 and re.fullmatch(r'\d{1,4}/\d{1,3}',re.sub(r'\s+','',candidate.text))]
                if len(readings)>1 or any(re.sub(r'\s+','',candidate.text)!=re.sub(r'\s+','',word.text)
                                          for candidate in readings):
                    raise Attention('驱动盘电量局部重读不唯一或冲突，未继续')
                candidates.extend(readings)
            if not candidates:
                raise Attention('驱动盘电量局部重读未达到95%，未继续')
            words=[max(candidates,key=lambda candidate:candidate.score)]
        state=BatteryState(self.c.stage,int(re.sub(r'\s+','',words[0].text).split('/')[0]),60)
        state.validate(self.target)
        return state

    def settings_page(self):
        return (len(self.u.targets('自动拆解',(580,310,850,395)))==1 and
                len(self.u.targets('结算驱动盘时自动拆解',(620,450,1000,525)))==1 and
                len(self.u.targets('确认',(800,690,1120,780)))==1)

    def check_settings(self):
        if not self.settings_page():
            raise Attention('未确认自动拆解设置页，未出战')
        on=[w for w in self.u.targets('ON',(1150,450,1270,525)) if w.score>=.95]
        if not on:
            on=[w for w in self.s.ocr_region((1178,470,1235,508))
                if re.fullmatch('ON',w.text.strip()) and w.score>=.95]
        if len(on)!=1:
            raise Attention('自动拆解设置与本次授权的ON/A及以下不一致，未出战')
        image=self.s.image
        if image is None or image.ndim!=3 or image.shape[0]<615 or image.shape[1]<1280:
            raise Attention('自动拆解设置截图范围无效，未出战')
        crop=image[580:615,980:1280]
        blue=(crop[:,:,0]>180)&(crop[:,:,2]<60)&(crop[:,:,1]>90)
        if float(blue.mean())<.7 or len(self.u.targets('A及以下',(1060,560,1210,640)))!=1:
            raise Attention('未确认游戏只自动拆解A及以下，未更改设置或出战')
        self.proof['auto_dismantle']='A及以下（保留用户原设置，平台只筛剩余S）'
        self.save()

    def observe_settings(self):
        self.read_battery()
        self.u.click('自动拆解',(130,990,330,1065))
        self.s.sleep(.8)
        self.u.read()
        self.s.evidence('zzz-disc-dismantle-settings-observed')
        self.check_settings()
        self.u.click('确认',(800,690,1120,780))
        self.u.wait(self.entry,'原自动拆解设置保持不变')

    def open_team(self):
        state=self.read_battery()
        if state.available<self.target['power']:
            raise Attention('电量不足一场，未点击下一步；不打开补充电量')
        self.proof.setdefault('initial_available',state.available)
        self.save()
        self.u.click('下一步',(1570,990,1820,1065))
        self.u.wait(self.team,'驱动盘出战队伍')
        self.verify_team()
        self.s.evidence('zzz-disc-team-observed')

    def verify_team(self):
        self.u.read()
        if self.generic:
            if not self.team():
                raise Attention('驱动盘出战队伍页无法确认，未出战')
            self.apply_preset()
            self.u.read()
            if not self.team():
                raise Attention('驱动盘出战队伍页无法确认，未出战')
            return self.battery_state().available
        if self.team() and not self.u.targets('蕾米埃尔',(200,860,400,940)):
            self.choose_remi_team()
            self.u.read()
        if not self.team() or len(self.u.targets('蕾米埃尔',(200,860,400,940)))!=1:
            raise Attention('驱动盘1号位蕾米埃尔队伍无法确认，未出战')
        return self.battery_state().available

    # Live 2026-10-24 (1920x1080 preset list): two card columns, the 1P icon of a
    # card starts at x~170 / ~985; the shared avatar templates start ~17px before it (PRESET_1P_X).
    PRESET_REMI=('zzz_preset_remielle','zzz_preset_remielle_dark','zzz_preset_remielle_dark_veil','zzz_preset_remielle_seashade')

    def remi_first_slot(self):
        """Top-most preset card whose 1P avatar is Remi (any skin), or None."""
        import cv2
        import numpy as np
        from .session import ASSETS, read_image
        image=self.s.image
        hits=[]
        for name in self.PRESET_REMI:
            template=read_image(ASSETS/'image'/(name+'.png'))
            if template is None:
                raise Attention('缺少蕾米埃尔预备编队头像模板，未更换队伍')
            result=cv2.matchTemplate(image,template,cv2.TM_CCOEFF_NORMED)
            for y,x in zip(*np.where(result>=.75)):
                if any(abs(int(x)-column)<=20 for column in self.PRESET_1P_X) and 120<=int(y)<=980:
                    hits.append((int(y),int(x),float(result[y,x])))
        if not hits:
            return None
        top=min(hit[0] for hit in hits)
        return max((hit for hit in hits if hit[0]-top<=40),key=lambda hit:hit[2])

    def choose_remi_team(self):
        """Pick a saved preset whose 1P is Remi. Presets are only selected, never edited."""
        import cv2
        import numpy as np
        self.u.click('预备编队',(340,970,620,1060))
        self.u.wait(self.preset_page,'预备编队列表',timeout=15)
        hit=None
        previous=None
        for page in range(10):
            self.u.read()
            self.s.evidence(f'zzz-disc-preset-page-{page}')
            hit=self.remi_first_slot()
            if hit:
                break
            frame=cv2.resize(self.s.image[120:980],(96,43))
            if previous is not None and float(np.mean(cv2.absdiff(frame,previous)))<2:
                break
            previous=frame
            self.s.swipe((960,820),(960,320),500)
            self.s.sleep(1)
        if not hit:
            self.s.key(0x1B)
            self.u.wait(self.team,'关闭预备编队返回队伍页',timeout=15)
            raise Attention('预备编队里没有1号位是蕾米埃尔的队伍，已终止；未更换队伍、未出战')
        y,x,score=hit
        # The card header (team name row) is the selectable area; avoid its edit/share icons.
        header=Word('预备编队卡片',(x+280 if x<500 else x+290,y-80,30,30))
        self.s.evidence('zzz-disc-preset-before-select')
        self.s.click(header)
        self.s.sleep(.8)
        self.u.read()
        self.s.evidence('zzz-disc-preset-selected')
        if not self.preset_confirm_enabled():
            raise Attention('点击预备编队卡片后预备出战未变为可用，未确认选队')
        self.u.click('预备出战',(1600,990,1880,1070))
        self.u.wait(self.team,'预备编队确认后的队伍页',timeout=20)
        self.s.evidence('zzz-disc-preset-applied')

    def single(self):
        self.fight_one()
        raise Attention('驱动盘单场已到结算，停止等待结算盘读取/标记校准；未进入下一场')

    def fight_one(self):
        self.navigate()
        self.fight_prepared()

    def fight_prepared(self):
        if not self.c.zzz_hold_attack_confirmed:
            raise Attention('未保存自动战斗按键许可，未出战')
        available=self.verify_team()
        if available<60:
            raise Attention('当前电量不足60，不补充电量')
        self.proof.setdefault('initial_available',available)
        self.current={'before':available,'cost':60,'state':'starting','attacks':0,'restarts':0}
        self.proof['battles'].append(self.current)
        self.save()
        self.s.evidence('zzz-disc-before-start')
        self.u.click('出战',(1600,970,1880,1060))
        self.fight_started()

    def fight_started(self):
        self.wait_battle_ready()
        self.s.sleep(ATTACK_DELAY_SECONDS)
        self.assert_battle()
        try:
            self.press_attack()
            self.wait_settlement()
        finally:
            self.s.release_left()
        self.assert_settlement()
        self.s.evidence('zzz-disc-settlement-observed')

    def fight_again(self):
        """Start the next battle straight from the verified, filtered settlement ("再来一次")."""
        allowed=('filtered',) if self.c.filter_equipment else ('settlement','filtered')
        if self.current is None or self.current['state'] not in allowed:
            raise Attention('S盘筛选尚未完成，未点击再来一次')
        if not self.c.zzz_hold_attack_confirmed:
            raise Attention('未保存自动战斗按键许可，未再来一次')
        self.u.wait(self.settlement,'筛选后成功结算稳定',timeout=8)
        state=[w for w in self.u.targets(r'\d{1,4}/60',(1080,990,1210,1060)) if w.score>=.95]
        if len(state)!=1:
            raise Attention('结算页电量无法唯一确认，未点击再来一次')
        available=int(re.sub(r'\s+','',state[0].text).split('/')[0])
        before=self.current['before']
        if not before-60<=available<=before-59:
            raise Attention('驱动盘结算后60电量消耗不一致，不继续挑战')
        if available<60:
            raise Attention('当前电量不足60，不补充电量')
        self.current.update(after=available,state='returned')
        self.save()
        self.s.evidence('zzz-disc-again-from-settlement')
        self.current={'before':available,'cost':60,'state':'starting','attacks':0,'restarts':0}
        self.proof['battles'].append(self.current)
        self.save()
        self.u.click('再来一次',(1200,990,1530,1065))
        self.fight_started()

    def run(self):
        prefix=''
        if self.c.zzz_craft_batteries or self.c.zzz_battery_sweep:
            self.navigate(open_team=False)
            crafted,swept=self.battery_phase()
            prefix=f'合成以太电池 {crafted} 个，扫荡 {swept} 次；'
            if self.read_battery().available<60:
                self.done=prefix.removesuffix('；')
                return prefix+'剩余电量不足一场，结束'
            self.open_team()
        else:
            self.navigate()
        initial=self.verify_team()
        budget=initial//60
        self.proof.update(initial_available=initial,total_budget=budget)
        self.save()
        for index in range(budget):
            self.s.check(input_action=True)
            if index:
                self.fight_again()
            else:
                self.fight_prepared()
            if self.c.filter_equipment:
                self.filter_settlement()
            if index+1==budget:
                self.return_to_challenge()
            self.u.log(f'已完成并核对驱动盘 {index+1}/{budget} 场；不补电量')
        self.done=prefix+f'已确认完成 {budget} 场驱动盘'
        return self.done+f'；原始{initial}电量预算已结束，未补充或追加自然恢复预算'

    def assert_settlement(self):
        self.u.wait(self.settlement,'驱动盘成功结算稳定',timeout=8)
        if self.current is not None:
            self.current['state']='settlement'
            self.save()

    def settlement(self):
        # Stylized heading OCR varies even on the same unchanged settlement.
        # Bind it to three independent high-confidence controls/objectives.
        title=self.u.text('挑战结果',(700,130,1250,300))
        # A decorative heading can lose characters despite a high OCR score.
        # The elapsed-time panel and two separate completed objectives form an
        # alternative identity, alongside the required controls below.
        if title is None:
            result_panel=[self.u.targets(pattern,rect) for pattern,rect in (
                ('总计用时[：:]',(70,600,230,665)),
                ('通关时长不超过4分钟',(100,725,430,775)),
                ('通关时长不超过2分钟',(100,775,430,830)))]
            title=all(len(words)==1 and words[0].score>=.95 for words in result_panel) or None
        anchors=[self.u.targets(pattern,rect) for pattern,rect in (
            ('完成',(1560,990,1850,1065)),('再来一次',(1200,990,1530,1065)),
            ('完成区域巡防',(100,650,400,730)))]
        return (title is not None and all(len(words)==1 and words[0].score>=.95 for words in anchors))

    def gold_rewards(self):
        image=self.s.image
        if image is None or image.shape[:2]!=(1080,1920):
            raise Attention('结算截图尺寸变化，未定位驱动盘')
        import cv2
        rewards=[]
        for y in (499,659):
            for x in (1384,1508,1633,1758):
                # The S-rank strip is pure gold (H 21, S/V 255); A/B strips are purple/blue. Judge by hue so an
                # in-game colour filter or lower saturation does not hide it (RGB thresholds failed at -30%).
                h,sat,v=cv2.split(cv2.cvtColor(image[y+35:y+45,x-35:x+35],cv2.COLOR_BGR2HSV))
                if float(((h>=14)&(h<=28)&(sat>=120)&(v>=150)).mean())>.7:
                    rewards.append(Word('S驱动盘',(x-25,y-20,50,40),1))
        return rewards

    def inspect_settlement(self,trial):
        if trial is None:
            raise Attention('未引用原驱动盘单场证据，不操作当前结算')
        self.proof={**self.proof,'source_trial':trial['source_run'],
                    'initial_available':trial['initial_available']}
        self.u.read()
        from .disc_reward import DiscRewards
        rewards=DiscRewards(self)
        rewards.to_top()
        if not self.settlement():
            raise Attention('未确认原驱动盘成功结算，不打开其他页面')
        state=self.u.targets(r'\d{1,4}/60',(1080,990,1210,1060))
        if len(state)!=1:
            raise Attention('原场结算电量无法确认')
        available=int(re.sub(r'\s+','',state[0].text).split('/')[0])
        if not trial['initial_available']-60<=available<=trial['initial_available']-59:
            raise Attention('原场结算60消耗不一致，不接续或新开挑战')
        from .settlement import process_settlement
        decisions=process_settlement(rewards,self.c.rules,self.c.allow_partial_discard,self.u.log,
                                     self.s.stopping,self.c.discard_unconfigured_sets,game='zzz')
        self.proof['decisions']=decisions
        self.proof['fingerprints']=rewards.fingerprints
        self.save()
        path=self.s.directory.parent/trial['source_run']/'zzz-disc-result.json'
        original=json.loads(path.read_text(encoding='utf-8'))
        if original!={k:v for k,v in trial.items() if k!='source_run'}:
            raise Attention('原场结算证明被其他任务修改，未确认后续预算')
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps({**original,'settlement_applied_run':self.s.directory.name,
                                        'settlement_fingerprints':rewards.fingerprints},
                                       ensure_ascii=False,indent=2),encoding='utf-8')
        temporary.replace(path)
        return '原驱动盘单场结算全部S盘已按保存规则处理并复核，未开下一场'

    def filter_settlement(self,expected=None):
        from .disc_reward import DiscRewards
        rewards=DiscRewards(self,expected=expected)
        rewards.to_top()
        decisions=self.settle(rewards)
        if expected is not None and rewards.fingerprints!=expected:
            raise Attention('原结算S盘指纹与完成记录不同，未继续下一场')
        self.current['decisions']=decisions
        self.current['fingerprints']=rewards.fingerprints
        self.current['state']='filtered'
        self.save()

    def return_to_challenge(self):
        allowed=('filtered',) if self.c.filter_equipment else ('settlement','filtered')
        if self.current is None or self.current['state'] not in allowed:
            raise Attention('S盘筛选尚未完成，未点击完成或继续')
        self.u.wait(self.settlement,'筛选后成功结算稳定',timeout=8)
        self.u.click('完成',(1560,990,1850,1065))
        self.u.wait(self.disc_list,'返回区域巡防Lv60入口',timeout=60)
        self.select_saved()
        self.reconcile_returned()

    def reconcile_returned(self):
        after=self.read_battery()
        upper=max(240,self.current['before']-59) if self.current.get('source_original') else self.current['before']-59
        lower=self.current['before']-60
        if 'resume_settlement_available' in self.current:
            observed=self.current['resume_settlement_available']
            if type(observed) is not int or not lower<=observed<=max(240,lower+1):
                raise Attention('接续结算电量记录无效，不继续挑战')
            if self.proof.get('source_resume'):
                initial=self.proof.get('initial_available')
                budget=self.proof.get('total_budget')
                completed=len(self.proof.get('battles',[]))
                if (type(initial) is not int or type(budget) is not int or budget!=initial//60 or
                        not 1<=completed<=budget or initial-completed*60<0 or
                        any(b.get('cost')!=60 for b in self.proof['battles'])):
                    raise Attention('接续原预算不一致，不继续挑战')
                # Settlement UI can keep the end-of-battle balance frozen while
                # recovery proceeds minutes later. Surplus balance is observed,
                # not converted into extra rounds: finish_budget uses only the
                # original budget minus the already-recorded battle count.
                upper=9999
                self.current['resume_balance_change']=after.available-observed
            else:
                lower,upper=observed,observed+1
        if not lower<=after.available<=upper:
            raise Attention('驱动盘返回后60电量消耗不一致，不继续挑战')
        if self.current.get('source_original'):
            self.proof['recovered_during_calibration']=after.available-(self.current['before']-60)
        self.current.update(after=after.available,state='returned')
        self.save()
        self.capture('zzz-disc-returned')

    def remaining(self,trial):
        if trial is None or not self.c.filter_equipment or not self.c.zzz_hold_attack_confirmed:
            raise Attention('缺少原场预算或筛选/攻击许可，未继续')
        path=self.s.directory.parent/trial['source_run']/'zzz-disc-result.json'
        original=json.loads(path.read_text(encoding='utf-8'))
        if original!={k:v for k,v in trial.items() if k!='source_run'} or original.get('continuation_run'):
            raise Attention('原始驱动盘预算已被领取或改变，不重建预算')
        self.proof.update(source_trial=trial['source_run'],initial_available=trial['initial_available'],
                          total_budget=trial['initial_available']//60,prior_completed=1)
        self.current={**trial['battles'][0],'source_original':True}
        self.proof['battles'].append(self.current)
        self.filter_settlement(expected=trial.get('settlement_fingerprints'))
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps({**original,'continuation_run':self.s.directory.name},
                                       ensure_ascii=False,indent=2),encoding='utf-8')
        temporary.replace(path)
        self.return_to_challenge()
        return self.finish_budget()

    def finish_budget(self):
        completed=len(self.proof['battles'])
        baseline=self.read_battery().available
        budget=self.proof['total_budget']-completed
        for index in range(budget):
            before=self.read_battery()
            expected=baseline-60*index
            if not expected<=before.available<=expected+2:
                raise Attention('剩余电量不符合原始预算，不新建或扩大预算')
            self.fight_one()
            self.filter_settlement()
            self.return_to_challenge()
        return f'原始{self.proof["initial_available"]}电量预算共{self.proof["total_budget"]}场已成功结算、筛选复核并返回；未补充或追加自然恢复预算'

    def recover(self,trial):
        if trial is None:
            raise Attention('缺少原场接续证据')
        path=self.s.directory.parent/trial['source_run']/'zzz-disc-result.json'
        original=json.loads(path.read_text(encoding='utf-8'))
        if original!={k:v for k,v in trial.items() if k!='source_run'} or original.get('recovery_run'):
            raise Attention('原场已接续或证据变化，不重试预算')
        temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps({**original,'recovery_run':self.s.directory.name},
                                       ensure_ascii=False,indent=2),encoding='utf-8')
        temporary.replace(path)
        self.proof={**original,'source_resume':trial['source_run'],
                    'source_trial':original.get('source_trial',trial['source_run'])}
        self.proof.pop('recovery_run',None)
        self.current=self.proof['battles'][-1]
        if len(self.proof['battles'])==1 and 'source_trial' in original:
            self.current['source_original']=True
        self.save()
        self.u.read()
        if self.disc_list():
            if self.current['state'] not in ('filtered','returned'):
                raise Attention('原场未筛选完却已离开结算，不继续')
            self.select_saved()
            self.reconcile_returned()
        else:
            self.filter_settlement(expected=self.current.get('fingerprints'))
            # The original battle may have ended long before this recovery.
            # Compare the return against a fresh settlement balance, while the
            # original before/cost/count and remaining budget stay immutable.
            self.u.wait(self.settlement,'接续筛选后的结算电量')
            balances=[w for w in self.u.targets(r'\d{1,4}/60',(1080,990,1210,1060)) if w.score>=.95]
            if len(balances)!=1:
                raise Attention('接续结算电量无法唯一确认，不继续挑战')
            observed=int(re.sub(r'\s+','',balances[0].text).split('/')[0])
            if not self.current['before']-60<=observed<=max(240,self.current['before']-59):
                raise Attention('接续结算电量与原场范围不一致，不继续挑战')
            self.current['resume_settlement_available']=observed
            self.save()
            self.return_to_challenge()
        return self.finish_budget()

    def teleport_dialog(self):
        return (len(self.u.targets('是否立即传送[？?]',(800,480,1120,565)))==1 and
                len(self.u.targets('确认',(1000,580,1300,720)))==1 and
                len(self.u.targets('取消',(650,580,940,720)))==1)
