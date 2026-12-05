from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.stages import (bind_stage, clear_stage_binding, row_region_owner, stage_catalog,
                                    visible_stage)
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI


def calyx(region):
    return next(s for s in stage_catalog()['stages'] if s['name'] == '回忆之蕾' and s['region'] == region)


DETAIL = [Word('回忆之蕾•拟造花萼（金）', (1210, 120, 370, 36), .99), Word('挑战', (1570, 965, 60, 34), .99)]


@pytest.fixture(autouse=True)
def clean():
    clear_stage_binding()
    yield
    clear_stage_binding()


def test_detail_without_region_needs_row_binding_for_that_exact_stage():
    snow, school = calyx('城郊雪原'), calyx('绘世学院')
    assert not visible_stage(DETAIL, snow)
    bind_stage(snow)
    assert visible_stage(DETAIL, snow)
    assert not visible_stage(DETAIL, school)
    clear_stage_binding()
    assert not visible_stage(DETAIL, snow)


def test_region_label_belongs_to_nearest_title_not_neighbour_row():
    upper = Word('回忆之蕾', (870, 480, 120, 34), .99)
    lower = Word('以太之蕾', (870, 615, 120, 34), .99)
    region = Word('城郊雪原', (870, 655, 100, 24), .99)  # under the lower row
    owners = [title for _, title in row_region_owner([upper, lower, region], calyx('城郊雪原'), [upper, lower])]
    assert owners == [lower]


def real_frame(name):
    import json
    from pathlib import Path
    data = json.loads((Path(__file__).parent / 'fixtures' / f'sr-calyx-list-{name}-20261023.json').read_text(encoding='utf-8'))
    return [Word(w['text'], tuple(w['box']), w['score']) for w in data]


def stage(name, region):
    return next(s for s in stage_catalog()['stages'] if s['name'] == name and s['region'] == region)


def titles_of(words):
    return [w for w in words if w.score >= .9 and w.text.endswith('之蕾')]


@pytest.mark.parametrize('frame,name,region,expected_y', [
    ('gold', '回忆之蕾', '城郊雪原', 512),
    ('gold', '以太之蕾', '边缘通路', 647),      # live OCR '?边缘通路' at .88
    ('gold', '藏珍之蕾', '大矿区', 782),
    ('red', '毁灭之蕾', '收容舱段', 397),
    ('red', '存护之蕾', '支援舱段', 718),
])
def test_real_list_rows_bind_region_to_the_title_above(frame, name, region, expected_y):
    words = real_frame(frame)
    owners = {title.box[1] for _, title in row_region_owner(words, stage(name, region), titles_of(words))}
    assert owners == {expected_y}


def test_real_list_region_of_title_scrolled_off_is_not_given_to_next_row():
    words = real_frame('red')  # '鳞渊境' (catalog 麟渊境) has its title above the viewport
    target = stage('毁灭之蕾', '麟渊境')
    assert row_region_owner(words, target, titles_of(words)) == []


def list_frame(region_under_target=True):
    target = Word('回忆之蕾', (870, 480, 120, 34), .99)
    other = Word('回忆之蕾', (870, 615, 120, 34), .99)
    return [target, Word('城郊雪原' if region_under_target else '流云渡', (870, 520, 100, 24), .99),
            Word('进入', (1530, 495, 60, 30), .99),
            other, Word('流云渡' if region_under_target else '城郊雪原', (870, 655, 100, 24), .99),
            Word('进入', (1530, 630, 60, 30), .99)]


def navigator(frames):
    frames = iter(frames)
    clicks = []
    s = SimpleNamespace(read=lambda: next(frames), click=lambda w: clicks.append(w.box), swipe=Mock(),
                        evidence=Mock(), sleep=Mock(), key=Mock(), directory=None)
    return StarRail(UI(s, 'starrail', lambda _: None)), s, clicks


def test_row_bound_navigation_clicks_the_matching_row_and_binds():
    op, s, clicks = navigator([list_frame(), DETAIL])
    op._enter_navigation_target(calyx('城郊雪原'))
    assert clicks == [(1530, 495, 60, 30)]
    assert visible_stage(DETAIL, calyx('城郊雪原'))
    s.evidence.assert_any_call('navigation-row-9e5320e1b9fa5c41')


def test_row_bound_navigation_picks_the_other_row_when_region_moves():
    op, s, clicks = navigator([list_frame(region_under_target=False), DETAIL])
    op._enter_navigation_target(calyx('城郊雪原'))
    assert clicks == [(1530, 630, 60, 30)]


def test_new_navigation_clears_a_previous_binding():
    bind_stage(calyx('城郊雪原'))
    op, s, clicks = navigator([])
    op._open_survival_index = Mock(side_effect=Attention('stop'))
    op.u.read = Mock()
    op.u.words = DETAIL
    with pytest.raises(Attention):
        op.navigate_stage(calyx('城郊雪原')['value'])
    assert not visible_stage(DETAIL, calyx('城郊雪原'))


def test_region_one_character_ocr_difference_is_accepted_only_when_unambiguous():
    from game_hub.native.stages import region_seen
    assert region_seen('鳞渊境', stage('毁灭之蕾', '麟渊境'))
    assert region_seen('?边缘通路', stage('以太之蕾', '边缘通路'))
    assert not region_seen('支援舱段', stage('毁灭之蕾', '收容舱段'))
