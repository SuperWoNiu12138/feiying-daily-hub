"""Read and operate only the current StarRail reward settlement, never inventory."""
from __future__ import annotations

import json

from .session import ASSETS, Attention, Unreadable, Word, read_image
from .ui import UI


def _on_dark_panel(image, bar):
    """The rarity underline sits on the dark panel gap under its card; the card art's own bottom edge, a few
    pixels higher, has the bright card above it. Rescaled lower-resolution frames thicken that edge into an
    underline-sized bar, so geometry alone cannot tell them apart."""
    import numpy as np
    x,y,w,h=bar
    above=image[max(0,y-5):y-1,x+10:x+w-10]
    below=image[y+h+1:y+h+6,x+10:x+w-10]
    return (above.size>0 and below.size>0 and
            float(np.median(above.max(axis=2)))<90 and float(np.median(below.max(axis=2)))<90)


def reward_cards(image):
    """Find the rarity underlines, validating the 1920px reward grid geometry."""
    import cv2
    import numpy as np
    if image.shape[:2] != (1080,1920):
        raise Attention('结算画面尺寸不匹配，未点击掉落')
    scroll=image[385:650,1380:1390]
    neutral=scroll.max(axis=2).astype(int)-scroll.min(axis=2)<20
    _,_,thumbs,_=cv2.connectedComponentsWithStats(((scroll.min(axis=2)>150)&neutral).astype(np.uint8)*255)
    thumbs=[(int(y),int(h)) for x,y,w,h,area in thumbs[1:] if 2<=w<=7 and h>=15]
    if len(thumbs)>1 or (thumbs and thumbs[0][0]+385>400):
        raise Attention('结算列表已滚动或滚动位置不明，未把可见中段当作本批首件')
    hsv=cv2.cvtColor(image,cv2.COLOR_BGR2HSV)
    mask=((hsv[:,:,1]>60)&(hsv[:,:,2]>40)&(hsv[:,:,2]<245)).astype(np.uint8)*255
    mask[:390]=0;mask[890:]=0;mask[:,:500]=0;mask[:,1420:]=0
    mask=cv2.morphologyEx(mask,cv2.MORPH_OPEN,np.ones((1,65),np.uint8))
    _,_,stats,_=cv2.connectedComponentsWithStats(mask)
    # Some multi-batch reward cards render a thicker colored underline; keep the
    # fixed grid geometry and accept only a small vertical range around it.
    bars=[(int(x),int(y),int(w),int(h)) for x,y,w,h,area in stats[1:] if 100<=w<=110 and 2<=h<=14]
    # The scrollable multi-batch panel shifts the first row upward by several
    # pixels. Derive its origin from the first-column underline, while keeping
    # the independently known column/row spacing and contiguous-prefix checks.
    origins=[b for b in bars if abs(b[0]-547)<=3 and 480<=b[1]<=525 and _on_dark_panel(image,b)]
    if len(origins)!=1:
        raise Attention('结算首行掉落位置未唯一确认，未点击掉落')
    origin_y=origins[0][1]
    cards=[]
    for row in range(4):
        for col in range(7):
            x,y=547+col*120,origin_y+row*120
            matches=[b for b in bars if abs(b[0]-x)<=3 and abs(b[1]-y)<=3]
            if len(matches)>1:
                raise Attention('结算卡片边框存在重复定位')
            if matches:
                cards.append(Word(f'{row}:{col}',(x,y-103,106,106),.99))
    if not cards:
        raise Attention('结算没有识别到本次掉落卡片')
    # Reward cards fill rows from the left. Holes indicate a layout change or an
    # occluded card, which cannot be called a complete enumeration.
    expected=[f'{i//7}:{i%7}' for i in range(len(cards))]
    if [c.text for c in cards]!=expected:
        raise Attention('结算掉落定位不连续，未确认全部掉落')
    return cards


def first_reward_card(image):
    """The first card's cell: its top is 396 or 403 by panel layout, and this centre is inside both. No pixel check
    of the card itself (the panel's highlight breaks up the rarity underline): the settlement text anchors come
    before this click and the detail's OCR title after it; the carousel proves batch completeness."""
    import cv2
    import numpy as np
    if image.shape[:2] != (1080,1920):
        raise Attention('结算画面尺寸不匹配，未点击掉落')
    scroll=image[385:650,1380:1390]
    neutral=scroll.max(axis=2).astype(int)-scroll.min(axis=2)<20
    _,_,thumbs,_=cv2.connectedComponentsWithStats(((scroll.min(axis=2)>150)&neutral).astype(np.uint8)*255)
    thumbs=[(int(y),int(h)) for x,y,w,h,area in thumbs[1:] if 2<=w<=7 and h>=15]
    if len(thumbs)>1 or (thumbs and thumbs[0][0]+385>400):
        raise Attention('结算列表已滚动或滚动位置不明，未把可见中段当作本批首件')
    return Word('0:0',(547,396,106,106),.99)


class RewardScreen:
    def __init__(self, session):
        self.s=session
        self.u=UI(session,'starrail',lambda _:None)
        self.cards=[]
        self.current=None
        self.visited=set()
        self.cursor = None
        self.entries = []

    def detail_title(self):
        from .relic_reader import pieces
        words=[w for w in self.u.words if 780<=w.box[0]<=1485 and 315<=w.box[1]<=380 and w.score>=.95]
        matches=[w.text.strip() for w in words if w.text.strip() in pieces() or w.text.strip()=='信用点']
        return matches[0] if len(matches)==1 else None

    def icon_state(self, kind):
        import cv2
        import numpy as np
        # The active lock is white/black, and disables the discard button.
        # Require both independently calibrated appearances: neutral gray or
        # an unfamiliar icon alone must never establish either state.
        lock_crop=self.s.image[339:372,439:472]
        discard_crop=self.s.image[391:424,439:472]
        locked=read_image(ASSETS/'image/sr_reward_locked.png')
        disabled=read_image(ASSETS/'image/sr_reward_discard_disabled_by_lock.png')
        if (locked is not None and disabled is not None and
                float(cv2.matchTemplate(lock_crop,locked,cv2.TM_CCOEFF_NORMED)[0,0])>=.98 and
                float(cv2.matchTemplate(discard_crop,disabled,cv2.TM_CCOEFF_NORMED)[0,0])>=.98 and
                float(np.mean(lock_crop.max(axis=2).astype(int)-lock_crop.min(axis=2)<20))>=.95 and
                float(np.mean(discard_crop.max(axis=2).astype(int)-discard_crop.min(axis=2)<20))>=.95):
            return kind=='lock', True
        y=339 if kind=='lock' else 391
        crop=self.s.image[y:y+33,439:472]
        negative=read_image(ASSETS/'image'/('sr_reward_unlocked.png' if kind=='lock' else 'sr_reward_not_discarded.png'))
        score=float(cv2.matchTemplate(crop,negative,cv2.TM_CCOEFF_NORMED)[0,0])
        b,g,r=[crop[:,:,i].astype(int) for i in range(3)]
        active=(r>140)&(g>95)&(b<140)&(r-b>40) if kind=='lock' else (r>140)&(r-g>45)&(r-b>45)
        fraction=float(np.mean(active))
        # The selected icon's pigment occupies about 17% of this 33px hitbox;
        # the rest is the neutral circle and hover ring. Verified on the live
        # discard state, including the game's own confirmation toast.
        if fraction>=.10:
            return True, True
        neutral=float(np.mean(crop.max(axis=2).astype(int)-crop.min(axis=2)<20))
        if score>=.90 and neutral>=.90:
            return False, True
        if kind=='lock' and neutral>=.90:
            # Marking discard disables and redraws the other (lock) button.
            # Recognize this exact inactive appearance only together with a
            # positively active discard icon; gray alone is not an unlocked
            # default, and no locked item is ever toggled.
            disabled=read_image(ASSETS/'image/sr_reward_lock_disabled_by_discard.png')
            disabled_score=float(cv2.matchTemplate(crop,disabled,cv2.TM_CCOEFF_NORMED)[0,0])
            if disabled_score>=.95 and self.icon_state('discard')==(True,True):
                return False, True
        # Unknown icon states protect the item; no negative default.
        return True, False

    def read_item(self):
        for attempt in range(3):
            item=self._read_item_once()
            if item is None or (item.complete and item.confidence>=.95):
                return item
            if attempt<2:
                self.s.sleep(.2)  # readonly retry; never repeat navigation input
        return item

    def _read_item_once(self):
        from .relic_reader import parse_relic,refine_detail_words
        self.u.read()
        if self.detail_title()=='信用点':
            self.s.evidence('settlement-credit-final')
            return None
        trace=[]
        if hasattr(self.s,'ocr_region'):
            self.u.words,trace=refine_detail_words(self.u.words,self.s.image,self.s.ocr_region)
        locked,lock_ok=self.icon_state('lock')
        discarded,discard_ok=self.icon_state('discard')
        item=parse_relic(self.u.words,locked=locked,discarded=discarded,states_reliable=lock_ok and discard_ok)
        # Keep both passes, including failed low-confidence identities. The
        # latest screenshot alone overwrites the forward pass on return.
        from dataclasses import asdict
        with (self.s.directory/'settlement-read-history.jsonl').open('a',encoding='utf-8') as history:
            history.write(json.dumps({'index':self.cursor,'item':item.model_dump(),'refinements':trace,
                                      'raw_words':[asdict(w) for w in getattr(self.s,'last_words',[])],
                                      'refined_words':[asdict(w) for w in self.u.words]},
                                     ensure_ascii=False)+'\n')
        self.s.evidence('relic-'+str(self.cursor if self.cursor is not None else 0))
        if trace:
            path=self.s.directory/('relic-'+str(self.cursor if self.cursor is not None else 0)+'-refinements.json')
            path.write_text(json.dumps(trace,ensure_ascii=False,indent=2),encoding='utf8')
        return item

    def reread(self):
        """A fresh read of the relic the walk shows now (no input); the walk compares the next page with it."""
        item=self.read_item()
        if self.entries and self.cursor==len(self.entries)-1:
            self.entries[-1]=item
        return item

    def advance(self, direction):
        # Arrow hitboxes are scoped by the recognized centered relic tooltip.
        self.u.read()
        if not self.detail_title():
            raise Attention('没有确认结算物品详情，未翻页')
        x=1590 if direction>0 else 280
        self.s.click(Word('本批下一个奖励' if direction>0 else '本批上一个奖励',(x,510,55,60)))
        self.u.wait(lambda:self.detail_title(), '本批奖励详情切换')

    def assert_settlement(self):
        self.u.read()
        if self.cursor is not None:
            if not self.detail_title():
                raise Attention('已离开本批结算详情，停止标记')
            return
        if self.detail_title() and not self.entries:
            self.dismiss_detail()
        if not (self.u.text('挑战成功|挑战完成',(600,150,1300,330)) and
                self.u.text('退出关卡',(400,850,1000,1080)) and
                self.u.text('再来一次|再次挑战',(1050,850,1500,1080))):
            raise Attention('未确认当前挑战结算页；不会进入仓库或继续挑战')

    def dismiss_detail(self):
        self.u.read()
        if not self.detail_title():
            raise Attention('未确认本批物品详情，未点击关闭')
        self.s.click(Word('关闭结算物品详情',(1838,42,50,50)))
        self.cursor=None
        self.u.wait(lambda:self.u.text('挑战成功|挑战完成',(600,150,1300,330)) and
                    self.u.text('退出关卡',(400,850,1000,1080)), '关闭物品详情并返回结算')

    def item_ids(self):
        # Read-only preview (inspect_all) only; marking uses walk().
        self.open_first()
        # The tooltip's arrows traverse the entire current reward list, including
        # offscreen rows, and omit low-star relics already converted by the game.
        # Credit is the independently recognized final reward for this cavern.
        for index in range(250):
            self.cursor=index
            item=self.read_item()
            self.entries.append(item)
            if item is None:
                break
            if index and item.fingerprint==self.entries[-2].fingerprint:
                raise Attention('结算翻页未确认变化，未把重复画面当成下一件')
            self.advance(1)
        else:
            raise Attention('结算奖励遍历超过上限，未开始标记')
        for index in range(len(self.entries)-2,-1,-1):
            self.advance(-1)
            self.cursor=index
            current=self.read_item()
            if current is None or current.fingerprint!=self.entries[index].fingerprint:
                (self.s.directory/'settlement-order-mismatch.json').write_text(json.dumps(
                    {'index':index,'expected':self.entries[index].model_dump(),
                     'actual':current.model_dump() if current is not None else None},
                    ensure_ascii=False,indent=2),encoding='utf-8')
                raise Attention('结算返回首件时物品顺序不一致，未开始标记')
        return [str(i) for i in range(len(self.entries))]

    @staticmethod
    def entry_title(entry):
        """The piece name of a walked entry: read for an Unreadable, from the catalog for a parsed relic."""
        if isinstance(entry,Unreadable):
            return entry.name
        from .relic_reader import pieces
        names=[name for name,piece in pieces().items() if piece['set']==entry.set_name and piece['slot']==entry.slot]
        return names[0] if len(names)==1 else ''

    def walk(self):
        """Yield (id, item) for each relic in the tooltip's own order while it is shown, so settlement marks it
        before moving on. The credit card that ends every cavern's list is recognized independently; a page turn
        that shows the same relic again is never taken as the next one.

        A relic whose fields cannot be parsed is yielded as its Unreadable only when the page turn is still
        positively known: its piece name reads unique at .95 and differs from the previous relic's (the first
        relic needs no turn). Otherwise, or when the next relic shows the same name, the walk stops as before."""
        self.open_first()
        for index in range(250):
            self.cursor=index
            previous=self.entries[-1] if index else None
            try:
                item=self.read_item()
            except Unreadable as exc:
                if not exc.name or self.detail_title()!=exc.name or (
                        previous is not None and self.entry_title(previous) in ('',exc.name)):
                    raise
                item=exc
            if previous is not None and item is not None:
                if isinstance(previous,Unreadable) or isinstance(item,Unreadable):
                    # No fingerprint on one side: only a different piece name proves the page turned.
                    changed=self.entry_title(item) not in ('',self.entry_title(previous))
                else:
                    changed=item.fingerprint!=previous.fingerprint
                if not changed:
                    raise Attention('结算翻页未确认变化，未把重复画面当成下一件')
            self.entries.append(item)
            self.current=str(index)
            if item is None:
                self.visited.add(self.current)
                return
            yield self.current,item
            self.advance(1)
        raise Attention('结算奖励遍历超过上限，未继续挑战')

    def open_first(self):
        # A user may have left the first detail open for calibration. Dismiss
        # only a known centered reward detail, then re-establish the settlement.
        self.u.read()
        if self.detail_title():
            self.dismiss_detail()
        self.assert_settlement()
        self.cards=[first_reward_card(self.s.image)]
        self.s.evidence('settlement-cards')
        self._open_first_detail()
        self.cursor=0
        self.entries=[]

    def _open_first_detail(self):
        # Opening a detail is reversible: a click the panel ignored is repeated only while the settlement still shows.
        for _ in range(3):
            self.s.click(self.cards[0])
            for _ in range(10):
                self.u.read()
                if self.detail_title():
                    return
                self.s.sleep(.4)
            self.assert_settlement()
        raise Attention('点击第一件掉落后没有出现详情，未继续')

    def open_item(self, item_id):
        self.assert_settlement()
        if not item_id.isdigit() or not 0<=int(item_id)<len(self.entries):
            raise Attention('装备定位不属于当前结算掉落')
        target=int(item_id)
        while self.cursor!=target:
            direction=1 if target>self.cursor else -1
            self.advance(direction)
            self.cursor+=direction
        self.current=item_id
        current=self.read_item()
        expected=self.entries[target]
        if (current is None)!=(expected is None) or (current is not None and current.fingerprint!=expected.fingerprint):
            raise Attention('标记前结算物品顺序发生变化')

    def mark(self, action):
        if action not in ('lock','discard'):
            raise Attention('不允许的结算标记')
        current=self.read_item()
        if current is None or not current.complete or current.confidence<.95 or current.locked or current.equipped:
            raise Attention('当前物品未可靠确认或已有锁定，不执行标记')
        if action=='discard' and current.discarded:
            return  # Discard is idempotent; never toggle an existing mark off.
        if action=='lock' and current.discarded:
            raise Attention('已有弃置标记，未擅自改变')
        y=339 if action=='lock' else 391
        self.s.click(Word('锁定遗器' if action=='lock' else '标记弃置',(439,y,33,33)))

    def verify(self, fingerprint, action):
        current=self.read_item()
        return bool(current is not None and current.complete and current.confidence>=.95 and
                    current.fingerprint==fingerprint and (current.locked if action=='lock' else current.discarded))

    def close_item(self):
        # Keep the detail open while visiting the next item in the same reward
        # list; close exactly once after the last item has been checked.
        self.visited.add(self.current)

    def enumeration_complete(self):
        complete=self.visited=={str(i) for i in range(len(self.entries))} and bool(self.entries) and self.entries[-1] is None
        if self.cursor is not None:
            self.dismiss_detail()
        self.assert_settlement()
        return complete

    def inspect_all(self, config, log):
        from .rules import decide
        ids=self.item_ids()
        results=[]
        for item in self.entries:
            if item is not None:
                decision=decide(item,config.rules,config.allow_partial_discard,config.discard_unconfigured_sets,game='starrail')
                results.append({'equipment':item.model_dump(),'decision':decision.model_dump()})
                log(f'只读试算：{item.set_name} / {item.slot} / {item.main} / {item.subs} → {decision.action}（{decision.reason}）')
        (self.s.directory/'settlement-preview.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
        self.dismiss_detail()
        self.assert_settlement()
        return f'已读取本批 {len(results)} 件遗器并试算保存规则；未标记、未挑战'
