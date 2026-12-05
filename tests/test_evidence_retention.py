"""data/native-runs stays bounded: only frames of finished runs go, and only with the user's switch on."""
import os

from fastapi.testclient import TestClient

from game_hub import diagnostics, evidence_retention as er
from game_hub.app import create_app
from game_hub.store import Store

NOW = 2_000_000_000
DAY = 86400
OLD = NOW - 30 * DAY


def frame(data, run, name, content=None, size=10, at=OLD):
    folder = data / 'native-runs' / run
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(content if content is not None else f'{run}/{name}'.encode().ljust(size, b'.'))
    os.utime(path, (at, at))
    return path


def finished(*ids):
    return [{'id': run, 'status': 'succeeded', 'created_at': f'2026-10-{i + 1:02d}T00:00:00+00:00'}
            for i, run in enumerate(ids)]


def names(paths):
    return sorted(f'{p.parent.name}/{p.name}' for p in paths)


def plan(data, runs, validation=(), **options):
    # Three newest stand-ins keep the diagnostics window off the runs a test looks at.
    return er.plan(data, runs + [{'id': f'z{i}', 'status': 'succeeded', 'created_at': f'2027-01-0{i + 1}T00:00:00+00:00'}
                                 for i in range(3)], validation, NOW, **options)


def test_exact_duplicates_keep_the_oldest_copy_and_never_touch_anything_else(tmp_path):
    first = frame(tmp_path, 'a', 'navigation-1.png', b'same', at=OLD)
    later = frame(tmp_path, 'b', 'navigation-1.png', b'same', at=OLD + 10)
    other = frame(tmp_path, 'b', 'navigation-2.png', b'diff', at=OLD + 10)
    sidecar = later.with_suffix('.json')
    sidecar.write_text('[]')
    result = plan(tmp_path, finished('a', 'b'))
    assert names(result['duplicates']) == ['b/navigation-1.png'] and result['evicted'] == []
    assert first.exists() and later.exists() and other.exists() and sidecar.exists()  # a plan removes nothing


def test_a_recent_frame_is_not_a_duplicate_but_its_older_twin_is(tmp_path):
    frame(tmp_path, 'a', 'x.png', b'same', at=OLD)
    frame(tmp_path, 'b', 'x.png', b'same', at=NOW - DAY)
    assert names(plan(tmp_path, finished('a', 'b'))['duplicates']) == ['a/x.png']


def test_each_replay_class_keeps_its_own_copy_of_a_duplicate(tmp_path):
    frame(tmp_path, 'a', 'navigation-1.png', b'same', at=OLD)
    frame(tmp_path, 'a', 'attention-a.png', b'same', at=OLD + 1)
    frame(tmp_path, 'b', 'attention-a.png', b'same', at=OLD + 2)
    frame(tmp_path, 'b', 'relic-0.png', b'same', at=OLD + 3)
    assert names(plan(tmp_path, finished('a', 'b'))['duplicates']) == ['a/navigation-1.png', 'b/attention-a.png']


def test_validation_runs_and_the_diagnostics_window_are_never_removed(tmp_path):
    frame(tmp_path, 'valid', 'x.png', b'same', at=OLD)
    frame(tmp_path, 'older', 'x.png', b'same', at=OLD - 10)
    for i in range(20):
        frame(tmp_path, 'latest', f'navigation-{i:02d}.png', b'twin', at=OLD + i)
        frame(tmp_path, 'older', f'navigation-{i:02d}.png', b'twin', at=OLD - 100 + i)
    frame(tmp_path, 'latest', 'acct1-attention-a.png', size=50, at=OLD)
    runs = finished('older', 'valid', 'b1', 'b2', 'latest')
    evidence = tmp_path / 'native-runs' / 'latest'
    exported = diagnostics.exported_pictures(evidence)
    result = er.plan(tmp_path, runs, {'valid'}, NOW, cap=1, class_keep={})
    removed = set(result['duplicates']) | set(result['evicted'])
    assert not removed & exported and {'valid/x.png'}.isdisjoint(names(removed))
    assert 'older/x.png' in names(removed)
    assert diagnostics.exported_pictures(evidence) == exported


def test_over_the_cap_thins_the_largest_kind_oldest_first_and_recent_frames_last(tmp_path):
    for i in range(4):
        frame(tmp_path, 'a', f'zzz-battle-{i}.png', size=100, at=OLD + i)
    frame(tmp_path, 'a', 'rare-page.png', size=100, at=OLD)
    frame(tmp_path, 'a', 'zzz-battle-9.png', size=100, at=NOW - DAY)
    result = plan(tmp_path, finished('a'), cap=300, class_keep={})
    assert names(result['evicted']) == ['a/zzz-battle-0.png', 'a/zzz-battle-1.png', 'a/zzz-battle-2.png']
    assert result['after_bytes'] == 300 and result['over_cap'] is False
    result = plan(tmp_path, finished('a'), cap=100, class_keep={})
    assert names(result['evicted']) == ['a/rare-page.png', 'a/zzz-battle-0.png', 'a/zzz-battle-1.png',
                                        'a/zzz-battle-2.png', 'a/zzz-battle-3.png']  # older ones first, then recent


def test_regression_classes_keep_their_newest_frames_including_multi_account_names(tmp_path):
    for i in range(3):
        frame(tmp_path, 'a', f'relic-{i}.png', size=100, at=OLD + i)
        frame(tmp_path, 'a', f'acct2-zzz-disc-item-{i}-batch.png', size=100, at=OLD + i)
        frame(tmp_path, 'a', f'acct1-attention-{i}.png', size=100, at=OLD + i)
        frame(tmp_path, 'a', f'battle-settlement-{i}.png', size=100, at=OLD + i)
    result = plan(tmp_path, finished('a'), cap=0, class_keep={'relic': 1, 'disc': 2, 'attention': 1, 'settlement': 1})
    assert names(result['evicted']) == ['a/acct1-attention-0.png', 'a/acct1-attention-1.png',
                                        'a/acct2-zzz-disc-item-0-batch.png',
                                        'a/battle-settlement-0.png', 'a/battle-settlement-1.png',
                                        'a/relic-0.png', 'a/relic-1.png']
    assert result['over_cap'] is True  # what must stay is reported, not removed


def test_unfinished_runs_and_unknown_folders_are_left_alone(tmp_path):
    frame(tmp_path, 'going', 'x.png', b'same', at=OLD)
    frame(tmp_path, 'stray', 'y.png', b'same', at=OLD)
    runs = [{'id': 'going', 'status': 'running', 'created_at': '2026-10-01'}]
    result = plan(tmp_path, runs, cap=0, class_keep={})
    assert result['duplicates'] == [] and result['evicted'] == [] and result['png_bytes'] == 8


def make_store(data):
    store = Store(data)
    store.set_setting('onboarding_done', True)
    return store


def patch_runs(monkeypatch, runs):
    monkeypatch.setattr(er, 'run_rows', lambda store: runs)


def test_tick_does_nothing_until_the_user_turns_the_switch_on(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    frame(tmp_path, 'a', 'x.png', b'same', at=OLD)
    twin = frame(tmp_path, 'b', 'x.png', b'same', at=OLD + 1)
    patch_runs(monkeypatch, finished('a', 'b', 'c1', 'c2', 'c3'))
    monkeypatch.setattr(er, 'validation_ids', lambda: set())
    assert er.tick(store, tmp_path, now=NOW) is None and twin.exists()
    er.set_enabled(store, True)
    assert er.tick(store, tmp_path, now=NOW)['removed'] == 1 and not twin.exists()
    assert (tmp_path / 'native-runs' / 'a' / 'x.png').exists()
    assert store.setting(er.LAST_KEY)['freed_bytes'] == 4


def test_tick_runs_once_a_day_and_never_while_busy(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    frame(tmp_path, 'a', 'x.png', b'same', at=OLD)
    twin = frame(tmp_path, 'b', 'x.png', b'same', at=OLD + 1)
    patch_runs(monkeypatch, finished('a', 'b', 'c1', 'c2', 'c3'))
    monkeypatch.setattr(er, 'validation_ids', lambda: set())
    er.set_enabled(store, True)
    monkeypatch.setattr(er, 'busy', lambda _: True)
    assert er.tick(store, tmp_path, now=NOW) is None and twin.exists()
    monkeypatch.setattr(er, 'busy', lambda _: False)
    assert er.tick(store, tmp_path, now=NOW) is not None and not twin.exists()
    assert er.tick(store, tmp_path, now=NOW + DAY - 1) is None
    assert er.tick(store, tmp_path, now=NOW + DAY) is not None


def test_a_run_that_starts_midway_stops_the_removal(tmp_path, monkeypatch):
    store = make_store(tmp_path)
    frame(tmp_path, 'a', 'x.png', b'same', at=OLD)
    twin = frame(tmp_path, 'b', 'x.png', b'same', at=OLD + 1)
    patch_runs(monkeypatch, finished('a', 'b', 'c1', 'c2', 'c3'))
    monkeypatch.setattr(er, 'validation_ids', lambda: set())
    er.set_enabled(store, True)
    answers = iter([False, True])
    monkeypatch.setattr(er, 'busy', lambda _: next(answers))
    assert er.tick(store, tmp_path, now=NOW) is None and twin.exists()
    assert store.setting(er.LAST_KEY) is None  # still due once the run has ended


def test_busy_sees_queued_runs_and_countdowns(tmp_path):
    store = make_store(tmp_path)
    assert er.busy(store) is False
    store.set_setting('autorun_pending', {'deadline': 1, 'games': ['zzz']})
    assert er.busy(store) is True


def test_validation_ids_come_from_the_real_asset():
    assert len(er.validation_ids()) == 7


def test_api_is_off_by_default_and_saves_the_switch(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        frame(tmp_path / 'data', 'a', 'x.png', size=25)
        status = client.get('/api/evidence-retention').json()
        assert status == {'enabled': False, 'cap_bytes': er.CAP_BYTES, 'png_bytes': 25, 'last': None}
        assert client.put('/api/evidence-retention', json={'enabled': True}).json()['enabled'] is True
        assert client.get('/api/evidence-retention').json()['enabled'] is True
