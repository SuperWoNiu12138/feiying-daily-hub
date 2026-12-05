"""Screen-confirmed ZZZ navigation. Unknown controls stop before challenge."""
import re

from .session import Attention, Word
from .zzz_power import stage_target
from .navigation import Navigation, row_destination


def yellow_boxes(image):
    import cv2
    if image is None or image.shape[:2] != (1080,1920):
        raise Attention('材料配置页分辨率无法确认，未选择预设')
    mask = cv2.inRange(cv2.cvtColor(image,cv2.COLOR_BGR2HSV), (20,130,140), (40,255,255))
    contours, _ = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
    return [cv2.boundingRect(c) for c in contours]


def selected_preset(image, words, *, allow_none=False):
    from .zzz_power import stage_catalog, MATERIAL_CATEGORIES
    known={stage['name'] for stage in stage_catalog()['stages'] if stage['category'] in MATERIAL_CATEGORIES}
    borders = [(x,y,w,h) for x,y,w,h in yellow_boxes(image)
               if 680<=y<=740 and 280<=w<=370 and 140<=h<=210]
    if not borders and allow_none:
        return None  # The selected preset is scrolled out of view.
    if len(borders) != 1:
        raise Attention('材料预设选中边框不唯一，未修改配置')
    x,y,w,h = borders[0]
    names = [word.text for word in words if word.score>=.95 and
             x<word.box[0]<x+w and y<word.box[1]<y+80 and word.text.strip() in known]
    if len(names) != 1:
        raise Attention('材料预设选中名称无法确认，未修改配置')
    return names[0]


def material_battery(words):
    values = []
    for word in words:
        x,y,w,h = word.box
        match = re.fullmatch(r'(\d{1,4})/(\d{1,3})',word.text.replace(' ',''))
        if match and word.score>=.95 and 1400<=x and x+w<=1620 and 970<=y and y+h<=1060:
            values.append(tuple(map(int,match.groups())))
    if len(values) != 1:
        raise Attention('材料配置页电量读回不唯一，未继续')
    return values[0]


class ZZZ:
    def __init__(self, ui):
        self.u, self.s = ui, ui.s

    def navigate_power(self, value, origin=None, *, adjust_preset=True, open_team=True):
        from .zzz_power import navigation_preflight
        navigation_preflight(value)
        target = stage_target(value)
        if target['category']=='驱动盘':
            if origin is not None:
                raise Attention('驱动盘导航不接受材料页起点')
            from .zzz_disc import DiscPort
            from .config import NativeConfig
            port=DiscPort(self.u,NativeConfig(game='zzz',stage=value))
            message=port.navigate(open_team=open_team)
            return message if not open_team else '已定位保存驱动盘并核对队伍，未点击出战或消耗电量'
        route = target['navigation']
        navigation = Navigation(self.u, 'zzz', target)
        if origin is not None:
            if origin not in ('world','material-list'):
                raise Attention('未知导航验证起点，未发送输入')
            with navigation.step('prepare', '准备导航起点：'+origin):
                self._return_world()
                if origin == 'material-list':
                    self._open_guide()
                    self._open_material_list(route)
        with navigation.step('locate', '核对当前页面与未关闭的编辑窗口'):
            self.u.read()
            self._check_existing_dialogs()
            at_material = bool(self.u.targets('随机敌人', (300,970,650,1060)) and
                               self.u.targets(r'\d{1,4}/\d{1,3}', (1400,970,1620,1060)))
        if at_material:
            with navigation.step('destination', '接续当前材料配置并核对目标与电量') as step:
                step['branch'] = 'existing-material-page'
                return self.configure_material(target, adjust_preset=adjust_preset)
        with navigation.step('guide', '打开绝区零快捷手册'):
            self._open_guide()
        with navigation.step('category', '选择'+route['tab']+'／'+route['section']) as step:
            if self._open_material_list(route):
                step['branch'] = 'existing-material-list'
        with navigation.step('entry', '定位目标所在材料卡片并确认传送入口'):
            self._select_material_entry(route)
        with navigation.step('teleport', '确认本次入口触发的传送'):
            self.s.evidence('zzz-skill-teleport')
            self.u.click('确认', (1000,580,1280,680))
            self.s.sleep(2)
            self.u.wait(lambda: self.u.targets('随机敌人', (300,970,650,1060)) and
                        self.u.targets(r'\d{1,4}/\d{1,3}', (1400,970,1620,1060)), '技能材料配置页')
        with navigation.step('destination', '核对所选预设、60 电量与单轮敌袭'):
            return self.configure_material(target, adjust_preset=adjust_preset)

    def leave_unsaved_editor(self):
        """Batch verification only: leave a card editor without saving; unknown prompts stop."""
        self.u.read()
        if not (self.u.targets('保存方案', (1550,970,1900,1060)) and
                self.u.targets('随机怪物卡', (500,100,800,190))):
            return False
        self.s.evidence('zzz-editor-leave-before')
        self.s.key(0x1B)

        def settled():
            if (self.u.targets('随机敌人', (300,970,650,1060)) and
                    self.u.targets(r'\d{1,4}/\d{1,3}', (1400,970,1620,1060))):
                return 'material'
            discard = self.u.targets('不保存|放弃|放弃修改|不保存并退出', (500,500,1500,900))
            return discard[0] if len(discard) == 1 else None
        result = self.u.wait(settled, '离开怪物卡编辑页（不保存）', timeout=15)
        if result != 'material':
            self.s.evidence('zzz-editor-discard-prompt')
            self.s.click(result)
            self.u.wait(lambda: settled() == 'material', '放弃编辑后返回材料配置页', timeout=15)
        self.s.evidence('zzz-editor-left-unsaved')
        return True

    def _check_existing_dialogs(self):
        if (self.u.targets('模板重命名', (600,300,1300,430)) or
                (self.u.targets('保存方案', (1550,970,1900,1060)) and
                 self.u.targets('随机怪物卡', (500,100,800,190)))):
            raise Attention('当前有未关闭的预设编辑页，请先自行保存或取消；未覆盖原有修改')
        if self.u.targets('是否立即传送[?？]', (700,450,1200,580)):
            raise Attention('当前已有传送确认，来源无法绑定本次导航，请先自行取消；未确认或挑战')

    def _return_world(self):
        self.u.read()
        self._check_existing_dialogs()
        if self.u.world():
            return
        material = (self.u.targets('随机敌人', (300,970,650,1060)) and
                    self.u.targets(r'\d{1,4}/\d{1,3}', (1400,970,1620,1060)))
        street = self.u.targets('街区', (180,0,450,120))
        if material and len(street)==1:
            selected_preset(self.s.image,self.u.words,allow_none=True)
            self.s.click(street[0])
        elif len(self.u.targets('日常|训练|作战', (600,120,1800,230)))>=2:
            self.s.key(0x1B)
        else:
            raise Attention('无法确认可安全返回街区的菜单，未准备起点')
        self.u.wait(lambda:self.u.world(), '返回街区且画面就绪', timeout=45)

    # The 快捷手册 icon template was cut on a dark street; in front of a bright one it scores lower (2026-11-20 run
    # 015f25f0: .796 against the .8 gate, with "F2" read under it at .998). In a replay of 2064 ZZZ frames the
    # other 139 world frames all matched at .8 or more. A weaker match is used only in the confirmed world and
    # only with its "F2" key cap read under it, and then only the F2 key is pressed, never a click.
    GUIDE_DIM_THRESHOLD = .6

    def _dim_guide_entry(self):
        area = self.u.area('normal_world_basic', '快捷手册')
        found = self.s.template(area['template'], area['rect'], threshold=self.GUIDE_DIM_THRESHOLD)
        return found[0] if len(found) == 1 else None

    def _open_guide(self):
        tabs = self.u.targets('日常|训练|作战', (600,120,1800,230))
        if len(tabs) < 2:
            for attempt in range(2):
                # Street icons appear before the return animation accepts clicks.
                self.s.sleep(1)
                self.u.read()
                if len(self.u.targets('日常|训练|作战', (600,120,1800,230))) >= 2:
                    return
                entry = self.u.locate('normal_world_basic', '快捷手册')
                dim = False
                if not entry and self.u.world():
                    entry = self._dim_guide_entry()
                    dim = entry is not None
                if not entry or not self.u.world():
                    raise Attention('尚未确认城市场景与快捷手册入口；未发送输入')
                cx = entry.box[0] + entry.box[2] // 2
                # The template already identifies the unique F2 icon; the key cap only
                # needs a clearly readable "F2" (it sits on a changing street background).
                shortcut = self.s.ocr_region((cx-28,108,cx+28,150),threshold=.85) if hasattr(self.s,'ocr_region') else []
                if len(shortcut)==1 and shortcut[0].text.strip().upper()=='F2' and shortcut[0].score>=.85:
                    self.s.evidence('zzz-guide-f2-confirmed')
                    self.s.key(0x71)
                elif dim:
                    raise Attention('尚未确认城市场景与快捷手册入口；未发送输入')
                else:
                    self.s.click(entry)
                try:
                    self.u.wait(lambda: len(self.u.targets('日常|训练|作战', (600,120,1800,230))) >= 2,
                                '绝区零快捷手册', timeout=4)
                    return
                except Attention as exc:
                    if (attempt or str(exc)!='等待画面超时：绝区零快捷手册' or not self.u.world()):
                        raise

    def _open_material_list(self, route):
        # Resume only with independent guide, section-content and target-card anchors.
        if (len(self.u.targets('日常|训练|作战', (600,120,1800,230))) >= 2 and
                self.u.targets('养成材料', (450,220,1300,320)) and
                len(self.u.targets(route['card'], (490,370,1250,900))) == 1):
            return True
        training = self.u.targets(re.escape(route['tab']), (600,120,1800,230))
        if len(training) != 1:
            raise Attention('快捷手册训练页签不唯一，未继续导航')
        self.s.click(training[0])
        self.u.wait(lambda: self.u.targets(re.escape(route['section']), (180,250,450,900)), '训练分类加载')
        simulation = self.u.targets(re.escape(route['section']), (180,250,450,900))
        if len(simulation) != 1:
            raise Attention('训练分类中未找到唯一实战模拟室，未继续导航')
        self.s.click(simulation[0])
        self.u.wait(lambda: self.u.targets('养成材料', (450,220,1300,320)),
                    '实战模拟室材料列表')

    def _select_material_entry(self, route):
        for _ in range(6):
            self.u.read()
            row = row_destination(self.u, route['card'], (490,370,1250,900), '前往', (1300,1650))
            if row:
                self.s.evidence('zzz-skill-guide-row')
                self.s.click(row[1])
                self.u.wait(lambda: self.u.targets('是否立即传送[?？]', (700,450,1200,580)),
                            '技能材料传送确认')
                return
            self.s.swipe((1100,830),(1100,500))
        self.s.evidence('zzz-training-navigation')
        raise Attention('未可靠定位技能材料卡片，已停止导航；未挑战、未消耗电量')

    def configure_material(self, target, *, adjust_preset=True):
        names = self.u.targets(re.escape(target['name']), (100,700,1850,880))
        if not names:
            for start,end in (((1650,800),(450,800)),((450,800),(1650,800))):
                for _ in range(8):
                    if not self.u.targets('随机敌人',(300,970,650,1060)):
                        raise Attention('材料预设列表锚点丢失，未继续滚动或挑战')
                    self.s.swipe(start,end,500)
                    self.u.read()
                    names=self.u.targets(re.escape(target['name']),(100,700,1850,880))
                    if names:
                        break
                if names:
                    break
        if len(names) != 1:
            raise Attention('技能材料预设没有唯一匹配所选目标，未继续')
        if selected_preset(self.s.image,self.u.words,allow_none=True) != target['name']:
            x,y,w,h = names[0].box
            # The title/pencil opens rename for an already-selected preset.
            self.s.click(Word(target['name'], (x,y+55,w,h)))
            self.u.read()
        if selected_preset(self.s.image,self.u.words) != target['name']:
            raise Attention('选择后未确认保存目标预设高亮，未继续')
        self.s.evidence('zzz-skill-destination')
        if not self.u.targets(r'共计[「]?\d[」]?轮敌袭', (750,120,1200,210)):
            raise Attention('没有确认材料怪物卡配置画面，未修改挑战消耗')
        if (material_battery(self.u.words)[1] == target['power'] and
                len(self.u.targets('共计[「]?1[」]?轮敌袭', (750,120,1200,210))) == 1):
            self.s.evidence('zzz-material-sixty-confirmed')
            return f'已确认{target["name"]}为 60 电量、1 轮敌袭；保留现有配置，未点击下一步或挑战'
        if not adjust_preset:
            # Entry verification only: never open the card editor or save a preset.
            self.s.evidence('zzz-material-preset-not-sixty')
            return (f'已定位并选中{target["name"]}预设，当前单场 {material_battery(self.u.words)[1]} 电量；'
                    '未修改预设（刷本时需调整为 60）')
        self.s.click(Word('第一张怪物卡', (130,220,300,430)))
        self.u.wait(lambda: self.u.targets('保存方案', (1550,970,1900,1060)) and
                    self.u.targets('随机怪物卡', (500,100,800,190)), '材料怪物卡编辑页')
        self.s.evidence('zzz-material-card-editor')
        for _ in range(5):
            available,cost = material_battery(self.u.words)
            cards = sorted((box for box in yellow_boxes(self.s.image)
                            if 240<=box[0]<=280 and 120<=box[1]<=900 and
                            160<=box[2]<=200 and 110<=box[3]<=135), key=lambda b:b[1])
            if cost not in (20,40,60,80,100) or len(cards)*20 != cost:
                raise Attention('怪物卡张数与电量消耗不符，未继续修改')
            if cost == target['power']:
                break
            expected = cost-20 if cost>target['power'] else cost+20
            if cost>target['power']:
                self.s.click(Word('移除末张怪物卡', cards[-1]))
            else:
                self.u.click('随机怪物卡', (500,100,800,190))
            self.u.read()
            updated = material_battery(self.u.words)
            if updated != (available,expected):
                raise Attention('怪物卡调整后电量变化不符，未保存或挑战')
        else:
            raise Attention('材料怪物卡调整超过上限，未保存或挑战')
        self.s.evidence('zzz-material-sixty-before-save')
        self.u.click('保存方案', (1550,970,1900,1060))
        self.u.wait(lambda: self.u.targets('随机敌人', (300,970,650,1060)), '保存后的材料配置页')
        if (selected_preset(self.s.image,self.u.words) != target['name'] or
                material_battery(self.u.words)[1] != target['power'] or
                len(self.u.targets('共计[「]?1[」]?轮敌袭', (750,120,1200,210))) != 1):
            raise Attention('保存后目标、60 电量或单轮敌袭未确认，未点击下一步或挑战')
        self.s.evidence('zzz-material-sixty-confirmed')
        return f'已导航至{target["name"]}，确认 60 电量、1 轮敌袭；未点击下一步、挑战或自动战斗，未消耗电量'
