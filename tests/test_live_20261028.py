"""Friend's v1.0.20 diagnostics (2026-10-28, 1920x1080): commission, mail and pass stalls."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np

from game_hub.native.session import Session, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI

FIXTURES = Path(__file__).parent/'fixtures'


def frame(name, left, top):
    crop = cv2.imdecode(np.fromfile(FIXTURES/name, np.uint8), cv2.IMREAD_COLOR)
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[top:top+crop.shape[0], left:left+crop.shape[1]] = crop
    return image


def test_commission_status_sentence_confirms_dispatch_when_tab_has_no_dispatched_row():
    # After claiming, the shown 专属材料 tab listed no dispatched row: only the reward panel sentence remained.
    state = ['claim']; clicks = []
    def read():
        words = [Word('委托', (98,45,60,38)), Word('进行中的委托', (206,813,178,36)), Word('4/4', (1108,813,60,38)),
                 Word('委托正在进行中，请等待奖励帕！', (1278,524,416,27))]
        if state[0] == 'claim':
            return words+[Word('领取奖励', (1456,907,120,36))]
        return words+[Word('委托派遣中，每小时可持续获得奖励帕！', (1212,907,546,34))]
    def click(word):
        clicks.append(word.text); state[0] = 'done'
    session = SimpleNamespace(read=read, click=click, evidence=lambda _: None)
    ui = UI(session, 'starrail', lambda _: None); ui.reward_popup = lambda: False
    operation = StarRail(ui); operation.enter = lambda _: None; operation.button_enabled = lambda _: True
    assert '当前委托在派遣中' in operation.assignments()
    assert clicks == ['领取奖励']


def test_commission_sentence_needs_its_status_wording():
    session = SimpleNamespace(read=lambda: [Word('委托', (98,45,60,38)), Word('委托奖励', (1222,647,122,35))],
                              click=Mock(), evidence=lambda _: None)
    ui = UI(session, 'starrail', lambda _: None); ui.reward_popup = lambda: False
    ui.observe = lambda check: check()
    operation = StarRail(ui); operation.enter = lambda _: None
    import pytest
    from game_hub.native.session import Attention
    with pytest.raises(Attention): operation.assignments()
    session.click.assert_not_called()


def test_badged_mail_envelope_matches_by_outline_on_both_phone_themes():
    for theme in ('green', 'orange'):
        found = Session.outline_symbol(SimpleNamespace(image=frame(f'starrail-phone-mail-{theme}.png', 1800, 180)),
                                       'sr_email_phone_glyph', (1820,200,1910,330))
        assert len(found) == 1 and found[0].box[:2] == (1847, 260) and found[0].score >= .88, theme
    assert Session.outline_symbol(SimpleNamespace(image=frame('starrail-phone-mail-world.png', 1800, 180)),
                                  'sr_email_phone_glyph', (1820,200,1910,330)) == []


def test_mail_outline_fallback_only_after_exact_templates_and_rechecks_mailbox():
    state = [[]]; envelope = Word('mail', (1847,260,36,26), .94)
    s = SimpleNamespace(read=lambda: state[0], template=Mock(return_value=[]), sleep=Mock(),
                        white_symbol=Mock(return_value=[]), outline_symbol=Mock(return_value=[envelope]), click=Mock())
    s.click.side_effect = lambda _: state.__setitem__(0, [Word('邮箱', (100,40,100,30), .99)])
    op = StarRail(UI(s, 'starrail', Mock())); op.phone = Mock()
    op.enter('email')
    s.outline_symbol.assert_called_once_with('sr_email_phone_glyph', (1820,200,1910,330))
    s.click.assert_called_once_with(envelope)


def test_badged_pass_reward_tab_lower_half_clears_its_threshold():
    image = frame('starrail-pass-tabs-badged.png', 750, 0)
    template = cv2.imdecode(np.fromfile(Path(__file__).parents[1]/'assets/native/image/sr_pass_tab_1_lower.png', np.uint8),
                            cv2.IMREAD_COLOR)
    values = cv2.matchTemplate(image[0:150,750:1150], template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, _) = cv2.minMaxLoc(values)
    assert .93 <= score < .97 and 750+x == 841
    others = values.copy(); others[:, max(0,x-20):x+20] = -1
    assert others.max() < .8


def test_pass_reward_tab_uses_lower_half_at_calibrated_threshold():
    state = ['task']; clicks = []; calls = []
    def read():
        if state[0] == 'task':
            return [Word('无名勋礼', (100,40,80,20)), Word('任务', (100,70,80,30)), Word('追踪', (1600,400,90,30))]
        return [Word('无名勋礼', (100,40,80,20)), Word('奖励', (100,70,80,30)), Word('解锁无名客的荣勋', (1600,900,250,30))]
    def template(name, region, **kwargs):
        calls.append((name, kwargs))
        return [Word('reward-tab', (841,64,53,30))] if name == 'sr_pass_tab_1_lower' else []
    def click(word):
        clicks.append(word.text); state[0] = 'reward'
    session = SimpleNamespace(read=read, click=click, sleep=lambda _: None, evidence=lambda _: None, template=template)
    ui = UI(session, 'starrail', lambda _: None); ui.reward_popup = lambda: False
    operation = StarRail(ui); operation.enter = lambda _: None
    operation.battle_pass()
    assert clicks == ['reward-tab']
    assert ('sr_pass_tab_1_lower', {'threshold': .93}) in calls
