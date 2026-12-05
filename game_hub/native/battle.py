"""Scoped StarRail auto-battle control; never launches or repeats a challenge."""
from __future__ import annotations

import json

from .session import ASSETS, Attention, Word, read_image
from .ui import UI


def auto_state(image):
    """Return a positively recognized on/off state, or None for unknown HUDs."""
    import cv2
    import numpy as np
    path=ASSETS/'starrail-battle.json'
    if image is None or image.shape[:2]!=(1080,1920) or not path.is_file():
        return None
    spec=json.loads(path.read_text(encoding='utf8'))
    x1,y1,x2,y2=spec['marker_rect']
    marker=read_image(ASSETS/'image'/spec['marker'])
    if marker is None:
        return None
    def white(a):
        return ((a.min(axis=2)>170)&(a.max(axis=2).astype(int)-a.min(axis=2)<40)).astype(np.uint8)*255
    current_marker=image[y1:y2,x1:x2]
    if current_marker.shape!=marker.shape or np.std(white(marker))<1:
        return None
    # Battle HUD frames score .90-1.0 (rescaled 1366x768: .899); every other historical frame <= .1.
    if float(cv2.matchTemplate(white(current_marker),white(marker),cv2.TM_CCOEFF_NORMED)[0,0])<.80:
        return None
    x1,y1,x2,y2=spec['auto_rect']
    crop=image[y1:y2,x1:x2]
    off=read_image(ASSETS/'image'/spec['off'])
    if off is None or crop.shape!=off.shape:
        return None
    on_path=ASSETS/'image'/spec['on']
    if not on_path.is_file():
        # Allows exactly one explicitly scoped calibration click on a known
        # inactive button. Success still requires a recognized active state.
        distance=float(np.sqrt(np.mean((crop.astype(float)-off.astype(float))**2))/255)
        return False if distance<.06 else None
    on=read_image(on_path)
    if on is None or on.shape!=crop.shape:
        return None
    # On: the icon is gold (with a frame); off: a half-transparent white icon over whatever is behind it. Comparing
    # grey levels with both references failed on a bright sky (2026-11-26 run d44b81e6: off read 41 vs 58, unsure),
    # so read only where the reference's gold icon is, and require the area around it to hold no gold: a yellow
    # background (StarRail's ginkgo trees) then gives no answer instead of a false "on".
    glyph=gold(on)
    near=cv2.dilate(glyph.astype(np.uint8),np.ones((11,11),np.uint8))>0
    if int(glyph.sum())<100:
        return None
    found=gold(crop)
    inside,outside=float(found[glyph].mean()),float(found[~near].mean())
    # 2026-11-26 replay of every historical battle HUD frame (20), also rescaled to 1600x900 and 1366x768:
    # on 0.64-1.00 inside / <=0.10 outside, off 0.00 / 0.00.
    if outside>.2:
        return None
    if inside>=.4:
        return True
    if inside>.05 or outside>.05:
        return None
    # Off only for a visible white icon. A gold icon still fading in is not gold yet but lifts blue far less than
    # red over its background (whiteness 0.53-0.64 at any opacity, half-way blends too); the inactive white icon
    # lifts them alike (0.90-1.17; replay 0.90-0.97, its reference on a red background 1.00).
    lit,whiteness=white_icon(crop,glyph,near)
    return False if lit>=.35 and .8<=whiteness<=1.4 else None


def white_icon(crop,glyph,near):
    """Share of icon pixels standing out from the background, and how evenly they lift blue and red over it."""
    import cv2
    import numpy as np
    gray=cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY).astype(int)
    lit=(gray>float(np.median(gray[~near]))+25)&glyph
    b,r=crop[:,:,0].astype(float),crop[:,:,2].astype(float)
    bg_b,bg_r=float(np.median(b[~near])),float(np.median(r[~near]))
    lift_b,lift_r=(b-bg_b)/max(1.,255-bg_b),(r-bg_r)/max(1.,255-bg_r)
    chosen=lit&(lift_r>.1)
    if not chosen.any():
        return 0.,0.
    return float(lit.sum()/glyph.sum()),float(np.median(lift_b[chosen]/lift_r[chosen]))


def gold(a):
    """The active auto-battle icon's gold, never the neutral white of the inactive one."""
    b,g,r=[a[:,:,i].astype(int) for i in range(3)]
    return (r>170)&(g>130)&(r-b>70)&(g-b>50)


class AutoBattle:
    def __init__(self,session,log=lambda _:None):
        self.s,self.log=session,log
        self.u=UI(session,'starrail',log)

    def state(self):
        return auto_state(self.s.image)

    def stable_state(self, attempts=20):
        previous=None
        consecutive=0
        for _ in range(attempts):
            self.u.read()
            state=self.state()
            if state is None:
                previous=None
                consecutive=0
            elif state==previous:
                consecutive+=1
                if consecutive>=2:
                    return state
            else:
                previous=state
                consecutive=1
            self.s.sleep(.5)
        return None

    def ensure(self):
        state=self.stable_state()
        if state is True:
            self.s.evidence('auto-battle-already-on')
            return '已确认自动战斗开启，未重复切换'
        if state is not False:
            raise Attention('当前自动战斗图标或战斗 HUD 未可靠识别，未点击')
        spec=json.loads((ASSETS/'starrail-battle.json').read_text(encoding='utf8'))
        x1,y1,x2,y2=spec['auto_rect']
        self.s.evidence('auto-battle-before')
        self.s.click(Word('开启游戏内自动战斗',(x1,y1,x2-x1,y2-y1)))
        self.s.evidence('auto-battle-after-click')
        # Never toggle again while the HUD is transitioning or unknown.
        if self.stable_state(attempts=30) is True:
            self.s.evidence('auto-battle-enabled')
            self.log('已检测到自动战斗关闭，点击右上角图标并复核为开启')
            return '已开启并复核游戏内自动战斗'
        raise Attention('已点击一次自动战斗，但尚未取得稳定开启证据；未重复切换或继续挑战')
