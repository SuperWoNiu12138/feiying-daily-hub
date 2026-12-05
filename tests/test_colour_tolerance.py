"""Claim/tab colour states on darker captures, and click-and-verify when a harmless claim button's colour is unclear."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies

FIXTURES = Path(__file__).parent/'fixtures'
TAB_WORDS = [Word('选择奖励', (256,35,98,28), .99), Word('兑换商店', (480,35,96,28), .99),
             Word('等级回馈', (1228,31,110,36), .99), Word('成长任务', (1450,31,110,36), .99),
             Word('城募赠礼', (1672,31,110,36), .99)]
UNCLEAR = (220, 100, 0)  # saturated blue (BGR): neither yellow/gold nor a neutral grey label


def zzz(words, image):
    session = SimpleNamespace(image=image, click=Mock(), evidence=Mock(), sleep=Mock(), key=Mock(), read=lambda: words)
    ui = UI(session, 'zzz', Mock()); ui.words = words
    return ZZZDailies(ui, SimpleNamespace()), session


@pytest.mark.parametrize('brightness', [1.0, .85, .75])
def test_active_pass_tab_survives_darker_capture(brightness):
    image = np.zeros((1080,1920,3), np.uint8)
    strip = cv2.imdecode(np.fromfile(FIXTURES/'zzz-pass-tabs-tasks.png', np.uint8), cv2.IMREAD_COLOR)
    image[:100] = (strip.astype(np.float32)*brightness).astype(np.uint8)  # r,g>180 lost the tab at .85
    operation, _ = zzz(TAB_WORDS, image)
    assert operation.bp_active_tab() == '成长任务'


def test_darker_grey_mail_label_is_disabled_but_featureless_crop_stays_unknown():
    image = np.full((34,110,3), 20, np.uint8)
    image[10:24,10:100] = 70  # grey label below the old 80 floor, still clearly drawn
    operation, _ = zzz([], image)
    assert operation.email_claim_enabled(Word('全部领取', (0,0,110,34))) is False
    operation.s.image = np.full((34,110,3), 70, np.uint8)
    with pytest.raises(Attention, match='颜色无法确认（黄色'):
        operation.email_claim_enabled(Word('全部领取', (0,0,110,34)))


def test_darker_weekly_tick_still_counts_as_claimed():
    image = np.zeros((200,200,3), np.uint8)
    image[50:70,50:70] = (40,150,0)  # BGR green tick at reduced brightness (g<=170)
    operation, _ = zzz([], image)
    assert operation.green_pixels((0,0,200,200)) >= 60


def mail_words():
    return [Word('邮件', (150,40,60,34), .99), Word('全部领取', (150,1010,110,34), .99), Word('删除已读', (420,1010,110,34), .99)]


@pytest.mark.parametrize('reward', [False, True])
def test_zzz_mail_unclear_colour_is_settled_by_one_click(reward):
    image = np.zeros((1080,1920,3), np.uint8); image[1010:1044,150:260] = UNCLEAR
    operation, session = zzz(mail_words(), image)
    operation.u.wait = Mock(); operation.close_reward = Mock()
    operation.reward = Mock(return_value=reward)
    message = operation.email()
    session.click.assert_called_once()
    assert session.click.call_args.args[0].text == '全部领取'
    if reward:
        operation.close_reward.assert_called_once()
        assert '已确认邮件附件奖励' in message
    else:
        assert '没有出现附件奖励' in message


def test_zzz_pass_unclear_colour_clicks_once_and_stops_without_reward():
    image = np.zeros((1080,1920,3), np.uint8); image[1010:1046,1668:1780] = UNCLEAR
    words = TAB_WORDS+[Word('全部领取', (1668,1010,112,36), .99)]
    operation, session = zzz(words, image)
    operation.bp_open_tab = Mock(); operation.bp_reward = Mock(return_value=False)
    assert '点击后没有出现奖励' in operation.bp_claim('成长任务')
    session.click.assert_called_once_with(words[-1])


def test_starrail_mail_unclear_colour_clicks_once_then_counts_as_nothing_to_claim():
    words = [Word('邮箱', (98,33,46,30), .99), Word('全部领取', (1500,960,140,36), .99)]
    image = np.zeros((1080,1920,3), np.uint8); image[960:996,1500:1640] = UNCLEAR
    session = SimpleNamespace(image=image, read=lambda: words, click=Mock(), evidence=Mock(), sleep=Mock())
    ui = UI(session, 'starrail', Mock()); ui.reward_popup = lambda: False
    operation = StarRail(ui); operation.enter = lambda _: None
    assert '点击一次后没有附件奖励' in operation.email()
    session.click.assert_called_once_with(words[1])
    with pytest.raises(Attention, match='无法确认（金色'):
        operation.button_enabled(words[1])


def test_coffee_stop_reports_what_was_read():
    words = [Word('汀曼大师', (910,802,96,27), .99), Word('来杯「汀曼特调！', (1476,571,184,28), .91)]
    session = SimpleNamespace(read=lambda: words, click=Mock(), evidence=Mock(), ocr_region=lambda rect, **_: [])
    ui = UI(session, 'zzz', Mock()); ui.words = words
    operation = ZZZDailies(ui, SimpleNamespace(coffee='汀曼特调', allow_coffee_purchase=True))
    with pytest.raises(Attention, match=r'读到：来杯「汀曼特调！\(0\.91\)'):
        operation.order_coffee()
    session.click.assert_not_called()
