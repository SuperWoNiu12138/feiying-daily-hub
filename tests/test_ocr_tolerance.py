from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word, find, text_forms
from game_hub.native.stages import stage_catalog, stage_name_seen, visible_stage
from game_hub.native.ui import UI


def ui_with(words):
    ui = UI(SimpleNamespace(), 'starrail', Mock())
    ui.words = words
    return ui


@pytest.mark.parametrize('ocr,pattern', [
    ('●活跃度已满', '活跃度已满'),
    ('>阿玖', '阿玖'),
    ('?边缘通路', '边缘通路'),
    ('拟造花萼 (赤)', '拟造花萼（赤）'),
    ('进度120／120', r'进度(\d+)/(\d+)'),
    ('进度:0/1', r'进度：\d+/\d+'),
    ('「吼吼录像店」', '吼吼录像店'),
])
def test_decorated_or_width_variant_labels_match(ocr, pattern):
    word = Word(ocr, (10, 10, 50, 20), .99)
    assert find([word], pattern) is not None
    assert len(ui_with([word]).targets(pattern)) == 1


def test_raw_match_returns_original_word_and_variant_returns_normalized_text():
    raw = Word('领取', (0, 0, 10, 10), .99)
    assert find([raw], '领取') is raw
    hit = find([Word('>领取', (0, 0, 10, 10), .99)], '领取')
    assert hit.text == '领取' and hit.box == (0, 0, 10, 10)


@pytest.mark.parametrize('ocr,pattern', [
    ('领取奖励', '领取'),          # extra characters are never ignored
    ('80', '60'),                   # digits are never altered
    ('+3', '3'),                    # signs are never stripped
    ('1.5', '15'),
    ('已领取', '领取'),
])
def test_normalization_never_changes_content(ocr, pattern):
    assert find([Word(ocr, (0, 0, 10, 10), .99)], pattern) is None


def test_thresholds_and_ambiguity_are_unchanged():
    assert find([Word('>领取', (0, 0, 10, 10), .79)], '领取') is None
    assert ui_with([Word('>领取', (0, 0, 10, 10), .89)]).targets('领取') == []
    with pytest.raises(Attention):
        find([Word('领取', (0, 0, 10, 10)), Word('●领取', (50, 0, 10, 10))], '领取')


def test_text_forms_keep_raw_first():
    assert text_forms(' 指 南 ')[0] == '指南'


@pytest.mark.parametrize('ocr,name', [('塞王之形', '塞壬之形'), ('灼之形', '燔灼之形'),
                                      ('炽日之形', '烬日之形'), ('凝滞虚影·塞王之形', '塞壬之形')])
def test_real_single_character_stage_misreads_resolve_uniquely(ocr, name):
    assert stage_name_seen(ocr, name)
    others = [s['name'] for s in stage_catalog()['stages'] if s['name'] != name]
    assert not any(stage_name_seen(ocr, other) for other in others)


@pytest.mark.parametrize('ocr,name', [('冰棱之形', '冰酿之形'), ('冰X之形', '冰棱之形'),
                                      ('回忆之蕾', '记忆之蕾'), ('塞王之径', '塞壬之形'),
                                      ('之形', '塞壬之形')])
def test_confusable_or_wrong_category_stage_names_stay_rejected(ocr, name):
    assert not stage_name_seen(ocr, name)


def test_challenge_confirmation_tolerates_one_char_but_identify_stays_exact():
    stage = next(s for s in stage_catalog()['stages'] if s['name'] == '塞壬之形')
    words = [Word('塞王之形', (1300, 120, 200, 30), .87)]
    assert not visible_stage(words, stage)
    assert visible_stage(words, stage, tolerant=True)
    assert not visible_stage([Word('塞王之形', (1300, 120, 200, 30), .7)], stage, tolerant=True)
