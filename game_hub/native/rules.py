from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


STATS = ["生命值", "生命值%", "攻击力", "攻击力%", "防御力", "防御力%", "速度", "暴击率", "暴击伤害",
         "效果命中", "效果抵抗", "击破特攻", "能量恢复效率", "治疗量加成", "属性伤害加成",
         "异常精通", "异常掌控", "冲击力", "穿透率", "穿透值", "能量自动回复"]


class SubstatConditions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    required: list[str] = Field(default_factory=list, max_length=20)
    any_of: list[str] = Field(default_factory=list, max_length=20)
    minimum_matches: int = Field(default=0, ge=0, le=4)
    minimum_values: dict[str, float] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_substats(self):
        if self.minimum_matches > len(set(self.any_of)):
            raise ValueError("命中数量不能超过候选词条种数")
        if self.any_of and self.minimum_matches == 0:
            raise ValueError("选了候选词条后，请设置至少命中几个")
        for stat in [*self.required, *self.any_of, *self.minimum_values]:
            if stat not in STATS:
                raise ValueError("未知词条：" + stat)
        if any(value < 0 or value != value or value == float("inf") for value in self.minimum_values.values()):
            raise ValueError("词条数值必须为有限非负数")
        return self


class KeepRule(SubstatConditions):
    name: str = Field(min_length=1, max_length=80)
    sets: list[str] = Field(default_factory=list, max_length=30)
    slots: list[str] = Field(default_factory=list, max_length=12)
    mains: list[str] = Field(default_factory=list, max_length=30)
    mains_by_slot: dict[Literal['躯干', '脚部', '位面球', '连结绳', '4', '5', '6'],
                        Annotated[list[str], Field(max_length=30)]] = Field(default_factory=dict, max_length=7)
    substats_by_slot: dict[Literal['头部', '手部', '躯干', '脚部', '位面球', '连结绳',
                                  '1', '2', '3', '4', '5', '6'],
                           SubstatConditions] = Field(default_factory=dict, max_length=6)

    @model_validator(mode="after")
    def check(self):
        if not any([self.sets, self.slots, self.mains, any(self.mains_by_slot.values()),
                    self.required, self.any_of, self.minimum_values, self.substats_by_slot]):
            raise ValueError("保留规则至少需要一个条件")
        return self


def substat_conflict(conditions: SubstatConditions, main: str) -> str:
    mandatory = set(conditions.required) | set(conditions.minimum_values)
    if main in mandatory:
        return "主词条与必有副词条或数值门槛同名：" + main
    candidates = set(conditions.any_of) - {main}
    if len(candidates) < conditions.minimum_matches:
        return "排除同名主词条后，候选副词条不足要求数量"
    needed = len(mandatory) + max(0, conditions.minimum_matches - len(mandatory & candidates))
    if needed > 4:
        return "必须满足的副词条超过四种"
    return ""


class Equipment(BaseModel):
    fingerprint: str
    set_name: str = ""
    slot: str = ""
    main: str = ""
    subs: dict[str, float] = Field(default_factory=dict)
    complete: bool = False
    confidence: float = Field(default=0, ge=0, le=1)
    locked: bool = False
    equipped: bool = False
    discarded: bool = False
    all_substats_revealed: bool = False


class Decision(BaseModel):
    # keep: left unmarked for the player without pausing (ZZZ discs with a hidden 4th substat).
    action: Literal["lock", "discard", "review", "unchanged", "keep"]
    reason: str


def decide(item: Equipment, rules: list[KeepRule], allow_partial_discard: bool = False,
           discard_unconfigured_sets: bool = False, *, game: str = 'starrail') -> Decision:
    if item.locked or item.equipped:
        return Decision(action="unchanged", reason="保留已有锁定或已装备状态")
    if not rules and not discard_unconfigured_sets:
        return Decision(action="review", reason="尚未保存保留规则")
    if not item.complete or item.confidence < 0.95 or not all([item.fingerprint, item.set_name, item.slot, item.main]):
        return Decision(action="review", reason="装备信息未完整可靠识别")
    covered = any(not rule.sets or item.set_name in rule.sets for rule in rules)
    if not covered:
        if not discard_unconfigured_sets:
            return Decision(action="review", reason="此套装未配置保留规则，保留待看")
        # Set exclusion does not depend on hidden substats. An OCR typo or a
        # newly added set absent from our catalog must never become an exclusion.
        from .equipment_catalog import equipment_catalog
        if item.set_name not in {entry['value'] for entry in equipment_catalog(game)['sets']}:
            return Decision(action="review", reason="套装不在当前游戏目录中，保留待看")
        return Decision(action="discard", reason="已开启未配置规则套装弃置；此套装无保留规则")
    conflicts = []
    for rule in rules:
        matched = (not rule.sets or item.set_name in rule.sets) and (not rule.slots or item.slot in rule.slots)
        matched &= not rule.mains or item.main in rule.mains
        slot_mains = rule.mains_by_slot.get(item.slot, [])
        matched &= not slot_mains or item.main in slot_mains
        if not matched:
            continue
        conditions = rule.substats_by_slot.get(item.slot, rule)
        conflict = substat_conflict(conditions, item.main) if game == 'starrail' else ""
        if conflict:
            conflicts.append(rule.name + "：" + conflict)
            continue
        subs = {stat: value for stat, value in item.subs.items() if game != 'starrail' or stat != item.main}
        matched &= set(conditions.required).issubset(subs)
        matched &= len(set(conditions.any_of).intersection(subs)) >= conditions.minimum_matches
        matched &= all(subs.get(stat, -1) >= value for stat, value in conditions.minimum_values.items())
        if matched:
            if item.discarded:
                return Decision(action="review", reason="命中保留规则，但已有弃置标记，请核对")
            return Decision(action="lock", reason="命中保留规则：" + rule.name)
    if conflicts:
        return Decision(action="review", reason="主副词条条件冲突，保留待核对；" + "；".join(conflicts))
    # Star Rail shows the grey fourth substat, so its relics are fully known and the
    # partial-discard switch (no longer offered there) never applies.
    if not item.all_substats_revealed and game == 'starrail':
        return Decision(action="review", reason="存在未显示副词条，保留待看")
    if not item.all_substats_revealed and not allow_partial_discard:
        return partial_decision(item, rules)
    return Decision(action="discard", reason="全部保留规则均不满足")


def partial_decision(item: Equipment, rules: list[KeepRule]) -> Decision:
    """A ZZZ disc whose 4th substat is not revealed yet and that no rule matches on what is shown
    (user, 2026-11-06). Per rule that fits its set/slot/main: with required substats, all of them must
    already show; without, the shown candidates plus the one hidden substat must still reach the
    minimum. Any such rule: left unmarked for the player, no pause. None: discarded."""
    for rule in rules:
        if rule.sets and item.set_name not in rule.sets or rule.slots and item.slot not in rule.slots:
            continue
        if rule.mains and item.main not in rule.mains:
            continue
        slot_mains = rule.mains_by_slot.get(item.slot, [])
        if slot_mains and item.main not in slot_mains:
            continue
        conditions = rule.substats_by_slot.get(item.slot, rule)
        shown = set(item.subs)
        if conditions.required:
            if set(conditions.required).issubset(shown):
                return Decision(action="keep", reason=f"第4条副词条未显示，已有{rule.name}的全部必带词条，不锁不弃留给你看")
        elif conditions.any_of:
            if len(set(conditions.any_of) & shown) + 1 >= conditions.minimum_matches:
                return Decision(action="keep", reason=f"第4条副词条未显示，{rule.name}的副带词条补上第4条仍可能满足，不锁不弃留给你看")
        else:
            return Decision(action="keep", reason=f"第4条副词条未显示，{rule.name}只限数值，不锁不弃留给你看")
    return Decision(action="discard", reason="第4条副词条未显示，已显示的词条缺少必带词条或副带词条已不可能满足")
