"""以太电池 crafting and 自动战斗 sweeps from a ZZZ stage entry page (user, 2026-11-05).

Shared by the drive-disc and simulation-room ports. A port supplies `entry()` (its entry page is shown),
`battery_navigate()` (reach that page without opening the team), `sweep_rewards(index, sweep)` (handle the
获得 window), `proof`/`save()`, and the entry-page rects below. The popups after the entry page are the game's
own shared 以太电池 dialogs."""
import json
import re

from .session import Attention, Word

TITLE=r'以太电池[×xX]\d{1,4}'
TITLE_RECT=(1400,190,1700,250)
DIALOG_RECT=(780,420,1100,470)
# A confirmed craft not yet seen in the count (stopped run); a retry checks it before crafting again.
CRAFT_MARKER='zzz-craft-confirmed.json'


def battery_number(text):
    """The N of '以太电池×N'."""
    return int(re.sub(r'\D','',re.sub(r'\s+','',text).split('池')[-1]))


def label_number(text):
    """The N of a label like '合成数量×N'."""
    return int(re.sub(r'\D','',text))


def sweep_dialog_open(ui):
    """The 自动战斗 dialog for back_world: its title and both buttons, each sure. Unlike
    BatterySweep.sweep_dialog it does not need the 以太电池 count."""
    return all(len(found)==1 and ui.sure(found[0]) for found in
               (ui.targets(text,rect) for text,rect in (('选择使用次数',(600,290,860,360)),
                                                         ('前往合成',(700,720,940,790)),
                                                         ('自动战斗',(990,720,1220,790)))))


def sweep_result_window(ui):
    """The 获得 window after a battery sweep: title and a '第N次使用获得：' section."""
    return (len(ui.targets('获得',(380,190,480,250)))==1 and
            len(ui.targets(r'第\d{1,2}次使用获得[：:]',(395,320,600,370)))>=1)


class BatterySweep:
    ENTRY_LABEL='入口页'
    # Entry-page 自动战斗 button, the 以太电池 count left of it, and the digits alone for a tight re-read.
    SWEEP_BUTTON_RECT=(1100,990,1380,1065)
    BATTERY_COUNT_RECT=(990,995,1100,1060)
    BATTERY_TIGHT_RECT=(1030,1008,1095,1050)

    def sweep_rewards(self,index,sweep):
        """The open 获得 window of sweep `index`; nothing to handle by default."""

    def sweep_dialog(self):
        """The entry page's 自动战斗 dialog: 以太电池 count, the selected count and both buttons."""
        return (len(self.u.targets('选择使用次数',(600,290,860,360)))==1 and
                len(self.u.targets(TITLE,DIALOG_RECT))==1 and
                len(self.u.targets('前往合成',(700,720,940,790)))==1 and
                len(self.u.targets('自动战斗',(990,720,1220,790)))==1)

    def open_sweep_dialog(self,navigate=True):
        if navigate:
            self.battery_navigate()
        self.u.read()
        if not self.entry():
            raise Attention(f'未确认{self.ENTRY_LABEL}，未打开自动战斗')
        self.s.evidence('zzz-sweep-entry')
        buttons=[w for w in self.u.targets('自动战斗',self.SWEEP_BUTTON_RECT) if w.score>=.95]
        if len(buttons)!=1:
            raise Attention('入口页自动战斗按钮无法唯一确认，未点击')
        self.s.click(buttons[0])
        self.u.wait(self.sweep_dialog,'自动战斗次数弹窗')
        self.s.evidence('zzz-sweep-dialog')

    def close_to_entry(self,name):
        """Esc back to the entry page, at most three times, capturing each step."""
        for index in range(3):
            self.s.key(0x1B)
            self.s.sleep(1.2)
            self.u.read()
            self.s.evidence(f'{name}-esc-{index+1}')
            if self.entry():
                return
        raise Attention(f'按 Esc 三次后未回到{self.ENTRY_LABEL}，已截图，未再点击')

    def sweep_probe(self):
        """Calibration only: open the 自动战斗 dialog, capture it, close it. Nothing in it is clicked."""
        self.open_sweep_dialog()
        self.close_to_entry('zzz-sweep-after-close')
        return '已打开自动战斗弹窗截图后关闭；未确认扫荡、未合成、未消耗电量'

    def craft_probe(self):
        """Calibration only: from the dialog open 前往合成, capture the crafting page, Esc back. Nothing is crafted."""
        self.open_sweep_dialog()
        self.u.click('前往合成',(700,720,940,790))
        self.s.sleep(2)
        self.u.read()
        self.s.evidence('zzz-craft-page')
        self.close_to_entry('zzz-craft-back')
        return '已打开以太电池合成页截图后返回；未合成、未消耗电量'

    def entry_batteries(self):
        """以太电池 count beside the entry page's 自动战斗 button."""
        self.u.read()
        if not self.entry():
            raise Attention(f'未确认{self.ENTRY_LABEL}，未读取以太电池数量')
        words=[w for w in self.u.reread_targets(r'\d{1,4}',self.BATTERY_COUNT_RECT,self.BATTERY_TIGHT_RECT)
               if w.score>=.95]
        if len(words)!=1:
            raise Attention('入口页以太电池数量无法确认')
        return int(words[0].text.strip())

    def sweep_filtered(self,index):
        """One battery sweep from the entry page (user, 2026-11-05): the dialog's count must read 1; the port
        handles the 获得 window; back on the entry page exactly one battery is gone."""
        before=self.entry_batteries()
        if before<1:
            raise Attention('没有以太电池，未扫荡')
        self.open_sweep_dialog(navigate=False)
        for attempt in range(3):
            if (self.unique_value(r'消耗数量[×xX]\d{1,3}',(860,585,1060,640),label_number)==1 and
                    self.battery_word_count(DIALOG_RECT)==before):
                break
            # Fresh frames of the same dialog before stopping; nothing has been clicked in it.
            if attempt==2:
                raise Attention('自动战斗次数不是1或以太电池数量不一致，未点击')
            self.s.sleep(.5)
            self.u.read()
            if not self.sweep_dialog():
                raise Attention('自动战斗次数不是1或以太电池数量不一致，未点击')
        sweep={'index':index,'batteries_before':before,'state':'starting'}
        self.proof.setdefault('sweeps',[]).append(sweep)
        self.save()
        self.u.click('自动战斗',(990,720,1220,790))
        self.u.wait(self.sweep_result,'自动战斗获得窗口',timeout=20)
        self.s.evidence(f'zzz-sweep-result-{index:02d}')
        sweep['state']='result'
        self.save()
        self.sweep_rewards(index,sweep)
        self.close_to_entry(f'zzz-sweep-close-{index:02d}')
        after=self.entry_batteries()
        if after!=before-1:
            raise Attention('自动战斗后以太电池数量不是减少1，停止')
        sweep.update(batteries_after=after,state='returned')
        self.save()

    def sweep_once(self):
        """Calibration: one battery sweep from the saved target's entry page."""
        self.leave_craft_page()
        self.battery_navigate()
        self.sweep_filtered(1)
        return '已用1个以太电池自动战斗并返回入口'+self.SWEEP_ONCE_NOTE

    SWEEP_ONCE_NOTE=''

    def sweep_result(self):
        return sweep_result_window(self.u)

    def craft_page(self):
        return (len(self.u.targets('道具处理',(170,20,320,80)))==1 and
                len(self.u.targets(TITLE,TITLE_RECT))==1 and
                len(self.u.targets('合成',(1600,990,1800,1065)))==1)

    def craft_numbers(self):
        """(以太电池 count, power, craftable maximum) on the crafting page; each must read uniquely and be
        confirmed (UI.confirmed)."""
        def one(pattern,rect,what):
            found=self.unique_value(pattern,rect,lambda text:re.sub(r'\s+','',text))
            if found is None:
                raise Attention(what+'无法唯一确认，未合成')
            return found
        before=self.craft_title_count()
        if before is None:
            raise Attention('以太电池数量无法唯一确认，未合成')
        power=one(r'\d{1,4}/60',(1560,800,1700,840),'合成页电量')
        # The slider's right end is the game's own maximum (power, 储值电卡 and 丁尼 together); the small
        # '47/1' material label is often missed by OCR (live 2026-11-05).
        most=one(r'\d{1,3}',(1700,440,1770,490),'可合成上限')
        return before,int(power.split('/')[0]),int(most)

    def craft_title_count(self):
        """以太电池 count in the crafting page title, or None when it does not read uniquely at .95+."""
        return self.battery_word_count(TITLE_RECT)

    def battery_word_count(self,rect):
        """N of the unique '以太电池×N' in rect (crafting title, sweep dialog), or None.

        At 2560x1440 this stylized text reads .93-.962 (friend's v1.0.75: crafting title '以太电池× 74' .941
        after crafting 5 from 69; v1.0.90: '以太电池× 71' .947, sweep dialog .937-.961). A weaker unique
        reading counts only when UI.confirmed re-reads it at .95 with the same number and no crop reads
        another one."""
        return self.unique_value(TITLE,rect,battery_number)

    def unique_value(self,pattern,rect,value):
        """value() of the unique `pattern` match in rect when UI.confirmed accepts it, else None."""
        found=self.u.targets(pattern,rect)
        if len(found)!=1 or not self.u.confirmed(found[0],pattern,value):
            return None
        return value(found[0].text)

    def craft_marker(self):
        directory=getattr(self.s,'directory',None)
        return directory/CRAFT_MARKER if directory is not None else None

    def unverified_craft(self,before):
        """A craft this run confirmed but never saw in the count: True when the count now shows it (already
        crafted), False when the count is still the earlier one (it did not happen). Anything else stops."""
        marker=self.craft_marker()
        if marker is None or not marker.exists():
            return False
        saved=json.loads(marker.read_text(encoding='utf-8'))
        if before==saved['batteries_before']+saved['count']:
            self.u.log(f"本次任务已确认合成 {saved['count']} 个以太电池，数量已是 {before}，不重复合成")
            marker.unlink()
            return True
        if before==saved['batteries_before']:
            marker.unlink()
            return False
        raise Attention('以太电池数量与本次任务已确认的合成对不上，未合成')

    def crafted_popup(self):
        """The '获得 / 以太电池 / 确认' popup shown after crafting."""
        return (len(self.u.targets('获得',(880,395,1040,450)))==1 and
                len(self.u.targets('以太电池',(880,605,1040,645)))==1 and
                len(self.u.targets('确认',(860,700,1100,760)))==1)

    def leave_craft_page(self):
        """A crafting page left open by a stopped run: Esc back to the entry page first."""
        self.u.read()
        if self.craft_page() or self.crafted_popup():
            self.close_to_entry('zzz-craft-leftover')

    def craft_batteries(self,wanted):
        """Craft min(wanted, power//60, materials) 以太电池 (user, 2026-11-05: 自动合成电池, default 5), confirm it,
        and require the page's own battery count to rise by exactly that many. Returns the number crafted."""
        self.open_sweep_dialog(navigate=False)
        self.u.click('前往合成',(700,720,940,790))
        self.u.wait(self.craft_page,'以太电池合成页')
        self.s.evidence('zzz-craft-before')
        for attempt in range(3):
            # Fresh frames of the same page before stopping; nothing has been spent yet.
            try:
                before,power,most=self.craft_numbers()
                break
            except Attention:
                if attempt==2:
                    raise
            self.s.sleep(.5)
            self.u.read()
            if not self.craft_page():
                raise Attention('重新读取后未确认以太电池合成页，未合成')
        if self.unverified_craft(before):
            self.close_to_entry('zzz-craft-close')
            return 0
        count=min(wanted,power//60,most)
        if count>=1:
            for _ in range(count-1):
                self.s.click(Word('+',(1785,455,40,40),1))
                self.s.sleep(.3)
            self.u.read()
            if self.unique_value(r'合成数量[×xX]\d{1,3}',(1460,510,1600,545),label_number)!=count:
                raise Attention('合成数量与计划不一致，未合成')
            self.u.click('合成',(1600,990,1800,1065))
            question=rf'确认使用下列素材合成{count}个\[以太电池\]吗[？?]'
            self.u.wait(lambda:len(self.u.targets(question,(600,380,1320,450)))==1 and
                        len(self.u.targets('确认',(1000,690,1250,745)))==1,'以太电池合成确认')
            self.s.evidence('zzz-craft-confirm')
            self.proof['craft']={'wanted':wanted,'count':count,'batteries_before':before,'power_before':power,
                                 'state':'confirming'}
            self.save()
            marker=self.craft_marker()
            if marker is not None:
                marker.write_text(json.dumps({'batteries_before':before,'count':count}),encoding='utf-8')
            self.u.click('确认',(1000,690,1250,745))
            for attempt in range(12):
                self.s.sleep(1)
                self.u.read()
                if self.craft_page():
                    if self.craft_title_count()==before+count:
                        break
                elif self.crafted_popup():
                    # 获得 以太电池 ×N over the page: close it with Esc, never click inside.
                    self.s.evidence(f'zzz-craft-popup-{attempt}')
                    self.s.key(0x1B)
            else:
                raise Attention('已确认合成，但以太电池数量未按预期增加，停止')
            self.proof['craft'].update(state='crafted',batteries_after=before+count)
            self.save()
            if marker is not None and marker.exists():
                marker.unlink()
            self.s.evidence('zzz-craft-done')
        self.close_to_entry('zzz-craft-close')
        return count

    def craft_once(self):
        """Calibration: craft one 以太电池 from the saved target's entry page."""
        self.leave_craft_page()
        self.battery_navigate()
        count=self.craft_batteries(1)
        return f'已合成{count}个以太电池并返回入口'

    def battery_phase(self):
        """Craft, then sweep the saved count when that many batteries are there (user, 2026-11-05). Returns
        (crafted, swept); with too few batteries nothing is swept and the power is cleared by fighting."""
        crafted=self.craft_batteries(self.c.zzz_craft_count) if self.c.zzz_craft_batteries else 0
        swept=0
        if self.c.zzz_battery_sweep:
            have=self.entry_batteries()
            if have<self.c.zzz_sweep_count:
                self.u.log(f'以太电池 {have} 个，不够扫荡 {self.c.zzz_sweep_count} 次，改为普通清体力')
            else:
                for index in range(self.c.zzz_sweep_count):
                    self.s.check(input_action=True)
                    self.sweep_filtered(index+1)
                    swept+=1
                    self.u.log(f'已扫荡并核对 {swept}/{self.c.zzz_sweep_count} 次')
        return crafted,swept
