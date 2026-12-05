"""Windows batch controls. Every count change is read back before challenge."""
import re

from .power import PowerState
from .session import Attention, Word
from .stages import confirmed_challenge, stage_target, visible_stage
from .ui import UI


def quick_refill_state(image):
    """Known 1920px toggle: gold track/right thumb on, gray/left thumb off."""
    import numpy as np
    if image is None or image.shape[:2] != (1080,1920):
        raise Attention('快捷补充开拓力开关尺寸未知，未开始挑战')
    crop=image[805:831,1816:1876]
    b,g,r=[crop[:,:,i].astype(int) for i in range(3)]
    gold=float(np.mean((r>150)&(r-b>35)&(g>b+20)))
    left=float(np.mean(crop[:,:20].min(axis=2)>155))
    right=float(np.mean(crop[:,40:].min(axis=2)>155))
    if gold>.20 and right>.35 and left<.30:
        return True
    if gold<.05 and left>.35 and right<.30:
        return False
    raise Attention('快捷补充开拓力开关状态无法确认，未开始挑战')


def cost_digit_rect(image, region=(1378,966,1425,1001)):
    """Find digit ink inside the known footer, excluding × and its divider."""
    import cv2
    import numpy as np
    if image is None or image.shape[:2]!=(1080,1920):
        raise Attention('预计消耗数字区域尺寸未知，未挑战')
    x1,y1,x2,y2=region
    region_image=image[y1:y2,x1:x2]
    crop=cv2.cvtColor(region_image,cv2.COLOR_BGR2GRAY)
    # Red digits (insufficient stamina) are only just darker than 120 in gray; once a lower-resolution
    # frame is rescaled their thin strokes lighten and break apart, so count saturated red as ink too.
    b,g,r=[region_image[:,:,i].astype(int) for i in range(3)]
    ink=(crop<120)|(r-np.maximum(g,b)>60)
    _,_,stats,_=cv2.connectedComponentsWithStats(ink.astype(np.uint8)*255)
    digits=sorted([(int(x),int(y),int(w),int(h)) for x,y,w,h,area in stats[1:]
                   if 3<=w<=15 and 15<=h<=25],key=lambda r:r[0])
    if not 2<=len(digits)<=3 or max(x[1] for x in digits)-min(x[1] for x in digits)>2:
        raise Attention('预计消耗数字轮廓不完整，未挑战')
    if any(not 0<=right[0]-left[0]-left[2]<=8 for left,right in zip(digits,digits[1:])):
        raise Attention('预计消耗数字间距异常，未挑战')
    return (x1+digits[0][0]-3,y1,x1+digits[-1][0]+digits[-1][2]+3,y2)


def count_label_rects(image, box):
    """Split '挑战次数 N' at its widest ink gap into the fixed label and the count digits."""
    import numpy as np
    if image is None or image.shape[:2]!=(1080,1920):
        return None
    x,y,w,h=box
    crop=image[y:y+h,x:x+w]
    cols=np.where((crop.min(axis=2)>120).sum(axis=0)>0)[0]
    if len(cols)<2:
        return None
    gaps=np.diff(cols)
    split=int(np.argmax(gaps))
    if gaps[split]<8:
        return None
    label_end,digit_start=int(cols[split]),int(cols[split+1])
    return ((x-4,y-4,x+label_end+4,y+h+4),(x+digit_start-5,y-4,x+int(cols[-1])+6,y+h+4))


def confirmed_count(session, word):
    """Re-read a low-scored '挑战次数 N' as label and digits; both must equal the original."""
    match=re.fullmatch(r'挑战次数\s*(\d{1,2})',word.text.strip())
    rects=count_label_rects(session.image,word.box) if match and hasattr(session,'ocr_region') else None
    if not rects:
        return None
    label,digits=[[r for r in session.ocr_region(rect) if r.score>=.95] for rect in rects]
    if (len(label)==len(digits)==1 and re.sub(r'\s+','',label[0].text)=='挑战次数' and
            digits[0].text.strip()==match[1]):
        return int(match[1])
    return None


def count_after_label(session, label):
    """Count digits right of a reliable '挑战次数' label whose own digit box was cut short.

    Crops ALL bright ink in the bounded slot after the label and needs two padded reads that agree."""
    import numpy as np
    image=getattr(session,'image',None)
    if image is None or image.shape[:2]!=(1080,1920) or not hasattr(session,'ocr_region'):
        return None
    x,y,w,h=label.box
    # Same text row as the label only: the orange start button below has a white centre.
    x1,y1,x2,y2=x+w+2,max(0,y-4),min(1920,x+w+70),min(1080,y+h+4)
    crop=image[y1:y2,x1:x2]
    yy,xx=np.where(crop.min(axis=2)>150)
    if not len(xx) or xx.min()==0 or xx.max()>=crop.shape[1]-1 or yy.min()==0 or yy.max()>=crop.shape[0]-1:
        return None
    bounds=(x1+int(xx.min()),y1+int(yy.min()),x1+int(xx.max())+1,y1+int(yy.max())+1)
    reads=[[r for r in session.ocr_region((bounds[0]-pad,bounds[1]-pad,bounds[2]+pad,bounds[3]+pad))
            if r.score>=.95 and re.fullmatch(r'\d{1,2}',r.text.strip())] for pad in (3,8)]
    if all(len(batch)==1 for batch in reads) and reads[0][0].text.strip()==reads[1][0].text.strip():
        return int(reads[0][0].text.strip())
    return None


# Batch count row (1920px): plus right of the slider, minus left of it; the minus sits further right on 饰品提取.
COUNT_CONTROL_RECTS=((1780,840,1910,945),(1180,840,1560,945))


def count_control(image, direction):
    """Box of the enabled count '+' or '-' button (direction '+'/'-'), None when there is none.

    Shape, not template: white pill 55-85x28-46 (idle 66x30; the hover ring after a click makes it 70x34)
    holding one centred dark glyph. Disabled (dark pill) and sliding-in (dim) buttons have no white fill.
    Replay 2026-11-13 (scripts/ocr_regression/count_controls.py, 3238 frames, as captured and via 1600/1366 wide):
    pill 63-70x28-34, plus glyph 15-17 square at 23-25% ink, minus glyph 16-17x2-4, centred within 0.5 px;
    fading-in pills peak at 194-199 (< 200); no detection off the challenge page."""
    import cv2
    import numpy as np
    if direction not in ('+','-'):
        raise ValueError(direction)
    if image is None or image.shape[:2]!=(1080,1920):
        return None
    found=[]
    for x1,y1,x2,y2 in COUNT_CONTROL_RECTS:
        crop=image[y1:y2,x1:x2].astype(int)
        lo,hi=crop.min(axis=2),crop.max(axis=2)
        white=((lo>200)&(hi-lo<30)).astype(np.uint8)
        # Closing bridges the 1-2 px gap between the hover ring and the fill.
        white=cv2.morphologyEx(white,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        n,labels,stats,_=cv2.connectedComponentsWithStats(white)
        for i in range(1,n):
            x,y,w,h=(int(v) for v in stats[i][:4])
            if not (55<=w<=85 and 28<=h<=46) or x==0 or y==0 or x+w>=crop.shape[1] or y+h>=crop.shape[0]:
                continue
            # Glyph = dark pixels well inside the pill outline (holes of the filled component).
            body=np.zeros(white.shape,np.uint8)
            contours,_=cv2.findContours((labels==i).astype(np.uint8),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(body,contours,-1,1,-1)
            body=cv2.erode(body,np.ones((7,7),np.uint8))
            ink=(hi<110)&(body>0)
            ys,xs=np.where(ink)
            if len(xs)<20:
                continue
            gw,gh=int(xs.max()-xs.min()+1),int(ys.max()-ys.min()+1)
            if abs((xs.min()+xs.max())/2-(x+(w-1)/2))>4 or abs((ys.min()+ys.max())/2-(y+(h-1)/2))>4:
                continue
            glyph=ink[ys.min():ys.max()+1,xs.min():xs.max()+1]
            if direction=='-':
                match=12<=gw<=24 and gh<=6
            else:
                match=(12<=gw<=24 and 12<=gh<=24 and abs(gw-gh)<=4 and glyph.sum()<.6*gw*gh and
                       glyph.sum(axis=1).max()>=gw-3 and glyph.sum(axis=0).max()>=gh-3)
            if match:
                found.append((x1+x,y1+y,w,h))
    if len(found)>1:
        raise Attention('挑战次数的'+('加号' if direction=='+' else '减号')+'不唯一，未调整次数或挑战')
    return found[0] if found else None


class WindowsBatchPort:
    def __init__(self, session, config, log=lambda _:None):
        self.s, self.c, self.log = session, config, log
        self.u = UI(session, 'starrail', log)
        self.target = stage_target(config.stage)

    def refill_prompt(self):
        # The challenge page also has a "快捷补充开拓力" setting. It is
        # not a refill modal. Require an exact central dialog title instead.
        return bool(self.u.targets('开拓力补充|补充开拓力|开拓力不足|补充体力', (450,180,1500,800)))

    def disable_quick_refill(self):
        self.u.read()
        if (self.refill_prompt() or not visible_stage(self.u.words,self.target) or
                not self.u.text('挑战|开始挑战',(1300,900,1920,1080)) or
                not self.u.text('快捷补充开拓力',(1500,750,1830,850))):
            raise Attention('未确认保存副本的快捷补充设置，未开始挑战')
        if quick_refill_state(self.s.image):
            self.s.evidence('quick-refill-before')
            self.s.click(Word('关闭快捷补充开拓力',(1816,803,60,32)))
            self.u.read()
            if not visible_stage(self.u.words,self.target) or quick_refill_state(self.s.image) is not False:
                raise Attention('快捷补充开拓力关闭后未确认，未开始挑战')
            self.s.evidence('quick-refill-disabled')
            self.log('已关闭并复核快捷补充开拓力；不自动使用药品、储备或货币')

    def read(self):
        self.u.read()
        refill=self.refill_prompt()
        if refill:
            return PowerState(self.c.stage,0,self.target.get('power',0),0,0,False,True,False)
        if not confirmed_challenge(self.u,self.target):
            raise Attention('不是保存副本的批量挑战页面，未开始挑战')
        available=[]
        for w in self.u.words:
            if w.score<.9 or not (w.box[0]>=1300 and w.box[1]<150):
                continue
            match=re.search(r'(?<!\d)(\d{1,3})\s*/\s*300(?!\d)',w.text)
            if match:
                available.append(int(match[1]))
        if len(available)!=1:
            raise Attention('无法唯一读取当前开拓力，未开始挑战')
        counts=[]
        for w in self.u.words:
            if w.score>=.8 and 1270<=w.box[0]<=1800 and 800<=w.box[1]<=930:
                match=re.fullmatch(r'挑战次数\s*(\d{1,2})', w.text.strip())
                if match and w.score>=.95:
                    counts.append(int(match[1]))
                elif match and (count:=confirmed_count(self.s,w)) is not None:
                    counts.append(count)
                elif w.score>=.95 and re.fullmatch(r'挑战次数',w.text.strip()) and (
                        count:=count_after_label(self.s,w)) is not None:
                    counts.append(count)
        if not counts:
            counts=[int(m[1]) for w in self.u.words if w.score>=.95 and
                    1450<=w.box[0]<1750 and 800<=w.box[1]<=930 and
                    (m:=re.fullmatch(r'[x×]?\s*(\d{1,2})',w.text.strip()))]
        if len(counts)!=1:
            raise Attention('无法唯一读取批量挑战次数，未开始挑战')
        category=self.target['category']
        if category=='饰品提取' and self.u.targets('.*(?:沉浸器|燃料|星琼|储备).*',(1100,930,1650,1040)):
            raise Attention('饰品提取消耗区出现非自然开拓力资源，未开始挑战；不使用沉浸器或补充资源')
        maxima={'拟造花萼（金）':24,'拟造花萼（赤）':24,'凝滞虚影':8,'侵蚀隧洞':6,'饰品提取':6}
        if category not in maxima:
            raise Attention('此类关卡尚未验证批量次数上限，未开始挑战')
        cost=self.target.get('power')
        if not cost or not 1<=counts[0]<=maxima[category]:
            raise Attention('单次消耗或当前次数不合理，未开始挑战')
        # Reject an unrelated number read as the count by checking displayed
        # total cost against the selected mission's independent catalog cost.
        totals=[]
        cost_words=self.u.words
        for w in cost_words:
            if w.score>=.95 and 1150<=w.box[0]<(1590 if category=='饰品提取' else 1510) and 940<=w.box[1]<=1025:
                m=re.fullmatch(r'[x×]?\s*(\d{1,4})',w.text.strip())
                if m:
                    totals.append(int(m[1]))
        if not totals and hasattr(self.s,'ocr_region'):
            # Full-screen OCR often joins the multiplication sign to these
            # digits with low confidence. Read only the digit field, keeping
            # the same strict confidence threshold and catalog cross-check.
            if category in {'凝滞虚影','拟造花萼（金）','拟造花萼（赤）'}:
                region=(1260,966,1315,1001)
            elif category=='饰品提取':
                region=(1490,966,1540,1001)
            else:
                region=(1378,966,1425,1001)
            cost_words=self.s.ocr_region(cost_digit_rect(self.s.image,region))
            totals=[int(w.text.strip()) for w in cost_words if w.score>=.95 and
                    re.fullmatch(r'\d{1,4}',w.text.strip())]
        if totals != [cost*counts[0]]:
            raise Attention('画面预计开拓力消耗与批量次数不一致，未开始挑战')
        return PowerState(self.c.stage,available[0],cost,counts[0],maxima[category])

    def count_button(self, plus):
        """The count's enabled plus/minus: shape first, then exactly the templates used up to v1.0.88."""
        box=count_control(getattr(self.s,'image',None),'+' if plus else '-')
        if box:
            return Word('次数加' if plus else '次数减',box)
        if self.target['category']=='侵蚀隧洞' and plus:
            matches=[]
            for name in ('sr_batch_plus_v46','sr_batch_plus_v46_idle'):
                for found in self.s.template(name,(1790,850,1900,930),threshold=.95):
                    if not any(abs(found.box[0]-m.box[0])<=3 and abs(found.box[1]-m.box[1])<=3 for m in matches):
                        matches.append(found)
            return matches[0] if len(matches)==1 else None
        kind='饰品提取' if self.target['category']=='饰品提取' else '其他'
        return self.u.locate('challenge_mission',('次数加-' if plus else '次数减-')+kind)

    def select_count(self, count):
        for _ in range(30):
            state=self.read()
            if state.selected==count:
                return
            button=self.count_button(state.selected<count)
            # The page may still be sliding in: at most 3 fresh reads, each re-verifying page, count and cost.
            for _ in range(3):
                if button:
                    break
                self.s.sleep(.4)
                state=self.read()
                if state.selected==count:
                    return
                button=self.count_button(state.selected<count)
            if not button:
                raise Attention('挑战次数的'+('加号' if state.selected<count else '减号')+'未唯一确认，未调整次数或挑战')
            self.s.click(button)
        raise Attention('调整批量次数未能收敛，未开始挑战')

    def probe_count_controls(self):
        """Non-consuming calibration: select an affordable count, then restore."""
        from dataclasses import asdict
        from .power import affordable
        original=self.read()
        limit=affordable(original,self.c.stage)
        target=limit if limit!=original.selected else max(1,limit-1)
        if limit<2 or target==original.selected:
            raise Attention('当前可承担次数不足以验证加减控件，未挑战')
        self.s.evidence('batch-controls-before')
        self.select_count(target)
        changed=self.read()
        if changed.selected!=target or affordable(changed,self.c.stage)<target:
            raise Attention('次数控件试调后状态不一致，未挑战')
        self.s.evidence('batch-controls-changed')
        self.select_count(original.selected)
        restored=self.read()
        if restored.selected!=original.selected:
            raise Attention('次数控件未还原，未挑战')
        self.s.evidence('batch-controls-restored')
        return {'before':asdict(original),'changed':asdict(changed),'restored':asdict(restored)}

    def try_start(self):
        self.disable_quick_refill()
        self.read()  # Recheck stage/power/total immediately before clicking.
        self.u.click('挑战|开始挑战',(1300,900,1920,1080))
        team_attempts=0
        for tick in range(900):
            self.u.read()
            if self.refill_prompt():
                return 'refill'
            if self.u.targets('.*(?:阵亡|复活|次数已耗尽|无法获得挑战奖励).*'):
                raise Attention('队伍有阵亡或挑战次数用完，未确认提示')
            # Team selection is allowed only with the user's saved confirmation;
            # no team changes, support selection or consumables are performed.
            begin=self.u.text('开始挑战',(1300,900,1920,1080))
            if begin and self.u.team():
                if not self.c.auto_battle_confirmed:
                    raise Attention('尚未保存队伍与自动战斗确认')
                if team_attempts>=3:
                    raise Attention('队伍页开始确认仍未生效，停止重试；未更改队伍或开启下一场')
                # The footer can become visible during its entrance animation
                # before it accepts input. Wait and re-read the independently
                # anchored team page. A bounded retry is only legal while that
                # same page is still positively present, never in loading/HUD.
                self.s.sleep(1)
                self.u.read()
                if not self.u.team():
                    continue
                self.s.evidence('team-confirm-'+str(team_attempts))
                self.s.click(self.u.text('开始挑战',(1300,900,1920,1080)))
                team_attempts+=1
                self.s.sleep(2)
                continue
            if self.battle_visible():
                from .battle import AutoBattle
                self.log(AutoBattle(self.s,self.log).ensure())
                return 'started'
            if self.u.text('挑战成功|挑战完成',(600,150,1300,330)) and self.u.text('再来一次|再次挑战'):
                return 'started'  # Fresh settlement is also positive start evidence.
            if team_attempts and tick in (3,8,16):
                self.s.evidence('battle-wait-'+str(tick))
            self.s.sleep(.5)
        raise Attention('点击挑战后没有确认战斗已开始，停止后续操作')

    def battle_visible(self):
        from .battle import auto_state
        # The battle HUD's action labels are independent of the challenge page.
        return (auto_state(self.s.image) is not None or
                bool(self.u.targets('自动战斗|战技|普攻|终结技|目标选择',(900,500,1920,1080))))

    def cancel_refill(self):
        self.u.read()
        if not self.refill_prompt():
            raise Attention('未确认开拓力补充弹窗，未点击')
        self.u.click('取消',(350,550,1000,850))
        self.u.wait(lambda:not self.refill_prompt() and visible_stage(self.u.words,self.target), '取消补充开拓力')

    def return_to_challenge(self):
        self._exit_settlement()
        if visible_stage(self.u.words,self.target) and self.u.text('挑战|开始挑战',(1300,900,1920,1080)):
            return
        from .starrail import StarRail
        StarRail(self.u).navigate_stage(self.c.stage)

    def _exit_settlement(self):
        self.u.read()
        if not self.u.text('挑战成功|挑战完成') or not self.u.text('退出关卡'):
            raise Attention('没有确认当前批次结算，未退出或继续挑战')
        self.u.click('退出关卡',(350,800,1050,1080))
        self.u.wait(lambda:self.u.world() or
                    (visible_stage(self.u.words,self.target) and self.u.text('挑战|开始挑战',(1300,900,1920,1080))),
                    '退出本批关卡', timeout=60)

    def exit_to_world(self):
        self._exit_settlement()
        if self.u.world():
            return
        self.close_challenge()

    def close_challenge(self):
        # Current game versions reopen the challenge page on exit. Only
        # Escape after verifying this exact saved stage, never in battle.
        # The page animates in and swallows an early Escape, so wait for it to
        # be stable and re-press only while the same page is still shown.
        on_stage=lambda:bool(visible_stage(self.u.words,self.target) and
                             self.u.text('挑战|开始挑战',(1300,900,1920,1080)))
        self.u.observe(on_stage,attempts=6,stable_reads=2)
        # A page entered from the guide closes back to its 生存索引 (no battle in between, e.g. after 快速刷取;
        # friend's v1.0.89 run 2026-11-13); back_world then leaves that known guide menu.
        guide=lambda:len(self.u.targets('星际和平指南',(0,0,400,120)))==1
        for attempt in range(3):
            self.s.key(0x1B)
            try:
                self.u.wait(lambda:self.u.world() or guide(),'关闭已确认的副本挑战页',timeout=20 if attempt==2 else 8)
                if not self.u.world():
                    self.u.back_world()
                return
            except Attention:
                self.u.read()
                if attempt==2 or not on_stage():
                    raise
                self.u.log('副本挑战页仍在，再次关闭（只读确认后）')
