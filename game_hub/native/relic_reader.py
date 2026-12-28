"""Conservative parser for the centered settlement relic detail panel."""
import hashlib
import json
import re
from functools import lru_cache

from .equipment_catalog import equipment_catalog
from .rules import Equipment
from .substat_rolls import substat_value_ok
from .session import ASSETS, Attention, Unreadable, Word
from .ui import inside


STAT_ROWS_BOTTOM = 590


def set_effect_line(words):
    """The 「二件套：…」 line that directly follows the stat rows since the 4.8 client (first seen 2026-12-25), whose
    detail panel no longer shows the set name; None unless exactly one is read surely."""
    lines=[w for w in words if re.match(r'二件套\s*[:：]',w.text.strip()) and w.score>=.95 and
           inside(w,(780,450,1490,720)) and w.box[0]<830]
    return lines[0] if len(lines)==1 else None


def stat_rows_bottom(words):
    """Lowest y of a stat row: just above the set name (or the set effect), else the calibrated 590.

    The 适配培养目标的优秀遗器 badge pushes every row down (friend's 2026-11-13 frame: rows 474-627, set at 669;
    without it rows 406-557, set at 601), so a fixed bound misses the lower rows."""
    names={entry['set'] for entry in pieces().values()}
    sets=[w for w in words if w.text.strip() in names and w.score>=.95 and inside(w,(780,450,1490,720))]
    end=sets[0] if len(sets)==1 else set_effect_line(words) if not sets else None
    return max(STAT_ROWS_BOTTOM,end.box[1]-3) if end is not None else STAT_ROWS_BOTTOM


def aligned_value_rects(image, label, limit=610):
    """Two crops of ALL visible value-column ink, never of a partial OCR box."""
    import cv2
    import numpy as np
    if image is None or image.shape[:2]!=(1080,1920):
        return []
    _,ly,_,lh=label.box
    top,bottom=max(395,ly-3),min(limit,ly+lh+3)
    field=image[top:bottom,1300:1486]
    hsv=cv2.cvtColor(field,cv2.COLOR_BGR2HSV)
    ink=(cv2.cvtColor(field,cv2.COLOR_BGR2GRAY)<150)|((hsv[:,:,1]>80)&(hsv[:,:,2]>100))
    yy,xx=np.where(ink)
    if not (len(xx) and 0<int(xx.min())<=int(xx.max())<field.shape[1]-1 and 6<=int(yy.max()-yy.min())<=55):
        return []
    bounds=(1300+int(xx.min()),top+int(yy.min()),1301+int(xx.max()),top+1+int(yy.max()))
    rects=[(max(1300,bounds[0]-pad),max(top,bounds[1]-pad),
            min(1486,bounds[2]+pad),min(bottom,bounds[3]+pad)) for pad in (3,9)]
    return rects if len(set(rects))==2 else []


SLOT_LABEL=r'(头部|手部|躯干|脚部|位面球|连结绳)\s*\+\s*(\d{1,2})'


def split_slot_rects(image, box):
    """Dark part name and orange level digits of the slot label, split at the orange ink."""
    import numpy as np
    x,y,w,h=box
    if image is None:
        return None
    crop=image[y:y+h,x:x+w]
    if not crop.size:
        return None
    orange=(crop[:,:,2].astype(int)-crop[:,:,0]>80)&(crop[:,:,2]>150)
    cols=np.where(orange.sum(axis=0)>0)[0]
    if len(cols)<2:
        return None
    groups=[[int(cols[0]),int(cols[0])]]
    for c in cols[1:]:
        if c-groups[-1][1]>4:
            groups.append([int(c),int(c)])
        else:
            groups[-1][1]=int(c)
    # '+' then the digits; anything else is not the calibrated layout.
    if len(groups)<2 or groups[0][0]<8:
        return None
    a,b=groups[-1]
    rows=np.where(orange[:,a:b+1].sum(axis=1)>0)[0]
    name=(max(0,x-2),max(0,y-2),x+groups[0][0]-2,y+h+2)
    digits=(x+a-4,y+max(0,int(rows.min())-3),x+b+5,y+min(h,int(rows.max())+4))
    return name,digits


def refine_detail_words(words, image, read_region):
    """Re-read bounded fields; corroborate unusable OCR, never guess a value."""
    import cv2
    import numpy as np
    from dataclasses import asdict
    output=[];trace=[]
    normalize=lambda t:re.sub(r'\s+','',t).replace('（','(').replace('）',')').replace('％','%').replace('．','.')
    accepted={x['value'].removesuffix('%') for x in equipment_catalog('starrail')['substats']}
    catalog=equipment_catalog('starrail')
    stat_labels={x['value'].removesuffix('%') for x in catalog['mains']+catalog['substats']}
    low=stat_rows_bottom(words);limit=max(610,low)
    for word in words:
        x,y,w,h=word.box
        slot=re.fullmatch(SLOT_LABEL,word.text.strip())
        if slot and .8<=word.score<.95 and inside(word,(420,680,760,775)) and image is not None:
            # Some OCR models score the spaced '名 + 0' label low although every
            # glyph is right. Independently re-read the name and the orange
            # level; both must equal the original reading, never replace it.
            split=split_slot_rects(image,word.box)
            reads=[[r for r in read_region(rect) if r.score>=.95] for rect in split] if split else []
            chosen=None
            if (len(reads)==2 and all(len(batch)==1 for batch in reads) and
                    normalize(reads[0][0].text)==slot[1] and normalize(reads[1][0].text)==slot[2]):
                chosen=Word(slot[1]+'+'+slot[2],word.box,min(reads[0][0].score,reads[1][0].score))
            output.append(chosen or word)
            trace.append({'original':asdict(word),'split_slot':split,
                          'candidates':[asdict(r) for batch in reads for r in batch],
                          'accepted':asdict(chosen) if chosen else None})
            continue
        rects=[];expected=normalize(word.text);corroborate=False;label=False
        unusable_number=x>=1300 and 395<=y<=low and 0<=word.score<.8 and bool(re.fullmatch(r'\d+(?:[.．]\d+)?[%％]?',word.text.strip()))
        if x>=1300 and 395<=y<=low and 0<=word.score<.8 and image is not None and re.fullmatch(r'\d+(?:[.．]\d+)?[%％]?',word.text.strip()):
            # A rejected whole-screen token may contain only one stroke of a
            # digit (e.g. '1' at .18 for a visible '4'). Its tiny box is not a
            # safe crop. Bind to a unique reliable stat row, then find ALL ink
            # in that row's value column before making two padded full-token
            # reads. No crop may omit a leading digit or percent sign.
            labels=[v for v in words if 790<=v.box[0]<1180 and 395<=v.box[1]<=low and
                    v.score>=.95 and normalize(v.text) in accepted and
                    abs(v.box[1]+v.box[3]/2-(y+h/2))<13]
            if len(labels)==1:
                rects=aligned_value_rects(image,labels[0],limit);corroborate=bool(rects)
        elif x>=1300 and 395<=y<=low and .8<=word.score<.95 and re.fullmatch(r'\d+(?:[.．]\d+)?[%％]?',word.text.strip()):
            rects=[(x,y+2,min(1486,x+w),y+h-2)]
            if image is not None:
                crop=image[y:y+h,x:x+w]
                if crop.size:
                    yy,xx=np.where(cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)<120)
                    if len(xx):
                        rects.append((max(x,x+int(xx.min())-2),max(y,y+int(yy.min())-2),
                                      min(x+w,x+int(xx.max())+3),min(y+h,y+int(yy.max())+3)))
        elif 790<=x<1180 and 395<=y<=low and .8<=word.score<.95 and expected in stat_labels and image is not None:
            # A clear stat name can score just under .95 (friend's 2026-11-17 '防御力' .909 at x 832). Two
            # independent crops: the box without the icon column, and its dark ink alone.
            label=True
            left=max(832,x)
            if left<x+w:
                rects=[(left,y-2,min(1180,x+w+2),y+h+2)]
                crop=image[y:y+h,left:x+w]
                if crop.size:
                    # Glyph ink: dark on the light sub-stat rows, light on the grey main-stat band.
                    gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY).astype(int)
                    yy,xx=np.where(np.abs(gray-int(np.median(gray)))>40)
                    if len(xx):
                        rects.append((max(left,left+int(xx.min())-2),max(y,y+int(yy.min())-2),
                                      min(x+w,left+int(xx.max())+3),min(y+h,y+int(yy.max())+3)))
        elif 790<=x<832 and 450<=y<=low:
            match=re.fullmatch(r'([?？]?)(.+)[（(]\+3可激活[）)]',re.sub(r'\s+','',word.text))
            if match and match[2] in accepted:
                # The box reaches into the stat icon column (read as '?' or
                # read as nothing; the grey label then scored .947 on
                # 2026-11-09). Exclude the icon column and independently
                # confirm the complete inactive label.
                expected=normalize(word.text)[len(match[1]):]
                rects=[(832,y-2,min(1180,x+w+2),y+h+2)]
        candidates=[];reads=[]
        for rect in rects:
            batch=[r for r in read_region(rect) if r.score>=.95]
            reads.append(batch);candidates.extend(batch)
        chosen=None
        if label:
            # Each crop must read exactly the original name once at .95; the text and box stay the original's.
            if (len(reads)==2 and len(set(rects))==2 and all(len(batch)==1 for batch in reads) and
                    all(normalize(r.text)==expected for r in candidates)):
                chosen=Word(word.text,word.box,max(r.score for r in candidates))
        elif corroborate:
            if (len(reads)==2 and all(len(batch)==1 for batch in reads) and
                    len({normalize(r.text) for r in candidates})==1 and
                    re.fullmatch(r'\d+(?:\.\d+)?%?',normalize(candidates[0].text))):
                chosen=max(candidates,key=lambda r:r.score)
        elif not unusable_number and candidates and all(normalize(r.text)==expected for r in candidates):
            chosen=max(candidates,key=lambda r:r.score)
        output.append(chosen or word)
        if rects:
            trace.append({'original':asdict(word),'rects':rects,
                          'candidates':[asdict(r) for r in candidates],
                          'corroborated_unusable_number':corroborate,'stat_label':label,
                          'accepted':asdict(chosen) if chosen else None})
    # A detector can miss the value completely. A reliable stat label plus
    # visible complete numeric ink still supplies a bounded independent field;
    # require both high-confidence reads and never invent a default number.
    labels=[v for v in words if 790<=v.box[0]<1180 and 395<=v.box[1]<=low and
            v.score>=.95 and normalize(v.text) in accepted]
    for label in labels:
        cy=label.box[1]+label.box[3]/2
        if sum(abs(v.box[1]+v.box[3]/2-cy)<13 for v in labels)!=1:
            continue
        if any(v.box[0]>=1300 and abs(v.box[1]+v.box[3]/2-cy)<13 for v in output):
            continue
        rects=aligned_value_rects(image,label,limit)
        if not rects:
            continue
        reads=[[r for r in read_region(rect) if r.score>=.95] for rect in rects]
        candidates=[r for batch in reads for r in batch]
        chosen=None
        if (all(len(batch)==1 for batch in reads) and
                len({normalize(r.text) for r in candidates})==1 and
                re.fullmatch(r'\d+(?:\.\d+)?%?',normalize(candidates[0].text))):
            chosen=max(candidates,key=lambda r:r.score)
            output.append(chosen)
        trace.append({'missing_value_for':asdict(label),'rects':rects,
                      'candidates':[asdict(r) for r in candidates],
                      'accepted':asdict(chosen) if chosen else None})
    return output,trace


STAT_ICON_COLUMN_END = 850


@lru_cache(maxsize=1)
def pieces():
    return json.loads((ASSETS/'catalog/starrail-pieces.json').read_text(encoding='utf8'))['pieces']


def parse_relic(words, *, locked, discarded, states_reliable=True):
    # Values are read from the detail panel, never the set-effect prose below it.
    # Empty zero-information OCR boxes are detector noise, not extra fields.
    words=[w for w in words if w.text.strip()]
    names=[w for w in words if inside(w,(780,315,1490,390)) and w.text.strip() in pieces()]
    if len(names)!=1:
        raise Unreadable('结算详情的遗器名称未唯一识别；不会猜测套装或弃置')
    title=names[0]; entry=pieces()[title.text.strip()]
    slots=[(w,re.fullmatch(SLOT_LABEL,w.text.strip()))
           for w in words if inside(w,(420,680,760,775))]
    slots=[(w,m) for w,m in slots if m]
    if len(slots)!=1 or slots[0][1][1]!=entry['slot']:
        raise Unreadable('遗器部位与独立名称目录不一致，未执行标记',name=title.text.strip(),slot=entry['slot'])
    level=int(slots[0][1][2])
    sets=[w for w in words if w.text.strip()==entry['set'] and inside(w,(780,450,1490,720))]
    other=[w for w in words if w.text.strip() in {e['set'] for e in pieces().values()} and w.text.strip()!=entry['set']
           and inside(w,(780,450,1490,720))]
    if not sets and not other and set_effect_line(words) is not None:
        # The piece's exact name already gives its set (each name belongs to one set and one slot, and the slot was
        # checked above). Another set's name on the page refuses; one that is shown but misread ends up among the
        # stat rows: not reliable.
        sets=[set_effect_line(words)]
    if len(sets)!=1:
        raise Unreadable('遗器详情未确认套装名称，未执行标记',name=title.text.strip(),slot=entry['slot'])
    set_y=sets[0].box[1]
    catalog=equipment_catalog('starrail')
    accepted={x['value'].removesuffix('%') for x in catalog['mains']+catalog['substats']}
    labels=[w for w in words if inside(w,(790,395,1180,set_y-3))]
    values=[w for w in words if inside(w,(1300,395,1490,set_y-3))]
    rows=[];pending=[];confidence=[title.score,slots[0][0].score,sets[0].score];reliable=states_reliable;inactive_count=0
    for label in sorted(labels,key=lambda w:w.box[1]):
        text=re.sub(r'\s+','',label.text)
        inactive=re.fullmatch(r'(.+)[（(]\+3可激活[）)]',text)
        inactive=bool(inactive and inactive[1] in accepted) and inactive
        if inactive:
            # The grey fourth substat is already decided and shows its roll; it
            # takes part in rules like the active ones.
            inactive_count+=1
            text=inactive[1]
        # The stat icon left of each name can read as a stray glyph ("3" for the HP icon), with a high score in
        # sharp PrintWindow captures. On all evidence icon words end by x=834 and stat names at x>=880.
        if text not in accepted and label.box[0]+label.box[2]<=STAT_ICON_COLUMN_END:
            continue
        # A main stat can be recognized together with its value in narrow UI
        # layouts, which is deliberately not guessed by this calibrated parser.
        if text not in accepted:
            # The game's recommendation badge sits above the stat rows and has
            # no value; skip only that exact badge on a value-less row.
            if (re.fullmatch(r'适配培养目标的优秀遗器', text) and
                    not [w for w in values if abs((w.box[1]+w.box[3]/2)-(label.box[1]+label.box[3]/2))<13]):
                continue
            if label.score>=.8 and text:
                reliable=False
            continue
        candidates=[w for w in values if abs((w.box[1]+w.box[3]/2)-(label.box[1]+label.box[3]/2))<13]
        if len(candidates)!=1:
            reliable=False
            continue
        value=candidates[0];match=re.fullmatch(r'([0-9]{1,5}(?:[.．][0-9]{1,2})?)([%％]?)',value.text.strip())
        if not match:
            reliable=False
            continue
        number=float(match[1].replace('．','.'))
        stat=text+('%' if match[2] and text in ('生命值','攻击力','防御力') else '')
        if match[2] and not 0<number<=200:
            reliable=False
        if text in ('暴击率','暴击伤害','效果命中','效果抵抗','击破特攻','能量恢复效率','治疗量加成') and not match[2]:
            reliable=False
        confidence.extend([label.score,value.score]);(pending if inactive else rows).append((stat,number))
    if not 3<=len(rows)<=5 or len(values)!=len(rows)+len(pending) or inactive_count>1 or len(pending)!=inactive_count:
        reliable=False
    main=rows[0][0] if rows else ''
    active=dict(rows[1:])
    subs=dict(rows[1:]+pending)
    if len(subs)!=len(rows)-1+len(pending):
        reliable=False
    allowed=next(x['mains'] for x in catalog['slots'] if x['value']==entry['slot'])
    if main not in allowed:
        reliable=False
    if any(stat not in {x['value'] for x in catalog['substats']} for stat in subs):
        reliable=False
    # A level-0 drop has one low/mid/high roll per substat; any other number is a misread.
    if level==0 and any(not substat_value_ok('starrail',stat,value) for stat,value in subs.items()):
        reliable=False
    # Identity keeps only the active rows, as before the grey substat was used, so saved fingerprints still match.
    identity={'title':title.text.strip(),'level':level,'set':entry['set'],'slot':entry['slot'],'main':rows[:1],'subs':sorted(active.items())}
    fingerprint=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return Equipment(fingerprint=fingerprint,set_name=entry['set'],slot=entry['slot'],main=main,
                     subs=subs,complete=reliable,confidence=min(confidence),locked=locked,
                     discarded=discarded,equipped=False,all_substats_revealed=len(subs)==4)
