"""Runs at each reward settlement; never navigates to the inventory."""
import time

from .rules import decide
from .session import Attention, Cancelled, Unreadable

# Pause between two read-only re-reads of the same shown item.
REREAD_INTERVAL = .7
UNREADABLE_REASON = "装备信息未完整可靠识别"




def item_label(game, name, slot):
    """'异端的注射手套（手部）' for a StarRail piece, the ZZZ title '套装[盘位]'; '' when nothing is known."""
    if game == 'starrail':
        return name + (f'（{slot}）' if name and slot else '')
    return f'{name}[{slot}]' if name and slot else name


def equipment_label(item, game):
    if game == 'starrail':
        from .relic_reader import pieces
        names = [name for name, entry in pieces().items()
                 if entry['set'] == item.set_name and entry['slot'] == item.slot]
        return item_label(game, names[0] if len(names) == 1 else item.set_name, item.slot)
    return item_label(game, item.set_name, item.slot)


def _warn(log, message):
    # The run log takes a level; the single-argument loggers of checks and tests do not. No pop-up per item.
    try:
        log(message, 'warning', notify=False)
    except TypeError:
        log(message)


def _reread(port):
    # A port that keeps its own record of the shown item (the StarRail walk) updates it with the newer read.
    return port.reread() if hasattr(port, 'reread') else port.read_item()


def _sleep(port, seconds, stopping):
    session = getattr(port, 's', None)
    if session is not None and hasattr(session, 'sleep'):
        session.sleep(seconds)
    else:
        time.sleep(seconds)
    if stopping():
        raise Cancelled()


def _settle(port, item, seconds, stopping, log, item_id, unreliable):
    """Re-read the SAME shown item from fresh frames, without any input, while it would stay under review for
    an incomplete or unreliable read and the time lasts. Returns an item or the last Unreadable."""
    if seconds <= 0 or (not isinstance(item, Unreadable) and not unreliable(item)):
        return item
    deadline = time.monotonic() + seconds
    log(f"结算装备 {item_id}：未完整可靠识别，{seconds} 秒内重新识别；不发送输入")
    while time.monotonic() < deadline:
        _sleep(port, REREAD_INTERVAL, stopping)
        try:
            again = _reread(port)
        except Unreadable as exc:
            item = exc
            continue
        if again is None:
            raise Attention("重新识别时物品发生变化，已停止")
        item = again
        if not unreliable(item):
            log(f"结算装备 {item_id}：重新识别后已完整可靠")
            return item
    return item


def process_settlement(port, rules, allow_partial_discard, log, stopping,
                       discard_unconfigured_sets=False, *, game='starrail',
                       skip_unreadable=False, reread_seconds=0):
    """Decide and mark each reward item. With skip_unreadable, an item that stays under review (unreadable or
    otherwise) is left exactly as it is and the batch goes on; its decision carries `left` with the 1-based
    position, the name when known and the reason. Every other stop is unchanged."""
    port.assert_settlement()
    if hasattr(port, 'walk'):
        # The port shows one item at a time in the game's own order: mark each while it is shown, in one pass.
        items = port.walk()
    else:
        ids = port.item_ids()
        if len(ids) != len(set(ids)):
            raise Attention("结算掉落列表含有重复定位，已停止")
        items = ((item_id, None) for item_id in ids)
    decisions = []
    for item_id, item in items:
        if stopping():
            raise Cancelled()
        port.assert_settlement()
        if item is None:
            port.open_item(item_id)
            try:
                item = port.read_item()
            except Unreadable as exc:
                if not (skip_unreadable or reread_seconds > 0):
                    raise
                item = exc
            if item is None:  # The port positively identified a non-equipment reward.
                port.close_item()
                continue
        item = _settle(port, item, reread_seconds, stopping, log, item_id,
                       lambda read: decide(read, rules, allow_partial_discard, discard_unconfigured_sets,
                                           game=game).reason == UNREADABLE_REASON)
        if isinstance(item, Unreadable):
            if not skip_unreadable:
                raise item
            reason = str(item).split('，')[0].split('；')[0]
            decisions.append(_leave(port, item_id, item_label(game, item.name, item.slot), reason, True, log))
            port.close_item()
            continue
        decision = decide(item, rules, allow_partial_discard, discard_unconfigured_sets, game=game)
        log(f"结算装备 {item_id}：{decision.action}，{decision.reason}")
        if decision.action in ("lock", "discard"):
            current = port.read_item()
            if (current is None or current.confidence < .95 or
                    current.model_dump(exclude={'confidence'}) != item.model_dump(exclude={'confidence'})):
                raise Attention("标记前装备信息发生变化，已停止")
            port.mark(decision.action)
            if not port.verify(item.fingerprint, decision.action):
                raise Attention("无法确认装备标记已经生效，已停止后续挑战")
        record = {"item": item_id, **decision.model_dump()}
        if decision.action == 'review' and skip_unreadable:
            record = {**record, **_leave(port, item_id, equipment_label(item, game), decision.reason,
                                         decision.reason == UNREADABLE_REASON, log)}
        port.close_item()
        decisions.append(record)
    if not port.enumeration_complete():
        raise Attention("尚未确认本次全部掉落都已处理，不继续挑战")
    reviews = [d for d in decisions if d['action'] == 'review']
    if reviews and not skip_unreadable:
        raise Attention(f"本批 {len(reviews)} 件装备仍待核对，已保持原样；未继续挑战，未将本批报告为全部筛选成功")
    return decisions


def _leave(port, item_id, name, reason, unreadable, log):
    position = int(item_id) + 1
    session = getattr(port, 's', None)
    if session is not None and hasattr(session, 'evidence'):
        count = getattr(session, 'equipment_left_count', 0) + 1
        session.equipment_left_count = count
        session.evidence(f'equipment-left-{count}')
    _warn(log, f"结算装备 {item_id}：review，{reason}；保持原样，继续")
    return {"item": item_id, "action": "review", "reason": reason,
            "left": {"position": position, "name": name, "reason": reason, "unreadable": unreadable}}


def left_items(decisions):
    return [d['left'] for d in decisions if d.get('left')]


def left_summary(left):
    """'1 件装备未识别，保持原样：第 11 件 异端的注射手套（手部）'; the first five, then 等."""
    unreadable = all(entry.get('unreadable') for entry in left)
    shown = '、'.join(f"第 {entry['position']} 件" + (f" {entry['name']}" if entry.get('name') else '')
                      for entry in left[:5])
    if len(left) > 5:
        shown += ' 等'
    return f"{len(left)} 件装备{'未识别' if unreadable else '待核对'}，保持原样：{shown}"
