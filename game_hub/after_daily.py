"""Closing a game once its daily run is done (user request 2026-10-31, a switch per game, off by default).

Only a whole regular run that succeeded closes the game: after a failed item or a stop the game stays open for the
user to look at, and single-item, navigation and calibration runs are not "the dailies". The attempt never changes
the run's result. Endfield closes only the game, never MaaEnd or the launcher; multi-account runs close the game
themselves; the older saved-profile MaaEnd adapter is not covered."""
from .autostart import regular_daily
from .native.session import Attention
from .preferences import load
from .redact import redact


def game_to_close(store, snapshot):
    engine = snapshot.get('engine')
    if engine == 'native':
        return snapshot['config']['game_path']
    if engine == 'maa_current':
        from .catalog import Catalog
        from .endfield_launcher import launch_spec
        return launch_spec(Catalog(store), snapshot['instance_id'])[1]
    return None


def close_if_wanted(store, run, stopping):
    """Called between a run's success and its end, so the next queued game starts after this one has closed."""
    snapshot = run['snapshot']
    if (run['game'] not in load(store)['close_after_daily'] or stopping() or snapshot.get('accounts')
            or not regular_daily(snapshot)):
        return
    from .native import accounts
    try:
        game = game_to_close(store, snapshot)
        if game is None:
            return
        if accounts.close_game(game):
            store.event(run['id'], '日常已完成，已关闭游戏')
        else:
            store.event(run['id'], '日常已完成，没有找到运行中的游戏进程，没有需要关闭的')
    except Attention:
        store.event(run['id'], '没能关闭游戏：等待后进程仍未退出，请手动关闭；日常结果不受影响', 'warning')
    except Exception as exc:  # the dailies are already done: nothing here may fail the run or the worker
        store.event(run['id'], '没能关闭游戏：' + redact(str(exc)) + '；日常结果不受影响', 'warning')
