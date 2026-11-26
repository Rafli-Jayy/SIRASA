"""Visual-only Poli motion. Fixed cell width; no I/O or business transitions."""
from prompt_toolkit.utils import get_cwidth

FRAMES = {
    'ready': ('› · · · ·','· › · · ·','· · › · ·','· · · › ·','· · · · ›'),
    'call': ('» · · ·','· » · ·','· · » ·','· · · »'),
    'voice': ('◉ ◌ · · ·','· ◉ ◌ · ·','· · ◉ ◌ ·','· · · ◉ ◌','· · ◌ ◉ ·','· ◌ ◉ · ·'),
    'waiting': ('· · ◉ · ·','· ◌ ◎ ◌ ·','◌ · ◎ · ◌','· ◌ ◎ ◌ ·'),
    'verify': ('⌜   ⌟','⌜ ◇ ⌟','⌜ ◆ ⌟','⌜ ◇ ⌟'),
    'success': ('· ✓ ·','◌ ✓ ◌','◌ · ✓ · ◌','· ✓ ·','✓'),
    'defer': ('◴ ○','◷ ○','◶ ○','◵ ○'),
    'absent': ('⟪   ⟫',' ⟨ ⟩ ','◇','·','—'),
    'doctor': ('◴ ◷','◷ ◶','◶ ◵','◵ ◴'),
    'empty': ('·','○','◎','○'),
    'sync': ('◇','◈','▣','□','◇'),
    'recall': ('⠁⠂⠄⡀','⠂⠄⡀⠁','⠄⡀⠁⠂','⡀⠁⠂⠄'),
    'active': ('› · · · ·','· › · · ·','· · › · ·','· · · › ·','· · · · ›'),
    'checkin': ('·','◇','⟨◇⟩','⟪ ✓ ⟫','✓'),
    'closing': ('◌ · ◎ · ◌','· ◌ ◎ ◌ ·','· · ◉ · ·','· · ◎ · ·'),
    'checkout': ('◌ ✓ ◌','· ✓ ·','✓'),
    'public': ('· · ◉ · ·','· ◌ ◎ ◌ ·','◌ · ◎ · ◌','·   ○   ·','·'),
    'allocated': ('· ◉ ○ ·','○ ◉ · ·','· ◉ · ○'),
    'examining': tuple('⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'),
    'rest': ('◴','◷','◶','◵'),
    'notready': ('· ◇ ·','· ◆ ·','· ◇ ·','· · ·'),
    'offline': ('○',),
}
ONCE = frozenset(('call','success','defer','absent','sync','checkin','checkout','public'))
STATIC = dict(zip(FRAMES, ('›','›','›','◎','◇','✓','◷','—','○','·','◇','·','›','✓','◎','✓','·','◉','⠿','○','◇','○')))
INTERVAL = .2


def glyph(kind, elapsed=0., enabled=True):
    frames = FRAMES[kind]
    n = max(0, int(elapsed / INTERVAL))
    value = STATIC[kind] if not enabled or (kind in ONCE and n >= len(frames)) else frames[n % len(frames)]
    width = max(map(get_cwidth, (*frames, STATIC[kind])))
    return value + ' ' * (width - get_cwidth(value))
