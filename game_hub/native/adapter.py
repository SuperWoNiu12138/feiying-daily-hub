import time

from ..adapters import desktop_ready
from ..redact import redact
from .config import NativeCatalog, NativeConfig, task_items
from .runtime import WindowsEngine
from .session import Attention, Cancelled, Session, Unavailable, WindowContested, WindowTaken
from .starrail import EquipmentLeft, TrainingNotFull


# How long a failed item waits for the user's continue/skip/stop before the old skip-and-go-on.
DECISION_WAIT_SECONDS = 1800


class NativeAdapter:
    def __init__(self, store, session_factory=Session, engine_factory=WindowsEngine,
                 decision_wait=None, sleep=time.sleep):
        self.store, self.session_factory, self.engine_factory = store, session_factory, engine_factory
        self.decision_wait = DECISION_WAIT_SECONDS if decision_wait is None else decision_wait
        self.sleep = sleep

    def await_decision(self, run_id, items, item, reason, stopping, session, log):
        """Pause a failed item until the user picks continue/skip/stop; None after the wait budget.

        Sends no game input and never regains focus while the user fixes the game."""
        item['status'] = 'waiting_user'
        item['reason'] = reason
        item.pop('decision', None)
        self.store.update(run_id, items=items, message='等你处理：' + item['label'] + '：' + reason)
        # One pop-up per new problem (user 2026-11-12: 卡住的时候弹出来的消息太多了): the same reason again after
        # an unanswered pause in this run is only logged; the run's result still notifies.
        repeat = getattr(self, '_unanswered', None) == (run_id, reason)
        log('需要你处理「' + item['label'] + '」：' + reason + '。请在游戏里处理好后，在平台选择继续、跳过此项或停止任务', 'warning',
            notify=not repeat)
        if session is not None and hasattr(session, 'release_left'):
            session.release_left()
        start = time.monotonic()
        decision = None
        while time.monotonic() - start < self.decision_wait:
            if stopping():
                raise Cancelled()
            current = next((i for i in self.store.run(run_id)['items'] if i['id'] == item['id']), {})
            decision = current.get('decision')
            if decision in ('continue', 'skip', 'stop'):
                self._unanswered = None
                break
            decision = None
            self.sleep(1)
        else:
            self._unanswered = (run_id, reason)
            log('30 分钟内没有收到处理选择，按原方式跳过此项继续', 'warning', notify=False)
        if session is not None and hasattr(session, 'deadline'):
            # The run's time budget is for game work, not for waiting on the user.
            session.deadline += time.monotonic() - start
        item.pop('decision', None)
        item.pop('reason', None)
        item['status'] = 'running'
        self.store.update(run_id, items=items, message='正在执行')
        return decision

    def execute(self, run, stopping):
        from .stages import clear_stage_binding
        clear_stage_binding()
        catalog = NativeCatalog(self.store, run['game'])
        current = catalog.validate(self.store.profile(run['profile_id']))
        snapshot = run['snapshot']
        selected_tasks = snapshot.get('selected_tasks')
        navigation_only = snapshot.get('navigation_only', False)
        navigation_stage_ids = snapshot.get('navigation_stage_ids')
        navigation_origin = snapshot.get('navigation_origin')
        settlement_inspect = snapshot.get('settlement_inspect', False)
        settlement_apply = snapshot.get('settlement_apply', False)
        battle_check = snapshot.get('battle_check', False)
        material_check = snapshot.get('zzz_material_check')
        disc_check = snapshot.get('zzz_disc_check')
        trial_id = snapshot.get('zzz_trial_id')
        account_ids = snapshot.get('accounts')
        plans = snapshot.get('account_plans')
        snapshot = {k:v for k,v in snapshot.items() if k not in ('selected_tasks','navigation_only','settlement_inspect','settlement_apply','battle_check','navigation_stage_ids','navigation_origin','zzz_material_check','zzz_trial_id','zzz_disc_check','accounts','account_plans')}
        snapshot = {**snapshot, 'config': {'discard_unconfigured_sets': False, 'zzz_hold_attack_confirmed': False, 'zzz_battle_mode': 'remi_hold', 'zzz_preset_team': 0, 'zzz_craft_batteries': False, 'zzz_craft_count': 5, 'zzz_battery_sweep': False, 'zzz_sweep_count': 4, 'sr_quick_farm': False, 'skip_unreadable_equipment': True, 'equipment_reread_seconds': 10, **snapshot['config']}}
        if current != snapshot:
            return 'needs_attention', '排队期间自研配置发生变化，请重新提交'
        config = NativeConfig.model_validate(current['config'])
        if disc_check is not None:
            from .zzz_power import stage_target as zzz_target
            if (disc_check not in ('navigate','single','settlement','remaining','recover','sweep_probe','craft_probe','sweep_once','sweep_detail_probe','craft_once','sweep_resume') or config.game!='zzz' or
                    (zzz_target(config.stage)['category']!='驱动盘' and disc_check not in ('sweep_probe','craft_probe','sweep_once','craft_once')) or
                    selected_tasks!=['power'] or
                    navigation_only or navigation_origin is not None or navigation_stage_ids is not None or
                    settlement_inspect or settlement_apply or battle_check or material_check is not None or
                    ((disc_check in ('settlement','remaining','recover'))!=(trial_id is not None))):
                return 'needs_attention','驱动盘校准范围无效，未发送输入'
            if disc_check in ('single','remaining','recover') and not config.zzz_hold_attack_confirmed:
                return 'needs_attention','驱动盘单场未保存自动战斗按键许可，未发送输入'
            if disc_check in ('settlement','remaining','recover') and not config.filter_equipment:
                return 'needs_attention','驱动盘结算未保存筛选开关，未发送输入'
        from .zzz_trial import validate_reference, load_trial
        try:
            if disc_check is not None:
                from .zzz_disc import load_disc_trial,load_disc_recovery
                trial=(load_disc_recovery(self.store,trial_id,run['profile_id'],current['config']) if disc_check=='recover'
                       else load_disc_trial(self.store,trial_id,run['profile_id'],current['config'],mode=disc_check)) if trial_id else None
            else:
                validate_reference(material_check,trial_id)
                trial = load_trial(self.store,trial_id,run['profile_id'],current['config'],mode=material_check) if trial_id else None
        except (ValueError, Attention) as exc:
            return 'needs_attention',str(exc)
        if material_check is not None and (material_check not in ('team','single','remaining','recover') or config.game!='zzz' or config.stage!='zzz:skill:heating-test' or selected_tasks!=['power'] or navigation_only or navigation_origin is not None or navigation_stage_ids is not None or settlement_inspect or settlement_apply or battle_check):
            return 'needs_attention', '绝区零材料校准范围无效，未发送输入'
        if navigation_origin is not None and (navigation_origin not in ('world','material-list') or config.game!='zzz' or not navigation_only or selected_tasks!=['power'] or navigation_stage_ids is not None or settlement_inspect or settlement_apply or battle_check):
            return 'needs_attention', '导航起点范围无效，未发送游戏输入'
        if navigation_stage_ids is not None:
            from .stages import validate_navigation_stages
            try:
                validate_navigation_stages(navigation_stage_ids, config.game)
            except ValueError as exc:
                return 'needs_attention', str(exc)
            if not navigation_only or selected_tasks != ['power'] or config.game not in ('starrail','zzz') or settlement_inspect or settlement_apply or battle_check:
                return 'needs_attention', '多副本定位范围无效，未开始挑战'
        if battle_check and (selected_tasks!=['power'] or config.game!='starrail' or navigation_only or settlement_inspect or settlement_apply):
            return 'needs_attention', '接续当前战斗范围无效，未开始新挑战'
        if navigation_only and selected_tasks != ['power']:
            return 'needs_attention', '定位任务范围无效'
        if settlement_inspect and (selected_tasks!=['power'] or config.game!='starrail' or navigation_only):
            return 'needs_attention', '结算读取范围无效'
        if settlement_apply and (selected_tasks!=['power'] or config.game!='starrail' or navigation_only or settlement_inspect or not config.filter_equipment):
            return 'needs_attention', '结算筛选需要保存并启用装备规则与筛选开关'
        if selected_tasks is not None:
            if not selected_tasks or len(selected_tasks)!=len(set(selected_tasks)) or not set(selected_tasks)<=set(config.tasks):
                return 'needs_attention', '单项验证范围不属于已保存勾选'
            config = config.model_copy(update={'tasks':selected_tasks})
        old_items = run['items']
        by_id = {item['id']:item for item in old_items}
        ordered = [item['id'] for item in task_items(config.game, config.tasks)]
        if account_ids:
            # A run queued before accounts had their own settings has no plans: all use the game's config.
            plans = plans or {account: {'tasks': ordered, 'config': config.model_dump(), 'error': None}
                              for account in account_ids}
            ordered = [account + ':' + task for account in account_ids for task in plans[account]['tasks']]
        if len(by_id) != len(old_items) or set(by_id) != set(ordered):
            return 'needs_attention', '执行任务项与已保存勾选不一致，请重新核对配置'
        # Also handles a batch queued by an older client before this worker.
        items = [by_id[item_id] for item_id in ordered]
        self.store.update(run['id'], items=items)
        # Regular farming is authorized across catalog routes; weekly/high
        # difficulty remain excluded. Live page/resource checks still apply.
        if not (navigation_only or settlement_inspect or settlement_apply or battle_check or material_check or disc_check or account_ids) and 'power' in config.tasks:
            from .calibration import battle_preflight
            reason=battle_preflight(config)
            if reason:
                return 'needs_attention', reason
        if navigation_only and config.game == 'zzz':
            from .zzz_power import navigation_preflight
            try:
                navigation_preflight(config.stage)
            except Attention as exc:
                return 'needs_attention', str(exc)
        ready, reason = desktop_ready()
        if not ready:
            return 'needs_attention', reason
        folder = self.store.directory / 'native-runs' / run['id']
        session = None

        def log(message, level='info', notify=True):
            self.store.event(run['id'], redact(message), level, notify=notify)

        failures = []
        # Regular-daily items skipped because they got stuck: they make the end-of-run record (user, 2026-12-05).
        stuck = []
        # Items whose 每日实训 the game showed not full (StarRail): not complete, no pause (user, 2026-11-13).
        not_full = []
        # Regular dailies skip a failed item and go on, then post one record that stays (user, 2026-12-05); only a
        # game window taken by the user or another program pauses for the user. Calibration/one-off checks keep
        # the old flow.
        interactive = not (navigation_only or settlement_inspect or settlement_apply or battle_check
                           or material_check is not None or disc_check is not None)

        def run_item(engine, item):
            if disc_check is not None:
                return engine.check_zzz_disc(disc_check,trial=trial) if trial else engine.check_zzz_disc(disc_check)
            if material_check is not None:
                return engine.check_zzz_material(material_check,trial=trial) if trial else engine.check_zzz_material(material_check)
            if navigation_stage_ids is not None:
                return engine.navigate_stages(navigation_stage_ids)
            if battle_check:
                return engine.finish_current_battle()
            if settlement_apply:
                return engine.filter_current_settlement()
            if settlement_inspect:
                return engine.inspect_settlement()
            if navigation_only:
                return engine.navigate_power(origin=navigation_origin) if navigation_origin is not None else engine.navigate_power()
            return engine.execute(item['name'] if account_ids else item['id'])

        def run_list(session, engine, todo):
            """One game session's items: (stop the run?, last message). Stops on the user's choice or a game
            that is not operable (two failures in a row)."""
            message = None
            consecutive = 0
            for item in todo:
                attempt = 0
                while True:
                    try:
                        session.check()
                        item['status'] = 'running'
                        self.store.update(run['id'], items=items)
                        log(('开始：' if not attempt else '重试：') + item['label'])
                        message = run_item(engine, item)
                    except Unavailable as exc:
                        # Nothing to do now, shown by the game itself: not run, no pause, not a failure.
                        consecutive = 0
                        item['status'] = 'skipped'
                        item['reason'] = redact(str(exc))
                        self.store.update(run['id'], items=items)
                        log(item['reason'])
                        break
                    except TrainingNotFull as exc:
                        # Claimed what there was; not complete, never a pause or a reason to stop the game's list.
                        consecutive = 0
                        reason = redact(str(exc))
                        item['status'] = 'needs_attention'
                        self.store.update(run['id'], items=items)
                        failures.append((item['label'], reason))
                        not_full.append(item)
                        log('未完成：' + item['label'] + '：' + reason, 'warning', notify=False)
                        break
                    except EquipmentLeft as exc:
                        # The farming ran to its end; equipment it could not read stays as it is (user, 2026-11-17).
                        consecutive = 0
                        reason = redact(str(exc))
                        item['status'] = 'needs_attention'
                        self.store.update(run['id'], items=items)
                        failures.append((item['label'], reason))
                        log('未完成：' + item['label'] + '：' + reason, 'warning', notify=False)
                        break
                    except Attention as exc:
                        reason = redact(str(exc))
                        if not failures and not attempt:
                            session.evidence()
                        else:
                            session.evidence('attention-' + item['id'].replace(':', '-') + ('-' + str(attempt) if attempt else ''))
                        pauses = interactive and isinstance(exc, WindowTaken)
                        decision = (self.await_decision(run['id'], items, item, reason, stopping, session, log)
                                    if pauses else None)
                        if decision == 'continue':
                            attempt += 1
                            log('你已处理「' + item['label'] + '」，重新核对游戏画面后重试这一项')
                            session.focus()
                            if hasattr(session, 'reset_regain'):
                                session.reset_regain()
                            if hasattr(engine, 'started'):
                                engine.started = False
                            continue
                        item['status'] = 'needs_attention'
                        self.store.update(run['id'], items=items)
                        if decision == 'stop':
                            failures.append((item['label'], reason + '（你选择了停止任务）'))
                            log('已按你的选择停止本次任务，剩余项目不再执行', 'warning', notify=False)
                            return True, message
                        if decision == 'skip':
                            failures.append((item['label'], reason + '（你选择了跳过）'))
                            consecutive = 0
                            if hasattr(session, 'reset_regain'):
                                session.reset_regain()
                            log('已按你的选择跳过「' + item['label'] + '」，继续剩余项目')
                            break
                        failures.append((item['label'], reason))
                        if interactive and not pauses:
                            # Skipped at once, also after another failure; the run's record lists it.
                            stuck.append(item)
                            if hasattr(session, 'release_left'):
                                session.release_left()
                            if isinstance(exc, WindowContested) and hasattr(session, 'reset_regain'):
                                session.reset_regain()   # the next item starts with its own budget
                            log('未完成：' + item['label'] + '：' + reason + '；已跳过' +
                                ('，继续剩余项目' if item is not todo[-1] else ''), 'warning', notify=False)
                            break
                        # Finish the rest of this game's list before the queue moves on.
                        # Two failures in a row mean the game is not operable: stop there.
                        consecutive += 1
                        if consecutive >= 2:
                            return True, message
                        if item is not todo[-1]:
                            log('未完成：' + item['label'] + '：' + reason + '；继续本游戏剩余项目', 'warning', notify=False)
                        break
                    consecutive = 0
                    item['status'] = 'succeeded'
                    self.store.update(run['id'], items=items)
                    log(message)
                    log('完成：' + item['label'], 'success')
                    break
            return False, message

        def open_session():
            opened = self.session_factory(config, folder, stopping)
            capture = getattr(opened, 'capture_method', 'FramePool')
            if capture != 'FramePool' and config.capture_method == 'auto':
                from .session import CAPTURE_NAMES
                # A routine automatic fallback, not something to act on: no warning toast (user, 2026-10-29).
                log(f'已自动改用 {CAPTURE_NAMES.get(capture, capture)} 截图（Windows 图形捕获在这台电脑上不可用）')
            opened.focus()
            return opened

        try:
            if stopping():
                raise Cancelled()
            if account_ids:
                return self.execute_accounts(run, config, items, account_ids, plans, open_session, run_list,
                                             failures, stopping, log, not_full, stuck)
            session = open_session()
            engine = self.engine_factory(session, config, log)
            stopped, message = run_list(session, engine, items)
            if not_full and not stopped and hasattr(engine, 'return_to_training'):
                # Leave the game on the 每日实训 page (user, 2026-11-13); best effort, never changes the result.
                try:
                    engine.return_to_training()
                    log('已回到每日实训页')
                except Cancelled:
                    raise
                except Exception as exc:
                    log('未能回到每日实训页：' + redact(str(exc)), 'warning', notify=False)
            if failures:
                if stuck:
                    return 'needs_attention', self.record(items, failures), 'error'
                return 'needs_attention', self.summary(items, failures)
            return 'succeeded', message if navigation_only or settlement_inspect or settlement_apply or battle_check or material_check or disc_check else '所选任务已取得完成依据；未选择或未支持的日常不计为完成'
        except Cancelled:
            for item in items:
                if item['status'] in ('running', 'waiting_user'):
                    item['status'] = 'cancelled'
            self.store.update(run['id'], items=items)
            return 'cancelled', '已停止自研任务的后续输入'
        except Attention as exc:
            for item in items:
                if item['status'] == 'running':
                    item['status'] = 'needs_attention'
            self.store.update(run['id'], items=items)
            if session:
                session.evidence()
            return 'needs_attention', redact(str(exc))
        finally:
            if session:
                session.close()

    @staticmethod
    def record(items, failures):
        """The end-of-run record of a regular daily: every skipped item with its reason, then how many were done."""
        done = sum(1 for item in items if item['status'] == 'succeeded')
        record = f'未完成 {len(failures)} 项：' + '；'.join(f'{label}（{reason}）' for label, reason in failures)
        return record + (f'。其余 {done} 项已完成' if done else '')

    @staticmethod
    def summary(items, failures):
        done = sum(1 for item in items if item['status'] == 'succeeded')
        summary = failures[0][1]
        if len(failures) > 1:
            summary += '；另有 ' + str(len(failures) - 1) + ' 项未完成：' + '、'.join(label for label, _ in failures[1:])
        if done:
            summary += '（其余 ' + str(done) + ' 项已完成）'
        return summary

    def execute_accounts(self, run, config, items, account_ids, plans, open_session, run_list, failures, stopping, log,
                         not_full=(), stuck=()):
        """Each saved account in turn: close the game, write its login back, start, match the UID, run its items.

        One account's failure never blocks the next; two UID mismatches in a row stop the run because the
        switch itself is not working. The login the game had before the run is put back at the end.
        Accounts whose 每日实训 was not full are named in the run's result, posted as one error that stays on
        screen (user, 2026-11-13); the game is not taken back to that page, it is closed for the next account."""
        from .accounts import (AccountMismatch, Accounts, NeedsLogin, close_game, login_expired, read_login, tail,
                               write_login)
        from .calibration import battle_preflight
        saved = Accounts(self.store, config.game)
        original = read_login(config.game)
        mismatches = 0
        names = []
        halted = cancelled = False
        try:
            for index, account_id in enumerate(account_ids):
                todo = [item for item in items if item['id'].startswith(account_id + ':')]
                account = saved.get(account_id)
                usable = account is not None and account.get('enabled', True)
                if halted or not usable:
                    for item in todo:
                        item['status'] = 'skipped'
                    self.store.update(run['id'], items=items)
                    if not usable:
                        log('账号已删除或停用，跳过它的 ' + str(len(todo)) + ' 项', 'warning')
                    continue
                if stopping():
                    raise Cancelled()
                name = account['name']
                plan = plans[account_id]
                reason = plan['error']
                if not reason:
                    account_config = NativeConfig.model_validate(plan['config']).model_copy(update={'tasks': plan['tasks']})
                    reason = battle_preflight(account_config) if 'power' in plan['tasks'] else None
                if reason:
                    # Nothing was switched: report this account's settings and go on to the next one.
                    failures.append((name, reason))
                    for item in todo:
                        item['status'] = 'needs_attention'
                    self.store.update(run['id'], items=items)
                    log(f'账号「{name}」未执行：{reason}', 'warning')
                    continue
                log(f'切换到账号「{name}」（UID 尾号 {tail(account.get("uid"))}）')
                self.store.update(run['id'], message=f'正在执行：{name}')
                close_game(config.game_path, log, self.sleep)
                write_login(config.game, saved.login_values(account))
                session = None
                verified = False
                try:
                    session = open_session()
                    session.evidence_prefix = f'acct{index + 1}-'
                    engine = self.engine_factory(session, account_config, log)
                    try:
                        log(engine.enter_account(account['uid'], login_expired(name)))
                    except Attention as exc:
                        reason = redact(str(exc))
                        mismatches = mismatches + 1 if isinstance(exc, AccountMismatch) else 0
                        session.evidence()
                        failures.append((name, reason))
                        for item in todo:
                            item['status'] = 'needs_attention'
                        self.store.update(run['id'], items=items)
                        if isinstance(exc, NeedsLogin):
                            saved.record(account_id, status='needs_login')
                            self.store.notice('多账号', reason, 'warning')
                        log(f'账号「{name}」未执行：{reason}', 'warning')
                        if mismatches >= 2:
                            log('连续两个账号登录后 UID 都对不上，切换账号没有生效，停止剩余账号', 'warning')
                            halted = True
                        continue
                    verified = True
                    mismatches = 0
                    stop, _ = run_list(session, engine, todo)
                    if any(item in not_full for item in todo):
                        names.append(name)
                    for item in todo:
                        if item['status'] == 'pending':
                            item['status'] = 'skipped'
                    self.store.update(run['id'], items=items)
                    halted = halted or stop
                finally:
                    if session:
                        session.close()
                if verified:
                    # The game may refresh its login while running: keep the newest copy for next time.
                    close_game(config.game_path, None, self.sleep)
                    saved.record(account_id, login=read_login(config.game) or None, status='ok',
                                 success=all(item['status'] == 'succeeded' or
                                             (item['status'] == 'skipped' and item.get('reason')) for item in todo))
        except Cancelled:
            cancelled = True
            raise
        finally:
            if cancelled:
                # The user stopped the run and may take over the game: leave it running on this account.
                log('已停止；游戏保持当前账号，未恢复执行前的登录', 'warning')
            else:
                try:
                    close_game(config.game_path, None, self.sleep)
                    write_login(config.game, original)
                    log('已把游戏的登录恢复为执行前的账号')
                except (Attention, OSError) as exc:
                    log('未能恢复执行前的登录：' + redact(str(exc)), 'warning')
        if names:
            labels = {item['label'] for item in not_full}
            others = [failure for failure in failures if failure[0] not in labels]
            done = sum(1 for item in items if item['status'] == 'succeeded')
            message = '每日实训活跃度未满：' + '、'.join(names)
            if others:
                message += '；' + (self.record(items, others) if stuck else self.summary(items, others))
            elif done:
                message += '（其余 ' + str(done) + ' 项已完成）'
            return 'needs_attention', message, 'error'
        if failures:
            if stuck:
                return 'needs_attention', self.record(items, failures), 'error'
            return 'needs_attention', self.summary(items, failures)
        return 'succeeded', f'{len(account_ids)} 个账号的所选任务都已取得完成依据'
