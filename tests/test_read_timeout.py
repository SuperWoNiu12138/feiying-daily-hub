"""A recognition that does not return in time is read again once before the item pauses (2026-11-24: one OCR job
of StarRail run 5a9df382 hung 20 s at battle start; the same frame reads in 0.1 s offline)."""
from types import SimpleNamespace

import numpy as np
import pytest

from game_hub.native.session import Attention, Session
from game_hub.native.ui import UI


class Job:
    def __init__(self, value=None, done=True):
        self.done, self.succeeded, self.value = done, done, value

    def get(self):
        return self.value


def ocr(text):
    result = SimpleNamespace(text=text, box=(10, 10, 50, 20), score=.99)
    return SimpleNamespace(nodes=[SimpleNamespace(recognition=SimpleNamespace(all_results=[result]))])


class Tasker:
    def __init__(self, hangs):
        self.hangs, self.stops, self.posted = hangs, 0, 0

    def post_recognition(self, *_):
        self.posted += 1
        return Job(done=False) if self.posted <= self.hangs else Job(ocr('生存索引'))

    def post_stop(self):
        self.stops += 1
        return Job()


class Controller:
    resolution = (1920, 1080)

    def post_screencap(self):
        return Job(np.zeros((1080, 1920, 3), np.uint8))


def session(monkeypatch, hangs):
    s = object.__new__(Session)
    s.readonly, s.stopping, s.deadline = True, lambda: False, float('inf')
    s.image, s.tasker, s.controller = None, Tasker(hangs), Controller()
    clock = iter(range(10**6))
    monkeypatch.setattr('game_hub.native.session.time.monotonic', lambda: next(clock))
    monkeypatch.setattr('game_hub.native.session.time.sleep', lambda _: None)
    return s


def test_one_hung_recognition_is_read_again_and_logged(monkeypatch):
    s = session(monkeypatch, hangs=1)
    logged = []
    words = UI(s, 'starrail', logged.append).read()
    assert [w.text for w in words] == ['生存索引']
    assert s.tasker.posted == 2 and s.tasker.stops >= 1
    assert logged == ['识别超时，未输入，重读一次']


def test_a_second_timeout_pauses_and_names_what_timed_out(monkeypatch):
    s = session(monkeypatch, hangs=2)
    with pytest.raises(Attention, match='^识别超时（重读一次仍超时）$'):
        s.read()
    assert s.tasker.posted == 2


def test_a_hung_screencap_is_named_as_such(monkeypatch):
    s = session(monkeypatch, hangs=0)
    s.controller.post_screencap = lambda: Job(done=False)
    with pytest.raises(Attention, match='^截屏超时（重读一次仍超时）$'):
        s.read()
