"""Stage choices and conservative identification; no game inputs or config writes."""
import json
import re
from functools import lru_cache

from .session import ASSETS, Attention
from .catalog_icons import stage_icons


@lru_cache(maxsize=1)
def stage_catalog():
    return stage_icons('starrail',json.loads((ASSETS/'catalog/starrail-stages.json').read_text(encoding='utf-8')))


def stage_target(value):
    if value.startswith('sr:'):
        stage = next((s for s in stage_catalog()['stages'] if s['value'] == value), None)
        if stage is None:
            raise Attention('所选副本不在当前目录中，请重新选择；未开始挑战')
        return stage
    # Preserve old configurations and an explicitly selected screen-read name.
    if not value.strip():
        raise Attention('请先选择刷本目标')
    return {'value':value, 'name':value, 'category':'', 'region':'', 'drops':''}


def validate_navigation_stages(values, game=None):
    if not isinstance(values, list) or not 1 <= len(values) <= 100 or any(not isinstance(v, str) for v in values):
        raise ValueError('副本定位列表无效')
    if len(set(values)) != len(values):
        raise ValueError('副本定位列表不能重复')
    zzz = all(v.startswith('zzz:') for v in values)
    if game is not None and (game == 'zzz') != zzz:
        raise ValueError('副本定位列表与所选游戏不一致')
    if zzz:
        from .zzz_power import navigation_preflight
        for value in values:
            try:
                navigation_preflight(value)
            except Attention as exc:
                raise ValueError('批量入口验证仅限目录内常规副本：' + str(exc)) from exc
        return
    categories = {'侵蚀隧洞', '拟造花萼（金）', '拟造花萼（赤）', '凝滞虚影', '饰品提取'}
    allowed = {s['value'] for s in stage_catalog()['stages'] if s['category'] in categories}
    if not set(values) <= allowed:
        raise ValueError('批量入口验证仅限目录内常规副本，不会开放挑战权限')


def compact(text):
    return re.sub(r'\s+', '', text)


def _distance(a, b):
    previous = list(range(len(b)+1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j]+1, current[j-1]+1, previous[j-1]+(ca != cb)))
        previous = current
    return previous[-1]


def _near(text, name):
    """Smallest edit distance between name and any similar-length part of text."""
    sizes = range(max(1, len(name)-1), len(name)+2)
    return min((_distance(text[i:i+n], name) for n in sizes for i in range(max(1, len(text)-n+1))),
               default=len(name))


def stage_name_seen(text, name):
    """Exact name, or one OCR character off when no other catalog name is that close.

    Real misreads (塞壬→塞王, 燔灼→灼, 烬日→炽日) keep the category suffix; names
    one character apart in the catalog (冰棱/冰酿, 回忆/记忆) stay ambiguous.
    """
    text, name = compact(text), compact(name)
    if name in text:
        return True
    if len(name) < 4 or name[-2:] not in text or _near(text, name) > 1:
        return False
    others = {compact(s['name']) for s in stage_catalog()['stages']} - {name}
    return all(_near(text, other) > 1 for other in others)


def visible_stage(words, stage, tolerant=False):
    texts = [compact(w.text) for w in words if w.score >= .9]
    loose = [compact(w.text) for w in words if w.score >= .8] if tolerant else []
    if not (any(compact(stage['name']) in text for text in texts) or
            any(stage_name_seen(text, stage['name']) for text in loose)):
        return False
    # Duplicate mission names in the catalog must be distinguished by region.
    duplicates = [s for s in stage_catalog()['stages'] if s['name'] == stage['name']]
    return (len(duplicates) <= 1 or stage_bound(stage) or
            (bool(stage['region']) and any(compact(stage['region']) in t for t in texts)))


# Same-name calyxes show no region on their detail page. A navigation that
# clicked the unique entry of the row carrying the saved name and region binds
# that identity for the rest of the run; any new navigation or run clears it.
_bound = {}


def bind_stage(stage):
    import time
    _bound.clear()
    _bound[stage['value']] = time.monotonic()


def clear_stage_binding():
    _bound.clear()


def stage_bound(stage):
    import time
    started = _bound.get(stage['value'])
    return started is not None and time.monotonic() - started < 6 * 3600


def region_seen(text, stage):
    """Region label match; one OCR character off only if no same-name sibling is as close."""
    text, region = compact(text), compact(stage['region'])
    if not region:
        return False
    if region in text:
        return True
    if len(region) < 3 or _near(text, region) > 1:
        return False
    siblings = {compact(s['region']) for s in stage_catalog()['stages']
                if s['name'] == stage['name'] and s['value'] != stage['value']}
    return all(_near(text, other) > 1 for other in siblings if other)


def row_region_owner(words, stage, titles):
    """Region labels owned by the title directly above them in the same list row."""
    centre = lambda w: w.box[1] + w.box[3] / 2
    owned = []
    for word in words:
        if word.score < .8 or not region_seen(word.text, stage):
            continue
        above = [t for t in titles if 20 <= centre(word) - centre(t) <= 70]
        if len(above) == 1:
            owned.append((word, above[0]))
    return owned


def confirmed_challenge(ui, stage):
    if not ui.text('挑战|开始挑战', (1300,900,1920,1080)):
        return False
    if visible_stage(ui.words, stage):
        return True
    if hasattr(ui.s, 'ocr_region'):
        refined = ui.s.ocr_region((1200,110,1880,165))
        ui.words.extend(refined)
        if visible_stage(ui.words, stage):
            return True
        # A clear fresh title read decides; one-character tolerance applies to it.
        clear = [w for w in refined if w.score >= .9 and compact(w.text)]
        if clear:
            return visible_stage(clear, stage, tolerant=True)
    return visible_stage(ui.words, stage, tolerant=True)


def identify_stage(words):
    reliable = [w for w in words if w.score >= .9]
    # A list of destinations is not a challenge screen. Reading never navigates.
    if any(compact(w.text) in ('生存索引', '传送', '前往') for w in reliable):
        raise Attention('当前是关卡列表，请打开目标副本的挑战详情页再读取；未修改刷本目标')
    def challenge(word):
        x,y,w,h = word.box
        return compact(word.text) in ('挑战', '开始挑战') and x+w/2 >= 900 and y+h/2 >= 600
    if not any(challenge(w) for w in reliable):
        raise Attention('尚未识别到副本挑战页，请打开挑战详情后再读取；未发送游戏输入')
    matches = [s for s in stage_catalog()['stages'] if visible_stage(reliable, s)]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise Attention('画面同时匹配多个副本，请在列表中选择，未自动猜选')
    # New caverns/shadows/calyxes can be named from their clear title without
    # guessing rewards. Plain values retain the existing name-match semantics.
    pattern = r'(?:侵蚀隧洞|凝滞虚影|拟造花萼[（(][金赤][）)])?[·•・:：\-]?(?P<name>[\u4e00-\u9fff]{1,10}(?:之径|之形|之蕾))'
    names = {m['name'] for w in reliable if (m := re.fullmatch(pattern, compact(w.text)))}
    if len(names) == 1:
        name = names.pop()
        # A known but region-ambiguous title must not use the new-title fallback.
        if any(s['name'] == name for s in stage_catalog()['stages']):
            raise Attention('已读取副本名称，但无法区分同名副本的区域，请从列表选择')
        return {'value':name, 'name':name, 'category':'画面读取', 'region':'', 'drops':'目录未收录，未推断掉落内容'}
    raise Attention('没有可靠识别到唯一关卡名称，请从列表选择；未修改刷本目标')
