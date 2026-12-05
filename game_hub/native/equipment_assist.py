"""Opt-in settlement observer, run only by the existing desktop worker."""
from __future__ import annotations

import ctypes
import json
import time
import uuid
from ctypes import wintypes

from .config import NativeCatalog
from .session import Attention, Cancelled, Session, game_windows

GAMES = ('starrail', 'zzz')


def check_game(game):
    if game not in GAMES:
        raise ValueError('装备实时辅助仅支持星铁和绝区零')


def saved_config(store, game):
    check_game(game)
    catalog = NativeCatalog(store, game)
    profile = store.profile(f'{game}-native:{game}')
    catalog.validate(profile)
    config = catalog.config()
    if not config.rules and not config.discard_unconfigured_sets:
        raise ValueError('请先保存装备保留规则，或明确开启未配置套装弃置')
    return config


def assist_status(store, game):
    check_game(game)
    control = store.setting('assist_control_' + game, {})
    state = store.setting('assist_state_' + game, {})
    # A command wins over stale state from the previous generation.
    if state.get('token') != control.get('token'):
        state = {'state': 'waiting' if control.get('enabled') else 'off',
                 'message': '等待前台游戏结算' if control.get('enabled') else '已关闭'}
    return {**state, 'enabled': bool(control.get('enabled')), 'game': game}


def set_assist(store, game, enabled):
    check_game(game)
    if enabled:
        saved_config(store, game)
    store.set_setting('assist_control_' + game, {'enabled': enabled, 'token': uuid.uuid4().hex})
    return assist_status(store, game)


def foreground():
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    return user32.GetForegroundWindow()


def input_stamp():
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        raise Attention('无法核对用户输入状态，暂停装备辅助')
    return info.dwTime


class AssistSession(Session):
    """Never launch/focus a game; cancel on foreground or user-input changes."""
    def __init__(self, config, directory, stopping):
        self.expected_input = None
        self.own_input = False
        try:
            super().__init__(config, directory, stopping, readonly=True, attach_only=True)
        except Exception:
            self.close()
            raise

    def user_idle(self):
        # GetLastInputInfo includes our own input too; this is used only before
        # arming. During a batch, stamps between our own operations detect conflicts.
        now = ctypes.windll.kernel32.GetTickCount()
        return ((now - input_stamp()) & 0xffffffff) >= 1000

    def check(self, input_action=False):
        super().check(input_action=input_action)
        if hasattr(self, 'hwnd') and foreground() != self.hwnd:
            raise Attention('游戏失去前台，装备辅助已暂停')
        if self.expected_input is not None and not self.own_input and input_stamp() != self.expected_input:
            raise Attention('检测到用户操作，装备辅助已暂停；请确认画面后重新开启')

    def focus(self):
        raise Attention('装备辅助不会切换或抢占游戏前台')

    def _regain(self):
        self.focus()

    def arm(self):
        self.check()
        self.expected_input = input_stamp()
        self.readonly = False

    def _input(self, operation, *args):
        self.check(input_action=True)
        self.own_input = True
        try:
            return operation(*args)
        finally:
            self.own_input = False
            self.expected_input = input_stamp()

    def click(self, word):
        return self._input(super().click, word)

    def key(self, code):
        return self._input(super().key, code)

    def swipe(self, start, end, duration=500):
        return self._input(super().swipe, start, end, duration)


class SettlementContext:
    """Settlement-only ZZZ context, no battle port or farming budget."""
    def __init__(self, ui):
        self.u, self.s = ui, ui.s

    def settlement(self):
        return (len(self.u.targets('完成', (1560,990,1850,1065))) == 1 and
                len(self.u.targets('再来一次', (1200,990,1530,1065))) == 1 and
                len(self.u.targets('挑战结果', (700,130,1250,300))) == 1 and
                len(self.u.targets('完成区域巡防', (100,650,400,730))) == 1)

    def gold_rewards(self):
        # Pure detection, shared with farming; never constructs a DiscPort.
        from .zzz_disc import DiscPort
        return DiscPort.gold_rewards(self)


def screen_kind(ui, game):
    # Only reliable anchor text participates in automatic triggers.
    original = ui.words
    ui.words = [w for w in original if w.score >= .95]
    try:
        if game == 'starrail':
            settlement = (ui.text('挑战成功|挑战完成', (600,150,1300,330)) and
                          ui.text('退出关卡', (400,850,1000,1080)) and
                          ui.text('再来一次|再次挑战', (1050,850,1500,1080)))
            if settlement:
                return 'settlement'
            from .battle import auto_state
            if auto_state(ui.s.image) is not None:
                return 'away'
        else:
            if SettlementContext(ui).settlement():
                return 'settlement'
            if (len(ui.s.template('zzz_battle_pause',(60,40,140,115),threshold=.96)) == 1 and
                    len(ui.targets(r'\d{1,5}/\d{1,5}',(200,60,460,125))) == 1):
                return 'away'
        # The established world recognizer is readonly, never navigates.
        if ui.world():
            return 'away'
        return 'unknown'
    finally:
        ui.words = original


def settlement_port(session, game):
    if game == 'starrail':
        from .reward_screen import RewardScreen
        return RewardScreen(session)
    from .ui import UI
    from .disc_reward import DiscRewards
    return DiscRewards(SettlementContext(UI(session, game, lambda _: None)), batch_number=0)


class Observer:
    def __init__(self, store, stopping, session_factory=AssistSession,
                 window_finder=game_windows, foreground_fn=foreground,
                 classify=screen_kind, port_factory=settlement_port, external_busy=None):
        self.store, self.stopping = store, stopping
        self.session_factory, self.window_finder = session_factory, window_finder
        self.foreground_fn, self.classify, self.port_factory = foreground_fn, classify, port_factory
        self.external_busy = external_busy or self._external_busy
        self.candidates = {}
        self.sessions = {}
        self.external_checked = 0.0
        self.external_occupied = ''

    def _external_busy(self):
        from ..catalog import Catalog
        from ..adapters import tool_processes
        # Conservatively yield even to an idle external tool; no shared input lease. Named so the user knows what to close.
        return 'MaaEnd' if tool_processes(Catalog(self.store).root) else ''

    def reset(self):
        # Opt-in is session scoped. Restart must never silently resume input.
        for game in GAMES:
            self.close_session(game)
            set_assist(self.store, game, False)

    def close_session(self, game):
        record = self.sessions.pop(game, None)
        if record:
            try:
                record[1].close()
            except Exception:
                self.store.set_setting('queue_hold', '装备辅助识别器未确认退出，请核对工具后恢复队列')

    def close(self):
        for game in GAMES:
            self.close_session(game)
        self.candidates.clear()

    def state(self, game, control, state, message, **values):
        value = {'token': control.get('token'), 'state': state, 'message': message, **values}
        if self.store.setting('assist_state_' + game) != value:
            self.store.set_setting('assist_state_' + game, value)

    def blocked(self):
        """Why the assist must wait, or '' when it may observe."""
        if self.stopping():
            return '其他任务或工具占用中，辅助等待'
        if self.store.setting('queue_hold'):
            return '任务队列已暂停，辅助等待；恢复队列后自动开始'
        with self.store.connect() as db:
            if db.execute("SELECT 1 FROM runs WHERE status IN ('queued','running','cancelling') LIMIT 1").fetchone():
                return '有日常任务在排队或执行，辅助等待；任务结束后自动开始'
        if time.monotonic() - self.external_checked >= .5:
            tool = self.external_busy()
            self.external_occupied = (tool if isinstance(tool, str) else '外部工具') if tool else ''
            self.external_checked = time.monotonic()
        if self.external_occupied:
            return f'{self.external_occupied} 正在运行，辅助等待；关闭它（包括托盘图标）后自动开始'
        return ''

    def tick(self):
        for game in GAMES:
            control = self.store.setting('assist_control_' + game, {})
            if not control.get('enabled'):
                self.candidates.pop(game, None)
                self.close_session(game)
                continue
            session = None
            try:
                reason = self.blocked()
                if reason:
                    self.close_session(game)
                    self.candidates.pop(game, None)
                    self.state(game, control, 'waiting', reason)
                    continue
                config = saved_config(self.store, game)
                matches, _ = self.window_finder(config.game_path, config.window_title or None)
                if len(matches) != 1 or matches[0][0].hwnd != self.foreground_fn():
                    self.close_session(game)
                    self.candidates.pop(game, None)
                    self.state(game, control, 'waiting', '等待已运行的游戏位于前台；不会自动启动或切换')
                    continue
                window, pid = matches[0]
                identity = [int(window.hwnd), pid]
                digest = config.digest()
                def cancelled(game=game, control=control, digest=digest):
                    latest = self.store.setting('assist_control_' + game, {})
                    return (latest != control or self.blocked() or
                            saved_config(self.store, game).digest() != digest)
                folder = self.store.directory/'equipment-assist'/game
                session_key = (control.get('token'), identity, digest)
                if self.sessions.get(game, (None,))[0] != session_key:
                    self.close_session(game)
                    session = self.session_factory(config, folder/'observer', cancelled)
                    self.sessions[game] = (session_key, session)
                else:
                    session = self.sessions[game][1]
                from .ui import UI
                ui = UI(session, game, lambda _: None)
                ui.read()
                kind = self.classify(ui, game)
                candidate = (control.get('token'), identity, kind, digest)
                prior, count = self.candidates.get(game, (None, 0))
                count = count + 1 if prior == candidate else 1
                self.candidates[game] = (candidate, count)
                latch = self.store.setting('assist_latch_' + game, {})
                if kind == 'away' and count >= 2:
                    self.store.set_setting('assist_latch_' + game, {})
                if kind != 'settlement' or count < 2:
                    self.state(game, control, 'observing', '观察中，等待稳定的刷本结算页面')
                    continue
                if latch:
                    # Persist across off/on and restart. Unknown screens/details never rearm.
                    self.state(game, control, 'waiting_next', latch.get('message', '本批已接管过；等待离开结算并进入下一批'),
                               last_batch=latch.get('batch'), counts=latch.get('counts', {}))
                    continue
                if hasattr(session, 'user_idle') and not session.user_idle():
                    self.state(game, control, 'observing', '等待用户停止操作约一秒后再接管结算')
                    continue
                session.check()
                if cancelled():
                    raise Cancelled()
                batch = uuid.uuid4().hex
                self.store.set_setting('assist_latch_' + game, {'batch': batch, 'window': identity})
                session.directory = folder/batch
                session.directory.mkdir(parents=True, exist_ok=True)
                session.evidence('before')
                (session.directory/'rules.json').write_text(
                    config.model_dump_json(indent=2), encoding='utf-8')
                self.state(game, control, 'processing', '正在按保存规则处理本批装备，请暂勿操作游戏', last_batch=batch)
                self.store.notice('装备实时辅助', '正在处理本批结算，请暂勿操作游戏；不会继续挑战', 'info')
                session.deadline = time.monotonic() + config.timeout_seconds
                session.arm()
                from .settlement import process_settlement
                events = []
                results = process_settlement(self.port_factory(session, game), config.rules,
                    config.allow_partial_discard, events.append, cancelled,
                    config.discard_unconfigured_sets, game=game)
                session.evidence('after')
                counts = {action: sum(r['action'] == action for r in results)
                          for action in ('lock','discard','review','unchanged','keep')}
                message = (f"本批：锁定 {counts['lock']}，弃置 {counts['discard']}，待看 {counts['review']}，"
                           f"原样保留 {counts['unchanged']+counts['keep']}；未继续挑战")
                (session.directory/'result.json').write_text(json.dumps(
                    {'game':game,'batch':batch,'rules_digest':digest,'results':results,'events':events},
                    ensure_ascii=False, indent=2), encoding='utf-8')
                self.state(game, control, 'waiting_next', message, last_batch=batch, counts=counts)
                self.store.set_setting('assist_latch_' + game,
                    {'batch':batch,'window':identity,'message':message,'counts':counts})
                self.store.notice('装备实时辅助完成', message, 'warning' if counts['review'] else 'success')
                self.close_session(game)
            except Exception as exc:
                message = str(exc) or '辅助已取消或有其他任务待执行，请核对页面后重新开启'
                if session is not None:
                    try:
                        session.evidence('paused')
                        (session.directory/'error.json').write_text(
                            json.dumps({'message': message}, ensure_ascii=False), encoding='utf-8')
                    except Exception:
                        pass  # diagnostics must never mask cancellation or allow more input
                # Don't overwrite a newer user command; only disable this generation.
                with self.store.connect() as db:
                    disabled = db.execute('UPDATE settings SET value=? WHERE key=? AND value=?',
                        (json.dumps({**control, 'enabled': False}), 'assist_control_' + game,
                         json.dumps(control))).rowcount
                if disabled:
                    self.state(game, control, 'paused', message)
                    self.store.notice('装备实时辅助已暂停', message, 'warning')
                self.close_session(game)
