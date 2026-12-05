"""Character-independent ZZZ battle input (user request 2026-10-29): works with any team.

Taps basic attack, presses E (special) and Q (ultimate) on fixed timers; Q does nothing until the
ultimate is charged, and an E during a chain-attack prompt picks the first agent. No dodging and no
character switching. Only driven while a port has positively identified a running battle."""
import time

# Empty on the battle HUD and on the result pages, so a tap that lands after the battle ends clicks nothing.
TAP_POINT = (300, 180)
TAP_INTERVAL = .15
SPECIAL_EVERY = 2
ULTIMATE_EVERY = 3
# Inputs between two screen reads; a read takes about a second, so results are noticed within ~2s.
BURST_SECONDS = 1.2
KEY_E, KEY_Q = 0x45, 0x51


class GenericCombat:
    def __init__(self, session, clock=None):
        self.s, self.clock = session, clock or (lambda: time.monotonic())
        self.next_special = self.next_ultimate = None
        self.taps = self.specials = self.ultimates = 0

    def burst(self, seconds=BURST_SECONDS):
        now = self.clock()
        if self.next_special is None:
            self.next_special, self.next_ultimate = now, now + ULTIMATE_EVERY
        end = now + seconds
        while self.clock() < end:
            now = self.clock()
            if now >= self.next_special:
                self.s.tap_key(KEY_E)
                self.specials += 1
                self.next_special = now + SPECIAL_EVERY
            elif now >= self.next_ultimate:
                self.s.tap_key(KEY_Q)
                self.ultimates += 1
                self.next_ultimate = now + ULTIMATE_EVERY
            else:
                self.s.tap(*TAP_POINT)
                self.taps += 1
            self.s.sleep(TAP_INTERVAL)

    def summary(self):
        return {'taps': self.taps, 'specials': self.specials, 'ultimates': self.ultimates}
