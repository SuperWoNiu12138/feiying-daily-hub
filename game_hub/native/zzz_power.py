"""ZZZ battery budget and guarded battle sequencing; no StarRail controls."""
from dataclasses import dataclass
from functools import lru_cache
import json

from .session import ASSETS, Attention
from .catalog_icons import stage_icons

ATTACK_DELAY_SECONDS = 1
MATERIAL_CATEGORIES = {'基础材料','代理人晋升','音擎改装','技能材料'}


@lru_cache(maxsize=1)
def stage_catalog():
    catalog=stage_icons('zzz',json.loads((ASSETS/'catalog/zzz-stages.json').read_text(encoding='utf-8')))
    materials=sum(s['category'] in MATERIAL_CATEGORIES for s in catalog['stages'])
    discs=sum(s['category']=='驱动盘' for s in catalog['stages'])
    catalog['notice']=(f'{materials}个常规材料本、{discs}个驱动盘本已开放尝试，不含周常、专业挑战室或高难。'
                       '按保存目标逐屏核对，不补充电量；开放不代表每本已实测，异常会停止留图。')
    for stage in catalog['stages']:
        stage['navigation_verified']=stage.get('navigation_supported') is True
        stage['navigation_supported']=stage['category'] in MATERIAL_CATEGORIES | {'驱动盘'}
    return catalog


def stage_target(value):
    target = next((s for s in stage_catalog()['stages'] if s['value'] == value), None)
    if target is None:
        raise Attention('绝区零刷本目标尚未收录或校准，请重新选择；未消耗电量')
    return target


def navigation_preflight(value):
    target=stage_target(value)
    route=target.get('navigation',{})
    if (target['category'] not in MATERIAL_CATEGORIES | {'驱动盘'} or target.get('power')!=60 or
            not all(isinstance(route.get(key),str) and route[key] for key in ('tab','section','card'))):
        raise Attention('自动刷取仅开放目录内常规材料本和驱动盘本，不包含周常或高难；未消耗电量')


@dataclass(frozen=True)
class BatteryState:
    stage: str
    available: int
    cost: int

    def validate(self, target):
        if (self.stage != target['value'] or type(self.available) is not int or
                not 0 <= self.available <= 9999 or type(self.cost) is not int or
                self.cost != target['power']):
            raise Attention('目标、电量或单场消耗读回不一致，未继续挑战')


def clear_battery(port, session, config, log, *, max_battles=None):
    target = stage_target(config.stage)
    if not config.zzz_hold_attack_confirmed:
        raise Attention('请先确认战斗方式并允许自动战斗按键')
    port.navigate()
    prefix = ''
    if max_battles is None and (getattr(config, 'zzz_craft_batteries', False) or getattr(config, 'zzz_battery_sweep', False)):
        crafted, swept = port.battery_phase()
        prefix = f'合成以太电池 {crafted} 个，扫荡 {swept} 次；'
    initial = port.read_battery()
    initial.validate(target)
    if prefix and initial.available < initial.cost:
        return prefix + '剩余电量不足一场，结束'
    budget = initial.available // initial.cost
    if max_battles is not None:
        if type(max_battles) is not int or max_battles < 1:
            raise ValueError('max_battles must be a positive integer')
        budget = min(budget, max_battles)
    completed = 0
    # A fixed initial budget excludes natural recovery and later refills.
    for _ in range(budget):
        session.check(input_action=True)
        current = port.read_battery()
        current.validate(target)
        if current.available < current.cost:
            return prefix + f'当前电量不足一场，已确认完成 {completed} 场；未补充电量'
        port.start()
        port.wait_battle_ready()
        log('已确认入场动画结束，等待 1 秒后' + ('按通用循环连点普攻并定时按 E/Q' if config.zzz_battle_mode == 'generic'
                                               else '持续左键') + '；停止或异常时释放')
        session.sleep(ATTACK_DELAY_SECONDS)
        # Revalidate after the delay, before sending the first held input.
        port.assert_battle()
        try:
            port.press_attack()
            port.wait_settlement()
        finally:
            session.release_left()
        port.assert_settlement()
        if target['category'] == '驱动盘' and config.filter_equipment:
            port.filter_settlement()
        completed += 1
        log(f'已确认完成 {completed}/{budget} 场；本场消耗 {current.cost} 电量')
        port.return_to_challenge()
        after = port.read_battery()
        after.validate(target)
        if not current.available-current.cost <= after.available <= current.available-current.cost+1:
            raise Attention('结算后电量变化与单场消耗不一致，已停止后续挑战')
    if max_battles is not None:
        return f'单场校准已确认完成 {completed} 场；已到校准上限，未继续挑战、未补充电量'
    return prefix + f'已确认完成 {completed} 场；任务开始时的电量预算已清完，剩余不足一场，不补充电量'
