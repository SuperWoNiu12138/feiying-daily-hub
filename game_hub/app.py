from __future__ import annotations

import asyncio
import logging
import multiprocessing
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import psutil
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from filelock import FileLock
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .adapters import tool_processes
from .mcp_server import create_mcp
from .version import VERSION
from .paths import SERVICE_ID, data_identity, default_data_dir
from .service import Hub
from .store import Conflict, Store
from .worker import worker_main
from .elevation import is_admin
from .native.config import NativeCatalog, NativeConfig, TASKS
from .native.rules import Equipment, KeepRule, decide, STATS
from .native.equipment_catalog import equipment_catalog
from .native.coffee_catalog import coffee_catalog
from .native.stages import stage_catalog, identify_stage
from .native.zzz_power import stage_catalog as zzz_stage_catalog

ROOT = Path(__file__).resolve().parent.parent


def cancel_current_maa_on_exit(store):
    # Persist cancellation before the worker's shutdown event. A pending UAC
    # helper must not click Start after the user has already quit the platform.
    for run in store.runs(10000):
        if run['status']=='running' and run['game']=='endfield':
            if store.run(run['id'], internal=True)['snapshot'].get('engine')=='maa_current':
                store.cancel(run['id'])


class ProfileInput(BaseModel):
    game: str = "endfield"
    instance_id: str = Field(min_length=1, max_length=128)
    timeout_seconds: int = Field(default=7200, ge=60, le=43200)
    enabled: bool = True


class RunInput(BaseModel):
    endfield_launch_only: bool = False
    profile_id: str = Field(min_length=1, max_length=200)
    request_key: str | None = Field(default=None, min_length=1, max_length=128)
    task_ids: list[str] | None = Field(default=None, min_length=1, max_length=10)
    navigation_only: bool = False
    navigation_origin: Literal['world', 'material-list'] | None = None
    navigation_stage_ids: list[str] | None = Field(default=None, min_length=1, max_length=100)
    settlement_inspect: bool = False
    settlement_apply: bool = False
    battle_check: bool = False
    zzz_material_check: Literal['team', 'single', 'remaining', 'recover'] | None = None
    zzz_disc_check: Literal['navigate', 'single', 'settlement', 'remaining', 'recover', 'sweep_probe', 'craft_probe', 'sweep_once', 'sweep_detail_probe', 'craft_once', 'sweep_resume'] | None = None
    zzz_trial_id: str | None = Field(default=None,pattern=r'^[0-9a-f]{32}$')


class AutostartInput(BaseModel):
    enabled: bool


class AutorunInput(BaseModel):
    enabled: bool
    games: list[Literal['endfield', 'starrail', 'zzz']] = Field(default_factory=list, max_length=3)
    delay: int | None = Field(default=None, ge=10, le=3600)  # absent keeps the saved delay
    once_per_day: bool | None = None  # absent keeps the saved choice
    schedule: bool | None = None  # absent keeps the saved choice
    schedule_time: str | None = Field(default=None, pattern=r'^\d{2}:\d{2}$')


class PreferencesInput(BaseModel):
    theme: Literal['feiying', 'plain'] | None = None  # absent keeps the saved value
    games: list[Literal['endfield', 'starrail', 'zzz']] | None = Field(default=None, min_length=1, max_length=3)
    close_after_daily: list[Literal['endfield', 'starrail', 'zzz']] | None = Field(default=None, max_length=3)
    run_order: list[Literal['endfield', 'starrail', 'zzz']] | None = Field(default=None, max_length=3)


class PowerInput(BaseModel):
    after_auto: bool | None = None  # absent keeps the saved choice
    schedule: bool | None = None
    time: str | None = Field(default=None, pattern=r'^\d{2}:\d{2}$')


class SettingsInput(BaseModel):
    endfield_launcher_path: str | None = Field(default=None, min_length=1, max_length=1000)
    maaend_path: str | None = Field(default=None, min_length=1, max_length=1000)
    starrail_path: str | None = Field(default=None, min_length=1, max_length=1000)
    zzz_path: str | None = Field(default=None, min_length=1, max_length=1000)


class AccountSaveInput(BaseModel):
    name: str = Field(default='', max_length=30)


class AccountChange(BaseModel):
    id: str = Field(pattern=r'^[0-9a-f]{8}$')
    name: str = Field(min_length=1, max_length=30)
    enabled: bool = True


class ResumeInput(BaseModel):
    checked_tools_stopped: bool


class ResolveInput(BaseModel):
    item_id: str = Field(min_length=1, max_length=100)
    action: Literal['continue', 'skip', 'stop']


class AssistInput(BaseModel):
    enabled: bool


class ElevatedTaskInput(BaseModel):
    enabled: bool
    acknowledged_risk: bool = False


class HotkeyInput(BaseModel):
    ctrl: bool = False
    alt: bool = False
    shift: bool = False
    win: bool = False
    key: str = Field(min_length=1, max_length=6)


class OpenUrlInput(BaseModel):
    url: str = Field(min_length=8, max_length=300)


# Only these pages may be opened in the system browser from the UI.
EXTERNAL_PAGES = ('https://maaend.com/', 'https://github.com/SuperWoNiu12138/feiying-daily-hub')


class RulePreview(BaseModel):
    equipment: Equipment
    rules: list[KeepRule] = Field(max_length=100)
    allow_partial_discard: bool = False
    discard_unconfigured_sets: bool = False
    game: Literal['starrail', 'zzz'] = 'starrail'


class WindowInput(BaseModel):
    game_path: str = Field(min_length=1, max_length=1000)


class ScreenInput(WindowInput):
    window_title: str = Field(default='', max_length=120)


def create_app(data_dir: Path | None = None, start_worker=True):
    directory = (data_dir or default_data_dir()).resolve()
    store = Store(directory)
    hub = Hub(store)
    mcp = create_mcp(hub)

    async def autorun_timer():
        # A login start (autostart.arm) or the daily schedule (schedule_tick) leaves a pending countdown; queue it once it runs out.
        from . import autostart
        while True:
            try:
                await asyncio.to_thread(autostart.schedule_tick, store)
                if autostart.pending(store):
                    await asyncio.to_thread(autostart.fire, hub)
            except Exception:
                logging.exception("Auto-run after login failed")
                store.set_setting("autorun_pending", None)
            try:
                from . import power
                await asyncio.to_thread(power.tick, store)
            except Exception:
                logging.exception("Automatic shutdown check failed")
                store.set_setting("shutdown_pending", None)
            await asyncio.sleep(1)

    async def auto_update_timer():
        # User switch (off by default); installs only while idle. Only installed releases update themselves.
        from . import updater
        await asyncio.sleep(120)
        while True:
            await asyncio.to_thread(updater.auto_tick, store, directory)
            await asyncio.sleep(60)

    async def evidence_retention_timer():
        # User switch (off by default); see evidence_retention.
        from . import evidence_retention
        while True:
            await asyncio.sleep(evidence_retention.TICK_SECONDS)
            try:
                await asyncio.to_thread(evidence_retention.tick, store, directory)
            except Exception:
                logging.exception("Evidence retention failed")

    @asynccontextmanager
    async def lifespan(app):
        lock = FileLock(str(directory / "platform.lock"), timeout=0)
        worker = None
        stop = None
        with lock:
            try:
                if start_worker:
                    # Refuse a second task owner while an older worker is still alive.
                    with FileLock(str(directory / "worker.lock"), timeout=0):
                        pass
                    context = multiprocessing.get_context("spawn")
                    stop, ready = context.Event(), context.Event()
                    worker = context.Process(target=worker_main, args=(str(directory), stop, ready, os.getpid()), daemon=True)
                    worker.start()
                    if not await asyncio.to_thread(ready.wait, 10):
                        raise RuntimeError("任务执行器启动失败，请检查是否已有平台在运行")
                app.state.worker = worker
                autorun = asyncio.create_task(autorun_timer()) if start_worker else None
                updating = asyncio.create_task(auto_update_timer()) if start_worker else None
                retention = asyncio.create_task(evidence_retention_timer()) if start_worker else None
                try:
                    async with mcp.session_manager.run():
                        yield
                finally:
                    if autorun:
                        autorun.cancel()
                    if updating:
                        updating.cancel()
                    if retention:
                        retention.cancel()
            finally:
                if worker:
                    cancel_current_maa_on_exit(store)
                    stop.set()
                    await asyncio.to_thread(worker.join, 35)
                    if worker.is_alive():
                        store.set_setting("queue_hold", "执行器未能正常退出，请确认工具已停止后恢复队列")
                        worker.terminate()
                        await asyncio.to_thread(worker.join, 5)

    app = FastAPI(title="绯英小助手", lifespan=lifespan)
    app.state.hub = hub
    allowed_hosts = ["localhost", "127.0.0.1", "[::1]"]
    if not start_worker:
        allowed_hosts.append("testserver")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)

    @app.middleware("http")
    async def local_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin:
            parsed = urlparse(origin)
            if parsed.scheme != request.url.scheme or parsed.netloc != request.url.netloc:
                return JSONResponse({"detail": "仅允许本机页面同源访问"}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "不接受跨站请求"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(KeyError)
    async def missing(request, exc):
        return JSONResponse({"detail": str(exc.args[0])}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.get("/api/update")
    def update_status():
        from . import updater
        return updater.status()

    @app.get("/api/update/check")
    def update_check(auto: bool = False):
        from . import updater
        return updater.check(force=not auto)

    @app.post("/api/update/download")
    def update_download(source: str | None = None):
        from . import updater
        return updater.start_download(directory, prefer=source)

    @app.post("/api/update/install")
    def update_install():
        from . import updater
        return updater.install(store, directory)

    @app.get("/api/update/auto")
    def update_auto_status():
        from . import updater
        return updater.auto_settings(store)

    @app.put("/api/update/auto")
    def update_auto_set(body: AutostartInput):
        from . import updater
        return updater.set_auto(store, body.enabled)

    @app.post("/api/update/defer")
    def update_defer():
        # The window holds unsaved edits: postpone an automatic install for a while.
        from . import updater
        updater.defer_auto()
        return {"ok": True}

    @app.get("/api/autostart")
    def autostart_status():
        from . import autostart
        autorun = autostart.autorun_settings(store)
        autorun["schedule_next"] = (autostart.next_time(store, "schedule_last_day", autorun["schedule_time"])
                                    if autorun["schedule"] else None)
        return {"enabled": autostart.enabled(), "reason": autostart.unsupported_reason(directory),
                "stale": autostart.stale_target(), "autorun": autorun, "delay_seconds": autorun["delay"], "delay_range": autostart.DELAY_RANGE}

    @app.post("/api/autostart")
    def set_autostart(body: AutostartInput):
        from . import autostart
        return {"enabled": autostart.set_enabled(body.enabled, directory), "stale": autostart.stale_target()}

    @app.put("/api/autorun")
    def set_autorun(body: AutorunInput):
        from . import autostart
        saved = autostart.save_autorun(store, body.enabled, body.games, body.delay, body.once_per_day,
                                       body.schedule, body.schedule_time)
        return {**saved, "schedule_next": autostart.next_time(store, "schedule_last_day", saved["schedule_time"])
                if saved["schedule"] else None}

    @app.post("/api/autorun/cancel")
    def cancel_autorun():
        from . import autostart
        return {"cancelled": autostart.cancel(store)}

    @app.get("/api/elevated-task")
    def elevated_task():
        from .elevation import ELEVATED_TASKS, elevated_task_installed, is_admin
        return {"enabled": all(elevated_task_installed(b) for b in ELEVATED_TASKS), "can_change": is_admin()}

    @app.post("/api/elevated-task")
    def set_elevated_task(body: ElevatedTaskInput):
        from .elevation import set_elevated_tasks
        from .paths import install_root
        if body.enabled and not body.acknowledged_risk:
            raise ValueError("开启前请先确认已了解风险")
        return set_elevated_tasks(body.enabled, install_root() / "client.cmd")

    @app.get("/api/evidence-retention")
    def evidence_retention_status():
        from . import evidence_retention
        return evidence_retention.status(store, directory)

    @app.put("/api/evidence-retention")
    def set_evidence_retention(body: AutostartInput):
        from . import evidence_retention
        evidence_retention.set_enabled(store, body.enabled)
        return evidence_retention.status(store, directory)

    @app.post("/api/open-url")
    def open_url(body: OpenUrlInput):
        if not body.url.startswith(EXTERNAL_PAGES):
            raise ValueError("不支持打开该链接")
        os.startfile(body.url)
        return {"opened": body.url}

    @app.get("/api/stop-hotkey")
    def stop_hotkey():
        from . import hotkey
        spec = hotkey.current(store)
        return {**hotkey.status(), "spec": spec, "label": hotkey.label(spec), "default": hotkey.DEFAULT,
                "keys": list(hotkey.KEYS)}

    @app.put("/api/stop-hotkey")
    def set_stop_hotkey(body: HotkeyInput):
        from . import hotkey
        spec = hotkey.save(store, body.model_dump())
        return {**hotkey.status(), "spec": spec, "label": hotkey.label(spec), "default": hotkey.DEFAULT,
                "keys": list(hotkey.KEYS)}

    @app.post("/api/diagnostics")
    def export_diagnostics():
        from .diagnostics import export, reveal
        path = export(store, directory)
        try:
            reveal(path)
        except OSError:
            pass
        return {"path": str(path)}

    @app.get("/api/onboarding")
    def onboarding():
        # Existing installs that already saved a game or MaaEnd are not walked through again.
        configured = any(store.setting(key) for key in ("native_starrail", "native_zzz", "maaend_path"))
        return {"done": bool(store.setting("onboarding_done", False)) or configured}

    @app.post("/api/onboarding")
    def finish_onboarding():
        store.set_setting("onboarding_done", True)
        return {"done": True}

    @app.get("/api/preferences")
    def get_preferences():
        from . import preferences
        return preferences.load(store)

    @app.put("/api/preferences")
    def set_preferences(body: PreferencesInput):
        from . import preferences
        return preferences.save(store, body.theme, body.games, body.close_after_daily, body.run_order)

    @app.get("/api/preferences/avatar")
    def get_avatar():
        from . import preferences
        path = preferences.avatar_path(store)
        if not path.is_file():
            raise KeyError("没有自定义头像")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.put("/api/preferences/avatar")
    async def set_avatar(request: Request):
        from . import preferences
        data = await request.body()
        return await asyncio.to_thread(preferences.save_avatar, store, data)

    @app.delete("/api/preferences/avatar")
    def remove_avatar():
        from . import preferences
        return preferences.remove_avatar(store)

    def power_view(saved):
        from .autostart import next_time
        return {**saved, "next": next_time(store, "shutdown_last_day", saved["time"]) if saved["schedule"] else None}

    @app.get("/api/power")
    def get_power():
        from . import power
        return power_view(power.settings(store))

    @app.put("/api/power")
    def set_power(body: PowerInput):
        from . import power
        return power_view(power.save(store, body.after_auto, body.schedule, body.time))

    @app.post("/api/power/cancel")
    def cancel_power():
        from . import power
        return {"cancelled": power.cancel(store)}

    @app.get("/api/health")
    def health():
        worker = getattr(app.state, "worker", None)
        return {"status": "ok", "worker_running": bool(worker and worker.is_alive()), "version": VERSION,
                "service_id": SERVICE_ID, "data_id": data_identity(directory), "elevated": is_admin()}

    @app.get("/api/overview")
    def overview():
        from .native.accounts import GAMES as ACCOUNT_GAMES, Accounts
        expired = [{'game': game, **account} for game in ACCOUNT_GAMES for account in Accounts(store, game).expired()]
        return {**hub.overview(), 'expired_logins': expired}

    @app.get('/api/notifications')
    def notifications(after: int | None = Query(default=None, ge=0)):
        return store.notifications(after)

    @app.post('/api/notifications/test')
    def test_notification():
        store.notice('通知测试成功', '这是测试通知。', 'success')
        return {'message':'通知已发送'}

    @app.get("/api/games")
    def games():
        return hub.games()

    @app.get("/api/tool")
    def tool(game: str = "endfield"):
        return hub.catalog_for(game).inspect()

    @app.post("/api/tools/{game}/open")
    def open_tool(game: str):
        return hub.open_tool(game)

    @app.put("/api/settings")
    def settings(body: SettingsInput):
        if any(run["status"] in ("queued", "running", "cancelling") for run in store.runs(10000)):
            raise Conflict("队列中存在任务，暂不能更换工具目录")
        changes = body.model_dump(exclude_none=True)
        if not changes:
            raise ValueError("请选择工具目录")
        for key, value in changes.items():
            path = Path(value).resolve()
            if key == 'endfield_launcher_path':
                if not path.is_file() or path.name.lower() != 'launcher.exe':
                    raise ValueError('请选择鹰角官方启动器 Launcher.exe，不能选择游戏 EXE')
                continue
            marker = {"maaend_path": "MaaEnd.exe", "starrail_path": "src/sr_od/context/sr_context.py",
                      "zzz_path": "src/zzz_od/context/zzz_context.py"}[key]
            if not (path / marker).is_file():
                raise ValueError("该目录中没有对应工具程序或源码")
        for key, value in changes.items():
            store.set_setting(key, str(Path(value).resolve()))
        return hub.catalog.inspect()

    @app.get("/api/profiles")
    def profiles():
        return store.profiles()

    @app.get('/api/native/{game}/equipment-assist')
    def equipment_assist_status(game: str):
        from .native.equipment_assist import assist_status
        return assist_status(store, game)

    @app.put('/api/native/{game}/equipment-assist')
    def equipment_assist_control(game: str, body: AssistInput):
        from .native.equipment_assist import set_assist
        return set_assist(store, game, body.enabled)

    @app.get("/api/native/{game}")
    def native_config(game: str):
        config = NativeCatalog(store, game).config()
        from .native.calibration import validation_record
        validation=validation_record() if game=='starrail' else {}
        capabilities={**validation,'regular_farming':True,'no_refill':True}
        return {"config": config.model_dump(), "stats": STATS, "catalog": equipment_catalog(game),
                "capabilities": capabilities,
                "coffee_catalog": coffee_catalog() if game == 'zzz' else None,
                "stage_catalog": stage_catalog() if game == 'starrail' else zzz_stage_catalog(),
                "tasks": [{"id": key, "label": label, "description": description,
                           "status": '常规副本已开放 · 不补体力' if key=='power' else validation.get('claims',{}).get(key, '待场景校准' if key in ('signin','shop','coffee') else '待实机验证')}
                          for key, label, description in TASKS[game]],
                "profile": next((p for p in store.profiles() if p["instance_id"] == "native:" + game), None)}

    @app.put("/api/native/{game}")
    def save_native(game: str, body: NativeConfig):
        if game != body.game:
            raise ValueError("游戏与配置不一致")
        return NativeCatalog(store, game).save(body)

    @app.post("/api/native/rules/preview")
    def preview_rules(body: RulePreview):
        return decide(body.equipment, body.rules, body.allow_partial_discard,
                      body.discard_unconfigured_sets, game=body.game).model_dump()

    @app.get("/api/native/windows/list")
    def native_windows():
        from .native.session import windows
        return [{"title": w.window_name} for w in windows() if w.window_name in ("崩坏：星穹铁道", "绝区零", "Honkai: Star Rail", "Zenless Zone Zero")]

    @app.post("/api/native/{game}/windows")
    def detect_windows(game: str, body: WindowInput):
        NativeCatalog(store, game)  # Validate the game independently of incomplete form fields.
        from .native.session import detect_game_windows
        return detect_game_windows(body.game_path)

    @app.post("/api/native/{game}/inspect")
    def inspect_native(game: str, body: NativeConfig):
        if game != body.game:
            raise ValueError("游戏与配置不一致")
        if any(r["status"] in ("queued", "running", "cancelling") for r in store.runs(10000)):
            raise Conflict("队列有任务时不能另建画面检测")
        from .native.session import Session
        session = Session(body, directory / "native-inspect" / game, lambda: False, readonly=True)
        try:
            words = session.read()
            session.evidence("screen")
            return {"words": [{"text": w.text, "score": w.score, "box": w.box} for w in words],
                    "message": "仅截屏与识别，未发送游戏输入"}
        finally:
            session.close()

    @app.post("/api/native/{game}/env-check")
    def env_check(game: str, body: NativeConfig):
        """Read-only: capture a few frames and judge window, capture, resolution, margin, brightness, HDR."""
        if game != body.game or game not in ("starrail", "zzz"):
            raise ValueError("游戏与配置不一致")
        if not body.game_path:
            raise ValueError("请先在「游戏与窗口」里选择游戏程序并识别窗口")
        if any(r["status"] in ("queued", "running", "cancelling") for r in store.runs(10000)):
            raise Conflict("有任务在排队或执行时不能检测运行环境")
        from .native.envcheck import check
        return check(body, directory / "native-inspect" / game)

    def idle_queue(action):
        if any(r["status"] in ("queued", "running", "cancelling") for r in store.runs(10000)):
            raise Conflict("有任务在排队或执行时不能" + action)

    @app.get("/api/native/{game}/accounts")
    def list_accounts(game: str):
        from .native.accounts import Accounts
        return {"accounts": Accounts(store, game).listing()}

    @app.post("/api/native/{game}/accounts/current")
    def save_current_account(game: str, body: AccountSaveInput):
        """Read-only: the UID on screen and the game's saved login; no input, no focus change."""
        from .native.accounts import Accounts, read_login, read_uid
        from .native.session import Session
        accounts = Accounts(store, game)
        idle_queue("保存账号")
        config = NativeCatalog(store, game).config()
        if not config.game_path:
            raise ValueError("请先在「游戏与窗口」里选择游戏程序")
        session = Session(config, directory / "native-inspect" / game, lambda: False, readonly=True)
        try:
            uid = read_uid(session, game)
        finally:
            session.close()
        if uid is None:
            raise ValueError("画面上读不到 UID：请进入游戏停在大世界或菜单页（左下角/右下角能看到 UID）后再保存")
        return {"account": accounts.add_current(uid, read_login(game), body.name),
                "accounts": accounts.listing()}

    @app.put("/api/native/{game}/accounts")
    def update_accounts(game: str, body: list[AccountChange]):
        from .native.accounts import Accounts
        accounts = Accounts(store, game)
        idle_queue("修改账号")
        return {"accounts": accounts.update([change.model_dump() for change in body])}

    @app.put("/api/native/{game}/accounts/{account_id}/settings")
    def save_account_settings(game: str, account_id: str, body: dict[str, dict]):
        from .native.accounts import Accounts
        accounts = Accounts(store, game)
        idle_queue("修改账号")
        return {"accounts": accounts.save_settings(account_id, body, NativeCatalog(store, game).config())}

    @app.delete("/api/native/{game}/accounts/{account_id}")
    def delete_account(game: str, account_id: str):
        from .native.accounts import Accounts
        accounts = Accounts(store, game)
        idle_queue("删除账号")
        return {"accounts": accounts.delete(account_id)}

    @app.post("/api/native/{game}/accounts/login-page")
    def open_login_page(game: str):
        """Close the game, keep a copy of its login, clear it and start the game on its login page.

        The user logs in by hand; nothing is typed here (the 退出登录 button in the game is never needed)."""
        from .native.accounts import Accounts, close_game, read_login, write_login
        Accounts(store, game)
        idle_queue("切换到登录页")
        config = NativeCatalog(store, game).config()
        path = Path(config.game_path)
        if not path.is_file() or path.suffix.lower() != ".exe":
            raise ValueError("请先在「游戏与窗口」里选择游戏程序")
        close_game(config.game_path)
        login = read_login(game)
        if login:
            store.set_setting("accounts_login_backup_" + game, {"saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                                               "login": protect_login(login)})
        write_login(game, {})
        from .external_process import popen as popen_external
        try:
            popen_external([str(path)], cwd=str(path.parent))
        except OSError as exc:
            if getattr(exc, "winerror", None) != 740:
                raise ValueError("游戏启动失败：" + str(exc)) from exc
            from .elevation import launch_elevated
            launch_elevated([str(path)], path.parent)
        return {"message": "游戏已在登录页启动：请登录要添加的号，进入游戏后点「保存当前账号」"}

    def protect_login(login):
        import json
        from .native.accounts import protect
        return protect(json.dumps(login))

    @app.get("/api/native/{game}/env-check")
    def last_env_check(game: str):
        import json
        path = directory / "native-inspect" / game / "env-check-result.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    @app.post('/api/native/{game}/stage/inspect')
    def inspect_stage(game: str, body: ScreenInput):
        if game != 'starrail':
            raise ValueError('当前仅支持读取崩铁关卡')
        if any(r['status'] in ('queued', 'running', 'cancelling') for r in store.runs(10000)):
            raise Conflict('队列有任务时不能另建画面检测')
        from .native.session import Session, detect_game_windows
        title = body.window_title
        if not title.strip():
            detected = detect_game_windows(body.game_path)['windows']
            if len(detected) != 1:
                raise ValueError('请先在游戏与配置中识别并选择游戏窗口')
            title = detected[0]['title']
        # Partial form is intentional: stage, rules and battle consent need not
        # exist yet. This endpoint cannot submit a task, launch or focus a game.
        config = NativeConfig(game=game, game_path=body.game_path, window_title=title)
        session = Session(config, directory/'native-inspect'/game, lambda:False, readonly=True)
        try:
            words = session.read()
            session.evidence('stage')
            stage = identify_stage(words)
            return {'stage':stage, 'message':'仅读取关卡，未点击挑战、未消耗体力；请核对目标后保存'}
        finally:
            session.close()

    @app.post("/api/profiles")
    def save_profile(body: ProfileInput):
        return hub.catalog_for(body.game).save(body.instance_id, body.timeout_seconds, body.enabled)

    @app.post("/api/runs")
    def submit(body: RunInput):
        return hub.submit(body.profile_id, body.request_key, body.task_ids, body.navigation_only, body.settlement_inspect, body.settlement_apply, body.battle_check, body.navigation_stage_ids, body.navigation_origin, body.zzz_material_check, body.zzz_trial_id, zzz_disc_check=body.zzz_disc_check, endfield_launch_only=body.endfield_launch_only)

    @app.get("/api/runs")
    def runs(limit: int = Query(default=50, ge=1, le=100)):
        return store.runs(limit)

    @app.get("/api/runs/{run_id}")
    def run(run_id: str):
        return store.run(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str):
        return store.cancel(run_id)

    @app.post("/api/runs/{run_id}/resolve")
    def resolve(run_id: str, body: ResolveInput):
        return store.resolve(run_id, body.item_id, body.action)

    @app.get("/api/runs/{run_id}/logs")
    def logs(run_id: str, after: int = Query(default=0, ge=0)):
        return store.events(run_id, after)

    @app.post("/api/queue/resume")
    def resume(body: ResumeInput):
        if not body.checked_tools_stopped:
            raise ValueError("请先确认工具已停止")
        if tool_processes(hub.catalog.root):
            raise Conflict("MaaEnd 仍在运行，请先停止它")
        for run in store.runs(10000):
            if run["status"] == "unknown" and run["pid"]:
                try:
                    proc = psutil.Process(run["pid"])
                    internal = store.run(run["id"], internal=True)
                    if proc.create_time() == internal["process_created"]:
                        raise Conflict("上次执行的工具进程仍在运行，请先停止它")
                except psutil.NoSuchProcess:
                    pass
        store.resume()
        return {"resumed": True}

    app.mount("/mcp", mcp.streamable_http_app())
    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/")
        def index():
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store"})
    else:
        @app.get("/")
        def build_required():
            return JSONResponse({"message": "请先运行 frontend 中的 npm run build", "api": "/docs"})
    return app
