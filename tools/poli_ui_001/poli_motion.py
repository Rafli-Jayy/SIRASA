"""Pure Poli glyphs. No I/O, no business transitions, no sleeps."""
FRAMES = {
    'ready': ('› · · · ·','· › · · ·','· · › · ·','· · · › ·','· · · · ›'),
    'call': ('» · · ·','· » · ·','· · » ·','· · · »'),
    'waiting': ('· · ◉ · ·','· ◌ ◎ ◌ ·','◌ · ◎ · ◌','· ◌ ◎ ◌ ·'),
    'verify': ('› · · ·','· › · ·','· · › ·','· · · ›'),
    'success': ('· · ✓ · ·','· ◌ ✓ ◌ ·','◌ · ✓ · ◌','    ✓    '),
    'absent': ('◉ ◎ ◉','◎ ○ ◎','○ · ○','· · ·'),
    'doctor': ('◴','◷','◶','◵'),
    'recall': ('⠁⠂⠄⡀','⠂⠄⡀⠁','⠄⡀⠁⠂','⡀⠁⠂⠄'),
    'empty': ('·','○','◎','○'),
    'voice': ('» · · ·','· » · ·','· · » ·','· · · »'),
}
STATIC = {'success':'✓', 'absent':'—', 'verify':'›', 'ready':'›', 'waiting':'◎',
          'doctor':'○','recall':'·','empty':'·','voice':'›','call':'›'}
ACTIVE = 'NOMOR AKTIF DI POLI INI'
RECEIPT = 'PASIEN DISERAHKAN'
ABSENCE = 'HASIL PANGGILAN POLI'
PREFIX = 'poli-motion:'


def marker(kind, label):
    if kind not in FRAMES:
        raise ValueError('Unknown Poli motion')
    return PREFIX+kind, label


def glyph(kind, motion=None):
    if motion is None or not motion.enabled:
        return STATIC[kind]
    effect = motion.active_effect()
    if kind in ('success','absent') and effect != kind:
        return STATIC[kind]
    if kind == 'waiting' and effect == 'call':
        kind = 'call'
    return FRAMES[kind][int(motion.clock()/.18)%len(FRAMES[kind])]


def render_marker(style, label, motion):
    kind = style.removeprefix(PREFIX)
    color = 'success' if kind=='success' else 'warning' if kind in ('absent','doctor','recall') else 'number'
    return 'class:'+color, glyph(kind,motion)+'  '+label


def frame_key(lines, motion):
    if not motion.enabled:
        return ()
    return tuple(glyph(style.removeprefix(PREFIX),motion) for style,_ in lines if style.startswith(PREFIX))
