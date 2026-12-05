from datetime import datetime, timedelta, timezone

import pytest

from game_hub.mood import current_mood
from game_hub.store import Store

NOW = datetime(2026, 10, 23, 5, 0, tzinfo=timezone.utc)


class FakeStore:
    def __init__(self, runs, assist=None):
        self._runs, self._assist = runs, assist or {}

    def runs(self, limit):
        return self._runs[:limit]

    def setting(self, key, default=None):
        game = key.removeprefix('assist_control_')
        return {'enabled': True, 'token': 't'} if key.startswith('assist_control_') and self._assist.get(game) else (default or {})


def run(status, minutes_ago=None):
    finished = None if minutes_ago is None else (NOW - timedelta(minutes=minutes_ago)).isoformat()
    return {'status': status, 'finished_at': finished}


@pytest.mark.parametrize('runs,expected', [
    ([], 'idle'),
    ([run('running')], 'working'),
    ([run('queued'), run('succeeded', 1)], 'working'),
    ([run('succeeded', 5)], 'success'),
    ([run('needs_attention', 5)], 'attention'),
    ([run('unknown', 5)], 'attention'),
    ([run('failed', 5)], 'error'),
    ([run('cancelled', 5)], 'idle'),
    ([run('succeeded', 45)], 'idle'),  # old results fade back to idle
    ([run('succeeded', 20), run('failed', 3)], 'error'),  # newest finish wins regardless of list order
])
def test_mood_follows_queue_and_latest_result(runs, expected):
    assert current_mood(FakeStore(runs), NOW) == expected


def test_assist_shows_inspect_unless_a_task_runs():
    assert current_mood(FakeStore([run('succeeded', 5)], {'zzz': True}), NOW) == 'inspect'
    assert current_mood(FakeStore([run('running')], {'zzz': True}), NOW) == 'working'


def test_mood_reads_real_store(tmp_path):
    assert current_mood(Store(tmp_path)) == 'idle'


def test_tray_mood_images_exist_for_every_mood():
    from game_hub.desktop import mood_image
    from game_hub.mood import MOODS
    for mood in MOODS:
        assert mood_image(mood, 32).size == (32, 32)
