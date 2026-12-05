from __future__ import annotations

import sys
from pathlib import Path

import psutil
from filelock import FileLock

from .adapters import MaaEndAdapter
from .after_daily import close_if_wanted
from .native.adapter import NativeAdapter
from .maa_current import CurrentMaaAdapter
from .redact import redact
from .store import Conflict, Store


class RemovedAdapter:
    """Runs queued for the OneDragon adapter, removed on 2026-11-04, end without starting anything."""
    def execute(self, run, stopping):
        raise ValueError("一条龙配置已移除，请在游戏页保存自研配置")


def execute_one(store, adapter, run, stopping):
    level = None
    try:
        # An adapter may add the result pop-up's level (an error that stays on screen).
        status, message, *rest = adapter.execute(run, stopping)
        level = rest[0] if rest else None
    except (ValueError, KeyError, Conflict) as exc:
        status, message = "needs_attention", redact(str(exc))
    except Exception as exc:
        status, message = "unknown", "执行器异常，需要检查工具状态：" + redact(str(exc))
    if status == "succeeded":
        close_if_wanted(store, run, stopping)
    store.finish(run["id"], status, message, level=level)


def worker_main(directory: str, stop, ready, parent_pid: int):
    with FileLock(str(Path(directory) / "worker.lock"), timeout=0):
        store = Store(Path(directory))
        store.recover()
        adapters = {"endfield": MaaEndAdapter(store), "starrail": RemovedAdapter(), "zzz": RemovedAdapter()}
        native = NativeAdapter(store)
        current_maa = CurrentMaaAdapter(store)
        from .native.equipment_assist import Observer
        observer = Observer(store, stop.is_set)
        observer.reset()
        ready.set()
        try:
            while not stop.is_set() and psutil.pid_exists(parent_pid):
                run = store.claim()
                if run:
                    observer.close()
                    engine = run['snapshot'].get('engine')
                    # Source-only calibration convenience: reload a fixed set of
                    # native modules between jobs in the same worker. No extra
                    # process, endpoint or permission elevation is created. Frozen
                    # releases never load source from this development marker.
                    marker = Path(__file__).resolve().parent.parent / '.tmp' / 'native-source-reload'
                    if engine=='native' and not getattr(sys,'frozen',False) and marker.is_file():
                        if marker.read_text(encoding='utf8').strip()==str(Path(directory).resolve()):
                            import importlib
                            for name in ('navigation','ui','relic_reader','reward_screen','battle','batch','starrail','zzz_power','zzz','zzz_daily','zzz_trial','zzz_material','disc_reader','disc_reward','zzz_disc','calibration','runtime','adapter'):
                                module=importlib.import_module('game_hub.native.'+name)
                                importlib.reload(module)
                            native = sys.modules['game_hub.native.adapter'].NativeAdapter(store)
                    adapter = current_maa if engine=='maa_current' else native if engine=='native' else adapters[run['game']]
                    execute_one(store, adapter, run,
                                lambda: stop.is_set() or store.run(run["id"])["status"] == "cancelling")
                else:
                    observer.tick()
                    stop.wait(1)
        finally:
            observer.close()
