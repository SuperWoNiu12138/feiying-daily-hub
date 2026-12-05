"""Friend's v1.0.82 diagnostics (2026-11-11, ZZZ coffee): the saved drink was shown clearly, but the label sits on
the "ORDER HERE" sign and every single reading stayed under .95 (.866 whole screen). Agreeing readings of the
saved name now buy it; a weak single guess, a different name or two matching rows still stop."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.ui import UI
from game_hub.native.zzz_daily import ZZZDailies, drink_name

SCREEN = [Word('汀曼大师', (914, 805, 92, 26), .999), Word('不喝了', (1476, 728, 74, 30), 1.0),
          Word('来杯「汀曼特调」！', (1478, 573, 184, 28), .866), Word('来杯「鲜萃红茶！', (1476, 649, 182, 27), .911)]
ROW1 = ['来杯「汀曼特调」！', '来杯「汀曼特调」！D', '来杯「汀曼特调」！', '来杯「汀曼特调」！']
ROW2 = ['来杯「鲜萃红茶」！', '来杯「鲜萃红茶！', '来杯「鲜萃红茶」！', '来杯「鲜萃红茶」！']


def coffee(drink, row1=ROW1, row2=ROW2, scores=(.925, .939, .91, .93), screen=SCREEN):
    """Crops of row 1 (y < 620) and row 2 return the given texts, all under the .95 gate."""
    crops = {}

    def ocr_region(rect, threshold=.95):
        row = row1 if rect[1] < 620 else row2
        index = crops.setdefault(rect, len([r for r in crops if (r[1] < 620) == (rect[1] < 620)]))
        word = Word(row[index], (rect[0], rect[1], rect[2] - rect[0], rect[3] - rect[1]), scores[index])
        return [word] if word.score >= threshold else []
    session = SimpleNamespace(read=lambda: screen, click=Mock(), evidence=Mock(), ocr_region=ocr_region)
    ui = UI(session, 'zzz', Mock()); ui.words = list(screen)
    operation = ZZZDailies(ui, SimpleNamespace(coffee=drink, allow_coffee_purchase=True))
    operation.u.wait = Mock(side_effect=Attention('missing reward'))
    return operation, session


@pytest.mark.parametrize('drink,y', [('汀曼特调', 566), ('鲜萃红茶', 644)])
def test_agreeing_readings_of_the_saved_drink_buy_it(drink, y):
    operation, session = coffee(drink)
    with pytest.raises(Attention, match='missing reward'):
        operation.order_coffee()
    clicked = session.click.call_args.args[0]
    assert drink_name(clicked.text) == drink and clicked.box[1] == y   # the best crop of that row


@pytest.mark.parametrize('case', ['too few', 'other drink', 'both rows', 'unsure'])
def test_weak_disagreeing_or_ambiguous_readings_never_buy(case):
    kwargs = {'too few': {'row1': ['来杯「汀曼特调」！', '来杯', '来杯', '来杯']},
              'other drink': {'row1': ['来杯「汀曼特调」！', '来杯「汀曼特调」！', '来杯「汀曼特调」！', '来杯「打曼特调」！']},
              'both rows': {'row2': ROW1, 'screen': SCREEN[:3] + [Word('来杯「汀曼特调」！', (1476, 649, 182, 27), .911)]},
              'unsure': {'scores': (.84, .84, .84, .84)}}[case]
    operation, session = coffee('汀曼特调', **kwargs)
    with pytest.raises(Attention, match='保存饮品'):
        operation.order_coffee()
    session.click.assert_not_called()


@pytest.mark.parametrize('text,name', [('来杯「汀曼特调」！', '汀曼特调'), ('来杯「汀曼特调」！D', '汀曼特调'),
                                       ('>来杯汀曼特调！', '汀曼特调'), ('来杯r汀曼特调', None), ('不喝了', None)])
def test_drink_name(text, name):
    assert drink_name(text) == name
