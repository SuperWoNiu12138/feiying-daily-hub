import json
from pathlib import Path

import numpy as np
import pytest

from game_hub.native.relic_reader import parse_relic
from game_hub.native.reward_screen import first_reward_card, reward_cards
from game_hub.native.reward_screen import RewardScreen
from game_hub.native.session import Attention, Word
from game_hub.native.rules import KeepRule, decide
from game_hub.native.config import NativeCatalog
from game_hub.native.config import NativeConfig
from game_hub.native.batch import WindowsBatchPort
from game_hub.service import Hub
from game_hub.store import Conflict, Store


def test_initial_focus_verifies_owner_and_releases_input_queue(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.session import Session
    current = [99]
    user = SimpleNamespace(
        ShowWindow=Mock(), SetForegroundWindow=Mock(),
        GetForegroundWindow=Mock(side_effect=lambda:current[0]),
        GetWindowThreadProcessId=Mock(return_value=20),
        AttachThreadInput=Mock(return_value=True),
        BringWindowToTop=Mock(side_effect=lambda _:current.__setitem__(0,42)), SwitchToThisWindow=Mock())
    kernel = SimpleNamespace(GetCurrentThreadId=Mock(return_value=10))
    monkeypatch.setattr('game_hub.native.session.last_input_time',lambda:-1e9)  # nobody at the keyboard
    monkeypatch.setattr('game_hub.native.session.ctypes.WinDLL',lambda name,**_:user if name=='user32' else kernel)
    monkeypatch.setattr('game_hub.native.session.window_pid',lambda _:123)
    session = object.__new__(Session)
    session.hwnd, session.pid, session.readonly = 42,123,False
    session.stopping=lambda:False
    session.deadline=float('inf')
    session.sleep=lambda _:None
    session.focus()
    assert user.AttachThreadInput.call_args_list == [((10,20,True),),((10,20,False),)]
    # The user authorized regaining foreground for active ordinary jobs.
    current[0]=99
    user.AttachThreadInput.reset_mock()
    session.check(input_action=True)
    assert current[0]==42
    assert user.AttachThreadInput.call_count==2
    # Failed foreground attempts still detach and report failure.
    user.BringWindowToTop.side_effect=None
    current[0]=99
    with pytest.raises(Attention,match='不在前台'):session.focus()
    assert user.AttachThreadInput.call_args_list[-1] == ((10,20,False),)
    user.AttachThreadInput.reset_mock()
    monkeypatch.setattr('game_hub.native.session.window_pid',lambda _:999)
    with pytest.raises(Attention,match='所属进程'):session.focus()
    user.AttachThreadInput.assert_not_called()
    session.readonly=True
    session.focus()
    user.AttachThreadInput.assert_not_called()


@pytest.mark.parametrize('readonly,foreground',[(False,99),(False,42),(True,99)])
def test_read_refocuses_before_capture_but_readonly_never_focuses(monkeypatch,readonly,foreground):
    monkeypatch.setattr('game_hub.native.session.last_input_time',lambda:-1e9)  # nobody at the keyboard
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native import session as session_module
    from game_hub.native.session import Session
    user=SimpleNamespace(GetForegroundWindow=Mock(return_value=foreground))
    library=Mock(return_value=user)
    monkeypatch.setattr(session_module,'ctypes',SimpleNamespace(WinDLL=library))
    session=object.__new__(Session)
    session.readonly=readonly
    session.hwnd=42
    session.stopping=lambda:False
    session.deadline=float('inf')
    events=[]
    session.focus=Mock(side_effect=lambda:events.append('focus'))
    session.controller=SimpleNamespace(post_screencap=Mock(
        side_effect=lambda:events.append('capture') or SimpleNamespace(succeeded=False)))
    session.wait=lambda job:job
    with pytest.raises(Attention,match='截屏失败'):
        session.read()
    assert events==(['focus','capture'] if not readonly and foreground!=42 else ['capture'])
    if readonly:
        library.assert_not_called()


def test_held_mouse_focus_loss_releases_before_refocus_and_fresh_capture(monkeypatch):
    monkeypatch.setattr('game_hub.native.session.last_input_time',lambda:-1e9)  # nobody at the keyboard
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native import session as session_module
    from game_hub.native.session import Session
    current=[99];events=[]
    user=SimpleNamespace(GetForegroundWindow=Mock(side_effect=lambda:current[0]))
    monkeypatch.setattr(session_module,'ctypes',SimpleNamespace(WinDLL=lambda *_,**__:user))
    monkeypatch.setattr('game_hub.native.session.window_pid',lambda _:123)
    session=object.__new__(Session)
    session.hwnd,session.pid,session.readonly,session._left_held=42,123,False,True
    session.stopping=lambda:False
    session.deadline=float('inf')
    def release():
        events.append('release');session._left_held=False
    session.release_left=Mock(side_effect=release)
    session.focus=Mock(side_effect=lambda:events.append('focus') or current.__setitem__(0,42))
    session.controller=SimpleNamespace(post_screencap=Mock(side_effect=lambda:events.append('capture') or SimpleNamespace(succeeded=False)))
    session.wait=lambda job:job
    with pytest.raises(Attention,match='截屏失败'):
        session.read()
    assert events==['release','focus','capture']
    assert not session._left_held


def test_startup_supply_is_claimed_before_ready_and_uid_is_not_ready():
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    supply=[Word('列车补给',(876,53,166,48)),Word('点击领取今日补给',(864,917,194,28)),
            Word('UID:123456',(30,1040,150,25))]
    reward=[Word('获得奖励',(800,200,250,50)),Word('点击空白处关闭',(750,900,350,40))]
    world=[Word('导航',(100,20,100,40))]
    state=[supply]; clicks=[]
    def click(word):
        clicks.append(word.text)
        state[0]=reward if word.text=='点击领取今日补给' else world
    session=SimpleNamespace(read=lambda:state[0],click=click,sleep=lambda _:None,
                            evidence=lambda _:None,white_symbol=lambda *a,**k:[])
    ui=UI(session,'starrail',lambda _:None)
    ui.ready()
    assert clicks==['点击领取今日补给','点击空白处关闭']
    state[0]=[Word('UID:123456',(30,1040,150,25))]
    with pytest.raises(Attention,match='未进入可操作画面'):ui.ready()
    assert len(clicks)==2
    state[0]=[Word('侵蚀隧洞',(104,51,102,32)),Word('挑战',(1616,966,56,32))]
    ui.ready()
    state[0]=[Word('挑战成功',(800,200,250,40)),Word('退出关卡',(600,960,150,40))]
    ui.ready()
    state[0]=[Word('队伍',(94,41,56,26)),Word('快速编队',(1266,968,102,32)),Word('开始挑战',(1622,966,106,34))]
    ui.ready()
    assert len(clicks)==2


def test_daily_guide_already_active_does_not_wait_for_inactive_icon():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.ui import UI
    from game_hub.native.starrail import StarRail
    state=['phone'];reads=[0];clicks=[]
    def read():
        if state[0]=='phone':return [Word('开拓等级',(100,100,100,30))]
        reads[0]+=1
        words=[Word('星际和平指南',(104,41,114,22))]
        return words if reads[0]==1 else words+[Word('每日实训',(102,65,104,28))]
    def template(name,*a,**k):
        assert name=='sr_guide','active daily tab must not require an inactive template'
        return [Word('guide',(400,400,70,70))]
    def click(word):clicks.append(word.text);state[0]='guide'
    session=SimpleNamespace(read=read,template=template,click=click,sleep=lambda _:None,white_symbol=lambda *a,**k:[])
    StarRail(UI(session,'starrail',lambda _:None)).enter('daily')
    assert clicks==['guide']


def test_real_gold_claim_is_enabled_and_gray_mail_is_disabled():
    import cv2
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    from game_hub.native.starrail import StarRail
    for kind,expected in [('gold',True),('disabled',False)]:
        image=cv2.imread(str(Path(__file__).parent/'fixtures'/f'starrail-claim-{kind}.png'))
        session=SimpleNamespace(image=image)
        operation=StarRail(UI(session,'starrail',lambda _:None))
        assert operation.button_enabled(Word('claim',(0,0,image.shape[1],image.shape[0]))) is expected


def test_assignments_claim_accepts_ocr_plus_and_redispatches_existing_selection():
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    from game_hub.native.starrail import StarRail
    state=['claim'];clicks=[];evidence=[]
    def read():
        if state[0]=='claim':
            return [Word('委托',(50,40,100,40)),Word('+领取奖励',(1420,910,160,40)),
                    Word('进行中',(500,300,80,30))]
        if state[0]=='again':
            return [Word('委托',(50,40,100,40)),Word('再次派遣',(1400,910,160,40))]
        return [Word('委托',(50,40,100,40)),Word('进行中',(500,300,80,30))]
    def click(word):
        clicks.append(word.text)
        state[0]='again' if state[0]=='claim' else 'done'
    session=SimpleNamespace(read=read,click=click,evidence=evidence.append)
    ui=UI(session,'starrail',lambda _:None)
    ui.reward_popup=lambda:False
    operation=StarRail(ui);operation.enter=lambda _:None
    operation.button_enabled=lambda _:True
    assert '当前委托在派遣中' in operation.assignments()
    assert clicks==['+领取奖励','再次派遣']
    assert evidence==['assignments-before','assignments-claim-0',
                      'assignments-redispatch-1','assignments-complete']


def test_assignments_disabled_claim_reports_no_mature_reward_without_clicking():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.ui import UI
    from game_hub.native.starrail import StarRail
    session=SimpleNamespace(
        read=lambda:[Word('委托',(50,40,100,40)),Word('领取奖励',(1420,910,160,40)),
                     Word('进行中',(500,300,80,30))],
        click=Mock(),evidence=lambda _:None)
    ui=UI(session,'starrail',lambda _:None)
    ui.reward_popup=lambda:False
    operation=StarRail(ui);operation.enter=lambda _:None
    operation.button_enabled=lambda _:False
    assert '暂无可领取奖励' in operation.assignments()
    session.click.assert_not_called()


def test_pass_partial_claim_label_is_clicked_and_pending_claim_cannot_report_done():
    from types import SimpleNamespace
    from game_hub.native.ui import UI
    from game_hub.native.starrail import StarRail
    state=['claim']; clicks=[]
    title=Word('任务',(100,70,80,30))
    def read():
        if state[0]=='claim':return [title,Word('键领取',(1654,901,80,30))]
        if state[0]=='pending':return [title,Word('领取',(1600,400,90,30))]
        if state[0]=='done':return [title,Word('追踪',(1600,400,90,30))]
        return [Word('奖励',(100,70,80,30)),Word('解锁无名客的荣勋',(1600,900,250,30))]
    def click(word):
        clicks.append(word.text)
        state[0]='done' if word.text=='键领取' else 'reward'
    session=SimpleNamespace(read=read,click=click,sleep=lambda _:None,evidence=lambda _:None,
                            template=lambda *a,**k:[Word('reward-tab',(850,30,80,50))])
    ui=UI(session,'starrail',lambda _:None)
    ui.reward_popup=lambda:False
    operation=StarRail(ui);operation.enter=lambda _:None
    operation.button_enabled=lambda _:True
    operation.battle_pass()
    assert clicks==['键领取','reward-tab']
    state[0]='pending';clicks.clear()
    with pytest.raises(Attention,match='仍有领取按钮'):operation.battle_pass()
    assert clicks==[]


@pytest.fixture
def native(tmp_path):
    store=Store(tmp_path/'data')
    exe=tmp_path/'Game.exe';exe.write_bytes(b'fixture')
    return store,NativeConfig(game='starrail',game_path=str(exe),window_title='Fixture',tasks=['email'])


def fixture_words():
    return [Word(**x) for x in json.loads((Path(__file__).parent/'fixtures/starrail-settlement-detail.json').read_text(encoding='utf8'))]


def test_real_settlement_detail_reads_flat_and_percentage_stats():
    item=parse_relic(fixture_words(),locked=False,discarded=False)
    assert item.complete and item.confidence>=.95
    assert (item.set_name,item.slot,item.main)==('戏梦点星的伶人','手部','攻击力')
    assert item.subs=={'生命值':38,'暴击伤害':5.8,'效果抵抗':3.4,'击破特攻':5.8}
    assert item.all_substats_revealed
    assert decide(item,[KeepRule(name='速度双暴',sets=[item.set_name],required=['速度'],any_of=['暴击率','暴击伤害'],minimum_matches=2)],True).action=='discard'


def test_unrecognized_row_or_missing_value_never_discard():
    for words in [
        [Word('未知词条',w.box,w.score) if w.text=='生命值' else w for w in fixture_words()],
        [w for w in fixture_words() if w.text!='38'],
        [Word(w.text,w.box,.8) if w.text=='38' else w for w in fixture_words()],
    ]:
        item=parse_relic(words,locked=False,discarded=False)
        assert decide(item,[KeepRule(name='速度',required=['速度'])],True).action=='review'


def test_detail_refinement_needs_strict_same_value_and_preserves_unknown():
    from game_hub.native.relic_reader import refine_detail_words
    words=[Word(**w) for w in json.loads((Path(__file__).parent/'fixtures/starrail-relic-low-number.json').read_text(encoding='utf8'))]
    original=next(w for w in words if w.text=='4.3%')
    def crop(text,score):
        return lambda rect:[Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
    refined,_=refine_detail_words(words,None,crop('4.3%',.999))
    assert next(w for w in refined if w.box[1]==original.box[1]+2).score>=.95
    for text,score in [('4.8%',.999),('4.3%',.94)]:
        refined,_=refine_detail_words(words,None,crop(text,score))
        item=parse_relic(refined,locked=False,discarded=False)
        assert decide(item,[KeepRule(name='速度',required=['速度'])],True).action=='review'
    words=[Word(**w) for w in json.loads((Path(__file__).parent/'fixtures/starrail-relic-icon-prefix.json').read_text(encoding='utf8'))]
    refined,_=refine_detail_words(words,None,crop('生命值（+3可激活）',.999))
    assert parse_relic(refined,locked=False,discarded=False).complete
    refined,_=refine_detail_words(words,None,crop('未知词条（+3可激活）',.999))
    assert not parse_relic(refined,locked=False,discarded=False).complete


def test_inactive_label_box_reaching_icon_column_without_glyph_is_reread():
    # 2026-11-09 relic 9: '攻击力（+3可激活）' boxed from x=802 (icon column)
    # without a '?' scored .947 on most frames, so the pre-mark re-read failed.
    from game_hub.native.relic_reader import refine_detail_words
    words=[Word(**w) for w in json.loads((Path(__file__).parent/'fixtures/sr-relic-inactive-no-icon-20261109.json').read_text(encoding='utf8'))]
    words=[Word('躯干+0',w.box,.997) if w.text=='躯干 + 0' else w for w in words]
    assert parse_relic(words,locked=False,discarded=False).confidence<.95
    rects=[]
    def crop(text,score):
        def read(rect):
            rects.append(rect)
            return [Word(text,(rect[0],rect[1],rect[2]-rect[0],rect[3]-rect[1]),score)]
        return read
    refined,_=refine_detail_words(words,None,crop('攻击力（+3可激活）',.999))
    item=parse_relic(refined,locked=False,discarded=False)
    assert item.complete and item.confidence>=.95 and rects and all(r[0]==832 for r in rects)
    assert item.subs=={'生命值':33.0,'生命值%':3.8,'防御力%':5.4,'攻击力':19.0}
    for text,score in [('生命值（+3可激活）',.999),('攻击力（+3可激活）',.94),('攻击力',.999)]:
        refined,_=refine_detail_words(words,None,crop(text,score))
        assert parse_relic(refined,locked=False,discarded=False).confidence<.95


def test_wrong_set_or_slot_and_unknown_icon_are_protected():
    for words in [[Word('晨昏交界的翔鹰',w.box,w.score) if w.text=='戏梦点星的伶人' else w for w in fixture_words()],
                  [w for w in fixture_words() if w.text!='戏梦点星的伶人' and not w.text.startswith('二件套')],
                  [Word('头部+0',w.box,w.score) if w.text=='手部+0' else w for w in fixture_words()]]:
        with pytest.raises(Attention):parse_relic(words,locked=False,discarded=False)
    item=parse_relic(fixture_words(),locked=False,discarded=False,states_reliable=False)
    assert not item.complete
    assert decide(item,[KeepRule(name='速度',required=['速度'])],True).action=='review'


def test_grey_plus_three_stat_counts_as_the_fourth_substat():
    words=[Word(**x) for x in json.loads((Path(__file__).parent/'fixtures/starrail-settlement-hidden.json').read_text(encoding='utf8'))]
    item=parse_relic(words,locked=False,discarded=False)
    assert item.complete and item.all_substats_revealed and len(item.subs)==4
    assert '击破特攻' in item.subs
    assert item.subs['攻击力']==16 and item.subs['攻击力%']==3.4
    # Same fingerprint as when the grey stat was ignored: saved records still match.
    assert item.fingerprint.startswith('bcffe83da362')
    assert decide(item,[KeepRule(name='击破',required=['击破特攻'])]).action=='lock'
    assert decide(item,[KeepRule(name='速度',required=['速度'])]).action=='discard'


def test_starrail_ignores_saved_partial_discard_switch_for_unrevealed_relics():
    words=[Word(**x) for x in json.loads((Path(__file__).parent/'fixtures/starrail-settlement-hidden.json').read_text(encoding='utf8'))]
    item=parse_relic(words,locked=False,discarded=False).model_copy(update={'all_substats_revealed':False})
    rules=[KeepRule(name='速度',required=['速度'])]
    assert decide(item,rules,True,game='starrail').action=='review'
    assert decide(item,rules,True,game='zzz').action=='discard'


def test_reward_card_geometry_requires_continuous_known_grid():
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    for i in range(9):
        x,y=547+i%7*120,506+i//7*120
        image[y:y+3,x:x+106]=[114,173,210]
    assert [w.text for w in reward_cards(image)]==[f'{i//7}:{i%7}' for i in range(9)]
    image[506:509,667:773]=0
    with pytest.raises(Attention,match='不连续'):reward_cards(image)


def test_actual_multi_batch_scroll_panel_uses_shifted_first_row():
    import cv2
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[380:650,530:1400]=cv2.imread(str(Path(__file__).parent/'fixtures/starrail-multi-rewards.png'))
    cards=reward_cards(image)
    assert len(cards)>=10 and cards[0].text=='0:0'
    assert cards[0].box[1] in range(393,401)
    underline_y=cards[0].box[1]+103+120
    for x in (547,667):
        image[underline_y:underline_y+10,x:x+106]=[114,173,210]
    assert len(reward_cards(image))>=10
    scrolled=image.copy()
    scrolled[385:650,1380:1390]=0
    scrolled[450:520,1382:1386]=200
    with pytest.raises(Attention,match='已滚动'):reward_cards(scrolled)
    # Cropping off the first row cannot silently start enumeration at row two.
    image[380:520]=0
    with pytest.raises(Attention,match='首行'):reward_cards(image)


def test_first_reward_card_does_not_depend_on_the_rarity_underline():
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[499:502,547:653]=[114,173,210]
    # The panel's highlight: the underline's middle row overexposed, a bright gap around it.
    highlighted=np.full_like(image,70)
    highlighted[499,547:653]=[129,182,212]
    highlighted[500,547:653]=[140,206,245]
    highlighted[501,547:653]=[83,119,138]
    for frame in (image,highlighted,np.zeros_like(image)):
        card=first_reward_card(frame)
        assert card.text=='0:0' and card.box==(547,396,106,106)
    for top in (396,403):  # both panel layouts seen in real settlements
        assert top<=card.box[1]+card.box[3]//2<top+106


def test_first_reward_card_still_refuses_a_scrolled_list_or_wrong_size():
    scrolled=np.zeros((1080,1920,3),dtype=np.uint8)
    scrolled[450:520,1383:1387]=255
    with pytest.raises(Attention,match='已滚动'):first_reward_card(scrolled)
    with pytest.raises(Attention,match='尺寸'):first_reward_card(np.zeros((768,1366,3),dtype=np.uint8))


def friend_settlement_words():
    """OCR of a real settlement that stopped on the old underline check (2026-11-01, 2560x1440 PrintWindow)."""
    return [Word(text,box,score) for text,box,score in [
        ('退出关卡',(662,958,102,28),.999988),('低星遗器自动转化为遗失碎金×30',(764,678,388,28),.999871),
        ('挑战成功',(830,212,254,69),.999989),('战斗耗时 01分钟05秒',(852,299,214,26),.98245),
        ('成功奖励',(914,345,88,28),.999994),('上轮挑战波次：3',(1124,911,160,20),.999925),
        ('再来一次',(1206,956,106,34),.999978),('遗器设置',(1300,49,100,28),.999919),
        ('重新编队',(1510,958,100,28),.999851)]]


def settlement_session(reads):
    from types import SimpleNamespace
    frames=iter(reads)
    last={'words':[]}
    def read():
        last['words']=next(frames,last['words'])
        return last['words']
    clicks=[]
    session=SimpleNamespace(image=np.zeros((1080,1920,3),dtype=np.uint8),read=read,sleep=lambda _:None,
                            evidence=lambda _:None,click=lambda word:clicks.append(word.box),stopping=lambda:False)
    return session,clicks


def test_first_card_opens_on_text_anchors_alone_and_detail_title_proves_it():
    from game_hub.native.reward_screen import RewardScreen
    from game_hub.native.relic_reader import pieces
    title=sorted(pieces())[0]
    settlement=friend_settlement_words()
    session,clicks=settlement_session([settlement,settlement,[Word(title,(800,330,200,30),.99)]])
    port=RewardScreen(session)
    port.open_first()
    assert clicks==[(547,396,106,106)]
    assert port.cursor==0 and port.entries==[]


def test_first_card_click_the_panel_ignored_is_repeated_only_while_settlement_shows():
    from game_hub.native.reward_screen import RewardScreen
    from game_hub.native.relic_reader import pieces
    title=sorted(pieces())[0]
    settlement=friend_settlement_words()
    session,clicks=settlement_session([settlement]*13+[[Word(title,(800,330,200,30),.99)]])
    RewardScreen(session).open_first()
    assert len(clicks)==2


def test_first_card_gives_up_after_three_clicks_and_never_clicks_an_unknown_screen():
    from game_hub.native.reward_screen import RewardScreen
    settlement=friend_settlement_words()
    session,clicks=settlement_session([settlement])
    with pytest.raises(Attention,match='没有出现详情'):
        RewardScreen(session).open_first()
    assert len(clicks)==3
    session,clicks=settlement_session([settlement,settlement,[Word('加载中',(900,500,100,30),.99)]])
    with pytest.raises(Attention,match='未确认当前挑战结算页'):
        RewardScreen(session).open_first()
    assert len(clicks)==1


def test_verified_discard_icon_and_unknown_state_do_not_toggle():
    import cv2
    from types import SimpleNamespace
    from game_hub.native.session import ASSETS
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[339:372,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_unlocked.png'))
    image[391:424,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_discarded.png'))
    port=RewardScreen(SimpleNamespace(image=image))
    assert port.icon_state('lock')==(False,True)
    assert port.icon_state('discard')==(True,True)
    image[391:424,439:472]=0
    assert port.icon_state('discard')==(True,False)


def test_disabled_lock_after_discard_needs_both_positive_references():
    import cv2
    from types import SimpleNamespace
    from game_hub.native.session import ASSETS
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[339:372,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_lock_disabled_by_discard.png'))
    image[391:424,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_not_discarded.png'))
    port=RewardScreen(SimpleNamespace(image=image))
    assert port.icon_state('lock')==(True,False)
    image[391:424,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_discarded.png'))
    assert port.icon_state('lock')==(False,True)
    image[391:424,439:472]=0
    assert port.icon_state('lock')==(True,False)


def test_locked_relic_needs_closed_lock_and_disabled_discard_pair():
    import cv2
    from types import SimpleNamespace
    from game_hub.native.session import ASSETS
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    image[339:372,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_locked.png'))
    image[391:424,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_discard_disabled_by_lock.png'))
    port=RewardScreen(SimpleNamespace(image=image))
    assert port.icon_state('lock')==(True,True)
    assert port.icon_state('discard')==(False,True)
    image[391:424,439:472]=0
    assert port.icon_state('lock')==(True,False)
    assert port.icon_state('discard')==(True,False)
    image[391:424,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_discard_disabled_by_lock.png'))
    image[339:372,439:472]=cv2.imread(str(ASSETS/'image/sr_reward_unlocked.png'))
    assert port.icon_state('discard')==(True,False)


def test_single_task_verification_preserves_saved_config_and_dedup(native):
    store,config=native
    config=config.model_copy(update={'tasks':['email','daily']})
    profile=NativeCatalog(store,'starrail').save(config)
    original=store.setting('native_starrail')
    hub=Hub(store)
    submitted=hub.submit(profile['id'],'verify-only',['email'])
    run=store.run(submitted['run']['id'],internal=True)
    assert [i['id'] for i in run['items']]==['email']
    assert run['snapshot']['config']['tasks']==['email','daily']
    assert store.setting('native_starrail')==original
    assert hub.submit(profile['id'],'verify-only',['email'])['deduplicated']
    with pytest.raises(Conflict):hub.submit(profile['id'],'verify-only',['daily'])
    with pytest.raises(Conflict):hub.submit(profile['id'],None,['daily'])
    with pytest.raises(ValueError):hub.submit(profile['id'],None,['power'])
    with pytest.raises(ValueError):hub.submit(profile['id'],None,['email'],navigation_only=True)


def test_reward_inspection_cannot_be_mixed_with_navigation(native):
    store,config=native
    profile=NativeCatalog(store,'starrail').save(config)
    with pytest.raises(ValueError):Hub(store).submit(profile['id'],None,['email'],settlement_inspect=True)
    with pytest.raises(ValueError):Hub(store).submit(profile['id'],None,['power'],True,True)


def test_uncalibrated_live_battle_stops_before_creating_session(native,monkeypatch):
    from game_hub.native.adapter import NativeAdapter
    store,config=native
    config=config.model_copy(update={'tasks':['power'],'stage':'Fixture','rounds':1,
                                      'auto_battle_confirmed':True,'filter_equipment':False})
    profile=NativeCatalog(store,'starrail').save(config)
    Hub(store).submit(profile['id'])
    run=store.claim()
    monkeypatch.setattr('game_hub.native.calibration.battle_preflight',lambda _:'未验证，未消耗体力')
    def forbidden(*args):pytest.fail('uncalibrated battle must not connect or send input')
    status,message=NativeAdapter(store,session_factory=forbidden).execute(run,lambda:False)
    assert status=='needs_attention' and '未消耗体力' in message


def challenge_words():
    return [Word('密伶之径',(100,50,180,35)),Word('47/300+',(1646,51,124,28)),
            Word('2',(1540,850,25,30)),Word('80',(1260,958,80,35)),
            Word('挑战',(1550,960,100,36))]


@pytest.mark.parametrize('refined,accepted', [('密伶之径', True), ('其他之径', False)])
def test_challenge_title_refinement_requires_exact_target(refined, accepted):
    from types import SimpleNamespace
    words = challenge_words()
    words[0] = Word('密伶之径', (1208, 120, 180, 35), .84)
    session = SimpleNamespace(read=lambda: list(words),
                              ocr_region=lambda rect: [Word(refined, (1208, 120, 180, 35), .99)])
    port = WindowsBatchPort(session, NativeConfig(game='starrail', stage='sr:a1a6cc12ebdddce7'))
    if accepted:
        assert port.read().selected == 2
    else:
        with pytest.raises(Attention, match='不是保存副本'):
            port.read()


def test_shadow_cost_digit_region_excludes_multiplication_symbol():
    import numpy as np
    from game_hub.native.batch import cost_digit_rect
    image = np.full((1080, 1920, 3), 255, dtype=np.uint8)
    image[975:992,1287:1297] = 0
    image[975:992,1300:1310] = 0
    image[981:989,1270:1278] = 0
    assert cost_digit_rect(image, (1260,966,1315,1001)) == (1284,966,1313,1001)


@pytest.mark.parametrize('category,digit_x', [
    ('凝滞虚影',1287), ('拟造花萼（金）',1287), ('拟造花萼（赤）',1287), ('饰品提取',1507),
])
def test_batch_reads_cost_from_each_category_layout(category, digit_x):
    import numpy as np
    from types import SimpleNamespace
    from game_hub.native.stages import stage_catalog
    stage = next(s for s in stage_catalog()['stages'] if s['category'] == category)
    image = np.full((1080,1920,3), 255, dtype=np.uint8)
    image[975:992,digit_x:digit_x+10] = 0
    image[975:992,digit_x+13:digit_x+23] = 0
    words = [Word(stage['name'], (1210,120,280,35)), Word(stage['region'], (100,50,300,35)),
             Word('73/300', (1646,51,124,28)), Word('挑战次数1', (1490,850,140,30)),
             Word('挑战', (1550,960,100,36))]
    crops = []
    def recognize(rect):
        crops.append(rect)
        return [Word(str(stage['power']), (digit_x,975,23,17), .999)]
    port = WindowsBatchPort(SimpleNamespace(read=lambda: words, ocr_region=recognize, image=image),
                            NativeConfig(game='starrail', stage=stage['value']))
    state = port.read()
    assert (state.cost,state.selected) == (stage['power'],1)
    assert crops == [(digit_x-3,966,digit_x+26,1001)]


def test_batch_port_cross_checks_count_and_total_before_input():
    from types import SimpleNamespace
    from game_hub.native.stages import stage_catalog
    stage=next(x for x in stage_catalog()['stages'] if x['name']=='密伶之径')
    config=NativeConfig(game='starrail',stage=stage['value'])
    words=challenge_words()
    session=SimpleNamespace(read=lambda:words)
    port=WindowsBatchPort(session,config)
    state=port.read()
    assert (state.available,state.cost,state.selected,state.maximum)==(47,40,2,6)
    words[:]=[Word('40',w.box) if w.text=='80' else w for w in words]
    with pytest.raises(Attention,match='消耗与批量次数不一致'):port.read()
    words[:]=challenge_words()+[Word('300/300',(1450,50,120,30))]
    with pytest.raises(Attention,match='唯一读取当前开拓力'):port.read()


def test_challenge_count_label_and_shortcut_are_not_a_refill_modal():
    from types import SimpleNamespace
    words=challenge_words()
    words[:]=[Word('挑战次数2',w.box) if w.text=='2' else w for w in words]
    words.append(Word('快捷补充开拓力',(1634,804,170,27)))
    port=WindowsBatchPort(SimpleNamespace(read=lambda:words),NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7'))
    assert port.read().selected==2
    assert not port.read().refill_prompt
    words.append(Word('开拓力补充',(850,320,200,50)))
    assert port.read().refill_prompt


def test_total_cost_refinement_requires_confidence_and_independent_match():
    import cv2
    from types import SimpleNamespace
    words=[Word(w.text,w.box,.85) if w.text=='80' else w for w in challenge_words()]
    refined=[Word('80',(1380,966,30,35),.999)]
    image=np.full((1080,1920,3),230,dtype=np.uint8)
    image[966:1001,1378:1425]=cv2.imread(str(Path(__file__).parent/'fixtures/starrail-batch-cost-40.png'))
    session=SimpleNamespace(read=lambda:words,ocr_region=lambda _:refined,image=image)
    port=WindowsBatchPort(session,NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7'))
    assert port.read().selected==2
    refined[:]=[Word('80',(1380,966,30,35),.94)]
    with pytest.raises(Attention,match='消耗与批量次数不一致'):port.read()
    refined[:]=[Word('81',(1380,966,30,35),.999)]
    with pytest.raises(Attention,match='消耗与批量次数不一致'):port.read()
    # A confident but conflicting full-screen value must not be overwritten by
    # a fallback that happens to agree with the catalog.
    words[:]=[Word('40',w.box) if w.text=='80' else w for w in challenge_words()]
    refined[:]=[Word('80',(1380,966,30,35),.999)]
    with pytest.raises(Attention,match='消耗与批量次数不一致'):port.read()


def test_cost_rect_follows_actual_digit_ink_and_rejects_blank_or_occluded():
    import cv2
    from game_hub.native.batch import cost_digit_rect
    image=np.full((1080,1920,3),230,dtype=np.uint8)
    for amount,rect in [('40',(1379,966,1409,1001)),('120',(1380,966,1420,1001))]:
        image[966:1001,1378:1425]=cv2.imread(str(Path(__file__).parent/'fixtures'/f'starrail-batch-cost-{amount}.png'))
        assert cost_digit_rect(image)==rect
    image[:]=0
    with pytest.raises(Attention,match='轮廓不完整'):cost_digit_rect(image)


def test_batch_control_probe_restores_count_without_starting_challenge(tmp_path):
    from dataclasses import replace
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.power import PowerState
    config=NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7')
    port=WindowsBatchPort(SimpleNamespace(evidence=Mock()),config)
    state=[PowerState(config.stage,160,40,1,6)]
    port.read=lambda:state[0]
    port.select_count=Mock(side_effect=lambda count:state.__setitem__(0,replace(state[0],selected=count)))
    port.try_start=Mock(side_effect=AssertionError('must not challenge during probe'))
    proof=port.probe_count_controls()
    assert [proof[k]['selected'] for k in ['before','changed','restored']]==[1,4,1]
    port.try_start.assert_not_called()
    state[0]=replace(state[0],available=39)
    port.select_count.reset_mock()
    with pytest.raises(Attention,match='不足以验证'):port.probe_count_controls()
    port.select_count.assert_not_called()


def test_settlement_exit_can_reopen_challenge_without_assuming_world(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    settlement=[Word('挑战成功',(800,220,250,50)),Word('退出关卡',(600,960,180,40))]
    state=[settlement];clicks=[]
    def click(word):
        clicks.append(word.text)
        state[0]=challenge_words()
    session=SimpleNamespace(read=lambda:state[0],click=click,sleep=lambda _:None,
                            white_symbol=lambda *a,**k:[],key=Mock(side_effect=lambda _:state.__setitem__(0,[Word('导航',(100,50,100,40))])))
    port=WindowsBatchPort(session,NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7'))
    monkeypatch.setattr('game_hub.native.starrail.StarRail.navigate_stage',Mock(side_effect=AssertionError('already on saved stage')))
    port.return_to_challenge()
    session.key.assert_not_called()
    state[0]=settlement
    port.exit_to_world()
    session.key.assert_called_once_with(0x1B)
    assert clicks==['退出关卡','退出关卡']


def test_exit_repeats_escape_when_reopened_challenge_page_swallowed_the_first_one(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    settlement=[Word('挑战成功',(800,220,250,50)),Word('退出关卡',(600,960,180,40))]
    state=[settlement];presses=[]
    def click(word):
        state[0]=challenge_words()
    def key(code):
        presses.append(code)
        if len(presses)==2:state[0]=[Word('导航',(100,50,100,40))]
    session=SimpleNamespace(read=lambda:state[0],click=click,sleep=lambda _:None,
                            white_symbol=lambda *a,**k:[],key=key)
    port=WindowsBatchPort(session,NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7'))
    monkeypatch.setattr(port.u,'world',lambda:state[0][0].text=='导航')
    port.exit_to_world()
    assert presses==[0x1B,0x1B]


def test_quick_refill_unknown_never_starts_and_on_is_disabled_then_verified():
    from types import SimpleNamespace
    from game_hub.native.batch import quick_refill_state
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    with pytest.raises(Attention,match='状态无法确认'):quick_refill_state(image)
    image[805:831,1816:1876]=[60,160,200]
    image[805:831,1856:1876]=[200,200,200]
    assert quick_refill_state(image) is True
    clicks=[]
    words=challenge_words()+[Word('快捷补充开拓力',(1634,804,170,27))]
    def click(word):
        clicks.append(word.text)
        image[805:831,1816:1876]=[70,70,70]
        image[805:831,1816:1836]=[200,200,200]
    session=SimpleNamespace(image=image,read=lambda:words,click=click,evidence=lambda _:None)
    port=WindowsBatchPort(session,NativeConfig(game='starrail',stage='sr:a1a6cc12ebdddce7'))
    port.disable_quick_refill()
    assert quick_refill_state(image) is False
    port.disable_quick_refill()
    assert clicks==['关闭快捷补充开拓力']
    image[:]=0
    with pytest.raises(Attention,match='状态无法确认'):port.try_start()
    assert clicks==['关闭快捷补充开拓力']


def test_real_quick_refill_on_off_crops_and_dim_unknown_are_distinct():
    import cv2
    from game_hub.native.batch import quick_refill_state
    image=np.zeros((1080,1920,3),dtype=np.uint8)
    for state,expected in [('on',True),('off',False)]:
        crop=cv2.imread(str(Path(__file__).parent/'fixtures'/f'starrail-quick-refill-{state}.png'))
        image[805:831,1816:1876]=crop
        assert quick_refill_state(image) is expected
        image[805:831,1816:1876]=crop//4
        with pytest.raises(Attention,match='状态无法确认'):quick_refill_state(image)


def test_batch_port_never_confirms_refill_or_guesses_unknown_screen():
    from types import SimpleNamespace
    from game_hub.native.stages import stage_catalog
    stage=next(x for x in stage_catalog()['stages'] if x['name']=='密伶之径')
    config=NativeConfig(game='starrail',stage=stage['value'])
    clicks=[]
    words=[Word('开拓力补充',(850,320,200,50)),Word('确认',(1050,720,100,40)),Word('取消',(650,720,100,40))]
    def click(word):
        clicks.append(word.text)
        words[:]=challenge_words()
    session=SimpleNamespace(read=lambda:words,click=click,sleep=lambda _:None)
    port=WindowsBatchPort(session,config)
    assert port.read().refill_prompt
    port.cancel_refill()
    assert clicks==['取消']
    words[:]=[Word('未知页面',(0,0,100,40))]
    with pytest.raises(Attention):port.read()
    assert clicks==['取消']


def test_supply_arriving_late_during_navigation_is_claimed_by_back_world():
    # Live 2026-10-26 cold start: ready() passed, then 列车补给 covered the guide mid-navigation.
    from types import SimpleNamespace
    from unittest.mock import Mock
    from game_hub.native.ui import UI
    supply=[Word('列车补给',(876,51,164,48),.999),Word('点击领取今日补给',(864,915,192,28),1.0),
            Word('剩余：29天',(870,107,174,39),1.0),Word('UID:100000001',(36,1042,124,20),1.0)]
    reward=[Word('获得奖励',(800,200,250,50)),Word('点击空白处关闭',(750,900,350,40))]
    world=[Word('导航',(100,20,100,40))]
    state=[supply]; clicks=[]
    def click(word):
        clicks.append(word.text)
        state[0]=reward if word.text=='点击领取今日补给' else world
    session=SimpleNamespace(read=lambda:state[0],click=click,sleep=lambda _:None,key=Mock(),
                            evidence=lambda _:None,white_symbol=lambda *a,**k:[])
    ui=UI(session,'starrail',lambda _:None)
    ui.world=lambda:state[0] is world
    ui.back_world()
    assert clicks==['点击领取今日补给','点击空白处关闭']
    session.key.assert_not_called()
