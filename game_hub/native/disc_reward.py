"""ZZZ settlement-only reward port; never opens the inventory."""
import json
import re
from .disc_reader import clean, parse_disc, refine_disc_words
from .session import ASSETS, Attention, Unreadable, Word, read_image
from .equipment_catalog import equipment_catalog
from .ui import inside


class DiscRewards:
    def __init__(self,port,expected=None,batch_number=None):
        self.p,self.u,self.s=port,port.u,port.s
        self.batch_number = batch_number
        self.cards=[]
        self.current=None
        self.visited=set()
        self.boundary=False
        self.last_item=None
        self.fingerprints={}
        self.expected=expected

    def batch_index(self):
        return len(self.p.proof['battles']) if self.batch_number is None else self.batch_number

    def capture(self,name):
        self.s.evidence(f'{name}-batch-{self.batch_index():02d}')

    def detail(self):
        anchors=(len(self.u.targets('主属性',(610,400,760,460)))==1 and
                len(self.u.targets('副属性',(610,500,760,550)))==1 and
                len(self.u.targets('套装效果',(610,650,790,700)))==1)
        if not anchors:
            return False
        sets={entry['value'] for entry in equipment_catalog('zzz')['sets']}
        def known_title(word):
            match=re.fullmatch(r'(.+)\[[1-6]\]',clean(word.text))
            return bool(match and match[1] in sets)
        direct=self.u.targets(r'.+\[[1-6]\]',(610,225,1050,290))
        if len(direct)==1 and known_title(direct[0]):
            return True
        titles=[w for w in self.u.words if inside(w,(610,225,1050,290))]
        if len(titles)!=1:
            return False
        x,y,w,h=titles[0].box
        if w<=60:
            return False
        candidates=[c for c in self.s.ocr_region((x,y,x+w,y+h)) if c.score>=.95 and
                    known_title(c)]
        if len(candidates)!=1:
            repeated=[word for word in self.u.words if inside(word,(620,690,1300,750)) and
                      clean(word.text) in sets and word.score>=.95]
            names=[c for c in self.s.ocr_region((x,y,x+w-60,y+h)) if c.score>=.95 and clean(c.text) in sets]
            if not names:
                # A tight detection box may cut the first character. Require a
                # fresh padded read of the full catalog name and agreement with
                # the independently displayed set, never prefix completion.
                names=[c for c in self.s.ocr_region((max(610,x-6),max(220,y-4),x+w-56,y+h+4))
                       if c.score>=.95 and clean(c.text) in sets]
            slots=[c for c in self.s.ocr_region((645,344,666,366)) if c.score>=.95 and re.fullmatch('[1-6]',clean(c.text))]
            slot_source='badge'
            if not slots:
                # The stylized 5 badge resembles S. Read the independently
                # cropped bracketed suffix rather than substituting S -> 5.
                suffix=[c for c in self.s.ocr_region((x+w-65,y,x+w,y+h)) if c.score>=.95 and
                        re.fullmatch(r'\[[1-6]\]',clean(c.text))]
                if len(suffix)==1:
                    slots=[Word(clean(suffix[0].text)[1],suffix[0].box,suffix[0].score)]
                    slot_source='bracketed-title-suffix'
            if len(repeated)!=1 or len(names)!=1 or len(slots)!=1 or clean(names[0].text)!=clean(repeated[0].text):
                return False
            candidates=[Word(clean(names[0].text)+'['+clean(slots[0].text)+']',titles[0].box,
                             min(names[0].score,slots[0].score,repeated[0].score))]
            from dataclasses import asdict
            (self.s.directory/'zzz-disc-title-confirmation.json').write_text(
                json.dumps({'original':asdict(titles[0]),'set_read':asdict(names[0]),
                            'slot_read':asdict(slots[0]),'slot_source':slot_source,'repeated_set':asdict(repeated[0]),
                            'accepted':asdict(candidates[0])},ensure_ascii=False,indent=2),encoding='utf-8')
        self.u.words=[word for word in self.u.words if word is not titles[0]]+candidates
        return True

    def arrow(self,direction):
        rect=(1550,750,1595,785) if direction=='down' else (1550,400,1595,440)
        return len(self.s.template('zzz_disc_rewards_'+direction,rect,threshold=.96))==1

    def grid(self):
        import numpy as np
        return self.s.image[430:765,1320:1830].astype(np.int16)

    def swipe(self,start,end):
        """Swipe, then read until two frames 0.15 s apart match: after a swipe the list keeps
        moving and bounces a few pixels, which shifts cards off the calibrated gold strips."""
        import numpy as np
        self.s.swipe(start,end,500)
        self.u.read()
        for _ in range(12):
            before=self.grid()
            self.s.sleep(.15)
            self.u.read()
            if float(np.abs(self.grid()-before).mean())<3:
                return
        raise Attention('结算列表滑动后未停稳，停止')

    def to_top(self):
        self.u.read()
        if self.detail():
            self.s.key(0x1B)
            self.u.wait(self.p.settlement,'关闭结算驱动盘详情')
        if not self.p.settlement():
            raise Attention('未确认驱动盘结算，不滚动其他页面')
        for _ in range(4):
            if not self.arrow('up'):
                break
            self.swipe((1740,470),(1740,730))
        if self.arrow('up') or not self.arrow('down'):
            raise Attention('未确认结算列表首行/末行边界，不标记')

    def assert_settlement(self):
        self.u.read()
        if self.current is not None:
            self.u.wait(self.detail,'驱动盘详情稳定',timeout=6)
        else:
            self.u.wait(self.p.settlement,'本场区域巡防结算稳定',timeout=6)

    def item_ids(self):
        self.to_top()
        self.cards=self.p.gold_rewards()
        # Rarity-sorted grid, two visible rows of four. Boosted-drop clears (双倍)
        # carry S discs into the second row; a full second row may hide more.
        if not 1<=len(self.cards)<=7:
            raise Attention('S盘不在已核验结算前两行，停止枚举')
        expected=[(1359+124*(i%4),479+160*(i//4)) for i in range(len(self.cards))]
        if any(abs(card.box[0]-x)>2 or card.box[1]!=y for card,(x,y) in zip(self.cards,expected)):
            raise Attention('S盘定位不连续，停止枚举')
        self.capture('zzz-disc-enumeration-top')
        for _ in range(4):
            self.swipe((1740,700),(1740,460))
            if not self.arrow('down'):
                break
        if not self.arrow('up') or self.arrow('down'):
            raise Attention('结算末行边界无法确认，不把前两行当全部')
        # The bottom view shows the last two rows. S discs may appear there only
        # as the unchanged second-row run, now in the upper visible row.
        second=[(card.box[0],card.box[1]-160) for card in self.cards if card.box[1]==639]
        bottom=[(card.box[0],card.box[1]) for card in self.p.gold_rewards()]
        if bottom not in ([],second):
            raise Attention('结算底部仍有S盘或边界无法确认，不把前两行当全部')
        empty=sorted(self.u.targets('EMPTY',(1425,695,1820,755)),key=lambda word:word.box[0])
        if not empty:
            # A full last row has no EMPTY slot: one more swipe must leave the grid
            # unchanged (a still frame differs by ~0.5, a scrolled one by 31+).
            import numpy as np
            grid=self.grid()
            self.swipe((1740,700),(1740,460))
            moved=float(np.abs(self.grid()-grid).mean())
            if (moved>=3 or self.arrow('down') or not self.arrow('up') or
                    [(card.box[0],card.box[1]) for card in self.p.gold_rewards()]!=bottom):
                raise Attention('结算末行已满且再次下滑后列表变化，停止后续挑战')
        elif (len(empty) not in (1,2,3) or
                any(abs((word.box[0]+word.box[2]/2)-x)>8
                    for word,x in zip(empty,(1508,1633,1758)[-len(empty):]))):
            raise Attention('结算末行空位边界变化，停止后续挑战')
        self.capture('zzz-disc-enumeration-bottom')
        self.boundary=True
        self.to_top()
        if [w.box for w in self.cards]!=[w.box for w in self.p.gold_rewards()]:
            raise Attention('返回首行后S盘定位变化，停止')
        if self.expected is not None and set(self.expected)!={str(i) for i in range(len(self.cards))}:
            raise Attention('原场S盘数量与完成记录不同，不标记')
        return list(range(len(self.cards)))

    def open_item(self,item_id):
        if item_id not in range(len(self.cards)):
            raise Attention('驱动盘索引不属于本批结算')
        self.assert_settlement()
        if self.p.gold_rewards()[item_id].box!=self.cards[item_id].box:
            raise Attention('S盘结算位置发生变化，不打开')
        self.s.click(self.cards[item_id])
        self.u.wait(self.detail,'本批S盘详情')
        self.current=item_id

    def caption_state(self,kind):
        """State from the on-screen caption text: True (解除…), False (plain 锁定/弃置), None unreadable/ambiguous."""
        word,rect=('锁定',(950,925,1160,990)) if kind=='lock' else ('弃置',(810,925,990,990))
        found=[]
        for candidate in self.u.words:
            text=re.sub(r'\s+','',candidate.text)
            if candidate.score>=.9 and inside(candidate,rect) and word in text:
                found.append('解除' in text)
        # One caption only; any disagreement or duplicate is "unreadable", never a guess.
        return found[0] if len(found)==1 else None

    def icon_only_state(self,kind):
        """State from the calibrated icon templates: True/False, or None when neither matches."""
        import cv2
        name='zzz_disc_unlocked' if kind=='lock' else 'zzz_disc_not_discarded'
        active_name='zzz_disc_locked' if kind=='lock' else 'zzz_disc_discarded'
        x=702 if kind=='lock' else 631
        crop=self.s.image[835:885,x:x+49]
        inactive=read_image(ASSETS/'image'/(name+'.png'))
        active=read_image(ASSETS/'image'/(active_name+'.png'))
        if inactive is None or active is None or crop.shape!=inactive.shape:
            raise Attention('驱动盘标记模板或截图范围无效')
        active_score=float(cv2.matchTemplate(crop,active,cv2.TM_CCOEFF_NORMED)[0,0])
        inactive_score=float(cv2.matchTemplate(crop,inactive,cv2.TM_CCOEFF_NORMED)[0,0])
        if active_score>=.95 and inactive_score<.95:
            return True
        if inactive_score>=.95 and active_score<.95:
            return False
        return None

    def icon_state(self,kind):
        """(state, reliable). The caption text is read first, the icon is the fallback, and the
        two must not contradict each other; unknown or conflicting states protect the item."""
        text=self.caption_state(kind)
        icon=self.icon_only_state(kind)
        if text is not None and icon is not None and text!=icon:
            return True,False
        if text is not None:
            return text,True
        if icon is not None:
            return icon,True
        return True,False

    def read_item(self):
        # Scanline animation can change a numeric glyph between two captures.
        # Retry observation only; never mark from an incomplete read or suppress
        # identity mismatches, lost detail pages or cancellation.
        for attempt in range(3):
            try:
                return self._read_item_once()
            except Attention as exc:
                if (str(exc) not in ('驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续挑战',
                                     '驱动盘套装/盘位标题未唯一识别，未标记')
                        or attempt==2):
                    raise
                self.u.log('驱动盘本帧读取不完整，重新截屏核对；未发送标记')
                self.s.sleep(.6)

    def _read_item_once(self):
        self.u.wait(self.detail,'驱动盘详情锚点稳定后读取',timeout=6)
        locked,lock_ok=self.icon_state('lock')
        discarded,discard_ok=self.icon_state('discard')
        self.u.words,trace=refine_disc_words(self.u.words,self.s.ocr_region,self.s.image)
        item=parse_disc(self.u.words,locked=locked,discarded=discarded,states_reliable=lock_ok and discard_ok)
        self.capture('zzz-disc-item-'+str(self.current))
        path=self.s.directory/(f'zzz-disc-batch-{self.batch_index():02d}-item-{self.current}.parsed.json')
        path.write_text(json.dumps(item.model_dump(),ensure_ascii=False,indent=2),encoding='utf-8')
        path.with_suffix('.refinements.json').write_text(json.dumps(trace,ensure_ascii=False,indent=2),encoding='utf-8')
        if not item.complete or item.confidence<.95:
            raise Unreadable('驱动盘信息或已有锁/弃状态未完整可靠识别，保留并停止，不继续挑战',
                             name=item.set_name,slot=item.slot)
        if self.expected is not None and self.expected.get(str(self.current))!=item.fingerprint:
            raise Attention('当前S盘指纹与原场记录不同，不标记或继续')
        self.last_item=item
        self.fingerprints[str(self.current)]=item.fingerprint
        return item

    def mark(self,action):
        if action not in ('lock','discard') or not self.detail():
            raise Attention('驱动盘标记动作或详情无效')
        expected=self.last_item
        current=self.read_item()
        if expected is None or current.model_dump(exclude={'confidence'})!=expected.model_dump(exclude={'confidence'}):
            raise Attention('驱动盘标记前再次读回发生变化，未发送标记')
        if (action=='lock' and current.locked) or (action=='discard' and current.discarded):
            return
        if current.locked or current.discarded:
            raise Attention('本件已有相反标记，未切换原标记')
        self.s.key(0x54 if action=='lock' else 0x52)
        self.s.sleep(.6)
        self.u.read()
        self.capture('zzz-disc-mark-'+action+'-'+str(self.current))

    def verify(self,fingerprint,action):
        for _ in range(2):
            current=self.read_item()
            if (current.fingerprint!=fingerprint or
                    not (current.locked if action=='lock' else current.discarded)):
                return False
            self.s.sleep(.3)
        self.capture('zzz-disc-mark-verified-'+str(self.current))
        return True

    def close_item(self):
        if not self.detail():
            raise Attention('驱动盘详情丢失，不猜测关闭')
        self.s.key(0x1B)
        self.u.wait(self.p.settlement,'返回本批结算列表')
        self.visited.add(self.current)
        self.current=None

    def enumeration_complete(self):
        return self.boundary and self.visited==set(range(len(self.cards)))
