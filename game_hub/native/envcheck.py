"""Read-only environment check: will recognition be reliable on this machine's game window?

It never launches, focuses or sends input to the game: a read-only Session captures a few frames from the
saved window. Levels come from 2026-10-29 offline measurements on data/native-runs world frames:
- StarRail HUD icon (white silhouette) .885-.95+ against its .85 gate; at 70% brightness it falls to .78-.83.
- ZZZ 功能导览 template .921-.969 against .88.
- The brightest UI white is 255 on every settled world frame of both games; 85% brightness caps it at 216.
  Arrival fade-ins read lower, so the brightest of a few frames counts."""
import json
import time
from datetime import datetime
from pathlib import Path

from .session import CAPTURE_NAMES, Attention, Session, resolution_problem

ANCHORS = {'starrail': ('HUD 图标', .85, .90), 'zzz': ('功能导览图标', .88, .92)}
BRIGHT_OK = 235
FRAMES = 3


def item(key, label, status, value, advice=''):
    return {'key': key, 'label': label, 'status': status, 'value': value, 'advice': advice}


def anchor_score(session, game):
    if game == 'starrail':
        found = session.white_symbol('sr_normal_world_ui_icon_01', (1800, 0, 1910, 110), threshold=-1)
    else:
        found = session.template('zzz_normal_world_function_menu', (1776, 28, 1869, 117), threshold=.3)
    return max((w.score for w in found), default=0.0)


def brightest(image):
    import numpy as np
    return int(np.percentile(image.max(axis=2), 99.98))


def check(config, directory, *, session_factory=Session, hdr=None, sleep=time.sleep):
    from .display import hdr_state
    from .ui import UI
    hdr = hdr or hdr_state
    game = config.game
    directory = Path(directory)
    items = []
    try:
        session = session_factory(config, directory, lambda: False, readonly=True)
    except Attention as exc:
        message = str(exc)
        if '窗口' in message and '截取' not in message:
            items.append(item('window', '游戏窗口', 'fail', '没有找到', message + '。若游戏已经打开，确认平台和游戏都以管理员身份运行'))
        else:
            items.append(item('window', '游戏窗口', 'ok', '已找到'))
            items.append(item('capture', '截图', 'fail', '无法截取画面', message))
        return finish(directory, game, items)
    try:
        items.append(item('window', '游戏窗口', 'ok', f'{config.window_title or "已找到"}（进程 {session.pid}）'))
        method = CAPTURE_NAMES.get(session.capture_method, session.capture_method)
        if session.capture_method == 'FramePool':
            items.append(item('capture', '截图方式', 'ok', method))
        else:
            items.append(item('capture', '截图方式', 'info', method,
                              'Windows 图形捕获在这台电脑上不可用，已自动换用。识别照常进行；下面几项更能说明画面是否清楚'))
        frames = []
        for index in range(FRAMES):
            if index:
                sleep(.5)
            job = session.wait(session.controller.post_screencap())
            image = job.get() if job.succeeded else None
            if image is not None and image.size:
                frames.append(image)
        if not frames:
            items.append(item('frame', '截图内容', 'fail', '截图失败', '截图方式连上了但拿不到画面，可在「游戏与窗口」换一种截图方式再试'))
            return finish(directory, game, items)
        image = max(frames, key=brightest)
        if image.max() < 8:
            items.append(item('frame', '截图内容', 'fail', '全黑',
                              '截到的是黑屏：游戏可能最小化了，或这种截图方式不支持这个游戏。把游戏窗口还原后再试，或换一种截图方式'))
            return finish(directory, game, items)
        raw = session.controller.resolution
        problem = resolution_problem(raw, image)
        size = f'{raw[0]}×{raw[1]}' if raw and raw[0] else f'{image.shape[1]}×{image.shape[0]}'
        if problem:
            items.append(item('resolution', '游戏分辨率', 'fail', size, problem))
            return finish(directory, game, items, session)
        if raw and raw[0] and raw[0] < 1920:
            items.append(item('resolution', '游戏分辨率', 'warn', size + '（16:9）',
                              '可以运行，但低于 1920×1080 时小字和细线会变糊，偶尔会因为看不清而停下；建议改成 1920×1080 或更高'))
        else:
            items.append(item('resolution', '游戏分辨率', 'ok', size + '（16:9）'))
        try:
            words = session.read()
        except Attention as exc:  # e.g. the window was resized between frames
            items.append(item('frame', '截图内容', 'fail', '识别失败', str(exc)))
            return finish(directory, game, items, session)
        ui = UI(session, game, lambda _: None)
        ui.words = words
        name, gate, good = ANCHORS[game]
        score = anchor_score(session, game)
        if not ui.world() and score < gate:
            items.append(item('page', '当前画面', 'warn', '不是大世界',
                              '下面两项要在大世界测：关掉所有菜单和对话，让角色站在大世界里再检测一次'))
            items.append(item('anchor', '识别余量', 'info', '未检测'))
            items.append(item('brightness', '画面亮度', 'info', '未检测'))
        else:
            items.append(item('page', '当前画面', 'ok', '大世界'))
            value = f'{name} {score:.2f}（门槛 {gate:.2f}，本机正常 {good:.2f} 以上）'
            if score >= good:
                items.append(item('anchor', '识别余量', 'ok', value))
            elif score >= gate:
                items.append(item('anchor', '识别余量', 'warn', value,
                                  '刚过门槛，余量偏小：画面偏暗、偏糊或开了滤镜时容易认不出。检查下面的亮度和 HDR，'
                                  '并关掉显卡/游戏的锐化、滤镜和画面增强'))
            else:
                items.append(item('anchor', '识别余量', 'warn', value,
                                  '图标没认出来（靠文字认出了大世界）。常见原因：画面偏暗、HDR、显卡滤镜、分辨率偏低'))
            peak = brightest(image)
            if peak >= BRIGHT_OK:
                items.append(item('brightness', '画面亮度', 'ok', f'最亮的白色 {peak}/255'))
            else:
                items.append(item('brightness', '画面亮度', 'warn', f'最亮的白色只有 {peak}/255（正常接近 255）',
                                  '截到的画面整体偏暗：常见原因是开了 HDR、调低了游戏亮度/伽马，或显卡的颜色滤镜。'
                                  '把游戏亮度恢复默认、关掉滤镜后再检测'))
        state = hdr(session.hwnd)
        if state is None:
            items.append(item('hdr', 'Windows HDR', 'info', '无法读取'))
        elif state:
            items.append(item('hdr', 'Windows HDR', 'warn', '已开启',
                              'HDR 会让截图颜色变灰、变暗。如果上面的亮度或余量偏低，先在 Windows 设置 → 系统 → 屏幕 里关闭“使用 HDR”再试'))
        else:
            items.append(item('hdr', 'Windows HDR', 'ok', '未开启'))
        return finish(directory, game, items, session)
    finally:
        try:
            session.close()
        except Attention:
            pass


def finish(directory, game, items, session=None):
    worst = 'fail' if any(i['status'] == 'fail' for i in items) else 'warn' if any(i['status'] == 'warn' for i in items) else 'ok'
    summary = {'fail': '有问题会导致无法运行，请按提示处理后再检测',
               'warn': '可以运行，但有几项可能让识别偶尔停下，建议按提示调整',
               'ok': '环境正常，识别余量充足'}[worst]
    result = {'game': game, 'checked_at': datetime.now().isoformat(timespec='seconds'), 'status': worst,
              'summary': summary, 'items': items, 'message': '仅截屏与识别，未切换前台、未发送任何游戏输入'}
    directory.mkdir(parents=True, exist_ok=True)
    if session is not None and getattr(session, 'image', None) is not None:
        session.evidence('env-check')
    # env-check.png/.json are the screenshot and its words; the verdict sits beside them.
    (directory/'env-check-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return result
