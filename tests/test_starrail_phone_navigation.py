from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from game_hub.native.session import Attention,Word
from game_hub.native.ui import UI
from game_hub.native.starrail import StarRail


@pytest.mark.parametrize('task,label,title',[
    ('assignments','委托','委托'),('pass','无名勋礼','无名勋礼'),('daily','指南','星际和平指南')])
def test_phone_navigation_prefers_verified_unique_text_over_theme_template(task,label,title):
    state=[[Word(label,(1430,653,100,30),.99)]]
    s=SimpleNamespace(read=lambda:state[0],template=Mock(side_effect=AssertionError('text is enough')),
                      sleep=Mock(),white_symbol=Mock(),click=Mock())
    s.click.side_effect=lambda _:state.__setitem__(0,[Word(title,(100,40,300,30),.99),Word('每日实训',(100,80,150,30),.99)])
    op=StarRail(UI(s,'starrail',Mock()));op.phone=Mock()
    op.enter(task)
    assert s.click.call_args.args[0].text==label
    s.template.assert_not_called();s.white_symbol.assert_not_called()


def test_mail_silhouette_fallback_is_scoped_and_rechecks_mailbox_title():
    state=[[]];glyph=Word('mail',(1847,260,36,26),.99)
    s=SimpleNamespace(read=lambda:state[0],template=Mock(return_value=[]),sleep=Mock(),
                      white_symbol=Mock(return_value=[glyph]),click=Mock())
    s.click.side_effect=lambda _:state.__setitem__(0,[Word('邮箱',(100,40,100,30),.99)])
    op=StarRail(UI(s,'starrail',Mock()));op.phone=Mock()
    op.enter('email')
    s.white_symbol.assert_called_once_with('sr_email_phone_glyph',(1820,200,1910,330),threshold=.96)
    s.click.assert_called_once_with(glyph)


def test_duplicate_phone_text_never_clicks_a_guessed_tile():
    words=[Word('委托',(1400,600,100,30),.99),Word('委托',(1600,600,100,30),.99)]
    s=SimpleNamespace(read=lambda:words,click=Mock(),template=Mock())
    op=StarRail(UI(s,'starrail',Mock()));op.phone=Mock()
    with pytest.raises(Attention,match='无法唯一定位'):op.enter('assignments')
    s.click.assert_not_called();s.template.assert_not_called()


def test_tinted_mail_glyph_still_requires_exact_scoped_template_and_mailbox():
    state=[[]];glyph=Word('mail',(1849,260,36,26),.97)
    def template(name,region,**kwargs):
        if name=='sr_email':return []
        assert name=='sr_email_phone_glyph' and region==(1820,200,1910,330) and kwargs=={'threshold':.95}
        return [glyph]
    s=SimpleNamespace(read=lambda:state[0],template=template,sleep=Mock(),
                      white_symbol=Mock(return_value=[]),click=Mock())
    s.click.side_effect=lambda _:state.__setitem__(0,[Word('邮箱',(100,40,100,30),.99)])
    op=StarRail(UI(s,'starrail',Mock()));op.phone=Mock();op.enter('email')
    s.click.assert_called_once_with(glyph)


def test_survival_tab_badge_fallback_is_scoped_and_rechecks_destination():
    state=[[Word('星际和平指南',(100,30,250,30),.99),Word('每日实训',(100,80,150,30),.99)]]
    tab=Word('survival lower',(452,202,58,40),.99)
    def template(name,region,**kwargs):
        assert region==(250,120,1100,280)
        if name=='sr_survival_index':return []
        assert name=='sr_survival_index_lower' and kwargs=={'threshold':.9}
        return [tab]
    s=SimpleNamespace(read=lambda:state[0],template=template,click=Mock(),sleep=Mock())
    s.click.side_effect=lambda _:state.__setitem__(0,[Word('生存索引',(100,80,150,30),.99)])
    op=StarRail(UI(s,'starrail',Mock()));op.phone=Mock(side_effect=AssertionError('already in guide'))
    op.u.read();op._open_survival_index()
    s.click.assert_called_once_with(tab)


def test_pass_notification_badge_crop_requires_title_and_destination():
    reward=[False];calls=[]
    def read():
        return [Word('无名勋礼',(100,35,150,30),.99),
                Word('奖励' if reward[0] else '任务',(100,75,100,30),.99),
                Word('解锁无名客的荣勋' if reward[0] else '追踪',(1450,900 if reward[0] else 400,250,30),.99)]
    tab=Word('reward-lower',(841,64,54,30),.99)
    def template(name,region,threshold):
        calls.append((name,region,threshold))
        return [tab] if name=='sr_pass_tab_1_lower' else []
    s=SimpleNamespace(read=read,template=template,click=Mock(),sleep=Mock(),evidence=Mock())
    s.click.side_effect=lambda _:reward.__setitem__(0,True)
    u=UI(s,'starrail',Mock());u.reward_popup=lambda:False
    op=StarRail(u);op.enter=Mock();op.battle_pass()
    assert calls==[('sr_pass_tab_1',(750,0,1150,150),.85),('sr_pass_tab_1_lower',(750,0,1150,150),.93)]
    s.click.assert_called_once_with(tab)
