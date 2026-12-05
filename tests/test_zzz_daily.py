from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies


def fixture(words):
    session=SimpleNamespace(read=lambda:words,click=Mock(),key=Mock(),evidence=Mock(),
                            ocr_region=Mock(return_value=[]))
    ui=UI(session,'zzz',Mock())
    ui.words=words
    operation=ZZZDailies(ui,SimpleNamespace())
    operation.guide=Mock()
    return operation,session


def test_new_shortcut_grid_needs_all_independent_tiles_and_selects_only_video_store():
    words=[Word('六分街',(1800,312,80,34),.99),Word('录像店',(1164,872,84,34),.99),
           Word('HIA俱乐部',(1740,872,140,34),.99),Word('报刊亭',(184,1030,60,28),.99)]
    operation,session=fixture(words)
    assert operation.shortcuts_page()
    operation.u.wait=Mock(side_effect=Attention('stop before teleport'))
    with pytest.raises(Attention,match='stop before teleport'):
        operation.shop_via_map()
    session.click.assert_called_once_with(words[1])
    for missing in range(4):
        operation.u.words=[w for i,w in enumerate(words) if i!=missing]
        assert not operation.shortcuts_grid()


def test_back_world_leaves_known_grid_and_map_without_selecting_a_destination():
    grid=[Word('六分街',(1800,312,80,34),.99),Word('录像店',(1164,872,84,34),.99),
          Word('HIA俱乐部',(1740,872,140,34),.99),Word('报刊亭',(184,1030,60,28),.99)]
    map_words=[Word('快捷导航',(1526,35,110,34),.99),Word('区域信息',(1408,135,106,33),.99)]
    frames=[grid,map_words,[Word('world',(0,0,10,10))]]
    s=SimpleNamespace(read=lambda:frames[0],key=Mock(),click=Mock())
    s.key.side_effect=lambda _:frames.pop(0)
    ui=UI(s,'zzz',Mock());ui.world=lambda:any(w.text=='world' for w in ui.words)
    ui.back_world()
    assert [call.args for call in s.key.call_args_list]==[(0x1B,),(0x1B,)]
    s.click.assert_not_called()


def test_back_world_leaves_unprocessed_zzz_settlement_only_via_finish():
    settlement=[Word('挑战结果',(780,180,400,90),.99),Word('完成',(1680,1010,70,34),.99),
                Word('再来一次',(1320,1010,110,34),.99)]
    frames=[settlement,[Word('world',(0,0,10,10))]]
    s=SimpleNamespace(read=lambda:frames[0],key=Mock(),click=Mock(side_effect=lambda w:frames.pop(0)),evidence=Mock())
    ui=UI(s,'zzz',Mock());ui.world=lambda:any(w.text=='world' for w in ui.words)
    ui.back_world()
    s.click.assert_called_once_with(settlement[1])
    s.key.assert_not_called()


def test_ready_accepts_leftover_zzz_settlement_without_clicking():
    settlement=[Word('挑战结果',(780,180,400,90),.99),Word('完成',(1680,1010,70,34),.99),
                Word('再来一次',(1320,1010,110,34),.99)]
    s=SimpleNamespace(read=lambda:settlement,key=Mock(),click=Mock(),evidence=Mock(),sleep=Mock())
    ui=UI(s,'zzz',Mock())
    ui.world=lambda:False
    ui.ready()
    s.click.assert_not_called();s.key.assert_not_called()


def test_auto_dismantle_notice_is_acknowledged_only_with_both_anchors():
    from game_hub.native.zzz_daily import dismiss_auto_dismantle_notice
    notice=Word('该驱动盘已自动拆解',(828,508,264,33),.998);confirm=Word('确认',(952,611,54,32),1.0)
    for words,expected in (([notice,confirm],True),([notice],False),([confirm],False),
                           ([Word('该驱动盘已自动拆解',(828,508,264,33),.9),confirm],False)):
        s=SimpleNamespace(click=Mock(),evidence=Mock())
        ui=UI(s,'zzz',Mock());ui.words=words
        assert dismiss_auto_dismantle_notice(ui) is expected
        assert s.click.call_count==int(expected)
        if expected:s.click.assert_called_once_with(confirm)


def test_back_world_acknowledges_notice_after_leaving_leftover_settlement():
    settlement=[Word('挑战结果',(780,180,400,90),.99),Word('完成',(1680,1010,70,34),.99),
                Word('再来一次',(1320,1010,110,34),.99)]
    notice=[Word('该驱动盘已自动拆解',(828,508,264,33),.998),Word('确认',(952,611,54,32),1.0)]
    frames=[settlement,notice,[Word('world',(0,0,10,10))]]
    s=SimpleNamespace(read=lambda:frames[0],key=Mock(),click=Mock(side_effect=lambda w:frames.pop(0)),
                      evidence=Mock(),sleep=Mock())
    ui=UI(s,'zzz',Mock());ui.world=lambda:any(w.text=='world' for w in ui.words)
    ui.back_world()
    assert [call.args[0].text for call in s.click.call_args_list]==['完成','确认']
    s.key.assert_not_called()


def test_back_world_waits_through_loading_screen_after_leaving_zzz_settlement():
    settlement=[Word('挑战结果',(780,180,400,90),.99),Word('完成',(1680,1010,70,34),.99),
                Word('再来一次',(1320,1010,110,34),.99)]
    loading=[Word('No.56',(294,948,84,28),.999),Word('COMBAT',(298,976,82,22),.99)]
    frames=[settlement]
    s=SimpleNamespace(read=lambda:frames[0],key=Mock(),evidence=Mock(),sleep=Mock(),template=Mock(return_value=[]))
    def click(word):
        frames[:]=[loading]
    s.click=Mock(side_effect=click)
    reads=[0]
    def read():
        if frames[0] is loading:
            reads[0]+=1
            if reads[0]>12:frames[:]=[[Word('world',(0,0,10,10))]]
        return frames[0]
    s.read=read
    ui=UI(s,'zzz',Mock());ui.world=lambda:any(w.text=='world' for w in ui.words)
    ui.back_world()
    assert reads[0]>=12
    s.key.assert_not_called()


def test_back_world_leaves_failed_result_page_via_exit_only():
    failed=[Word('挑战结果',(780,180,400,90),.9),Word('退出',(1690,1015,70,34),.99)]
    frames=[failed,[Word('world',(0,0,10,10))]]
    s=SimpleNamespace(read=lambda:frames[0],key=Mock(),click=Mock(side_effect=lambda w:frames.pop(0)),
                      evidence=Mock(),sleep=Mock())
    ui=UI(s,'zzz',Mock());ui.world=lambda:any(w.text=='world' for w in ui.words)
    ui.back_world()
    s.click.assert_called_once_with(failed[1])
    s.key.assert_not_called()
    both=failed+[Word('再来一次',(1320,1010,110,34),.99)]
    ui.words=both
    assert ui.zzz_failed_result_exit() is None


def test_shop_success_greeting_can_be_split_but_still_needs_bound_confirmation():
    words=[Word('丁尼广进，',(816,508,152,35),.99),Word('生意兴隆！',(952,508,140,35),.99),
           Word('确认',(952,613,54,30),.99)]
    operation,session=fixture(words)
    assert operation.shop_success()
    for missing in range(3):
        operation.u.words=[w for i,w in enumerate(words) if i!=missing]
        assert not operation.shop_success()
    session.key.assert_not_called();session.click.assert_not_called()


def test_snack_destination_recovers_truncated_name_and_missing_stylized_sign():
    operation,session=fixture([Word('吼吼先',(994,81,62,20),.98)])
    operation.u.world=Mock(return_value=True)
    session.ocr_region.side_effect=lambda rect: [
        Word('吼吼先生' if rect==(990,80,1076,104) else 'CHECK IN',
             (rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),
             .9925 if rect==(990,80,1076,104) else .9174)]
    assert operation.snack_destination()
    session.key.assert_not_called();session.click.assert_not_called()


def test_snack_destination_requires_world_full_name_and_independent_checkin():
    operation,session=fixture([])
    operation.u.world=Mock(return_value=False)
    assert not operation.snack_destination()
    session.ocr_region.assert_not_called()
    operation.u.world.return_value=True
    session.ocr_region.return_value=[Word('吼吼先',(994,81,62,20),.999)]
    assert not operation.snack_destination()
    session.ocr_region.return_value=[Word('吼吼先生',(994,81,78,20),.94)]
    assert not operation.snack_destination()
    session.key.assert_not_called();session.click.assert_not_called()


def test_daily_destination_binds_title_progress_and_button_in_same_card():
    words=[Word('品尝1次咖啡',(842,480,146,34),.99),Word('进度：0/1',(832,434,138,28),.99),
           Word('前往',(936,855,56,30),.99),Word('进行一次刮刮乐、',(1166,482,190,28),.99),
           Word('进度：0/1',(1150,430,144,34),.99),Word('前往',(1258,853,56,32),.99)]
    operation,session=fixture(words)
    assert operation.go_card('signin') is False
    session.click.assert_called_once_with(words[-1])


def test_prepare_accepts_verified_open_guide_without_login_wait_or_input():
    words=[Word('日常',(950,160,80,30),.99),Word('训练',(1140,160,80,30),.99),
           Word('今日最大活跃度',(428,264,190,33),.99)]
    operation,session=fixture(words)
    operation.prepare()
    session.click.assert_not_called()
    session.key.assert_not_called()


def test_prepare_accepts_already_open_training_guide_without_input():
    words=[Word('日常',(956,162,64,38),.99),Word('训练',(1144,162,62,32),.99),
           Word('作战',(1332,162,64,38),.99),Word('实战模拟室',(232,476,142,28),.99),
           Word('区域巡防',(244,583,118,34),.99),Word('专业挑战室',(232,692,144,34),.99)]
    operation,session=fixture(words)
    operation.u.ready=Mock()
    operation.prepare()
    operation.u.ready.assert_not_called()
    session.key.assert_not_called();session.click.assert_not_called()


def test_prepare_dismisses_verified_monthly_card_then_accepts_world():
    monthly=[Word('+今日到账',(730,420,124,34),.99),
             Word('月卡剩余7天',(736,591,154,34),.99),
             Word('×90',(736,627,118,42),.99)]
    world=[Word('功能导览',(1700,50,120,40),.99)]
    state=[monthly]
    session=SimpleNamespace(
        read=lambda:state[0],click=Mock(side_effect=lambda _:state.__setitem__(0,world)),
        key=Mock(),evidence=Mock())
    ui=UI(session,'zzz',Mock())
    ui.words=monthly
    ui.ready=Mock()
    operation=ZZZDailies(ui,SimpleNamespace())
    operation.prepare()
    session.click.assert_called_once_with(monthly[1])
    session.evidence.assert_called_once_with('zzz-monthly-card-0')
    ui.ready.assert_called_once()


def test_cold_start_monthly_card_arriving_after_prepare_is_dismissed_in_ready():
    monthly=[Word('+今日到账',(730,422,124,34),.896537),
             Word('月卡剩余6天',(738,593,154,34),.995288),Word('×90',(736,627,118,42),.958757)]
    states=iter([[],monthly,[Word('功能导览',(1700,50,120,40),.99)]])
    session=SimpleNamespace(read=lambda:next(states),click=Mock(),key=Mock(),evidence=Mock(),sleep=Mock())
    ui=UI(session,'zzz',Mock());ui.reward_popup=lambda:False
    ui.world=lambda:any(w.text=='功能导览' for w in ui.words)
    ui.ready()
    session.click.assert_called_once_with(monthly[1])
    session.evidence.assert_called_once_with('zzz-monthly-card-ready')
    session.key.assert_not_called()


@pytest.mark.parametrize('missing',[0,1,2])
def test_monthly_card_requires_all_three_scoped_anchors(missing):
    from game_hub.native.zzz_daily import dismiss_monthly_card
    words=[Word('+今日到账',(730,422,124,34),.99),
           Word('月卡剩余6天',(738,593,154,34),.99),Word('×90',(736,627,118,42),.99)]
    operation,session=fixture([w for i,w in enumerate(words) if i!=missing])
    assert not dismiss_monthly_card(operation.u)
    session.click.assert_not_called()


def test_prepare_does_not_dismiss_incomplete_monthly_card():
    operation,session=fixture([Word('月卡剩余7天',(736,591,154,34),.99),
                               Word('×90',(736,627,118,42),.99)])
    operation.u.ready=Mock(side_effect=Attention('unknown'))
    with pytest.raises(Attention,match='unknown'):
        operation.prepare()
    session.click.assert_not_called()


@pytest.mark.parametrize('missing',[None,0,1,2,3])
def test_daily_can_leave_confirmed_disc_entry_without_starting_challenge(missing):
    words=[Word('奖励详情',(840,500,100,30),.99),Word('等级Lv.60',(1600,40,140,30),.99),
           Word('自动拆解',(160,1010,110,30),.99),Word('下一步',(1620,1010,110,30),.99)]
    words=[w for i,w in enumerate(words) if i!=missing]
    operation,session=fixture(words)
    operation.u.world=lambda:any(w.text=='功能导览' for w in operation.u.words)
    session.key.side_effect=lambda _:setattr(session,'read',lambda:[Word('功能导览',(1700,50,120,40),.99)])
    session.sleep=Mock()
    if missing is None:
        operation.prepare()
        session.key.assert_called_once_with(0x1B)
        session.click.assert_not_called()
    else:
        assert not operation.u.zzz_disc_entry()
        session.key.assert_not_called()


def test_daily_previously_completed_never_claims_or_goes_again():
    words=[Word('进行一次刮刮乐、',(1166,482,190,28),.99),Word('进度：1/1',(1150,430,144,34),.99),
           Word('前往',(1258,853,56,32),.99)]
    operation,session=fixture(words)
    assert '此前已完成' in operation.signin()
    session.click.assert_not_called()


@pytest.mark.parametrize('words',[
    [Word('进行一次刮刮乐、',(1166,482,190,28),.99),Word('进度：0/1',(832,434,138,28),.99)],
    [Word('进行一次刮刮乐、',(1166,482,190,28),.6)],
    [Word('进行一次刮刮乐、',(1166,482,190,28),.99)]*2,
])
def test_ambiguous_or_unbound_daily_never_clicks(words):
    operation,session=fixture(words)
    with pytest.raises(Attention):
        operation.go_card('signin')
    session.click.assert_not_called()


def coffee_words(drink='汀曼特调'):
    return [Word('汀曼大师',(910,800,98,33)),Word('不喝了',(1444,728,106,34)),
            Word('来杯'+drink+'！',(1446,569,222,36))]


def test_coffee_arrow_prefix_is_menu_and_low_confidence_saved_label_is_refined():
    words=coffee_words()
    words[-1]=Word('>来杯汀曼特调！',(1448,573,222,28),.941945)
    operation,session=fixture(words)
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    confirmed=Word('来杯「汀曼特调」！',(1480,575,190,30),.99)
    session.ocr_region.side_effect=lambda rect,**_:[confirmed] if rect==(1480,575,1670,605) else []
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention,match='missing reward'):
        operation.order_coffee()
    session.click.assert_called_once_with(confirmed)


@pytest.mark.parametrize('allowed,drink',[(False,'汀曼特调'),(True,'鲜萃红茶')])
def test_coffee_rejects_missing_permission_or_different_saved_drink(allowed,drink):
    operation,session=fixture(coffee_words(drink))
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=allowed)
    with pytest.raises(Attention):
        operation.order_coffee()
    session.click.assert_not_called()


def test_coffee_uses_only_saved_exact_choice_then_requires_actual_reward():
    words=coffee_words()
    operation,session=fixture(words)
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention,match='missing reward'):
        operation.order_coffee()
    session.click.assert_called_once_with(words[-1])


def test_coffee_menu_found_when_decline_row_is_misread_with_low_score():
    words=coffee_words()
    words[1]=Word('×不喝了',(1444,730,106,28),.869)
    operation,session=fixture(words)
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention,match='missing reward'):
        operation.order_coffee()
    session.click.assert_called_once_with(words[-1])


@pytest.mark.parametrize('row',[0,1])
def test_coffee_scoped_ocr_requires_exact_saved_choice_in_either_row(row):
    operation,session=fixture(coffee_words('打曼特调'))
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    rects=[(1480,575,1670,605),(1480,652,1670,682)]
    choice=Word('来杯汀曼特调！',(1480,rects[row][1],190,30),.952004)
    results=[[],[]]
    results[row]=[choice]
    session.ocr_region.side_effect=results
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention,match='missing reward'):
        operation.order_coffee()
    assert [call.args[0] for call in session.ocr_region.call_args_list]==rects
    session.click.assert_called_once_with(choice)


@pytest.mark.parametrize('results',[
    [[],[]],
    [[Word('来杯打曼特调！',(1480,575,190,30),.99)],[]],
    [[Word('来杯汀曼特调！',(1480,575,190,30),.949)],[]],
    [[Word('来杯汀曼特调！',(1480,575,190,30),.99)]]*2,
])
def test_coffee_scoped_ocr_never_buys_wrong_low_confidence_or_ambiguous_choice(results):
    operation,session=fixture(coffee_words('打曼特调'))
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    tight=iter(results)
    session.ocr_region.side_effect=lambda rect,**kw:(next(tight,[]) if not kw else []) if rect[0]==1480 and rect[1] in (575,652) else []
    with pytest.raises(Attention,match='保存饮品'):
        operation.order_coffee()
    session.click.assert_not_called()


@pytest.mark.parametrize('ending',['','，这里'])
def test_coffee_late_hour_greeting_advances_only_to_saved_choice(ending):
    greeting=Word('您好，这个时间还来点餐的人不多呢。想喝点什么，不论助眠还是提神'+ending,
                  (472,895,892,28),.995723)
    initial=[Word('汀曼大师',(912,802,96,29),.989724),greeting]
    operation,session=fixture(initial)
    states=iter([initial,coffee_words()])
    session.read=lambda:next(states)
    session.sleep=Mock()
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention,match='missing reward'):
        operation.order_coffee()
    assert [call.args[0] for call in session.click.call_args_list]==[greeting,coffee_words()[-1]]


@pytest.mark.parametrize('speaker',['汀曼大师','其他店员'])
def test_coffee_dialogue_content_does_not_matter_but_speaker_does(speaker):
    line=Word('今天也有很多新鲜饮品。',(472,895,500,28),.99)
    initial=[Word(speaker,(912,802,96,29),.99),line]
    operation,session=fixture(initial)
    # An unknown speaker is only re-observed (bounded); its line is never advanced.
    states=iter([initial,coffee_words()] if speaker=='汀曼大师' else [initial]*4)
    session.read=lambda:next(states)
    session.sleep=Mock()
    operation.c=SimpleNamespace(coffee='汀曼特调',allow_coffee_purchase=True)
    operation.u.wait=Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention):operation.order_coffee()
    if speaker=='汀曼大师':
        assert session.click.call_args_list[0].args[0]==line
        assert session.click.call_count==2
    else:session.click.assert_not_called()


def test_coffee_reward_cannot_be_confused_with_food_or_other_battery_amount():
    words=[Word('获得',(928,405,64,37)),Word('确认',(952,714,54,30)),
           Word('电量',(948,617,30,16)),Word('80',(948,587,30,20))]
    operation,_=fixture(words)
    assert operation.coffee_reward()
    operation.u.words=words[:-1]+[Word('60',(948,587,30,20))]
    assert not operation.coffee_reward()
    operation.u.words=words[:2]+[Word('食物',(948,617,30,16)),words[-1]]
    assert not operation.coffee_reward()


def test_snack_reveal_is_bounded_and_never_enters_redemption_or_share():
    operation,session=fixture([Word('点击盲盒，查看今天的卡片吧',(750,950,400,30))])
    session.sleep=Mock()
    with pytest.raises(Attention,match='三次'):
        operation.reveal_snack()
    assert session.click.call_count==3
    assert all('翻卡' in call.args[0].text for call in session.click.call_args_list)


def test_snack_reveal_waits_for_fading_reward_popup_before_deciding():
    reveal=[Word('点击盲盒，查看今天的卡片吧',(750,950,400,30))]
    reward=[Word('获得',(928,405,64,37)),Word('确认',(952,714,54,30))]
    operation,session=fixture(reveal)
    session.sleep=Mock()
    frames=iter([reveal,[],[],reward])
    operation.u.read=lambda:setattr(operation.u,'words',next(frames,reward))
    operation.finish_snack_reward=Mock(return_value='ok')
    assert operation.reveal_snack()=='ok'
    operation.finish_snack_reward.assert_called_once()


def test_finish_snack_card_accepts_actual_card_then_safe_return_not_missing_task_alone():
    words=[Word("Roarin'",(950,710,120,30)),Word('确定',(900,850,80,35)),
           Word('分享',(1780,920,80,35))]
    operation,session=fixture(words)
    operation.u.wait=Mock()
    operation.u.world=Mock(return_value=True)
    assert '未分享' in operation.finish_snack_card()
    session.click.assert_called_once_with(words[1])
    session.key.assert_called_once_with(0x1B)
    operation.u.words=[]
    with pytest.raises(Attention):
        operation.finish_snack_card()
    assert session.click.call_count==1


def test_already_selected_first_promoter_is_not_removed():
    words=[Word('选择宣传员',(104,1014,118,28)),Word('宣传风格',(60,236,80,28)),
           Word('换下',(1650,1010,80,30)),Word('蕾米埃尔',(584,389,84,27)),
           Word('蕾米埃尔',(60,135,128,39))]
    operation,session=fixture(words)
    operation.u.wait=Mock()
    operation.open_tapes=Mock(return_value='tapes')
    assert operation.select_first_promoter()=='tapes'
    session.click.assert_not_called()
    session.key.assert_called_once_with(0x1B)


def test_shop_does_not_start_with_missing_recommended_tape():
    words=[Word('经营状况',(1360,33,110,34)),Word('开始营业',(1614,956,110,34)),
           Word('盗洞奇兵',(1102,569,106,28)),Word('真相不止一个',(1336,569,154,28))]
    operation,session=fixture(words)
    with pytest.raises(Attention,match='三格'):
        operation.start_shop()
    session.click.assert_not_called()


def test_shop_success_may_auto_return_to_world():
    words=[Word('诚信经营，丁尼为本！',(814,508,278,33)),Word('确认',(952,613,54,30))]
    operation,session=fixture(words)
    operation.u.world=Mock(return_value=True)
    operation.u.wait=Mock(side_effect=lambda predicate,*_,**__:predicate() or pytest.fail('wrong state'))
    operation.u.back_world=Mock()
    assert '开始营业' in operation.finish_shop()
    session.click.assert_called_once_with(words[1])


def test_shop_unknown_confirm_never_clicks():
    operation,session=fixture([Word('确认',(1104,611,54,32)),Word('取消',(800,613,56,30))])
    with pytest.raises(Attention):
        operation.confirm_shop()
    session.click.assert_not_called()


def test_daily_node_requires_full_activity_and_same_bar_label():
    operation,session=fixture([Word('今日最大活跃度',(428,264,190,33)),
                               Word('400',(470,301,104,36)),
                               Word('400',(1450,740,120,35))])
    with pytest.raises(Attention):
        operation.daily()
    session.click.assert_not_called()


def test_mail_claim_never_clicks_delete_and_requires_reward():
    import numpy as np
    words=[Word('邮件',(180,35,80,35)),Word('全部领取',(150,1010,110,34)),
           Word('删除已读',(430,1010,110,34))]
    operation,session=fixture(words)
    session.image=np.zeros((1080,1920,3),dtype=np.uint8)
    session.image[1010:1044,150:260]=(0,220,220)
    operation.u.wait=Mock()
    operation.close_reward=Mock()
    operation.email()
    session.click.assert_called_once_with(words[1])
    operation.close_reward.assert_called_once()


def test_mail_disabled_claim_is_explicit_no_attachments_without_clicking():
    import numpy as np
    words=[Word('邮件',(180,35,80,35)),Word('全部领取',(150,1010,110,34)),
           Word('删除已读',(430,1010,110,34))]
    operation,session=fixture(words)
    session.image=np.zeros((1080,1920,3),dtype=np.uint8)
    session.image[1010:1044,150:260]=102
    operation.u.wait=Mock()
    assert '没有可领取附件' in operation.email()
    session.click.assert_not_called()
    session.evidence.assert_called_with('zzz-email-no-claimable-attachments')


@pytest.mark.parametrize('color',[(0,0,0),(255,255,255),(0,100,220),(70,70,70)])
def test_mail_unknown_claim_color_never_means_done_or_click(color):
    import numpy as np
    operation,session=fixture([])
    session.image=np.full((34,110,3),color,dtype=np.uint8)
    with pytest.raises(Attention,match='颜色无法确认'):
        operation.email_claim_enabled(Word('全部领取',(0,0,110,34)))
    session.click.assert_not_called()


def test_mail_lime_green_claim_is_enabled():
    import numpy as np
    operation,session=fixture([])
    image=np.zeros((34,110,3),dtype=np.uint8)
    image[8:22,10:100]=(0,189,148)  # BGR of the live lime-green label
    session.image=image
    assert operation.email_claim_enabled(Word('全部领取',(0,0,110,34)))


def test_mail_invalid_claim_region_is_not_clipped_into_a_done_state():
    import numpy as np
    operation,session=fixture([])
    session.image=np.full((34,110,3),102,dtype=np.uint8)
    with pytest.raises(Attention,match='区域无效'):
        operation.email_claim_enabled(Word('全部领取',(-1,0,110,34)))


def test_shop_dialog_retries_f_once_after_swallowed_first_press():
    operation,_=fixture([])
    presses=[]
    operation.interact=lambda *a,**k:presses.append(1)
    operation.u.world=Mock(return_value=True)
    outcomes=iter([Attention('等待画面超时：录像店经营对话'),None])
    def wait(*a,**k):
        result=next(outcomes)
        if result:raise result
    operation.u.wait=wait
    operation.open_shop_dialog()
    assert len(presses)==2
    outcomes=iter([Attention('x'),Attention('y')])
    presses.clear()
    with pytest.raises(Attention):operation.open_shop_dialog()
    assert len(presses)==2
