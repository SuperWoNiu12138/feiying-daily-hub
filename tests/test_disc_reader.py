import pytest

from game_hub.native.disc_reader import parse_disc
from game_hub.native.disc_reader import refine_disc_words
from game_hub.native.rules import KeepRule, decide
from game_hub.native.session import Attention, Word


def observed_words():
    return [Word(text,box,.99) for text,box in [
        ('自由蓝调[ 1]',(628,240,206,41)),('等级 00 / 15',(626,285,132,34)),
        ('自由蓝调',(642,708,84,28)),('生命值',(640,464,66,28)),('550',(888,462,50,30)),
        ('穿透值',(640,557,68,30)),('9',(914,557,26,26)),
        ('暴击伤害',(984,557,84,30)),('4.8%',(1220,557,60,28)),
        ('暴击率',(640,613,66,30)),('2.4%',(876,611,62,30)),
        ('2件套：异常精通+30点',(640,752,216,28))]]


@pytest.mark.parametrize('suffix_score', [.988221,.94])
def test_low_title_confidence_is_refined_from_repeated_set_and_suffix(suffix_score):
    words=[Word('极地重金属[5]',(626,240,246,41),.908996),
           Word('极地重金属',(642,708,102,28),.997171)]
    def read(rect):
        if rect==(807,240,872,281):
            return [Word('[5]',(807,240,65,41),suffix_score)]
        if rect==(645,344,666,366):
            return [Word('S',(645,344,21,22),.61543)]
        return []
    refined,trace=refine_disc_words(words,read)
    assert refined[0].text=='极地重金属[5]'
    assert refined[0].score==(suffix_score if suffix_score>=.95 else .908996)
    assert bool(trace)==(suffix_score>=.95)


def parse(words=None,**kwargs):
    return parse_disc(observed_words() if words is None else words,
                      **{'locked':False,'discarded':False,'states_reliable':True,**kwargs})


def test_observed_disc_identity_stats_hidden_slot_and_set_effect_exclusion():
    item=parse()
    assert item.complete and item.confidence==.99
    assert (item.set_name,item.slot,item.main)==('自由蓝调','1','生命值')
    assert item.subs=={'穿透值':9,'暴击伤害':4.8,'暴击率':2.4}
    assert not item.all_substats_revealed
    rule=KeepRule(name='saved',sets=['自由蓝调'],required=['异常精通'])
    assert decide(item,[rule],True,game='zzz').action=='discard'
    assert decide(item,[rule],False,game='zzz').action=='discard'   # required 异常精通 not shown (user, 2026-11-06)


@pytest.mark.parametrize('index,text',[(3,'未识别'),(4,'550?'),(8,'4.8'),(6,'9%')])
def test_unknown_stat_or_invalid_unit_cannot_be_discarded(index,text):
    words=observed_words()
    old=words[index]
    words[index]=Word(text,old.box,.99)
    item=parse(words)
    assert not item.complete
    assert decide(item,[],True,True,game='zzz').action=='review'


def test_duplicate_substat_low_confidence_and_unknown_icon_states_protect():
    words=observed_words()
    words[9]=Word('穿透值',words[9].box,.99)
    assert not parse(words).complete
    words=observed_words()
    words[4]=Word('550',words[4].box,.9)
    item=parse(words)
    assert item.confidence==.9
    assert decide(item,[],True,True,game='zzz').action=='review'
    assert not parse(states_reliable=False).complete


def test_unknown_set_slot_or_level_stops_and_marks_do_not_change_fingerprint():
    for index,text in [(0,'未知套装[1]'),(0,'自由蓝调[7]'),(1,'等级03/15'),(2,'极地重金属')]:
        words=observed_words()
        words[index]=Word(text,words[index].box,.99)
        with pytest.raises(Attention):
            parse(words)
    assert parse().fingerprint==parse(discarded=True).fingerprint==parse(locked=True).fingerprint


def test_exact_local_rereads_restore_level_title_and_missing_number_without_guessing():
    words=observed_words()
    words[0]=Word('自由蓝调[1]',words[0].box,.9)
    words[1]=Word('等级00/15',words[1].box,.9)
    words=[w for i,w in enumerate(words) if i!=6]
    def read(rect):
        if rect==(628,240,834,281):
            return [Word('自由蓝调[1]',(628,240,206,41),.99)]
        if rect==(625,288,675,318):
            return [Word('等级',(625,288,50,30),.99)]
        if rect==(677,287,759,318):
            return [Word('00/15',(677,287,82,31),.99)]
        if rect==(865,550,945,596):
            return [Word('9',(914,557,26,26),.99)]
        return []
    refined,trace=refine_disc_words(words,read)
    assert trace
    assert parse(refined).complete and parse(refined).confidence>=.95
    assert not parse(refine_disc_words(words,lambda _:[])[0]).complete


def test_conflicting_high_confidence_numeric_reads_are_not_accepted():
    words=[w for i,w in enumerate(observed_words()) if i!=6]
    def read(rect):
        return [Word('9',(914,557,26,26),.99),Word('8',(914,557,26,26),.99)] if rect==(865,550,945,596) else []
    assert not parse(refine_disc_words(words,read)[0]).complete


@pytest.mark.parametrize('score,conflict,accepted',[(.41,False,True),(.81,False,False),(.41,True,False)])
def test_unusable_glyph_requires_two_complete_agreeing_numeric_crops(score,conflict,accepted):
    import numpy as np
    words=observed_words()
    words[6]=Word('C',words[6].box,score)
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[560:580,918:928]=255
    calls=[]
    def read(rect):
        if rect==(865,550,945,596):return []
        if rect[0]>=900 and rect[1]>=550 and rect[2]<=945 and rect[3]<=596:
            calls.append(rect)
            return [Word('8' if conflict and len(calls)>1 else '9',(918,560,10,20),.99)]
        return []
    result,trace=refine_disc_words(words,read,image)
    assert len(set(calls))==2
    assert parse(result).complete==accepted


@pytest.mark.parametrize('main,value',[('冲击力','4.5%'),('异常掌控','9%'),('能量自动回复','10%')])
def test_slot_six_percentage_main_stats_keep_catalog_names(main,value):
    words=observed_words()
    words[0]=Word('自由蓝调[6]',words[0].box,.99)
    words[3]=Word(main,words[3].box,.99)
    words[4]=Word(value,words[4].box,.99)
    item=parse(words)
    assert item.complete and item.main==main
