"""Doctor-only glyphs. Frames never represent a transaction or readiness decision."""
ACTIVE = 'PASIEN AKTIF DI RUANG INI'
DONE = 'PEMERIKSAAN SELESAI'
PREFIX = 'doctor-motion:'
FRAMES = {
    'ready': ('› · · · ·','· › · · ·','· · › · ·','· · · › ·','· · · · ›'),
    'allocated': ('· · ◉ · ·','· ◌ ◎ ◌ ·','◌ · ◎ · ◌','· ◌ ◎ ◌ ·'),
    'handover': ('» · · ·','· » · ·','· · » ·','· · · »'),
    'accepted': ('· ◌ ✓ ◌ ·','◌ · ✓ · ◌','· ◌ ✓ ◌ ·'),
    'exam': ('◴','◷','◶','◵'),
    'rest': ('⠁⠂⠄⡀','⠂⠄⡀⠁','⠄⡀⠁⠂','⡀⠁⠂⠄'),
    'idle': ('· · ○ · ·','· ○ ◎ ○ ·','· · ○ · ·'),
    'closing': ('» · · «','· » « ·','· · ◇ · ·'),
    'done': ('· ✧ ✓ ✧ ·','✧ · ✓ · ✧','· ✧ ✓ ✧ ·'),
    'blocked': ('—',),
}
STATIC = {'ready':'›','allocated':'◎','handover':'›','accepted':'✓','exam':'○','rest':'·','idle':'·','closing':'◇','done':'✓','blocked':'—'}


def marker(kind, label):
    if kind not in FRAMES: raise ValueError('Unknown doctor motion')
    return PREFIX+kind,label


def glyph(kind, motion=None):
    if motion is None or not motion.enabled or (kind=='done' and motion.active_effect()!='success'):
        return STATIC[kind]
    frames=FRAMES[kind]
    return frames[int(motion.clock()/.25)%len(frames)]


def render_marker(style,label,motion):
    kind=style.removeprefix(PREFIX)
    color='success' if kind in ('ready','accepted','done') else 'warning' if kind in ('allocated','rest','closing','blocked') else 'number'
    return 'class:'+color,glyph(kind,motion)+'  '+label


def frame_key(lines,motion):
    if not motion.enabled:return ()
    return tuple(glyph(style.removeprefix(PREFIX),motion) for style,_ in lines if style.startswith(PREFIX))
