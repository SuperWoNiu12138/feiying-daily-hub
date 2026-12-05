"""Closing a session ends the capture at once (2026-11-21: the yellow capture border stayed on ZZZ after a run)."""
import gc
import weakref
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Session


class Job:
    done = True


class Maa:
    """Stands in for the MaaFramework tasker/controller; destroying the controller is what ends the capture."""
    def post_stop(self):
        return Job()


def session():
    s = object.__new__(Session)
    s.tasker, s.controller = Maa(), Maa()
    return s


def test_close_drops_the_controller_even_while_the_session_sits_in_a_cycle():
    s = session()
    s.cycle = s                               # a finished session kept alive by a reference cycle
    controller, tasker = weakref.ref(s.controller), weakref.ref(s.tasker)
    gc.disable()
    try:
        s.close()
        assert controller() is None and tasker() is None
    finally:
        gc.enable()
    s.close()                                 # a second close is harmless


def test_an_engine_that_does_not_stop_keeps_both_and_reports_it(monkeypatch):
    s = session()
    stuck = Mock(done=False)
    s.tasker.post_stop = lambda: stuck
    clock = iter(range(0, 100, 5))
    monkeypatch.setattr('game_hub.native.session.time.monotonic', lambda: next(clock))
    monkeypatch.setattr('game_hub.native.session.time.sleep', lambda _: None)
    with pytest.raises(Attention, match='识别引擎未确认停止'):
        s.close()
    assert s.controller is not None and s.tasker is not None
