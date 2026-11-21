"""Animasi terminal ringan, tanpa I/O, sleep atau dependensi UI.

Waktu monotonic dan state lokal sesi; controller tetap sumber fakta transaksi.
"""
from __future__ import annotations

from time import monotonic

SPINNER = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
WAVES = ('▂▄▆█▆▄▂', '▄▆█▆▄▂▄', '▆█▆▄▂▄▆', '█▆▄▂▄▆█')
FRAME_SECONDS = 0.1
INTRO_SECONDS = 1.8
LOGO_REVEAL_SECONDS = 1.0
CALL_SECONDS = 3.0
SUCCESS_SECONDS = 2.4
DELTA_SECONDS = 2.0


class Motion:
    def __init__(self, *, enabled=True, clock=monotonic):
        self.enabled = enabled
        self.clock = clock
        self.intro_at = None
        self.busy_at = clock()
        self.effect = ''
        self.effect_at = 0.0
        self.deltas = {}
        self.metric_at = 0.0
        self.sync_at = None
        self.dashboard_at = None
        self.dashboard_changes = (False, False)

    def start(self):
        self.intro_at = self.clock()
        self.begin_busy()

    def begin_busy(self):
        self.busy_at = self.clock()

    def announce(self, effect):
        self.effect = effect if self.enabled else ''
        self.effect_at = self.clock()

    def observe(self, before, after):
        if not self.enabled:
            return
        changed = {key: value-before[key] for key, value in after.items()
                   if key in before and value != before[key]}
        if changed:
            self.deltas = changed
            self.metric_at = self.clock()

    def clear_metrics(self):
        self.deltas = {}

    def logo_count(self):
        if not self.enabled or self.intro_at is None:
            return 6
        return min(6, 1 + max(0, int((self.clock()-self.intro_at)/FRAME_SECONDS)))

    def marquee(self, started_at, width=15):
        """Indikator gerak, bukan persentase progres."""
        if not self.enabled:
            return ""
        span = min(3, width)
        steps = max(1, width - span)
        tick = max(0, int((self.clock()-started_at)/FRAME_SECONDS))
        pos = tick % (2*steps)
        pos = min(pos, 2*steps-pos)
        return "·"*pos + "━"*span + "·"*(width-pos-span)

    def spinner(self):
        elapsed = self.clock()-self.busy_at
        if not self.enabled or elapsed < 0.15:
            return ''
        return SPINNER[int(elapsed/FRAME_SECONDS) % len(SPINNER)]

    def active_effect(self):
        duration = CALL_SECONDS if self.effect == 'call' else SUCCESS_SECONDS
        return self.effect if self.enabled and self.clock()-self.effect_at < duration else ''

    def wave(self):
        if self.active_effect() != 'call':
            return ''
        return WAVES[int((self.clock()-self.effect_at)/FRAME_SECONDS) % len(WAVES)]

    def active_deltas(self):
        return self.deltas if self.enabled and self.clock()-self.metric_at < DELTA_SECONDS else {}

    def success_mark(self):
        if self.active_effect() != "success":
            return ""
        return "✓" if self.clock()-self.effect_at < .25 else "✓ Berhasil"

    def fraction(self, duration, *, intro=False):
        start = self.intro_at if intro else self.effect_at
        if not self.enabled or start is None:
            return 1.0
        return min(1.0, max(0.0, (self.clock()-start)/duration))

    def synced(self):
        self.sync_at = self.clock()

    def live_pulse(self):
        return self.enabled and self.sync_at is not None and self.clock()-self.sync_at < .7

    def idle_mark(self):
        """Titik berjalan bolak-balik; lebar tetap, tanpa kedipan layar."""
        if not self.enabled:
            return '· · · · · · ·'
        tick = int(self.clock()/.25) % 12
        position = min(tick, 12-tick)
        return ' '.join('●' if i == position else '·' for i in range(7))

    def ready_mark(self):
        if not self.enabled:
            return '› · · · ·'
        position = int(self.clock()/.25) % 5
        return ' '.join('›' if i == position else '·' for i in range(5))

    def dashboard_observe(self, current_changed, next_changed):
        if self.enabled and (current_changed or next_changed):
            self.dashboard_at = self.clock()
            self.dashboard_changes = (current_changed, next_changed)

    def dashboard_effect(self):
        if self.enabled and self.dashboard_at is not None and self.clock()-self.dashboard_at < 1.8:
            return self.dashboard_changes
        return (False, False)

    def dashboard_fraction(self):
        return min(1., max(0., (self.clock()-self.dashboard_at)/.65)) if self.dashboard_at is not None and self.enabled else 1.

    def confirm_glyph(self):
        """Centang tipis dengan aksen simetris, tanpa gambar blok."""
        if self.active_effect() != 'success':
            return '✓'
        elapsed = self.clock()-self.effect_at
        if elapsed < .2:
            return '· ✓ ·'
        if elapsed < .4:
            return '·  ✓  ·'
        if elapsed < .6:
            return '·   ✓   ·'
        if elapsed < .8:
            return '·  · ✓ ·  ·'
        return '✓'

    def frame_key(self, mode, *, empty=False, ready=False):
        """Frame visual terpisah dari polling database."""
        active = self.active_effect() if mode == 'menu' else ''
        return (int(self.fraction(LOGO_REVEAL_SECONDS, intro=True)*max(map(len, LOGO))) if mode == 'intro' else 0,
                active, int(self.fraction(.8)*44) if active else 0,
                self.wave() if active == 'call' else '',
                self.confirm_glyph() if active == 'success' else '',
                tuple(self.active_deltas().items()) if mode == 'menu' else (),
                self.live_pulse() if mode == 'menu' else False,
                self.idle_mark() if mode == 'menu' and empty else '',
                self.ready_mark() if mode == 'menu' and ready else '',
                self.dashboard_effect() if mode == 'menu' else (),
                int(self.dashboard_fraction()*44) if mode == 'menu' and any(self.dashboard_effect()) else 0)


# Glyph terminal monospace. Tidak menggunakan font eksternal.
LOGO = (
    '███████╗██╗██████╗  █████╗ ███████╗ █████╗ ',
    '██╔════╝██║██╔══██╗██╔══██╗██╔════╝██╔══██╗',
    '███████╗██║██████╔╝███████║███████╗███████║',
    '╚════██║██║██╔══██╗██╔══██║╚════██║██╔══██║',
    '███████║██║██║  ██║██║  ██║███████║██║  ██║',
    '╚══════╝╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝╚═╝  ╚═╝',
)
DIGITS = {
    '0': ('###','# #','# #','# #','###'), '1': (' ##','  #','  #','  #','  #'),
    '2': ('###','  #','###','#  ','###'), '3': ('###','  #','###','  #','###'),
    '4': ('# #','# #','###','  #','  #'), '5': ('###','#  ','###','  #','###'),
    '6': ('###','#  ','###','# #','###'), '7': ('###','  #','  #','  #','  #'),
    '8': ('###','# #','###','# #','###'), '9': ('###','# #','###','  #','###'),
}
CHECK = ('✓',)  # kompatibilitas import test versi 013


def number_art(number):
    if not number or any(c not in DIGITS for c in number):
        return ()
    return tuple('  '.join(DIGITS[c][i].replace('#','█') for c in number) for i in range(5))


def reveal(rows, fraction):
    width = max(map(len, rows), default=0)
    count = max(0, min(width, int(width*fraction)))
    return tuple(row[:count].ljust(width) for row in rows)
