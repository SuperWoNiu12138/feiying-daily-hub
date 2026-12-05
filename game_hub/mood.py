"""绯英's current mood, derived from the shared run queue and assist state (presentation only)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

MOODS = ('idle', 'working', 'success', 'attention', 'error', 'rewards', 'inspect')
LABELS = {'idle': '摸鱼中', 'working': '努力干活中', 'success': '搞定啦', 'attention': '等你看一眼',
          'error': '出错了', 'rewards': '拿到奖励啦', 'inspect': '盯着结算中'}
# The plain theme's tray wording (preferences: theme 'plain').
PLAIN_LABELS = {'idle': '空闲', 'working': '执行中', 'success': '已完成', 'attention': '需要处理',
                'error': '出错', 'rewards': '已领取奖励', 'inspect': '结算辅助中'}
RESULT = {'succeeded': 'success', 'needs_attention': 'attention', 'unknown': 'attention', 'failed': 'error'}
RECENT = timedelta(minutes=30)


def current_mood(store, now: datetime | None = None) -> str:
    runs = store.runs(10)
    if any(run['status'] == 'running' and any(item.get('status') == 'waiting_user' for item in run.get('items', []))
           for run in runs):
        return 'attention'
    if any(run['status'] in ('queued', 'running', 'cancelling') for run in runs):
        return 'working'
    from .native.equipment_assist import assist_status
    for game in ('starrail', 'zzz'):
        try:
            if assist_status(store, game)['enabled']:
                return 'inspect'
        except Exception:
            continue
    now = now or datetime.now(timezone.utc)
    finished = [run for run in runs if run.get('finished_at')]
    if finished:
        latest = max(finished, key=lambda run: run['finished_at'])
        if now - datetime.fromisoformat(latest['finished_at']) <= RECENT:
            return RESULT.get(latest['status'], 'idle')
    return 'idle'
