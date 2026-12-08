"""How long screenshots and recognition take is recorded, never acted on (2026-12-08: two OCR timeouts of ZZZ run
4cf50176 right after boot could not be told apart from a stuck engine)."""
import json

import pytest

from game_hub.native import session as session_module
from game_hub.native.session import Attention, machine_load, process_cpu_times, timing_stats
from tests.test_read_timeout import Job, session

LOAD = {'cpu_percent': 97.0, 'memory_percent': 81.0, 'top_cpu': [{'name': 'MsMpEng.exe', 'percent': 40.0}]}


def records(directory, s=None):
    if s is not None and getattr(s, '_sampler', None):
        s._sampler.join(5)     # the load is sampled on its own thread
    return [json.loads(line) for line in (directory / 'read-timings.jsonl').read_text(encoding='utf-8').splitlines()]


@pytest.fixture
def timed(monkeypatch, tmp_path):
    def make(hangs=0):
        s = session(monkeypatch, hangs)
        s.directory = tmp_path
        monkeypatch.setattr(session_module, 'machine_load', lambda: dict(LOAD))
        return s
    return make


def test_only_slow_reads_are_written_with_the_pc_load_and_every_read_is_summarized(timed, monkeypatch, tmp_path):
    s = timed()
    durations = iter([.2, .4, 5.5, .3])   # screencap, OCR, screencap, OCR
    monkeypatch.setattr(s, '_timed', lambda stage, run: (s._note_timing(stage, next(durations)), run())[1])
    s.read()
    s.read()
    slow, = records(tmp_path, s)
    assert slow['stage'] == 'screencap' and slow['seconds'] == 5.5 and not slow['timed_out']
    assert slow['cpu_percent'] == 97.0 and slow['top_cpu'][0]['name'] == 'MsMpEng.exe'
    s.write_timing_summary()
    summary = records(tmp_path)[-1]['summary']
    assert summary['screencap'] == {'count': 2, 'median': 5.5, 'p95': 5.5, 'max': 5.5}
    assert summary['OCR']['count'] == 2 and summary['OCR']['max'] == .4
    s.write_timing_summary()                   # once per session
    assert len(records(tmp_path)) == 2


def test_a_timeout_is_written_and_the_reread_still_happens(timed, tmp_path):
    s = timed(hangs=1)
    assert [w.text for w in s.read()] == ['生存索引']
    timeout, = [r for r in records(tmp_path, s) if r.get('timed_out')]
    assert timeout['stage'] == 'OCR' and timeout['seconds'] > 20


def test_a_second_timeout_still_pauses_with_both_written(timed, tmp_path):
    s = timed(hangs=2)
    with pytest.raises(Attention, match='^识别超时（重读一次仍超时）$'):
        s.read()
    assert [r['stage'] for r in records(tmp_path, s) if r.get('timed_out')] == ['OCR', 'OCR']


def test_a_record_that_cannot_be_written_never_stops_the_read(timed, tmp_path, monkeypatch):
    s = timed(hangs=1)
    s.directory = tmp_path / 'missing' / 'run'
    monkeypatch.setattr(session_module, 'machine_load', lambda: 1 / 0)
    assert [w.text for w in s.read()] == ['生存索引']
    s._sampler.join(5)
    s.write_timing_summary()
    assert not (tmp_path / 'missing').exists()


def test_a_load_that_cannot_be_read_still_writes_the_timing(timed, tmp_path, monkeypatch):
    s = timed(hangs=1)
    monkeypatch.setattr(session_module, 'machine_load', lambda: 1 / 0)
    s.read()
    timeout, = [r for r in records(tmp_path, s) if r.get('timed_out')]
    assert timeout['load'] == '未能读取'


def test_summary_statistics():
    assert timing_stats([3, 1, 2]) == {'count': 3, 'median': 2, 'p95': 3, 'max': 3}
    assert timing_stats([.123]) == {'count': 1, 'median': .12, 'p95': .12, 'max': .12}


def test_one_snapshot_lists_this_process():
    import os
    times = process_cpu_times()
    name, spent = times[os.getpid()]
    assert name.lower().startswith('python') and spent > 0 and len(times) > 20


def test_machine_load_reads_this_pc():
    load = machine_load(sample_seconds=.05)
    assert 0 <= load['cpu_percent'] <= 100 and 0 < load['memory_percent'] <= 100
    assert len(load['top_cpu']) <= 5 and all({'name', 'percent'} <= set(p) for p in load['top_cpu'])


def test_a_screencap_timeout_is_named_screencap(timed, tmp_path):
    s = timed()
    s.controller.post_screencap = lambda: Job(done=False)
    with pytest.raises(Attention):
        s.read()
    assert {r['stage'] for r in records(tmp_path, s)} == {'screencap'}
