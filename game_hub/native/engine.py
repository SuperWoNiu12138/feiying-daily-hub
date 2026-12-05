from __future__ import annotations

import time

from .session import Attention, find
from .settlement import process_settlement
from .stages import stage_target, visible_stage
from .power import affordable, begin_batch


class Engine:
    def __init__(self, session, config, log, settlement_factory=None, batch_factory=None):
        self.s, self.c, self.log = session, config, log
        self.settlement_factory = settlement_factory
        self.batch_factory = batch_factory

    def wait_for(self, pattern, timeout=12, region=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            words = self.s.read()
            target = find(words, pattern, region)
            if target:
                return target
            self.s.sleep(0.3)
        raise Attention("没有找到预期画面或按钮：" + pattern)

    def click_text(self, pattern, region=None):
        self.s.click(self.wait_for(pattern, region=region))

    def enter(self, task):
        expected = {"email": "邮件", "assignments": "委托", "daily": "每日实训" if self.c.game == "starrail" else "日常",
                    "pass": "无名勋礼" if self.c.game == "starrail" else "丽都城募"}[task]
        words = self.s.read()
        if find(words, expected):
            return
        if self.c.game == "starrail":
            if not find(words, "开拓等级"):
                self.s.key(0x1B)
                self.wait_for("开拓等级")
            icon = {"email": "sr_email", "assignments": "sr_assignments", "daily": "sr_guide", "pass": "sr_pass"}[task]
            icons = self.s.template(icon)
            if len(icons) != 1:
                raise Attention("菜单入口无法唯一识别：" + expected)
            self.s.click(icons[0])
            if task == "daily":
                self.click_text("每日实训")
        else:
            # Only navigate through explicit text-labelled entries. Unknown screens
            # never trigger repeated Escape or unrestricted clicks.
            entry = find(words, expected)
            if not entry:
                self.s.key(0x1B)
                words = self.s.read()
                entry = find(words, "快捷手册" if task == "daily" else expected)
            if not entry:
                raise Attention("请先打开对应的菜单入口：" + expected)
            self.s.click(entry)
            if task == "daily":
                self.click_text("日常")
        self.wait_for(expected)

    def claim(self, task):
        self.enter(task)
        label = {"email": "邮件", "assignments": "委托", "daily": "每日实训" if self.c.game == "starrail" else "日常",
                 "pass": "无名勋礼" if self.c.game == "starrail" else "丽都城募"}[task]
        for _ in range(12):
            words = self.s.read()
            if not find(words, label):
                popup = find(words, "获得奖励|获得物品|领取成功")
                if popup:
                    confirm = find(words, "确认|点击空白处关闭|点击任意空白处关闭")
                    if not confirm:
                        raise Attention("奖励弹窗已出现，但关闭入口不明确")
                    self.s.click(confirm)
                    continue
                raise Attention("已离开预期领奖页面，停止点击")
            if task == "email" and find(words, "暂无邮件|暂无可领取奖励|全部奖励已领取"):
                return "邮件奖励已领取或没有可领邮件"
            if task == "assignments" and find(words, "委托派遣中|派遣中") and not find(words, "领取奖励|领取"):
                return "委托仍在派遣，当前没有可领取项目"
            claim = find(words, "全部领取|一键领取|领取奖励|领取", (600, 200, 1920, 1080))
            if claim:
                self.s.click(claim)
                continue
            if find(words, "已全部领取|已领取|今日奖励已领取|本日奖励已领取"):
                return "已确认可领取奖励的完成标记；不代表全部游戏日常完成"
            raise Attention("未找到可领取按钮或明确的已领取状态")
        raise Attention("领取次数超过预期，停止避免重复点击")

    def power(self):
        if self.c.filter_equipment and not self.settlement_factory:
            raise Attention("结算装备界面尚未实机校准，未开始挑战、未消耗体力")
        if self.c.rounds == 0 and not self.batch_factory:
            raise Attention('批量次数与体力读取尚未实机校准，未开始挑战、未消耗体力')
        target = stage_target(self.c.stage)
        deadline = time.monotonic() + 12
        while not visible_stage(self.s.read(), target):
            if time.monotonic() >= deadline:
                raise Attention('当前挑战页与所选副本／区域不一致，未开始挑战')
            self.s.sleep(.3)
        if self.c.rounds == 0:
            port = self.batch_factory(self.s, self.c)
            initial = port.read()
            affordable(initial, self.c.stage)
            remaining = initial.available // initial.cost
            completed = 0
            for _ in range(100):
                count = begin_batch(port, self.c.stage, self.s.stopping, self.log, remaining)
                if count == 0:
                    return f'当前体力不足再挑战一次，已结束；确认完成 {completed} 次，不补充体力'
                self.wait_power_settlement()
                self.filter_settlement()
                completed += count
                remaining -= count
                if remaining == 0:
                    return f'已确认完成 {completed} 次，已用完本次当前体力预算，不补充体力'
                port.return_to_challenge()
            raise Attention('达到批次上限，停止后续挑战，请检查当前体力识别')
        for index in range(self.c.rounds):
            self.log(f"第 {index + 1}/{self.c.rounds} 轮挑战")
            if index == 0:
                self.click_text("开始挑战|挑战", (900, 600, 1920, 1080))
                # Some missions require confirming the existing team once more.
                words = self.s.read()
                begin = find(words, "开始挑战", (900, 600, 1920, 1080))
                if begin:
                    self.s.click(begin)
            self.wait_power_settlement()
            self.filter_settlement()
            if index + 1 < self.c.rounds:
                self.click_text("再来一次|再次挑战", (900, 600, 1920, 1080))
        return "已确认所有配置轮次的结算"

    def wait_power_settlement(self):
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            words = self.s.read()
            if find(words, '.*(体力不足|开拓力不足|补充开拓力|战斗失败|挑战失败).*'):
                raise Attention('体力不足或挑战失败，未购买／补充体力')
            if find(words, '再来一次|再次挑战') and find(words, '挑战成功|挑战完成|获得奖励'):
                return
            self.s.sleep(1)
        raise Attention('未在时限内确认挑战结算')

    def filter_settlement(self):
        if self.c.filter_equipment:
            process_settlement(self.settlement_factory(self.s), self.c.rules, self.c.allow_partial_discard,
                               self.log, self.s.stopping, self.c.discard_unconfigured_sets, game=self.c.game)

    def execute(self, task):
        if task == "power":
            return self.power()
        if task in ("email", "assignments", "daily", "pass"):
            return self.claim(task)
        if task in ("signin", "shop", "coffee"):
            raise Attention("该场景尚待实机校准，未执行购买或经营操作")
        raise Attention("不支持的任务")
