from __future__ import annotations

from .catalog import Catalog, GAMES
from .native.config import NativeCatalog, NativeConfig, task_items
from .store import Conflict, Store


class Hub:
    def __init__(self, store: Store):
        self.store = store
        self.catalog = Catalog(store)

    def catalog_for(self, game):
        """The external tool behind a game: only Endfield has one (MaaEnd)."""
        if game == "endfield":
            return self.catalog
        raise ValueError("不支持的游戏")

    def games(self):
        profiles = self.store.profiles()
        try:
            current = self.catalog.current()
            profiles = [p for p in profiles if p['game'] != 'endfield'] + [{
                'id':'endfield:current', 'game':'endfield', 'instance_id':current['id'],
                'name':'MaaEnd 当前实例：'+current['name'], 'tasks':current['tasks'],
                'enabled':True, 'timeout_seconds':7200, 'managed_by':'MaaEnd'}]
        except (OSError, ValueError, KeyError, TypeError):
            profiles = [p for p in profiles if p['game'] != 'endfield']
        def available(game):
            if game == "endfield":
                return self.catalog.inspect()["available"]
            return any(p["game"] == game and p["instance_id"].startswith("native:") for p in profiles)
        return [{**game, "available": available(game["id"]),
                 "profiles": [p for p in profiles if p["game"] == game["id"]]} for game in GAMES]

    def open_tool(self, game):
        if game not in ("endfield", "starrail", "zzz"):
            raise ValueError("不支持的游戏")
        if any(r["status"] in ("queued", "running", "cancelling") for r in self.store.runs(10000)):
            raise Conflict("队列中有任务，请等待任务停止后再打开软件")
        if game in ("starrail", "zzz"):
            return {"reused": True, "message": "自研工具已集成在小助手中，请在对应游戏页配置；未执行日常任务"}
        return self.catalog.open_gui()

    def submit(self, profile_id: str, request_key: str | None = None, task_ids: list[str] | None = None, navigation_only: bool = False, settlement_inspect: bool = False, settlement_apply: bool = False, battle_check: bool = False, navigation_stage_ids: list[str] | None = None, navigation_origin: str | None = None, zzz_material_check: str | None = None, zzz_trial_id: str | None = None, *, zzz_disc_check: str | None = None, endfield_launch_only: bool = False):
        if endfield_launch_only and (profile_id != 'endfield:current' or task_ids is not None or navigation_only or settlement_inspect or settlement_apply or battle_check or navigation_stage_ids is not None or navigation_origin is not None or zzz_material_check is not None or zzz_trial_id is not None or zzz_disc_check is not None):
            raise ValueError('仅启动终末地不能混合其他游戏或执行模式')
        if zzz_disc_check is not None and (zzz_disc_check not in ('navigate','single','settlement','remaining','recover','sweep_probe','craft_probe','sweep_once','sweep_detail_probe','craft_once','sweep_resume') or task_ids!=['power'] or
                navigation_only or navigation_origin is not None or navigation_stage_ids is not None or
                settlement_inspect or settlement_apply or battle_check or zzz_material_check is not None or
                ((zzz_disc_check in ('settlement','remaining','recover'))!=(zzz_trial_id is not None))):
            raise ValueError('驱动盘校准必须单独选择power，不能混合其他执行模式')
        from .native.zzz_trial import validate_reference
        if zzz_disc_check is None:
            validate_reference(zzz_material_check,zzz_trial_id)
        if zzz_material_check is not None and (zzz_material_check not in ('team','single','remaining','recover') or task_ids!=['power'] or navigation_only or navigation_origin is not None or navigation_stage_ids is not None or settlement_inspect or settlement_apply or battle_check):
            raise ValueError('绝区零材料校准必须单独选择 power，不混合其他模式')
        if navigation_origin is not None and (navigation_origin not in ('world','material-list') or not navigation_only or task_ids != ['power'] or navigation_stage_ids is not None or settlement_inspect or settlement_apply or battle_check):
            raise ValueError('导航起点仅支持绝区零单项定位，不能挑战或操作结算')
        if navigation_stage_ids is not None:
            from .native.stages import validate_navigation_stages
            validate_navigation_stages(navigation_stage_ids)
            if not navigation_only or task_ids != ['power'] or settlement_inspect or settlement_apply or battle_check:
                raise ValueError('多副本验证仅支持定位模式，不能开始挑战或操作结算')
        if battle_check and (task_ids!=['power'] or navigation_only or settlement_inspect or settlement_apply):
            raise ValueError('接续当前战斗必须单独选择清体力任务，不能混合定位、结算或新挑战')
        if settlement_apply and (task_ids!=['power'] or navigation_only or settlement_inspect):
            raise ValueError('单独结算筛选不能同时定位、读取或开始挑战')
        if settlement_inspect and (task_ids!=['power'] or navigation_only):
            raise ValueError('结算读取必须单独选择清体力任务，不能同时定位或开始挑战')
        if navigation_only and task_ids != ['power']:
            raise ValueError('仅定位副本必须单独选择已保存的清体力任务')
        if task_ids is not None and (not task_ids or len(task_ids)!=len(set(task_ids))):
            raise ValueError('单项验证必须选择不重复的已保存任务')
        if profile_id == 'endfield:current' or (task_ids is None and self._is_current_endfield(profile_id)):
            # A saved Endfield profile of MaaEnd's current instance takes the same launcher path: the old
            # adapter starts MaaEnd alone, whose direct Endfield.exe preaction the game refuses (2026-11-05).
            if task_ids is not None:
                raise ValueError('MaaEnd 任务选择请在 MaaEnd 中设置')
            return self.submit_current(request_key, launch_only=endfield_launch_only)
        existing = self.store.existing_request(request_key)
        if existing:
            if self.store.run(existing['id'],internal=True)['snapshot'].get('zzz_disc_check') != zzz_disc_check:
                raise Conflict('相同请求编号已用于不同的驱动盘校准范围')
            if self.store.run(existing['id'],internal=True)['snapshot'].get('zzz_trial_id') != zzz_trial_id:
                raise Conflict('相同请求编号已用于不同的校准预算')
            if self.store.run(existing['id'],internal=True)['snapshot'].get('zzz_material_check') != zzz_material_check:
                raise Conflict('相同请求编号已用于不同的材料校准范围')
            if self.store.run(existing['id'],internal=True)['snapshot'].get('navigation_origin') != navigation_origin:
                raise Conflict('相同请求编号已用于不同的导航起点')
            if existing["profile_id"] != profile_id:
                raise Conflict("相同请求编号已经用于另一份配置")
            old = self.store.run(existing['id'], internal=True)['snapshot'].get('selected_tasks')
            if old != task_ids:
                raise Conflict('相同请求编号已用于不同的执行范围')
            if self.store.run(existing['id'],internal=True)['snapshot'].get('navigation_stage_ids') != navigation_stage_ids:
                raise Conflict('相同请求编号已用于不同的副本定位范围')
            if bool(self.store.run(existing['id'],internal=True)['snapshot'].get('navigation_only')) != navigation_only:
                raise Conflict('相同请求编号的定位／执行模式不同')
            if bool(self.store.run(existing['id'],internal=True)['snapshot'].get('settlement_inspect')) != settlement_inspect:
                raise Conflict('相同请求编号的结算读取范围不同')
            if bool(self.store.run(existing['id'],internal=True)['snapshot'].get('settlement_apply')) != settlement_apply:
                raise Conflict('相同请求编号的结算筛选范围不同')
            if bool(self.store.run(existing['id'],internal=True)['snapshot'].get('battle_check')) != battle_check:
                raise Conflict('相同请求编号的当前战斗范围不同')
            return {"run": existing, "deduplicated": True}
        profile = self.store.profile(profile_id)
        if profile["game"] in ("starrail", "zzz") and not profile["instance_id"].startswith("native:"):
            raise ValueError("一条龙配置已移除，请在游戏页保存自研配置")
        catalog = NativeCatalog(self.store, profile["game"]) if profile["instance_id"].startswith("native:") else self.catalog_for(profile["game"])
        snapshot = catalog.validate(profile)
        if zzz_disc_check is not None:
            from .native.zzz_power import stage_target as zzz_target
            # Material stages share only the 以太电池 calibrations.
            if (snapshot.get('engine')!='native' or profile['game']!='zzz' or
                    (zzz_target(snapshot['config']['stage'])['category']!='驱动盘' and
                     zzz_disc_check not in ('sweep_probe','craft_probe','sweep_once','craft_once'))):
                raise ValueError('驱动盘校准仅支持已保存的绝区零驱动盘目标')
            if zzz_disc_check in ('single','remaining','recover') and not snapshot['config'].get('zzz_hold_attack_confirmed'):
                raise ValueError('驱动盘单场须先保存自动战斗按键许可')
            if zzz_disc_check in ('settlement','remaining','recover') and not snapshot['config'].get('filter_equipment'):
                raise ValueError('驱动盘结算校准须保留已保存的筛选开关与规则')
            snapshot={**snapshot,'zzz_disc_check':zzz_disc_check}
            if zzz_trial_id is not None:
                from .native.zzz_disc import load_disc_trial,load_disc_recovery
                if zzz_disc_check=='recover':
                    load_disc_recovery(self.store,zzz_trial_id,profile_id,snapshot['config'])
                else:
                    load_disc_trial(self.store,zzz_trial_id,profile_id,snapshot['config'],mode=zzz_disc_check)
                snapshot['zzz_trial_id']=zzz_trial_id
        if zzz_material_check is not None:
            if snapshot.get('engine')!='native' or profile['game']!='zzz' or snapshot['config']['stage']!='zzz:skill:heating-test':
                raise ValueError('材料校准仅支持已保存的绝区零升温测试')
            snapshot = {**snapshot, 'zzz_material_check':zzz_material_check}
            if zzz_trial_id is not None:
                from .native.zzz_trial import load_trial
                load_trial(self.store,zzz_trial_id,profile['id'],snapshot['config'],mode=zzz_material_check)
                snapshot['zzz_trial_id']=zzz_trial_id
        if navigation_origin is not None and (snapshot.get('engine') != 'native' or profile['game'] != 'zzz'):
            raise ValueError('导航起点仅支持绝区零自研配置')
        if navigation_stage_ids is not None and (snapshot.get('engine') != 'native' or profile['game'] not in ('starrail','zzz')):
            raise ValueError('多副本定位仅支持已保存的星铁或绝区零自研配置')
        if navigation_stage_ids is not None:
            from .native.stages import validate_navigation_stages
            validate_navigation_stages(navigation_stage_ids, profile['game'])
        if task_ids is not None:
            if snapshot.get('engine') != 'native' or not set(task_ids) <= set(snapshot['config']['tasks']):
                raise ValueError('只能验证当前保存并勾选的自研任务')
            snapshot = {**snapshot, 'selected_tasks':task_ids}
            if navigation_only:
                snapshot['navigation_only'] = True
                if navigation_origin is not None:
                    snapshot['navigation_origin'] = navigation_origin
                if navigation_stage_ids is not None:
                    snapshot['navigation_stage_ids'] = list(navigation_stage_ids)
            if settlement_inspect:
                snapshot['settlement_inspect'] = True
            if settlement_apply:
                snapshot['settlement_apply'] = True
            if battle_check:
                if profile['game']!='starrail':
                    raise ValueError('接续当前战斗仅支持已保存的星铁配置')
                snapshot['battle_check'] = True
        if snapshot.get('engine') == 'native':
            # Old profiles may carry the former reward-first ZZZ order. Derive
            # execution order without modifying saved selections or fingerprints.
            profile = {**profile, 'tasks':task_items(profile['game'], task_ids if task_ids is not None else snapshot['config']['tasks'])}
            regular = not (navigation_only or settlement_inspect or settlement_apply or battle_check or
                           navigation_stage_ids is not None or zzz_material_check or zzz_disc_check)
            if regular:
                # Saved accounts: every regular daily run goes through each enabled one in the saved order,
                # each with its own settings over the game's config.
                from .native.accounts import GAMES, Accounts
                accounts = Accounts(self.store, profile['game']) if profile['game'] in GAMES else None
                if accounts and accounts.enabled():
                    plans = accounts.plan(NativeConfig.model_validate(snapshot['config']), task_ids)
                    if not plans:
                        raise ValueError('启用的账号都没有勾选要执行的任务')
                    snapshot = {**snapshot, 'accounts':list(plans), 'account_plans':plans}
                    profile = {**profile, 'tasks':[{**task, 'id':account_id+':'+task['id'], 'label':plan['name']+' · '+task['label']}
                                                   for account_id, plan in plans.items()
                                                   for task in task_items(profile['game'], plan['tasks'])]}
            label=({'team':'升温队伍校准（不挑战）','single':'升温单场校准（最多60电量）','remaining':'升温初始预算接续','recover':'升温接续已记录战斗（不再开本）'}[zzz_material_check]) if zzz_material_check else '接续当前战斗（不再开本）' if battle_check else '只读核对本批掉落' if settlement_inspect else '筛选本批掉落' if settlement_apply else '定位副本（不挑战）' if navigation_only else None
            if label:
                profile={**profile,'name':profile['name']+' · '+label,
                         'tasks':[{**item,'label':label} for item in profile['tasks']]}
            if zzz_disc_check:
                disc_label={'navigate':'驱动盘导航校准（不挑战）','single':'驱动盘单场校准（结算停留）',
                            'settlement':'驱动盘原场结算校准（不挑战）','remaining':'驱动盘原始剩余预算校准',
                            'recover':'驱动盘原场预算接续（不重新计数）','sweep_probe':'自动战斗弹窗截图（不确认）','craft_probe':'以太电池合成页截图（不合成）','sweep_once':'以太电池自动战斗1次（结果页停留）','sweep_detail_probe':'自动战斗获得窗口S盘详情截图（不标记）','craft_once':'以太电池合成1个','sweep_resume':'筛选当前自动战斗获得窗口'}[zzz_disc_check]
                profile={**profile,'name':profile['name']+' · '+disc_label,
                         'tasks':[{**item,'label':disc_label} for item in profile['tasks']]}
        active = next((r for r in self.store.runs(10000) if r['profile_id']==profile_id and r['status'] in ('queued','running','cancelling')),None)
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('zzz_disc_check') != zzz_disc_check:
            raise Conflict('此配置已有不同驱动盘校准范围的任务')
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('zzz_trial_id') != zzz_trial_id:
            raise Conflict('此配置已有不同校准预算的任务')
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('zzz_material_check') != zzz_material_check:
            raise Conflict('此配置已有不同材料校准范围的任务')
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('navigation_origin') != navigation_origin:
            raise Conflict('此配置已有不同导航起点的任务')
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('selected_tasks')!=task_ids:
            raise Conflict('此配置已有不同执行范围的任务，请先等待或停止原任务')
        if active and self.store.run(active['id'],internal=True)['snapshot'].get('navigation_stage_ids') != navigation_stage_ids:
            raise Conflict('此配置已有不同副本定位范围的任务')
        if active and bool(self.store.run(active['id'],internal=True)['snapshot'].get('navigation_only')) != navigation_only:
            raise Conflict('此配置已有不同执行模式的任务')
        if active and bool(self.store.run(active['id'],internal=True)['snapshot'].get('settlement_inspect')) != settlement_inspect:
            raise Conflict('此配置已有不同结算读取范围的任务')
        if active and bool(self.store.run(active['id'],internal=True)['snapshot'].get('settlement_apply')) != settlement_apply:
            raise Conflict('此配置已有不同结算筛选范围的任务')
        if active and bool(self.store.run(active['id'],internal=True)['snapshot'].get('battle_check')) != battle_check:
            raise Conflict('此配置已有不同当前战斗范围的任务')
        run, duplicate = self.store.submit(profile, snapshot, request_key)
        if duplicate:
            # Store.submit serializes queue insertion. Recheck the winner after
            # its transaction, so concurrent requests for different subsets do
            # not masquerade as the same operation.
            existing_snapshot=self.store.run(run['id'],internal=True)['snapshot']
            fields=('selected_tasks','navigation_only','settlement_inspect','settlement_apply','battle_check','navigation_stage_ids','navigation_origin','zzz_material_check','zzz_trial_id','zzz_disc_check')
            if any(existing_snapshot.get(k)!=snapshot.get(k) for k in fields):
                raise Conflict('此配置已提交不同范围的任务，未重复开始')
        return {"run": run, "deduplicated": duplicate}

    def _is_current_endfield(self, profile_id):
        try:
            profile = self.store.profile(profile_id)
            return (profile is not None and profile.get('game') == 'endfield' and
                    profile.get('instance_id') == self.catalog.current()['id'])
        except Exception:
            return False

    def submit_current(self, request_key, *, launch_only=False):
        existing = self.store.existing_request(request_key)
        if existing:
            snapshot = self.store.run(existing['id'], internal=True)['snapshot']
            if snapshot.get('engine') != 'maa_current' or bool(snapshot.get('launch_only')) != launch_only:
                raise Conflict('相同请求编号已经用于另一份配置')
            return {'run':existing, 'deduplicated':True}
        for run in self.store.runs(10000):
            if run['game']=='endfield' and run['status'] in ('queued','running','cancelling'):
                old = self.store.run(run['id'], internal=True)
                if old['snapshot'].get('engine')=='maa_current':
                    if bool(old['snapshot'].get('launch_only')) != launch_only:
                        raise Conflict('已有不同范围的终末地任务，未重复开始')
                    reused, _ = self.store.submit(self.store.profile(run['profile_id']), old['snapshot'], request_key)
                    return {'run':reused, 'deduplicated':True, 'already_running':True,
                            'message':'终末地任务已在队列中，已显示原执行记录；未重复开始'}
                raise Conflict('终末地任务已在队列中，请查询已有执行记录；未重复开始')
        from .maa_current import MxuClient
        instance = self.catalog.current()
        with MxuClient(self.catalog) as mxu:
            endpoint = mxu.find()
            if endpoint:
                busy = mxu.busy(endpoint)
                if busy:
                    return {'run':None, 'already_running':True, 'instance_ids':busy,
                            'message':'MaaEnd 正在执行，未重复开始；已有手动任务不接管、不停止'}
                mxu.validate_config(endpoint, instance['id'], self.catalog.fingerprint(instance['id']))
        # Internal reference only: no MaaEnd configuration is edited. Read-only
        # list_games/overview never create profiles or change task selections.
        profile = self.catalog.save(instance['id'], 7200, True)
        snapshot = {**self.catalog.validate(profile), 'engine':'maa_current'}
        if launch_only:
            snapshot['launch_only'] = True
            profile = {**profile, 'name':'终末地 · 仅启动游戏', 'tasks':[{'id':'launch','name':'launch','label':'通过官方启动器启动终末地'}]}
        run, duplicate = self.store.submit(profile, snapshot, request_key)
        if bool(self.store.run(run['id'], internal=True)['snapshot'].get('launch_only')) != launch_only:
            raise Conflict('已有不同范围的终末地任务，未重复开始')
        return {'run':run, 'deduplicated':duplicate}

    def overview(self):
        return {"games": self.games(), "runs": self.store.runs(),
                "queue_hold": self.store.setting("queue_hold"), "tool": self.catalog.inspect(),
                "autorun_pending": self.store.setting("autorun_pending"),
                "shutdown_pending": self.store.setting("shutdown_pending"),
                "tools": {"endfield": self.catalog.inspect()}}
