import pytest
"""PP-OCRv6 reading differences: corroborated re-reads and tolerated decorations, never guesses."""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

from game_hub.native.disc_reader import refine_disc_words
from game_hub.native.relic_reader import refine_detail_words, split_slot_rects
from game_hub.native.session import Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies, dismiss_monthly_card

SLOT_BOX=(548,720,88,28)


def slot_image(orange=True):
    """Light panel, dark part name, orange '+' and level digit as in the live relic tooltip."""
    image=np.full((1080,1920,3),213,np.uint8)
    x,y,_,_=SLOT_BOX
    image[y+6:y+22,x+4:x+50]=30
    if orange:
        image[y+10:y+18,x+60:x+68]=(20,140,240)
        image[y+6:y+22,x+74:x+82]=(20,140,240)
    return image


def slot_reader(name='躯干',digits='0',score=.999):
    def read(rect):
        x1,_,x2,_=rect
        if x2<=SLOT_BOX[0]+60:
            return [Word(name,(x1,rect[1],x2-x1,20),score)]
        if x1>=SLOT_BOX[0]+66:
            return [Word(digits,(x1,rect[1],x2-x1,20),score)]
        return []
    return read


def test_split_slot_rects_separate_dark_name_from_orange_level():
    name,digits=split_slot_rects(slot_image(),SLOT_BOX)
    assert name[2]<=SLOT_BOX[0]+60<=digits[0]+4
    assert digits[0]>=SLOT_BOX[0]+66 and digits[2]<=SLOT_BOX[0]+SLOT_BOX[2]
    assert split_slot_rects(slot_image(orange=False),SLOT_BOX) is None


def test_low_scored_spaced_slot_label_is_confirmed_by_independent_name_and_level():
    word=Word('躯干 + 0',SLOT_BOX,.91)
    output,trace=refine_detail_words([word],slot_image(),slot_reader())
    assert output==[Word('躯干+0',SLOT_BOX,.999)]
    assert trace[0]['accepted']['text']=='躯干+0'


def test_slot_label_re_read_disagreement_or_missing_ink_keeps_the_original():
    word=Word('躯干 + 0',SLOT_BOX,.91)
    for reader in (slot_reader(digits='1'),slot_reader(name='头部'),slot_reader(score=.9)):
        assert refine_detail_words([word],slot_image(),reader)[0]==[word]
    assert refine_detail_words([word],slot_image(orange=False),slot_reader())[0]==[word]


def test_disc_known_stat_label_below_threshold_is_re_read_not_trusted():
    label=Word('防御力',(984,559,62,22),.947)
    confirmed=Word('防御力',(984,560,62,20),.99)
    output,_=refine_disc_words([label],lambda rect:[confirmed])
    assert output==[confirmed]
    for other in ([Word('攻击力',(984,560,62,20),.99)],[]):
        assert refine_disc_words([label],lambda rect,other=other:other)[0]==[label]


def test_disc_unknown_label_below_threshold_is_never_re_read():
    word=Word('防御',(984,559,62,22),.9)
    assert refine_disc_words([word],lambda rect:[Word('防御力',(984,560,62,20),.99)])[0]==[word]


def reread_ui(words,reread):
    session=SimpleNamespace(ocr_region=Mock(return_value=reread))
    ui=UI(session,'zzz',Mock());ui.words=words
    return ui,session


def test_reread_targets_uses_the_tight_field_only_when_the_screen_read_is_weak():
    strong=Word('等级Lv.60',(1586,35,132,34),.983)
    ui,session=reread_ui([strong],[])
    assert ui.reread_targets('等级Lv[.]60',(1550,15,1770,90),(1580,30,1725,72))==[strong]
    session.ocr_region.assert_not_called()
    again=Word('等级 Lv.60',(1586,35,132,34),.998)
    ui,session=reread_ui([Word('等级 Ly.60',(1588,33,126,28),.919)],[again])
    found=ui.reread_targets('等级Lv[.]60',(1550,15,1770,90),(1580,30,1725,72))
    assert found==[again]
    session.ocr_region.assert_called_once_with((1580,30,1725,72))


def test_reread_targets_never_resolves_ambiguity_or_accepts_a_different_value():
    ui,_=reread_ui([],[Word('100',(1556,317,38,24),.99)])
    assert ui.reread_targets('400',(1450,300,1650,360),(1535,310,1605,350))==[]
    twice=[Word('400',(1540,320,50,26),.99),Word('400',(1600,320,50,26),.99)]
    ui,session=reread_ui(twice,[])
    assert ui.reread_targets('400',(1450,300,1650,360),(1535,310,1605,350))==twice
    session.ocr_region.assert_not_called()
    ui,_=reread_ui([],[Word('400',(1540,320,50,26),.99),Word('400',(1560,320,50,26),.99)])
    assert ui.reread_targets('400',(1450,300,1650,360),(1535,310,1605,350))==[]


def test_monthly_card_amount_tolerates_the_currency_icon_read_as_a_glyph():
    words=[Word('+今日到账',(730,420,124,34),.99),Word('月卡剩余7天',(732,585,164,42),1.0),
           Word('7×90',(766,623,88,44),.976)]
    session=SimpleNamespace(click=Mock(),evidence=Mock())
    ui=UI(session,'zzz',Mock());ui.words=words
    assert dismiss_monthly_card(ui)
    session.click.assert_called_once_with(words[1])
    ui.words=words[:2]+[Word('×900',(766,623,88,44),.99)]
    assert not dismiss_monthly_card(ui)


def test_snack_destination_accepts_the_v6_checkin_spelling_only_with_the_npc():
    world=[Word('功能导览',(1700,50,120,40),.99)]
    for checkin in ('CHECKIN','CHECKN','CHECK'):
        words=world+[Word('吼吼先生',(990,80,86,24),.99),Word(checkin,(1262,166,234,50),1.0)]
        session=SimpleNamespace(ocr_region=Mock(return_value=[]))
        ui=UI(session,'zzz',Mock());ui.words=words;ui.world=lambda:True
        assert ZZZDailies(ui,SimpleNamespace()).snack_destination(), checkin
        ui.words=world+[Word(checkin,(1262,166,234,50),1.0)]
        assert not ZZZDailies(ui,SimpleNamespace()).snack_destination()
    ui.words=world+[Word('吼吼先生',(990,80,86,24),.99),Word('CHECKOUT',(1262,166,234,50),1.0)]
    assert not ZZZDailies(ui,SimpleNamespace()).snack_destination()


def test_weak_decorative_result_title_needs_its_tight_re_read_before_leaving():
    buttons=[Word('再来一次',(1316,1010,114,36),1.0),Word('完成',(1668,1008,64,38),1.0)]
    weak=Word('挑战结果',(730,166,456,105),.871)
    ui,session=reread_ui([weak]+buttons,[Word('挑战结果',(726,162,460,110),.99)])
    assert ui.zzz_leftover_settlement()==buttons[1]
    session.ocr_region.assert_called_once_with((724,160,1192,277))
    ui,_=reread_ui([weak]+buttons,[])
    assert ui.zzz_leftover_settlement() is None
    ui,_=reread_ui([weak]+buttons,[Word('挑战失败',(726,162,460,110),.99)])
    assert ui.zzz_leftover_settlement() is None


def test_reread_below_threshold_is_never_accepted():
    weak=Word('等级 Ly.60',(1588,33,126,28),.919)
    ui,_=reread_ui([weak],[Word('等级Lv.60',(1580,30,145,42),.9)])
    assert ui.reread_targets('等级Lv[.]60',(1550,15,1770,90),(1580,30,1725,72))==[]
    title=Word('挑战结果',(728,166,456,105),.932)
    buttons=[Word('再来一次',(1316,1010,114,36),1.0),Word('完成',(1668,1008,64,38),1.0)]
    ui,session=reread_ui([title]+buttons,[])
    session.ocr_region.side_effect=lambda rect,**kw:[] if kw else [Word('挑战结果',(724,160,468,117),.8947)]
    assert ui.zzz_leftover_settlement() is None   # one weak re-read alone is never enough


@pytest.mark.parametrize('crops,sure',[
    ([('挑战结果',.91)]*4,True),                      # the screen and its crops agree (user 2026-11-11)
    ([('挑战结果',.91)],False),                       # too few agreeing readings
    ([('挑战结果',.91)]*3+[('挑战失败',.9)],False),     # any other text stops it
    ([('挑战结果',.84)]*4,False),                      # agreeing but unsure
])
def test_weak_anchor_needs_agreeing_crops(crops,sure):
    title=Word('挑战结果',(728,166,456,105),.932)
    buttons=[Word('再来一次',(1316,1010,114,36),1.0),Word('完成',(1668,1008,64,38),1.0)]
    readings=iter(crops)
    def ocr_region(rect,threshold=.95):
        if threshold>=.95:
            return []                                   # the calibrated tight re-read finds nothing sure
        text,score=next(readings,(None,0))
        return [Word(text,rect,score)] if text and score>=threshold else []
    ui=UI(SimpleNamespace(ocr_region=ocr_region),'zzz',Mock());ui.words=[title]+buttons
    assert (ui.zzz_leftover_settlement() is not None)==sure
