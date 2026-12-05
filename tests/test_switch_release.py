"""switch_release starts the new client once more when the first start exited without becoming ready (2026-11-24:
v1.0.99's first start through the elevated task failed with 任务执行器启动失败 and the platform stayed down)."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('switch_release', Path(__file__).parents[1] / 'scripts/switch_release.py')
switch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(switch)


@pytest.fixture
def clock(monkeypatch):
    now = [0.0]

    def sleep(seconds):
        now[0] += seconds
    monkeypatch.setattr(switch.time, 'sleep', sleep)
    monkeypatch.setattr(switch.time, 'monotonic', lambda: now[0])
    return now


def scenario(monkeypatch, clock, outcomes):
    """outcomes per start: 'ready', 'exits' (process shows up, then quits) or 'hangs' (keeps running, never ready)."""
    starts, state = [], {}

    def start():
        starts.append(clock[0])
        state.update(kind=outcomes[len(starts) - 1], at=clock[0])

    def alive():
        kind, age = state.get('kind'), clock[0] - state.get('at', 0)
        return [1] if kind == 'hangs' or (kind == 'exits' and age < 5) or (kind == 'ready' and age >= 1) else []

    monkeypatch.setattr(switch, 'release_processes', lambda release: alive())
    ready = lambda: {'version': 'new'} if state.get('kind') == 'ready' and clock[0] - state['at'] >= 2 else None
    return starts, start, ready


def test_a_start_that_exits_is_started_once_more(monkeypatch, clock):
    starts, start, ready = scenario(monkeypatch, clock, ['exits', 'ready'])
    start()
    assert switch.wait_ready(ready, start, Path('release'), attempts=2) == {'version': 'new'}
    assert len(starts) == 2 and starts[1] < 30   # noticed the exit early, not after the full 3 minutes


def test_it_gives_up_after_the_second_start_exits(monkeypatch, clock):
    starts, start, ready = scenario(monkeypatch, clock, ['exits', 'exits'])
    start()
    with pytest.raises(RuntimeError, match='did not start'):
        switch.wait_ready(ready, start, Path('release'), attempts=2)
    assert len(starts) == 2


def test_a_client_that_is_still_running_is_never_started_twice(monkeypatch, clock):
    starts, start, ready = scenario(monkeypatch, clock, ['hangs', 'ready'])
    start()
    with pytest.raises(RuntimeError, match='still running'):
        switch.wait_ready(ready, start, Path('release'), attempts=2)
    assert len(starts) == 1


def test_one_attempt_never_starts_again(monkeypatch, clock):
    starts, start, ready = scenario(monkeypatch, clock, ['exits', 'ready'])
    start()
    with pytest.raises(RuntimeError, match='did not start'):
        switch.wait_ready(ready, start, Path('release'), attempts=1)
    assert len(starts) == 1
