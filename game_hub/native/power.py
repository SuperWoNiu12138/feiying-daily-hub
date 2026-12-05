"""Batch count policy. A calibrated UI port owns recognition and actual inputs."""
from dataclasses import dataclass
from typing import Literal, Protocol

from .session import Attention, Cancelled


@dataclass(frozen=True)
class PowerState:
    stage: str
    available: int
    cost: int
    selected: int
    maximum: int
    challenge_page: bool = True
    refill_prompt: bool = False
    reliable: bool = True


class BatchPort(Protocol):
    def read(self) -> PowerState: ...
    def select_count(self, count: int): ...
    def try_start(self) -> Literal['started', 'refill']: ...
    def cancel_refill(self): ...
    def return_to_challenge(self): ...


def affordable(state: PowerState, stage: str) -> int:
    if (state.reliable is not True or state.challenge_page is not True or state.refill_prompt is not False or state.stage != stage
            or any(type(v) is not int for v in (state.available, state.cost, state.selected, state.maximum))
            or state.available < 0 or state.cost <= 0 or not 0 <= state.maximum <= 100
            or not 0 <= state.selected <= state.maximum
            or (state.maximum == 0 and state.available >= state.cost)):
        raise Attention('关卡、当前体力、单次消耗或批量次数未可靠确认，未开始挑战')
    return min(state.available // state.cost, state.maximum)


def begin_batch(port: BatchPort, stage: str, stopping, log, limit=None) -> int:
    """Return confirmed started count, or zero when no challenge is affordable.

    Refill is cancelled and verified before a strictly decreasing retry. Never
    clicks a refill confirmation or supplies an item/currency choice to the port.
    """
    def check():
        if stopping():
            raise Cancelled()

    check()
    target = affordable(port.read(), stage)
    if limit is not None:
        if type(limit) is not int or limit < 0:
            raise Attention('剩余挑战预算无效，未开始挑战')
        target = min(target, limit)
    while target > 0:
        check()
        port.select_count(target)
        check()
        state = port.read()
        allowed = affordable(state, stage)
        if state.selected != target:
            raise Attention('批量次数调整后未确认生效，未点击挑战')
        if allowed < target:
            target = allowed
            continue
        check()
        outcome = port.try_start()
        if outcome == 'started':
            log(f'已确认开始本批 {target} 次挑战；仅使用当前体力')
            return target
        if outcome != 'refill':
            raise Attention('无法确认挑战已开始或出现补充提示，停止后续操作')
        # Even when cancellation was requested after the click, dismiss the
        # recognized refill prompt safely; no further challenge may be started.
        port.cancel_refill()
        check()
        affordable(port.read(), stage)  # Includes verifying the prompt is gone.
        target -= 1
        log(f'出现补充体力提示，已取消；本批改为 {target} 次，不使用体力药或货币')
    return 0
