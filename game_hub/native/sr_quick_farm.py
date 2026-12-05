"""StarRail 快速刷取 from a material stage's challenge page (user, 2026-11-13; own switch sr_quick_farm, off by default).

Each run costs the stage's 开拓力 plus one 券 and has no battle. 确认 is the only spending click; the count is set with
the dialog's own minus/plus and read back after every click. Completion needs 'n/n' and the top bar's 券 exactly n
lower, then the challenge page again with the power down by cost×n.

Geometry (1920 frame) comes from four user screenshots rescaled from 2000 px wide (×0.96), not session captures:
dialog at count 1 and 7, result window running (3/7) and done (7/7); the challenge-page word from the friend's
2026-11-12 凝滞虚影 frame (996,966). The tests/fixtures/starrail-quick-farm-*.json words are that OCR."""
import json
import re
import time

from .session import Attention
from .stages import compact, confirmed_challenge, stage_target

CATEGORIES={'拟造花萼（金）','拟造花萼（赤）','凝滞虚影'}
RECORD='sr-quick-farm.json'
BUTTON_RECT=(900,930,1180,1010)        # challenge page '快速刷取' (996,966,102,32)
TITLE_RECT=(800,290,1120,350)          # dialog title (892,303,134,36)
QUESTION_RECT=(500,435,1420,500)       # '是否快速刷取…?' (684,454,540,26)
COUNT_RECT=(820,535,1100,590)          # '刷取次数 N' (902,547,114,28)
MAXIMUM_RECT=(1220,560,1300,610)       # slider maximum '24' (1252,573,48,30)
COST_RECT=(780,665,1000,725)           # cost bar '消耗' (858,678,50,30); the numbers follow it, centred
CANCEL_RECT=(650,725,900,795)          # 取消 (738,744,58,32)
CONFIRM_RECT=(1040,725,1300,795)       # 确认 (1154,744,60,32)
TICKET_RECT=(1150,30,1480,90)          # top bar 券 'a/b' (1278,49,122,28)/(1292,49,...), left of the power
RESULT_TITLE_RECT=(800,230,1120,290)   # result window title (892,246)/(894,250)
RESULT_LABEL_RECT=(800,300,990,360)    # '刷取次数' (860,319)
RESULT_COUNT_RECT=(980,300,1100,360)   # 'k/n' (1010,319,50,30)
RESULT_COUNT_TIGHT=(1006,317,1090,353)  # only_rec on the screenshots: '7/7' .962 (whole screen .972), '3/7' .998
STOP_RECT=(850,780,1100,850)           # 停止 (948,798)
CLOSE_RECT=(640,780,880,850)           # 关闭 (740,798)
AGAIN_RECT=(1040,780,1320,850)         # 再来一次 (1134,798)
# No timing evidence: 30 s plus 15 s per run, polled about once a second.
RESULT_BASE_SECONDS=30
RESULT_PER_RUN_SECONDS=15
REGEN_ALLOWANCE=2
# After a count click (which already waits .65 s): fresh frames .4 s apart until the count is surely read, and
# how many clicks per selection may be repeated because every frame still showed the old count.
CLICK_READS=4
CLICK_RETRIES=2


def dark_split(image, box):
    """Split a dark-on-light 'label N' word at its widest ink gap into (label rect, digits rect), or None."""
    import numpy as np
    if image is None or image.shape[:2]!=(1080,1920):
        return None
    x,y,w,h=box
    crop=image[y:y+h,x:x+w]
    if crop.size==0:
        return None
    # Live screenshots: label glyphs 110-140, count digits 17-60, background 230.
    cols=np.where((crop.max(axis=2)<170).sum(axis=0)>0)[0]
    if len(cols)<2:
        return None
    gaps=np.diff(cols)
    split=int(np.argmax(gaps))
    if gaps[split]<8:
        return None
    label_end,digit_start=int(cols[split]),int(cols[split+1])
    return ((x-4,y-4,x+label_end+4,y+h+4),(x+digit_start-5,y-4,x+int(cols[-1])+6,y+h+4))


def cost_number_rects(image, label):
    """The two digit groups right of the cost bar's '消耗' (power, then 券); the icons between them have no
    dark unsaturated ink. Whole-screen OCR joins them across the 券 icon ('10'+'1' read '101')."""
    import cv2
    import numpy as np
    if image is None or image.shape[:2]!=(1080,1920):
        return None
    x,y,w,h=label.box
    x1,y1,x2,y2=x+w+2,max(0,y-4),min(1920,x+w+420),min(1080,y+h+4)
    crop=image[y1:y2,x1:x2].astype(int)
    lo,hi=crop.min(axis=2),crop.max(axis=2)
    ink=((hi<90)&(hi-lo<40)).astype(np.uint8)
    _,_,stats,_=cv2.connectedComponentsWithStats(ink)
    glyphs=sorted((int(a),int(b),int(c),int(d)) for a,b,c,d,area in stats[1:] if 12<=d<=22 and 2<=c<=16 and area>=15)
    groups=[]
    for glyph in glyphs:
        if groups and glyph[0]-(groups[-1][-1][0]+groups[-1][-1][2])<=8:
            groups[-1].append(glyph)
        else:
            groups.append([glyph])
    if len(groups)!=2 or any(len(group)>4 for group in groups):
        return None
    return [(x1+g[0][0],y1+min(t[1] for t in g),x1+g[-1][0]+g[-1][2],y1+max(t[1]+t[3] for t in g)) for g in groups]


def record_path(session):
    directory=getattr(session,'directory',None)
    return directory/(getattr(session,'evidence_prefix','')+RECORD) if directory is not None else None


def load_record(session):
    path=record_path(session)
    if path is None or not path.exists():
        return {'sweeps':[]}
    return json.loads(path.read_text(encoding='utf-8'))


class QuickFarm:
    def __init__(self, port, session, config, log):
        self.p,self.s,self.c,self.log=port,session,config,log
        self.u=getattr(port,'u',None)
        self.target=stage_target(config.stage)
        self.record=load_record(session)

    def save(self):
        path=record_path(self.s)
        if path is not None:
            path.write_text(json.dumps(self.record,ensure_ascii=False,indent=2),encoding='utf-8')

    def applies(self):
        return bool(self.c.sr_quick_farm and self.target['category'] in CATEGORIES)

    def recorded(self):
        """Runs of this stage this item already quick-farmed with completion evidence in this run."""
        return sum(s['count'] for s in self.record['sweeps'] if s['stage']==self.c.stage and s['state']=='done')

    def unverified(self):
        return any(s['state']=='confirming' for s in self.record['sweeps'])

    # Reads on the current words.
    def one(self, pattern, rect):
        found=self.u.targets(pattern,rect)
        return found[0] if len(found)==1 else None

    def button(self):
        word=self.u.text('快速刷取',BUTTON_RECT)
        return word if self.u.sure(word) else None

    def dialog(self):
        return bool(self.frame() and self.one(r'刷取次数\d{0,2}',COUNT_RECT))

    def frame(self):
        """The dialog's fixed anchors without the count: enough for 取消, which spends nothing."""
        return bool(self.u.sure(self.u.text('快速刷取',TITLE_RECT)) and
                    self.one(r'是否快速刷取.+',QUESTION_RECT) and
                    self.u.sure(self.u.text('取消',CANCEL_RECT)) and
                    self.u.sure(self.u.text('确认',CONFIRM_RECT)))

    def stage_named(self):
        """The question names the saved stage; the difficulty suffix is ignored."""
        question=self.one(r'是否快速刷取.+',QUESTION_RECT)
        return bool(question and compact(self.target['name']) in compact(question.text))

    def count(self):
        """'刷取次数 N': N at .95, or label and digits re-read apart at .95 with the same N, or the whole field
        re-read in wider crops (`UI.confirmed`) at .95 with the same N and no other N."""
        word=self.one(r'刷取次数\d{1,2}',COUNT_RECT)
        if word is None:
            return None
        value=re.sub(r'\D','',word.text)
        if word.score>=.95:
            return int(value)
        if not hasattr(self.s,'ocr_region'):
            return None
        rects=dark_split(getattr(self.s,'image',None),word.box)
        if rects:
            label,digits=[[r for r in self.s.ocr_region(rect) if r.score>=.95] for rect in rects]
            if (len(label)==len(digits)==1 and compact(label[0].text)=='刷取次数' and
                    digits[0].text.strip()==value):
                return int(value)
        if self.u.confirmed(word,r'刷取次数\d{1,2}',value=lambda text:re.sub(r'\D','',text)):
            return int(value)
        return None

    def maximum(self):
        found=[w for w in self.u.targets(r'\d{1,2}',MAXIMUM_RECT) if w.score>=.95]
        return int(found[0].text) if len(found)==1 else None

    def tickets(self):
        found=[w for w in self.u.targets(r'\d{1,4}/\d{3,4}',TICKET_RECT) if w.score>=.95]
        return int(found[0].text.split('/')[0]) if len(found)==1 else None

    def cost_numbers(self):
        """(power, 券) in the cost bar, each a unique reading at .95: separate whole-screen words, or both digit
        groups re-read alone with two paddings that agree."""
        label=self.u.text('消耗',COST_RECT)
        if not label or label.score<.9:
            return None
        x,y,w,h=label.box
        beside=sorted((v for v in self.u.words if v.score>=.95 and re.fullmatch(r'\d{1,4}',v.text.strip()) and
                       v.box[0]>=x+w and v.box[0]<x+w+420 and abs((v.box[1]+v.box[3]/2)-(y+h/2))<=12),
                      key=lambda v:v.box[0])
        if len(beside)==2:
            return int(beside[0].text),int(beside[1].text)
        rects=cost_number_rects(getattr(self.s,'image',None),label) if hasattr(self.s,'ocr_region') else None
        if not rects:
            return None
        values=[]
        for x1,y1,x2,y2 in rects:
            reads=[[r for r in self.s.ocr_region((x1-pad,y1-pad,x2+pad,y2+pad))
                    if r.score>=.95 and re.fullmatch(r'\d{1,4}',r.text.strip())] for pad in (4,8)]
            if not all(len(batch)==1 for batch in reads) or reads[0][0].text.strip()!=reads[1][0].text.strip():
                return None
            values.append(int(reads[0][0].text.strip()))
        return tuple(values)

    def progress(self):
        """(k, n) of an open result window, else None."""
        if not (self.u.sure(self.u.text('快速刷取',RESULT_TITLE_RECT)) and self.one('刷取次数',RESULT_LABEL_RECT)):
            return None
        found=[w for w in self.u.reread_targets(r'\d{1,2}/\d{1,2}',RESULT_COUNT_RECT,RESULT_COUNT_TIGHT) if w.score>=.95]
        if len(found)!=1:
            return None
        done,total=found[0].text.split('/')
        return int(done),int(total)

    # Inputs.
    def cancel(self):
        """取消 on a confirmed dialog, then the challenge page again."""
        self.u.read()
        if not self.frame():
            raise Attention('快速刷取弹窗未确认，未点击取消；已停止')
        self.s.click(self.u.text('取消',CANCEL_RECT))
        self.u.wait(lambda:confirmed_challenge(self.u,self.target),'取消快速刷取后返回挑战页')

    def abort(self, reason):
        self.s.evidence('quick-farm-attention')
        self.cancel()
        raise Attention(reason+'；已取消快速刷取，未确认')

    def off(self, reason):
        """Nothing spent and the challenge page is back: no further 快速刷取 in this run."""
        self.record['off']=reason
        self.save()
        self.log(reason+'；本次任务不再快速刷取，按战斗执行')
        return 0

    def shown_count(self):
        return self.count() if self.dialog() else None

    def read_after(self, current, step):
        """The count after one minus/plus click, from up to CLICK_READS fresh frames (no input in between):
        current+step as soon as one frame shows it surely; current when the last frame still surely shows the
        old count (the click was not taken); None when no frame gave a sure count. Any other sure value stops.

        Friend 2026-11-16 (v1.0.91, 2560x1440): 21 clicks read back 1→22, then the one frame after a click read
        '刷取次数 22' at .877 (cost bar on the same frame '220'+'22' at .9999) and the item stopped there."""
        value=None
        for attempt in range(CLICK_READS):
            if attempt:
                self.s.sleep(.4)
            self.u.read()
            value=self.shown_count()
            if value==current+step:
                return value
            if value is not None and value!=current:
                self.abort(f'快速刷取次数点击后从 {current} 变成 {value}，不是变化一次')
        return value

    def select(self, wanted):
        current=self.count()
        retries=0
        for _ in range(40):
            if current is None:
                self.abort('快速刷取次数无法读取')
            if current==wanted:
                return
            step=1 if current<wanted else -1
            if not self.dialog():
                raise Attention('快速刷取弹窗未确认，未调整次数；已停止')
            self.u.area_click('quick_farm','次数加' if step>0 else '次数减',anchored=True)
            after=self.read_after(current,step)
            if after is None:
                self.abort('快速刷取次数点击后无法读取')
            if after==current:
                # Every frame still surely shows the old count: the click was not taken. Click again, each
                # click still read back on its own; a late change shows as a jump of two and stops.
                retries+=1
                self.s.evidence(f'quick-farm-unchanged-{retries}')
                if retries>CLICK_RETRIES:
                    self.abort('快速刷取次数点击后没有变化一次')
                self.log(f'快速刷取次数点击后仍是 {current}，再点一次')
                continue
            current=after
        self.abort('快速刷取次数调整未能收敛')

    def planned(self, count, cost):
        return bool(self.dialog() and self.stage_named() and self.count()==count and
                    self.cost_numbers()==(cost*count,count))

    def run(self, state, budget):
        """Quick-farm up to `budget` runs from the confirmed challenge page `state`; returns the runs done."""
        if not self.applies() or budget<=0:
            return 0
        if self.record.get('off'):
            return 0
        if self.unverified():
            if self.c.rounds:
                raise Attention('本次任务有一次快速刷取已确认但未核对结果，未再次刷取或挑战')
            self.log('本次任务有一次快速刷取已确认但未核对结果；不再快速刷取，按战斗执行')
            return 0
        button=self.button()
        if not button:
            self.log('挑战页没有确认快速刷取按钮，按战斗执行')
            return 0
        self.s.click(button)
        if not self.u.observe(self.dialog,attempts=6):
            if confirmed_challenge(self.u,self.target):
                return self.off('快速刷取弹窗未打开')
            raise Attention('点击快速刷取后画面无法确认，未继续操作')
        self.s.evidence('quick-farm-dialog')
        if not self.stage_named():
            self.abort('快速刷取弹窗中的副本不是保存的副本，或无法读取')
        before=self.tickets()
        if before is None:
            self.abort('无法读取券数量')
        if before==0:
            self.cancel()
            return self.off('没有券')
        count=min(budget,before,state.maximum)
        shown=self.maximum()
        if shown is not None:
            count=min(count,shown)
        self.select(count)
        cost=state.cost
        # Fresh frames, no input in between: every reading must agree on one frame before 确认.
        if not self.u.observe(lambda:self.planned(count,cost),attempts=CLICK_READS):
            self.abort('快速刷取次数或消耗与计划不一致')
        self.s.evidence('quick-farm-confirm')
        sweep={'stage':self.c.stage,'count':count,'cost':cost,'tickets_before':before,
               'power_before':state.available,'state':'confirming'}
        self.record['sweeps'].append(sweep)
        self.save()
        self.s.click(self.u.text('确认',CONFIRM_RECT))
        self.wait_result(count)
        after=self.tickets()
        if after!=before-count:
            raise Attention('快速刷取后券数量不是减少 '+str(count)+'，未关闭结果窗口')
        self.s.evidence('quick-farm-done')
        sweep.update(state='done',tickets_after=after)
        self.save()
        self.s.click(self.u.text('关闭',CLOSE_RECT))
        self.u.wait(lambda:confirmed_challenge(self.u,self.target),'关闭快速刷取结果后返回挑战页')
        power=self.p.read().available
        sweep['power_after']=power
        self.save()
        spent=state.available-power
        if not cost*count-REGEN_ALLOWANCE<=spent<=cost*count:
            raise Attention(f'快速刷取后开拓力减少 {spent}，不是 {cost*count}；已停止')
        self.log(f'已快速刷取 {count} 次，券 {before} → {after}，开拓力 {state.available} → {power}')
        return count

    def wait_result(self, count):
        """Until 'count/count' with 关闭 and no 停止. Never clicks 停止 or 再来一次; anything else stops."""
        ticks=RESULT_BASE_SECONDS+RESULT_PER_RUN_SECONDS*count
        until=time.monotonic()+ticks
        for tick in range(ticks):
            self.s.check()
            self.u.read()
            if self.p.refill_prompt() or self.u.targets('.*(?:开拓力不足|券不足|数量不足|背包已满|已达上限).*'):
                raise Attention('快速刷取中出现提示，未点击；已停止')
            shown=self.progress()
            stop=self.u.text('停止',STOP_RECT)
            close=self.u.text('关闭',CLOSE_RECT)
            if shown and shown[1]!=count:
                raise Attention('快速刷取结果的总次数与确认的不一致，未点击')
            if shown and close and not stop:
                if shown[0]==count:
                    return
                raise Attention(f'快速刷取只完成 {shown[0]}/{count} 就结束了，未点击')
            if tick in (2,10):
                self.s.evidence(f'quick-farm-wait-{tick}')
            if time.monotonic()>=until:
                break
            self.s.sleep(1)
        raise Attention('快速刷取未在时限内完成，未点击停止或关闭')


def summary(quick, fought):
    return f'（快速刷取 {quick} 次，战斗 {fought} 次）'
