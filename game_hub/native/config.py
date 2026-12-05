from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .rules import KeepRule

TASKS = {
    "starrail": [
        ("power", "清体力", "自动导航与战斗，只用当前开拓力"),
        ("assignments", "领取委托", "领取后按原选择再次派遣"),
        ("email", "领取邮件", "只领取，不删除邮件"),
        ("daily", "每日实训奖励", "领取已达成的实训奖励"),
        ("pass", "无名勋礼奖励", "领取任务与等级奖励，不购买等级"),
    ],
    "zzz": [
        ("signin", "每日签到", "饼铺每日免费盲盒"),
        ("coffee", "咖啡", "购买选定饮品，获得 80 电量"),
        ("power", "清体力", "自动导航与战斗，只用当前电量"),
        ("shop", "录像店经营", "选第一位宣传员、推荐上架后开店"),
        ("email", "领取邮件", "只领取，不删除邮件"),
        ("daily", "活跃度奖励", "领取 400 活跃度奖励"),
        ("weekly", "丽都周纪", "领取已完成格子的积分与已达成的积分特赏"),
        ("pass", "丽都城募奖励", "领取成长任务与等级回馈，不购买等级"),
    ],
}


def task_items(game, selected):
    """Canonical order: perform selected dailies, then collect end rewards."""
    return [{'id':key,'name':key,'label':label} for key,label,_ in TASKS[game] if key in selected]


class NativeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    game: Literal["starrail", "zzz"]
    name: str = Field(default="我的日常", min_length=1, max_length=80)
    game_path: str = Field(default="", max_length=1000)
    window_title: str = Field(default="", max_length=120)
    tasks: list[str] = Field(default_factory=list, max_length=10)
    timeout_seconds: int = Field(default=7200, ge=60, le=43200)
    stage: str = Field(default="", max_length=100)
    # Zero selects current-power batch mode. Existing positive values keep their
    # original fixed-round meaning and fingerprint; no silent profile migration.
    rounds: int = Field(default=0, ge=0, le=100)
    # Historical field retained for saved-config fingerprints. This is consent
    # to use the existing team and in-game auto, not proof of the live HUD state.
    auto_battle_confirmed: bool = False
    zzz_hold_attack_confirmed: bool = False
    # 'remi_hold' is the live-verified 蕾米埃尔-in-slot-1 hold; 'generic' taps attack/E/Q with any team.
    zzz_battle_mode: Literal["remi_hold", "generic"] = "remi_hold"
    # Generic mode only: 0 keeps the current team, 1-6 picks that card on the first preset page.
    zzz_preset_team: int = Field(default=0, ge=0, le=6)
    # Drive-disc battery sweep (user, 2026-11-05; each off by default): craft this many batteries before
    # sweeping, and finish the remaining power with the entry page's 自动战斗 instead of fighting.
    zzz_craft_batteries: bool = False
    zzz_craft_count: int = Field(default=5, ge=1, le=99)
    zzz_battery_sweep: bool = False
    zzz_sweep_count: int = Field(default=4, ge=1, le=99)
    # StarRail 快速刷取 (user, 2026-11-13; off by default): 拟造花萼 and 凝滞虚影 runs cost 开拓力 plus one 券 each and
    # need no battle. Other categories keep the saved switch and ignore it.
    sr_quick_farm: bool = False
    filter_equipment: bool = True
    rules: list[KeepRule] = Field(default_factory=list, max_length=100)
    allow_partial_discard: bool = False
    discard_unconfigured_sets: bool = False
    # Farming settlements (user, 2026-11-17): an item that stays under review is left as it is and the farming goes
    # on, reported when the item ends; before that, the same shown item is re-read without input for this long.
    skip_unreadable_equipment: bool = True
    equipment_reread_seconds: int = Field(default=10, ge=0, le=300)
    coffee: str = Field(default="", max_length=80)
    allow_coffee_purchase: bool = False
    # Screenshot method for this game's window: 'auto' tries session.CAPTURE_METHODS in order.
    capture_method: Literal["auto", "FramePool", "PrintWindow", "GDI"] = "auto"

    @model_validator(mode="after")
    def check(self):
        allowed = {item[0] for item in TASKS[self.game]}
        equipment_run = self.game == 'starrail'
        if len(set(self.tasks)) != len(self.tasks) or not set(self.tasks) <= allowed:
            raise ValueError("任务列表含有重复或不支持的任务")
        if "power" in self.tasks and self.game == 'zzz':
            from .zzz_power import stage_target as zzz_stage_target
            target = zzz_stage_target(self.stage)
            equipment_run = target['category'] == '驱动盘'
            if not self.zzz_hold_attack_confirmed:
                raise ValueError('绝区零清体力需要确认战斗方式，并允许自动战斗按键')
            if self.zzz_battle_mode == 'remi_hold' and self.zzz_preset_team:
                raise ValueError('蕾米埃尔长按模式自行寻找 1 号位蕾米埃尔的预备编队，不使用编队编号')
            if self.rounds != 0:
                raise ValueError('绝区零清体力按开始时现有电量执行，不设置固定轮数')
        if (self.zzz_craft_batteries or self.zzz_battery_sweep) and not (self.game == 'zzz' and self.stage.startswith('zzz:')):
            raise ValueError('以太电池合成和自动战斗只用于绝区零清体力目标')
        if self.sr_quick_farm and self.game != 'starrail':
            raise ValueError('快速刷取只用于崩坏：星穹铁道清体力')
        if "power" in self.tasks and self.game == 'starrail' and (not self.stage or not self.auto_battle_confirmed):
            raise ValueError("清体力需要选择刷本目标，并确认使用已选队伍与游戏内自动战斗")
        if self.game=='starrail' and self.stage.startswith('sr:'):
            from .stages import stage_target
            equipment_run=stage_target(self.stage)['category'] in {'侵蚀隧洞','饰品提取'}
        if "power" in self.tasks and equipment_run and self.filter_equipment and not self.rules and not self.discard_unconfigured_sets:
            raise ValueError("结算筛选已开启，请保存保留规则，或明确开启未配置规则套装弃置")
        if self.stage.startswith('sr:'):
            from .stages import stage_target
            if self.game != 'starrail':
                raise ValueError('副本目录与游戏不一致')
            stage_target(self.stage)
        if "coffee" in self.tasks and (not self.coffee or not self.allow_coffee_purchase):
            raise ValueError("请选择饮品，并确认允许该项花费")
        for rule in self.rules:
            if rule.substats_by_slot:
                from .equipment_catalog import equipment_catalog
                slots = {slot['value'] for slot in equipment_catalog(self.game)['slots']}
                if not set(rule.substats_by_slot) <= slots:
                    raise ValueError('独立副词条含有不属于本游戏的部位或盘位')
            if rule.mains_by_slot:
                from .equipment_catalog import equipment_catalog
                allowed = {slot['value']: set(slot['mains']) for slot in equipment_catalog(self.game)['slots']
                           if len(slot['mains']) > 1}
                for slot, mains in rule.mains_by_slot.items():
                    if slot not in allowed:
                        raise ValueError(slot + '不是本游戏可设置主词条的部位')
                    if not set(mains) <= allowed[slot]:
                        raise ValueError(slot + '含有不能出现的主词条，请从目录选择')
        return self

    def digest(self):
        values = self.model_dump()
        if not self.zzz_hold_attack_confirmed:
            values.pop('zzz_hold_attack_confirmed')
        if self.zzz_battle_mode == 'remi_hold':
            values.pop('zzz_battle_mode')
        if not self.zzz_preset_team:
            values.pop('zzz_preset_team')
        if not self.zzz_craft_batteries and self.zzz_craft_count == 5:
            values.pop('zzz_craft_batteries'); values.pop('zzz_craft_count')
        if not self.zzz_battery_sweep and self.zzz_sweep_count == 4:
            values.pop('zzz_battery_sweep'); values.pop('zzz_sweep_count')
        if not self.sr_quick_farm:
            values.pop('sr_quick_farm')
        # Adding a disabled option must not invalidate existing saved profiles.
        if not self.discard_unconfigured_sets:
            values.pop('discard_unconfigured_sets')
        if self.capture_method == 'auto':
            values.pop('capture_method')
        # How a run handles an unreadable item is not part of what the profile was checked for.
        values.pop('skip_unreadable_equipment'); values.pop('equipment_reread_seconds')
        for rule in values['rules']:
            if not rule['substats_by_slot']:
                rule.pop('substats_by_slot')
            scoped = {slot: mains for slot, mains in rule['mains_by_slot'].items() if mains}
            if scoped:
                rule['mains_by_slot'] = scoped
            else:
                rule.pop('mains_by_slot')
        return hashlib.sha256(json.dumps(values, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class NativeCatalog:
    def __init__(self, store, game):
        if game not in TASKS:
            raise ValueError("不支持的自研游戏")
        self.store, self.game = store, game

    def config(self):
        return NativeConfig.model_validate(self.store.setting("native_" + self.game, {"game": self.game}))

    def save(self, config):
        if not config.tasks:
            raise ValueError("请选择至少一个任务")
        path = Path(config.game_path)
        if not path.is_file() or path.suffix.lower() != ".exe":
            raise ValueError("请填写实际 PC 游戏 EXE 路径")
        if not config.window_title.strip():
            from .session import detect_game_windows
            detected = detect_game_windows(config.game_path)
            if len(detected['windows']) > 1:
                raise ValueError('找到多个游戏窗口，请点击“识别窗口”并选择一个')
            if detected['windows']:
                config = config.model_copy(update={'window_title': detected['windows'][0]['title']})
            # A closed game is valid: the worker launches this exact EXE and
            # binds its unique owned window at execution time.
        if any(r["status"] in ("queued", "running", "cancelling") for r in self.store.runs(10000)):
            raise ValueError("请等待队列停止后再修改配置")
        self.store.set_setting("native_" + self.game, config.model_dump())
        tasks = task_items(self.game, config.tasks)
        return self.store.save_profile({"id": "native:" + self.game, "name": config.name, "tasks": tasks},
                                       config.digest(), config.timeout_seconds, True, self.game)

    def validate(self, profile):
        config = self.config()
        if not profile["enabled"] or profile["fingerprint"] != config.digest():
            raise ValueError("自研配置已停用或发生变化，请重新核对保存")
        if not Path(config.game_path).is_file():
            raise ValueError("游戏程序路径已失效")
        return {"engine": "native", "config": config.model_dump(), "fingerprint": config.digest()}
