"""Friend's v1.0.21 diagnostics (2026-10-29, 2560x1440 screen, PrintWindow): empty mailbox, dim pass button, coffee labels."""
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


def crop(name):
    return cv2.imdecode(np.fromfile(FIXTURES/name, np.uint8), cv2.IMREAD_COLOR)


def test_starrail_mailbox_with_no_mail_at_all_is_done_without_clicking():
    # 0/1000 mails: no claim button exists, only the centre sentence 没有新邮件.
    words = [Word('邮箱', (98,33,46,30), .99), Word('0/1000', (98,59,94,36), .99),
             Word('没有新邮件', (886,597,148,34), .99), Word('规则说明', (1658,45,106,36), .99)]
    session = SimpleNamespace(read=lambda: words, click=Mock(), evidence=Mock(), sleep=Mock())
    ui = UI(session, 'starrail', lambda _: None); ui.reward_popup = lambda: False
    operation = StarRail(ui); operation.enter = lambda _: None
    assert '没有可领取附件' in operation.email()
    session.click.assert_not_called()


def pass_fixture(name, box):
    session = SimpleNamespace(image=np.zeros((1080,1920,3), np.uint8), click=Mock(), evidence=Mock())
    session.image[1000:1052,1640:1880] = crop(name)
    ui = UI(session, 'zzz', Mock()); ui.words = [Word('全部领取', box, .9999)]
    return ZZZDailies(ui, SimpleNamespace())


def test_dim_yellow_pass_claim_is_enabled_and_grey_one_disabled():
    # The friend's frame renders the yellow label at about RGB 232/208/0 with soft edges: only .22 of
    # the box passed the fixed r,g>180 rule. Hue/saturation still separates it from the grey label.
    enabled, button = pass_fixture('zzz-pass-claim-dim.png', (1668,1010,112,36)).bp_claim_state('成长任务')
    assert enabled is True and button.text == '全部领取'
    assert pass_fixture('zzz-pass-claim-disabled.png', (1666,1010,114,36)).bp_claim_state('成长任务')[0] is False


def test_dim_yellow_mail_claim_is_enabled():
    image = np.zeros((34,110,3), np.uint8)
    image[8:15,10:100] = (0,208,232)   # .17 core text
    image[15:20,10:100] = (0,160,180)  # .12 anti-aliased edge: below the fixed rule, still yellow hue
    session = SimpleNamespace(image=image)
    operation = ZZZDailies(UI(session, 'zzz', Mock()), SimpleNamespace())
    assert operation.email_claim_enabled(Word('全部领取', (0,0,110,34)))


@pytest.mark.parametrize('drink,row', [('汀曼特调', 0), ('鲜萃红茶', 1)])
def test_coffee_label_padded_reread_when_tight_reread_is_just_below_gate(drink, row):
    words = [Word('汀曼大师', (910,802,96,27), .999), Word('不喝了', (1476,728,76,30), .9999),
             Word('来杯「汀曼特调」！', (1476,571,184,28), .867), Word('来杯「鲜萃红茶！', (1476,649,182,27), .926)]
    session = SimpleNamespace(read=lambda: words, click=Mock(), evidence=Mock())
    tight = {(1480,575,1670,605): Word('来杯「汀曼特调」！', (1480,575,190,30), .937),
             (1480,652,1670,682): Word('来杯「鲜萃红茶」！', (1480,652,190,30), .936)}
    padded = {(1470,566,1680,606): Word('来杯「汀曼特调」！', (1470,566,210,40), .967),
              (1470,644,1680,684): Word('来杯「鲜萃红茶！', (1470,644,210,40), .995)}
    session.ocr_region = lambda rect, **_: [tight.get(rect) or padded[rect]]
    ui = UI(session, 'zzz', Mock()); ui.words = words
    operation = ZZZDailies(ui, SimpleNamespace(coffee=drink, allow_coffee_purchase=True))
    operation.u.wait = Mock(side_effect=Attention('missing reward'))
    with pytest.raises(Attention, match='missing reward'):
        operation.order_coffee()
    session.click.assert_called_once_with(list(padded.values())[row])
