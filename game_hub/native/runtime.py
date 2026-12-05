"""Real Windows game operations. Fixture engines remain independent."""
from .engine import Engine
from .session import Attention
from .ui import UI
from .starrail import EquipmentLeft, StarRail


class WindowsEngine(Engine):
    def __init__(self, session, config, log):
        super().__init__(session, config, log)
        self.ui = UI(session, config.game, log)
        self.started = False
        # Farming settlement items left as they are (skip_unreadable_equipment); kept across retries of the item.
        self.equipment_left = []

    def navigate_stages(self, values):
        import json
        from dataclasses import asdict
        from .batch import WindowsBatchPort
        from .stages import stage_target, validate_navigation_stages
        validate_navigation_stages(values, self.c.game)
        if self.c.game == 'zzz':
            return self._navigate_zzz_stages(values)
        self.ui.ready()
        results = []
        path = self.s.directory / 'navigation-stages.json'
        for value in values:
            self.s.check()
            target = stage_target(value)
            self.log('仅验证指南入口：' + target['name'] + '；不会点击挑战')
            try:
                StarRail(self.ui).navigate_stage(value)
                # Local read context only: never save or alter the profile/snapshot.
                config = self.c.model_copy(update={'stage': value})
                port = WindowsBatchPort(self.s, config, self.log)
                for attempt in range(3):
                    try:
                        state = port.read()
                        break
                    except Attention as exc:
                        if attempt == 2:
                            raise
                        self.log('挑战页读回未稳定，仅等待后复读，不发送输入：' + str(exc))
                        self.s.sleep(.6)
                if not state.reliable or not state.challenge_page or state.refill_prompt or state.stage != value:
                    raise Attention('未可靠确认目标挑战页，停止入口验证')
                proof = {'stage': value, 'name': target['name'], 'category': target['category'],
                         'region': target['region'], 'status': 'succeeded',
                         'state': asdict(state), 'challenge_started': False}
                self.s.evidence('navigation-' + value.removeprefix('sr:'))
            except Attention as exc:
                results.append({'stage': value, 'name': target['name'], 'category': target['category'],
                                'region': target['region'], 'status': 'needs_attention', 'message': str(exc)})
                path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
                raise
            results.append(proof)
            path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
            self.log('已确认入口与挑战页读回：' + target['name'] + '；未挑战')
        return f'已核对 {len(results)} 个常规副本入口及挑战页；未开始战斗、未消耗体力，不代表刷本全链验证'

    def _navigate_zzz_stages(self, values):
        """Materials (from the street) first, then drive discs; stops at the first unknown state."""
        import json
        from .zzz import ZZZ
        from .zzz_power import stage_target
        route = ZZZ(self.ui)
        targets = [stage_target(value) for value in values]
        ordered = ([t for t in targets if t['category'] != '驱动盘'] +
                   [t for t in targets if t['category'] == '驱动盘'])
        path = self.s.directory / 'navigation-stages.json'
        results = []

        def material_page():
            return bool(self.ui.targets('随机敌人', (300,970,650,1060)) and
                        self.ui.targets(r'\d{1,4}/\d{1,3}', (1400,970,1620,1060)))

        self.ui.read()
        if route.leave_unsaved_editor():
            self.log('已离开上次停留的怪物卡编辑页，未保存')
        from .zzz_disc import cancel_refill_prompt
        if cancel_refill_prompt(self.ui):
            self.log('已取消上次停留的恢复电量提示，未补充')
        self.ui.read()
        if not material_page() and not self.ui.zzz_disc_entry():
            self.ui.ready()
            self.ui.read()
        if not self.ui.world() and not material_page() and not self.ui.zzz_disc_entry():
            self.ui.back_world()
        for target in ordered:
            self.s.check()
            self.log('仅验证入口：' + target['name'] + '；不会点击出战或挑战')
            entry = {'stage': target['value'], 'name': target['name'], 'category': target['category']}
            try:
                if target['category'] == '驱动盘':
                    self.ui.read()
                    if material_page():
                        route._return_world()
                    message = route.navigate_power(target['value'], open_team=False)
                else:
                    message = route.navigate_power(target['value'], origin='world', adjust_preset=False)
            except Attention as exc:
                results.append({**entry, 'status': 'needs_attention', 'message': str(exc)})
                path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
                raise
            self.s.evidence('navigation-' + target['value'].replace(':', '-'))
            results.append({**entry, 'status': 'succeeded', 'message': message, 'challenge_started': False})
            path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
            self.log('已确认入口：' + target['name'] + '；' + message)
        return f'已核对 {len(results)} 个绝区零副本入口；未出战、未消耗电量'

    def navigate_power(self, origin=None):
        if self.c.game == 'zzz':
            from .zzz import ZZZ
            return ZZZ(self.ui).navigate_power(self.c.stage, origin=origin)
        self.ui.read()
        self.s.evidence('navigation-start')
        self.log('核对当前页面，定位保存副本；不会开始挑战')
        self.ui.ready()
        self.ui.read()
        if self.ui.text('挑战成功|挑战完成',(600,150,1300,330)) and self.ui.text('退出关卡'):
            self.ui.click('退出关卡',(400,850,1000,1080))
            from .stages import stage_target,visible_stage
            self.ui.wait(lambda:self.ui.world() or
                         (visible_stage(self.ui.words,stage_target(self.c.stage)) and
                          self.ui.text('挑战|开始挑战',(1300,900,1920,1080))),
                         '返回副本入口',timeout=60)
        StarRail(self.ui).navigate_stage(self.c.stage)
        from .batch import WindowsBatchPort
        port=WindowsBatchPort(self.s,self.c,self.log)
        port.disable_quick_refill()
        state=port.read()
        from .power import affordable
        affordable(state,self.c.stage)
        from .calibration import validation_record
        if validation_record().get('batch') is not True:
            import json
            proof=port.probe_count_controls()
            (self.s.directory/'batch-controls.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2),encoding='utf8')
            self.log(f"已往返验证次数 {proof['before']['selected']} → {proof['changed']['selected']} → {proof['restored']['selected']}，未挑战")
        self.log(f'已读取当前开拓力 {state.available}，单次消耗 {state.cost}，当前批量 {state.selected}，上限 {state.maximum}')
        self.s.evidence('challenge-navigation')
        return '已定位保存的副本，未点击挑战、未消耗体力'

    def check_zzz_material(self, mode, trial=None):
        if self.c.game != 'zzz' or self.c.stage != 'zzz:skill:heating-test':
            raise Attention('升温校准目标不一致，未发送输入')
        if mode == 'single':
            from .zzz_material import MaterialPort
            from .zzz_power import clear_battery
            return clear_battery(MaterialPort(self.ui,self.c),self.s,self.c,self.log,max_battles=1)
        if mode == 'remaining':
            from .zzz_material import MaterialPort
            from .zzz_power import clear_battery
            from .zzz_trial import claim_trial
            if trial is None:
                raise Attention('缺少原单场校准预算，未开始')
            proof=claim_trial(trial,self.s.directory.name)
            port=MaterialPort(self.ui,self.c)
            port.reconcile_trial(proof)
            remaining=proof['initial_available']//60-1
            if remaining==0:
                return '原始电量预算仅够一场，已完成；未新建预算或继续挑战'
            message=clear_battery(port,self.s,self.c,self.log,max_battles=remaining)
            return '已接续原始固定预算；'+message.replace('单场校准','预算校准')
        if mode == 'recover':
            from .zzz_material import MaterialPort
            from .zzz_trial import claim_trial
            if trial is None:
                raise Attention('缺少已记录战斗，未接续')
            proof=claim_trial(trial,self.s.directory.name)
            return MaterialPort(self.ui,self.c).recover(proof)
        if mode != 'team':
            raise Attention('未知材料校准范围，未开始挑战')
        from .zzz import ZZZ, material_battery
        operations = ZZZ(self.ui)
        operations.navigate_power(self.c.stage)
        before = material_battery(self.ui.words)
        self.s.evidence('zzz-before-next')
        self.ui.click('下一步', (1600,970,1900,1060))
        self.s.sleep(2)
        self.ui.read()
        self.s.evidence('zzz-team-observed')
        if not self.ui.targets('出战|开始战斗|开始挑战', (1350,850,1920,1080)):
            raise Attention('已点击下一步但队伍页尚未核验，停止；未点击出战')
        return f'已进入队伍页，起始电量 {before[0]}/{before[1]}；未点击出战、未开始战斗'

    def check_zzz_disc(self,mode,trial=None):
        from .zzz_disc import DiscPort
        if mode not in ('navigate','single','settlement','remaining','recover','sweep_probe','craft_probe','sweep_once','sweep_detail_probe','craft_once','sweep_resume') or self.c.game!='zzz':
            raise Attention('未知驱动盘校准范围，未发送输入')
        from .zzz_power import stage_target
        if stage_target(self.c.stage)['category']!='驱动盘':
            # Material stages share only the 以太电池 calibrations.
            if mode not in ('sweep_probe','craft_probe','sweep_once','craft_once'):
                raise Attention('材料本只支持以太电池校准，未发送输入')
            from .zzz_material import MaterialPort
            return getattr(MaterialPort(self.ui,self.c),mode)()
        port=DiscPort(self.ui,self.c)
        if mode=='settlement':
            return port.inspect_settlement(trial)
        if mode=='remaining':
            return port.remaining(trial)
        if mode=='recover':
            return port.recover(trial)
        if mode=='single':
            return port.single()
        if mode in ('sweep_probe','craft_probe','sweep_once','sweep_detail_probe','craft_once','sweep_resume'):
            return getattr(port,mode)()
        port.navigate()
        return '已核对驱动盘目标、60消耗与1号位队伍；原自动拆解A及以下保持不变，未出战'

    def power(self):
        from .calibration import battle_preflight
        reason=battle_preflight(self.c)
        if reason:
            raise Attention(reason)
        if self.c.game=='zzz':
            from .zzz_power import stage_target,clear_battery
            if stage_target(self.c.stage)['category']=='驱动盘':
                from .zzz_disc import DiscPort
                port=DiscPort(self.ui,self.c,left=self.equipment_left)
                message=port.run()
                return self.report_left(message,getattr(port,'done','') or message)
            from .zzz_material import MaterialPort
            return clear_battery(MaterialPort(self.ui,self.c),self.s,self.c,self.log)
        return self.report_left(*self.starrail_power())

    def report_left(self,message,done):
        """The item ran to its end; items left as they are make it not complete, without a pause."""
        if not self.equipment_left:
            return message
        from .settlement import left_summary
        left,self.equipment_left[:]=list(self.equipment_left),[]
        raise EquipmentLeft(done+'；'+left_summary(left))

    def settle(self,left=None):
        """One StarRail settlement. With `left` (farming), unreadable items are re-read and may be left as they
        are; without it (checks, calibration) the old stop applies."""
        from .reward_screen import RewardScreen
        from .settlement import left_items, process_settlement
        farming=left is not None
        results=process_settlement(RewardScreen(self.s),self.c.rules,self.c.allow_partial_discard,
                                   self.log,self.s.stopping,self.c.discard_unconfigured_sets,game='starrail',
                                   skip_unreadable=farming and self.c.skip_unreadable_equipment,
                                   reread_seconds=self.c.equipment_reread_seconds if farming else 0)
        if farming:
            left.extend(left_items(results))
        return results

    def starrail_power(self):
        from .batch import WindowsBatchPort
        from .power import affordable, begin_batch
        from .stages import stage_target
        filter_equipment=self.c.filter_equipment and stage_target(self.c.stage)['category'] in {'侵蚀隧洞','饰品提取'}
        port=WindowsBatchPort(self.s,self.c,self.log)
        self.ui.read()
        if self.ui.text('挑战成功|挑战完成',(600,150,1300,330)) and self.ui.text('退出关卡'):
            if filter_equipment:
                self.filter_current_settlement(left=self.equipment_left)
            port.return_to_challenge()
        else:
            StarRail(self.ui).navigate_stage(self.c.stage)
        initial=port.read()
        affordable(initial,self.c.stage)
        remaining=initial.available//initial.cost
        from .sr_quick_farm import QuickFarm,summary
        quick=QuickFarm(port,self.s,self.c,self.log)
        # A retry of this item in the same run never quick-farms again what the record shows as done.
        swept=quick.recorded()
        if self.c.rounds:
            remaining=min(remaining,max(0,self.c.rounds-swept))
        if remaining>0:
            done=quick.run(initial,remaining)
            swept+=done
            remaining-=done
        completed=swept
        for _ in range(100):
            fought=completed-swept
            note=summary(swept,fought) if quick.applies() else ''
            head=f'已确认完成 {completed} 次{note}'
            if remaining<=0:
                if swept and not fought:
                    port.close_challenge()
                return head+'；本次当前体力预算已结束，不补充开拓力',head
            count=begin_batch(port,self.c.stage,self.s.stopping,self.log,remaining)
            if not count:
                return f'当前开拓力不足，已确认完成 {completed} 次{note}，不补充开拓力',head
            self.wait_power_settlement()
            self.ui.read()
            waves=self.ui.targets(r'上轮挑战波次[:：]'+str(count))
            if len(waves)!=1:
                raise Attention('本批结算波次与开始时的次数不一致，停止后续挑战')
            self.s.evidence('battle-settlement-'+str(completed))
            if filter_equipment:
                before=len(self.equipment_left)
                results=self.settle(self.equipment_left)
                kept=len(self.equipment_left)-before
                self.log(f'本批 {len(results)} 件装备均已核对，标记已验证' if not kept else
                         f'本批 {len(results)} 件装备已核对，{kept} 件保持原样，其余标记已验证')
            completed+=count
            remaining-=count
            if remaining:
                port.return_to_challenge()
            else:
                port.exit_to_world()
        raise Attention('本轮批次数超过上限，已停止')

    def inspect_settlement(self):
        from .reward_screen import RewardScreen
        return RewardScreen(self.s).inspect_all(self.c, self.log)

    def finish_current_battle(self):
        from .battle import AutoBattle
        self.log(AutoBattle(self.s,self.log).ensure())
        self.wait_power_settlement()
        self.s.evidence('current-battle-settlement')
        if self.c.filter_equipment:
            result=self.filter_current_settlement()
            return '当前战斗自动状态已核对，已取得结算；'+result
        return '当前战斗自动状态已核对并取得结算；未开始下一场挑战'

    def wait_power_settlement(self):
        import time
        from .battle import AutoBattle
        auto=AutoBattle(self.s,self.log)
        until=time.monotonic()+900
        while time.monotonic()<until:
            self.ui.read()
            if self.ui.targets('.*(?:战斗失败|挑战失败|开拓力不足|补充开拓力).*'):
                raise Attention('战斗失败或开拓力提示，已停止后续挑战')
            if (self.ui.text('挑战成功|挑战完成',(600,150,1300,330)) and
                    self.ui.text('再来一次|再次挑战')):
                return
            # Cinematics may hide the HUD. Only a positively identified inactive
            # control can trigger input; unknown frames never cause a click.
            if auto.state() is False:
                self.log(auto.ensure())
            self.s.sleep(1)
        raise Attention('未在时限内确认本批结算')

    def filter_current_settlement(self, left=None):
        results=self.settle(left)
        return f'本批 {len(results)} 件遗器已按保存规则核对并验证标记；未继续挑战'

    def start(self):
        self.log('连接已保存游戏，检查启动、登录与当前画面')
        if self.c.game=='zzz':
            from .zzz_daily import ZZZDailies
            ZZZDailies(self.ui,self.c).prepare()
        else:
            self.ui.ready()
        self.started = True

    def enter_account(self, uid, login):
        """Multi-account start: reach an operable screen (a login page goes to login()), then match the saved UID."""
        from .accounts import AccountMismatch, read_uid, tail
        self.ui.login = login
        try:
            self.start()
        finally:
            self.ui.login = None
        shown = read_uid(self.s, self.c.game)
        if shown is None:
            raise Attention('画面上读不到 UID，无法确认登录的是哪个号；未执行这个号的日常')
        if shown != uid:
            raise AccountMismatch(f'游戏里登录的是 UID 尾号 {tail(shown)}，不是保存的尾号 {tail(uid)}；未执行这个号的日常')
        return f'已确认登录的是 UID 尾号 {tail(uid)}'

    def return_to_training(self):
        """Single-account run whose 每日实训 was not full: leave the game on that page (user, 2026-11-13)."""
        StarRail(self.ui).enter('daily')

    def execute(self, task):
        if not self.started:
            self.start()
        if self.c.game == 'starrail':
            operations = StarRail(self.ui)
            methods={'assignments':operations.assignments,'email':operations.email,
                     'daily':operations.daily,'pass':operations.battle_pass}
            if task in methods:
                return methods[task]()
        else:
            from .zzz_daily import ZZZDailies
            operations=ZZZDailies(self.ui,self.c)
            methods={'signin':operations.signin,'coffee':operations.coffee,'shop':operations.shop,
                     'email':operations.email,'daily':operations.daily,'weekly':operations.weekly,
                     'pass':operations.battle_pass}
            if task in methods:
                return methods[task]()
        return super().execute(task)
