"""Pakem visual CENTERED-010 untuk workspace terminal."""
from prompt_toolkit.application import get_app
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import Button

STYLE = Style.from_dict({
    'art': '#67d4e8 bold', 'checkart': '#4ade80 bold', 'brand': '#67d4e8 bold', 'title': '#e2e8f0 bold', 'muted': '#94a3b8',
    'rule': '#475569', 'number': '#67d4e8 bold', 'success': '#4ade80 bold',
    'warning': '#fbbf24', 'error': '#f87171',
    'selected': '#67d4e8 bold noreverse bg:default',
    'field': '#e2e8f0 bg:default', 'frame.border': '#475569',
    'button.focused': '#67d4e8 bold noreverse bg:default',
    'radio-selected': '#67d4e8 bold noreverse bg:default',
    'radio-checked': '#67d4e8',
    'auth-error frame.border': '#f87171',
    'auth-success frame.border': '#4ade80',
    'auth-form button': 'bg:default noreverse',
    'auth-form button.focused': '#67d4e8 bold noreverse bg:default',
})


class ActionButton(Button):
    """Tombol form berupa pilihan teks dengan panah saat fokus."""
    def _get_text_fragments(self):
        self.left_symbol = '❯ ' if get_app().layout.has_focus(self) else '  '
        self.right_symbol = ' '
        return super()._get_text_fragments()
