"""Conservative reader for the centered ZZZ settlement S-disc tooltip."""
import hashlib
import json
import re

from .equipment_catalog import equipment_catalog
from .rules import Equipment
from .substat_rolls import substat_value_ok
from .session import Attention, Unreadable, Word
from .ui import inside


def clean(text):
    return (re.sub(r'\s+','',text).replace('％','%').replace('．','.')
            .translate(str.maketrans('［【］】','[[]]')))


def stat_names():
    catalog=equipment_catalog('zzz')
    return {entry['value'].removesuffix('%') for entry in catalog['mains']+catalog['substats']}


def refine_disc_words(words,read_region,image=None):
    from dataclasses import asdict
    output=[];trace=[]
    for word in words:
        x,y,w,h=word.box
        title=re.fullmatch(r'(.+)\[([1-6])\]',clean(word.text))
        if word.score<.95 and title and inside(word,(610,220,1050,290)):
            direct=[c for c in read_region((x,y,x+w,y+h)) if c.score>=.95 and clean(c.text)==clean(word.text)]
            if len(direct)==1:
                output.append(direct[0])
                trace.append({'original':asdict(word),'accepted':asdict(direct[0])})
                continue
            repeated=[c for c in words if inside(c,(620,690,1300,750)) and clean(c.text)==title[1] and c.score>=.95]
            badge=[c for c in read_region((645,344,666,366)) if clean(c.text)==title[2] and c.score>=.95]
            if not badge:
                suffix=[c for c in read_region((x+w-65,y,x+w,y+h)) if c.score>=.95 and
                        clean(c.text)=='['+title[2]+']']
                if len(suffix)==1:
                    badge=[Word(title[2],suffix[0].box,suffix[0].score)]
            if len(repeated)==len(badge)==1:
                confirmed=Word(repeated[0].text+'['+badge[0].text.strip()+']',word.box,
                               min(repeated[0].score,badge[0].score))
                output.append(confirmed)
                trace.append({'original':asdict(word),'independent_set':asdict(repeated[0]),
                              'independent_slot':asdict(badge[0]),'accepted':asdict(confirmed)})
                continue
        if word.score>=.95 or not inside(word,(620,280,1295,655)):
            output.append(word)
            continue
        expected=clean(word.text)
        if expected=='等级00/15':
            labels=[c for c in read_region((625,288,675,318)) if c.score>=.95 and clean(c.text)=='等级']
            numbers=[c for c in read_region((677,287,759,318)) if c.score>=.95 and clean(c.text)=='00/15']
            if len(labels)==len(numbers)==1:
                combined=Word(labels[0].text+numbers[0].text,word.box,min(labels[0].score,numbers[0].score))
                output.append(combined)
                trace.append({'original':asdict(word),'split_level':[asdict(labels[0]),asdict(numbers[0])],
                              'accepted':asdict(combined)})
                continue
        if not (re.fullmatch(r'(?:等级00/15|\d{1,5}(?:\.\d{1,2})?%?)',expected) or expected in stat_names()):
            output.append(word)
            continue
        rect=(x,y+1,x+w,y+h-1)
        candidates=[candidate for candidate in read_region(rect) if candidate.score>=.95]
        accepted=max(candidates,key=lambda candidate:candidate.score) if (
            candidates and all(clean(candidate.text)==expected for candidate in candidates)) else word
        output.append(accepted)
        trace.append({'original':asdict(word),'rect':rect,'candidates':[asdict(c) for c in candidates],
                      'accepted':asdict(accepted)})
    for labels,rect in [((620,450,855,505),(865,455,945,500)),
                        ((620,550,855,600),(865,550,945,596)),
                        ((970,550,1195,600),(1205,550,1288,596)),
                        ((620,605,855,655),(865,605,945,651)),
                        ((970,605,1195,655),(1205,605,1288,651))]:
        if not any(inside(w,labels) for w in words):
            continue
        old=[w for w in output if inside(w,rect)]
        if len(old)==1 and old[0].score>=.95:
            continue
        rects=[rect]
        if image is not None:
            import numpy as np
            x1,y1,x2,y2=rect
            crop=image[y1:y2,x1:x2]
            yy,xx=np.where((crop.min(axis=2)>180)&(crop.max(axis=2).astype(int)-crop.min(axis=2)<30))
            if len(xx):
                if xx.min()>0 and yy.min()>0 and xx.max()<x2-x1-1 and yy.max()<y2-y1-1:
                    for pad in (2,5):
                        rects.append((max(x1,x1+int(xx.min())-pad),max(y1,y1+int(yy.min())-pad),
                                      min(x2,x1+int(xx.max())+pad+1),min(y2,y1+int(yy.max())+pad+1)))
        reads=[(area,[c for c in read_region(area) if c.score>=.95 and
                      re.fullmatch(r'\d{1,5}(?:\.\d{1,2})?%?',clean(c.text))]) for area in rects]
        candidates=[c for _,values in reads for c in values]
        chosen=max(candidates,key=lambda c:c.score) if candidates else None
        unusable=(old and all(w.score<.8 for w in old)
                  and len({area for area,values in reads if len(values)==1})>=2)
        if (chosen and all(clean(c.text)==clean(chosen.text) for c in candidates) and
                (not old or (len(old)==1 and clean(old[0].text)==clean(chosen.text)) or unusable)):
            output=[w for w in output if not inside(w,rect)]+[chosen]
            trace.append({'numeric_rect':rect,'original':[asdict(w) for w in old],
                          'accepted':asdict(chosen)})
        else:
            trace.append({'numeric_rect':rect,'rects':rects,'candidates':[asdict(c) for c in candidates],
                          'accepted':None})
    return output,trace


# Field positions of a drive-disc detail. SETTLEMENT is the settlement's own detail page (two substat columns,
# the set name repeated under 套装效果). SWEEP is the DETAIL panel of the battery-sweep 获得 window (one
# column; 套装效果 follows the substats, its set name is below the fold, the empty second slot reads EMPTY).
SETTLEMENT_LAYOUT={'title':(610,220,1050,290),'repeated':(620,690,1300,750),'level':(620,280,900,330),
                   'main':(620,450,960,505),
                   'subs':((620,550,960,600),(970,550,1295,600),(620,605,960,655),(970,605,1295,655))}
SWEEP_LAYOUT={'title':(1085,355,1460,410),'repeated':None,'empty':(1300,405,1510,455),'level':(1140,405,1300,455),
              'main':(1095,495,1510,545),
              'subs':((1095,575,1510,625),(1095,627,1510,677),(1095,680,1510,728),(1095,730,1510,766)),
              'end':'套装效果'}


def parse_disc(words, *, locked, discarded, states_reliable, layout=SETTLEMENT_LAYOUT):
    # Empty zero-information OCR boxes are detector noise, not extra fields.
    words=[w for w in words if clean(w.text)]
    catalog=equipment_catalog('zzz')
    sets={entry['value'] for entry in catalog['sets']}
    titles=[(word,re.fullmatch(r'(.+)\[([1-6])\]',clean(word.text)))
            for word in words if inside(word,layout['title'])]
    titles=[(word,match) for word,match in titles if match and match[1] in sets]
    if len(titles)!=1:
        raise Unreadable('驱动盘套装/盘位标题未唯一识别，未标记')
    title,match=titles[0]
    set_name,slot=match[1],match[2]
    levels=[w for w in words if inside(w,layout['level']) and clean(w.text)=='等级00/15']
    if layout['repeated']:
        second=[w for w in words if inside(w,layout['repeated']) and clean(w.text)==set_name]
    else:
        second=[w for w in words if inside(w,layout['empty']) and clean(w.text)=='EMPTY']
    if len(second)!=1 or len(levels)!=1:
        raise Unreadable('S级未强化盘套装与等级复核不一致，未标记',name=set_name,slot=slot)
    confidence=[title.score,second[0].score,levels[0].score]
    accepted={entry['value'] for entry in catalog['mains']+catalog['substats']}
    base={name.removesuffix('%') for name in accepted}
    reliable=states_reliable

    def row(rect):
        nonlocal reliable
        fields=[w for w in words if inside(w,rect)]
        if not fields:
            return None
        labels=[w for w in fields if clean(w.text) in base]
        values=[(w,re.fullmatch(r'(\d{1,5}(?:\.\d{1,2})?)(%?)',clean(w.text))) for w in fields]
        values=[(w,m) for w,m in values if m]
        if len(fields)!=2 or len(labels)!=1 or len(values)!=1:
            reliable=False
            return None
        label=labels[0]
        value,number=values[0]
        name=clean(label.text)
        stat=name+('%' if number[2] and name in ('生命值','攻击力','防御力') else '')
        amount=float(number[1])
        percent=stat.endswith('%') or stat in ('暴击率','暴击伤害','穿透率','能量自动回复','冲击力','异常掌控') or stat.endswith('伤害加成')
        if stat not in accepted or bool(number[2])!=percent or amount<=0 or (percent and amount>200):
            reliable=False
        confidence.extend([label.score,value.score])
        return stat,amount

    main=row(layout['main'])
    subs=[]
    for rect in layout['subs']:
        if layout.get('end') and any(inside(w,rect) and clean(w.text)==layout['end'] for w in words):
            break
        value=row(rect)
        if value is not None:
            subs.append(value)
    allowed=next(entry['mains'] for entry in catalog['slots'] if entry['value']==slot)
    if (main is None or main[0] not in allowed or len(subs) not in (3,4) or
            len(dict(subs))!=len(subs) or any(stat not in {s['value'] for s in catalog['substats']} for stat,_ in subs)):
        reliable=False
    # A level-0 S disc substat is exactly one roll; any other number is a misread.
    if any(not substat_value_ok('zzz',stat,amount) for stat,amount in subs):
        reliable=False
    identity={'game':'zzz','set':set_name,'slot':slot,'level':0,'rarity':'S','main':main,'subs':sorted(subs)}
    fingerprint=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    return Equipment(fingerprint=fingerprint,set_name=set_name,slot=slot,main=main[0] if main else '',
                     subs=dict(subs),complete=reliable,confidence=min(confidence),locked=locked,
                     discarded=discarded,all_substats_revealed=len(subs)==4)
