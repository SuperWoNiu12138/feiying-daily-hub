"""2026-11-13: StarRail batch count plus/minus while the pointer still rests on the button.

Friend's v1.0.88 run 2026-11-12T224637 (凝滞虚影, account 2) stopped with '当前画面未识别到 challenge_mission /
次数加-其他': after the first click the game draws the hovered plus, which the idle template scores 0.76 (< .88)."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from game_hub.native.batch import WindowsBatchPort, count_control
from game_hub.native.config import NativeConfig
from game_hub.native.power import PowerState
from game_hub.native.session import Attention, Word
from game_hub.native.stages import stage_catalog

FIXTURES = Path(__file__).parent / 'fixtures'
TEMPLATES = Path(__file__).parents[1] / 'assets' / 'native' / 'image'
PLUS, MINUS = (1841, 888), (1250, 888)


def frame(name):
    """The fixture is the count row cut at (1180, 840) from a full 1920x1080 frame."""
    image = np.zeros((1080, 1920, 3), np.uint8)
    image[840:945, 1180:1910] = cv2.imread(str(FIXTURES / f'starrail-batch-count-{name}.png'))
    return image


def centre(box):
    x, y, w, h = box
    return x + w / 2, y + h / 2


def near(box, point):
    cx, cy = centre(box)
    return abs(cx - point[0]) <= 2 and abs(cy - point[1]) <= 2


@pytest.mark.parametrize('name,plus,minus', [
    ('plus-hover', PLUS, MINUS),
    ('minus-disabled', PLUS, None),
    ('minus-hover', PLUS, MINUS),
    ('plus-disabled', None, MINUS),
    ('sliding', None, None),
])
def test_count_control_finds_enabled_buttons_idle_or_hovered(name, plus, minus):
    image = frame(name)
    for direction, expected in (('+', plus), ('-', minus)):
        found = count_control(image, direction)
        if expected is None:
            assert found is None, (name, direction, found)
        else:
            assert found is not None and near(found, expected), (name, direction, found)


def test_count_control_hover_box_is_wider_than_idle():
    assert count_control(frame('plus-hover'), '+')[2] > count_control(frame('minus-disabled'), '+')[2]
    assert count_control(frame('minus-hover'), '-')[2] > count_control(frame('plus-hover'), '-')[2]


def test_count_control_rejects_two_candidates_and_unknown_frames():
    image = frame('minus-disabled')
    image[860:920, 1400:1520] = image[860:920, 1780:1900]  # a second enabled plus, in the left search rect
    with pytest.raises(Attention):
        count_control(image, '+')
    assert count_control(None, '+') is None
    assert count_control(np.zeros((900, 1600, 3), np.uint8), '+') is None
    with pytest.raises(ValueError):
        count_control(frame('plus-hover'), 'x')


def fake_template(image_ref):
    """Session.template on the current image: TM_CCOEFF_NORMED like MaaFramework, best match at threshold."""
    def template(name, region=None, threshold=.9):
        image = image_ref[0]
        x1, y1, x2, y2 = region
        crop = image[y1:y2, x1:x2]
        tpl = cv2.imread(str(TEMPLATES / f'{name}.png'))
        if crop.std() == 0:
            return []
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(crop, tpl, cv2.TM_CCOEFF_NORMED))
        return [Word(name, (x1+x, y1+y, tpl.shape[1], tpl.shape[0]), score)] if score >= threshold else []
    return template


def batch_port(category, image, selected, maximum, cost=40):
    stage = next(s for s in stage_catalog()['stages'] if s['category'] == category)
    config = NativeConfig(game='starrail', stage=stage['value'])
    image_ref = [image]
    clicks, sleeps = [], []
    state = [PowerState(config.stage, 211, cost, selected, maximum)]

    def click(word):
        # Seize input leaves the real pointer on the button: the frame keeps the hovered look it showed.
        clicks.append(word)
        step = 1 if near(word.box, PLUS) else -1 if near(word.box, MINUS) else 0
        state[0] = replace(state[0], selected=state[0].selected + step)

    session = SimpleNamespace(click=click, sleep=sleeps.append, template=fake_template(image_ref))
    session.image = image
    port = WindowsBatchPort(session, config)
    reads = []

    def read():
        reads.append(state[0].selected)
        session.image = image_ref[0]
        return state[0]
    port.read = read
    return port, session, image_ref, clicks, sleeps, reads, state


def test_shadow_stage_plus_is_clicked_while_the_pointer_rests_on_it():
    # The reported frame: 凝滞虚影, count 2 with the hovered plus; raising the count needs repeated clicks.
    port, _, _, clicks, _, _, state = batch_port('凝滞虚影', frame('plus-hover'), 2, 8, cost=30)
    port.select_count(4)
    assert state[0].selected == 4 and len(clicks) == 2 and all(near(c.box, PLUS) for c in clicks)


def test_cavern_minus_is_clicked_while_the_pointer_rests_on_it():
    # 9a0a2288 batch-controls-restored: 侵蚀隧洞 count 3 with the hovered minus (old minus template 0.705).
    port, _, _, clicks, _, _, state = batch_port('侵蚀隧洞', frame('minus-hover'), 3, 6)
    port.select_count(1)
    assert state[0].selected == 1 and len(clicks) == 2 and all(near(c.box, MINUS) for c in clicks)


@pytest.mark.parametrize('category', ['侵蚀隧洞', '凝滞虚影'])
def test_template_fallback_still_clicks_when_the_shape_finds_nothing(monkeypatch, category):
    monkeypatch.setattr('game_hub.native.batch.count_control', lambda *_: None)
    port, _, _, clicks, sleeps, _, state = batch_port(category, frame('minus-disabled'), 1, 6)
    port.select_count(2)
    assert state[0].selected == 2 and len(clicks) == 1 and near(clicks[0].box, PLUS) and sleeps == []
    assert clicks[0].text in {'sr_batch_plus_v46', 'sr_batch_plus_v46_idle', 'sr_challenge_mission_battle_times_plus'}


def test_missing_button_is_observed_again_before_clicking():
    port, session, image_ref, clicks, sleeps, reads, state = batch_port('凝滞虚影', np.zeros((1080, 1920, 3), np.uint8), 2, 8, 30)
    original = port.read

    def read():
        if len(reads) == 2:  # the page finished sliding in on the third read
            image_ref[0] = frame('plus-hover')
        return original()
    port.read = read
    port.select_count(3)
    assert state[0].selected == 3 and len(clicks) == 1 and sleeps == [.4, .4] and len(reads) == 4


@pytest.mark.parametrize('target,word', [(5, '加号'), (1, '减号')])
def test_missing_button_stops_after_bounded_reads_with_plain_message(target, word):
    port, _, _, clicks, sleeps, reads, _ = batch_port('凝滞虚影', np.zeros((1080, 1920, 3), np.uint8), 2, 8, 30)
    with pytest.raises(Attention) as error:
        port.select_count(target)
    assert str(error.value) == f'挑战次数的{word}未唯一确认，未调整次数或挑战'
    assert clicks == [] and sleeps == [.4, .4, .4] and len(reads) == 4
