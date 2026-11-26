"""Doctor-only adaptive EXAM presentation. No database, service writes or audio.

The field keys and validation rules are imported from the existing EXAM contract.
Widget objects survive layout changes; the controller remains the draft owner.
"""
from __future__ import annotations

from prompt_toolkit.application import get_app
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.filters import Condition
from prompt_toolkit.layout import ConditionalContainer, Dimension, DynamicContainer, HSplit, VSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.widgets import Frame, RadioList, TextArea

from ..services.exam_fields import ALLERGY, OUTCOME, REQUIRED, STEPS, RecordError, validate_step
from .ui_theme import ActionButton

SHORT_STEPS = ('Anamnesis', 'Vital', 'Fisik', 'Diagnosis', 'Tindakan', 'Review')
# Stable per-frame cell width; small terminal glyphs, never a progress bar.
FRAMES = (
    ('⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'),
    ('◴ ◶', '◷ ◷', '◶ ◴', '◵ ◵'),
    ('⌜ · ⌟', '⌜ ◇ ⌟', '⌞ ◆ ⌝', '⌞ ◇ ⌝'),
    ('·  ◇  ·', ' · ◇ · ', '  ·◆·  ', '   ◆   '),
    ('· ─┬─ ·', '  ›┬─ ·', '  ─┬›  ', '  ─┴─ ›'),
)
REVIEW_FRAMES = ('◉ ○ ○', '○ ◉ ○', '○ ○ ◉', '○ ◉ ○')

GROUPS = {
    1: (('KELUHAN PASIEN', ('chief_complaint', 'complaint_duration', 'additional_complaint')),
        ('RIWAYAT KESEHATAN', ('medical_history', 'medication_history')),
        ('INFORMASI ALERGI', ('allergy_status', 'allergy_note'))),
    2: (('PENGUKURAN FISIK', ('weight_kg', 'height_cm')),
        ('TEKANAN DARAH', ('systolic', 'diastolic')),
        ('TANDA VITAL', ('temperature_c', 'pulse', 'respiratory_rate', 'spo2'))),
    3: (('KONDISI UMUM', ('general_condition',)),
        ('TEMUAN PEMERIKSAAN FISIK', ('physical_findings',)),
        ('PEMERIKSAAN TAMBAHAN', ('additional_findings',))),
    4: (('KESIMPULAN', ('conclusion',)), ('DIAGNOSIS SIMULASI', ('diagnosis_note',)),
        ('CATATAN TAMBAHAN', ('additional_note',))),
    5: (('CATATAN TINDAKAN', ('action_note',)), ('HASIL PELAYANAN', ('follow_up_kind',)),
        ('CATATAN TINDAK LANJUT', ('follow_up_note',))),
}
HEIGHTS = {'chief_complaint': 3, 'additional_complaint': 2, 'medical_history': 3,
           'medication_history': 3, 'allergy_note': 2, 'physical_findings': 6,
           'additional_findings': 3, 'conclusion': 5, 'diagnosis_note': 4,
           'additional_note': 2, 'action_note': 4, 'follow_up_note': 4}


def glyph(step, elapsed, enabled=True):
    frames = FRAMES[step-1]
    # Static first frame when SIRASA_NO_MOTION is set.
    return frames[int(max(0, elapsed)/.25) % len(frames)] if enabled else frames[0]


def stepper(mask, step, width):
    """Current step always takes precedence over its saved bit (review edit)."""
    tokens = []
    for i, name in enumerate(SHORT_STEPS, 1):
        current = i == step
        saved = i <= 5 and bool(mask & (1 << (i-1)))
        mark = '›' if current else '✓' if saved else '·'
        style = 'class:number' if current else 'class:success' if saved else 'class:muted'
        tokens.append((style, f'{mark}{i} {name}'))
    if sum(get_cwidth(t) for _,t in tokens) + 2*(len(tokens)-1) > width:
        tokens = [(s,t.split(' ',1)[0]) for s,t in tokens]
    result = []
    for token in tokens:
        if result: result.append(('', '  ' if width >= 26 else ' '))
        result.append(token)
    return result


def required_count(record):
    return sum(record.get(k) is not None and bool(str(record[k]).strip()) for k in REQUIRED)


def field_issue(step, key, value):
    """Re-use service validation for format hints; not an alternative gate."""
    values = {k: None for k, _, _ in STEPS[step-1][1]}
    values[key] = value
    try:
        validate_step(step, values, complete=False)
    except RecordError as exc:
        return str(exc)
    return ''


def _line(text, style='class:muted', **kw):
    return Window(FormattedTextControl(lambda: [(style, text() if callable(text) else text)]),
                  dont_extend_height=True, wrap_lines=True, **kw)


def _centered(content):
    return VSplit([Window(), content, Window()])


def _pad(text, width):
    return text + ' ' * max(0, width-get_cwidth(text))


class DecisionCards:
    """Single focusable selection field; left/right/up/down update existing value.

    The explicit blank choice is retained for incomplete drafts. No outcome causes
    a transaction; only the existing controller save/finalize can do that.
    """
    def __init__(self, value, width):
        self.width = width
        self.options = [('', 'Belum diisi'), *OUTCOME.items()]
        self.index = next((i for i,(k,_) in enumerate(self.options) if k == value), 0)
        self.current_value = self.options[self.index][0]
        kb = KeyBindings()
        @kb.add('left')
        @kb.add('up')
        def previous(event): self.move(-1)
        @kb.add('right')
        @kb.add('down')
        def following(event): self.move(1)
        @kb.add('enter')
        @kb.add(' ')
        def select(event): self.current_value = self.options[self.index][0]
        self.control = FormattedTextControl(self.fragments, focusable=True,
                                            show_cursor=False, key_bindings=kb)
        self.window = Window(self.control, dont_extend_height=True, wrap_lines=True,
                             always_hide_cursor=True)

    def move(self, step):
        self.index = (self.index + step) % len(self.options)
        self.current_value = self.options[self.index][0]

    def fragments(self):
        focused = get_app().layout.has_focus(self.window)
        def style(i):
            return 'class:selected' if i == self.index and focused else 'class:number' if i == self.index else 'class:muted'
        if self.width() < 76:
            out=[]
            for i,(_,label) in enumerate(self.options):
                if i: out.append(('', '\n'))
                out.append((style(i), ('❯ ' if i == self.index else '  ') + label))
            return out
        cell = min(27, (self.width()-10)//3)
        out=[(style(0), ('❯ ' if self.index == 0 else '  ')+'Belum diisi\n')]
        for row in range(3):
            if row: out.append(('', '\n'))
            for i,(_,label) in enumerate(self.options[1:],1):
                if i>1: out.append(('', ' '))
                text = ('┌'+'─'*(cell-2)+'┐' if row == 0 else
                        '└'+'─'*(cell-2)+'┘' if row == 2 else
                        '│'+_pad(('❯ ' if i==self.index else '  ')+label,cell-2)+'│')
                out.append((style(i),text))
        return out

    def __pt_container__(self):
        return self.window


class ExamForm:
    """Build one stage using existing field definitions and stable widget objects."""
    def __init__(self, step, values, width, read_only, notice=''):
        self.step, self.width = step, width
        self.show_required = bool(notice and not notice.startswith('✓'))
        self.fields = STEPS[step-1][1]
        self.widgets, self.blocks, self.kinds = {}, {}, {}
        for key, label, kind in self.fields:
            val = values.get(key)
            self.kinds[key] = kind
            if kind == 'allergy':
                widget = RadioList([('', 'Belum diisi'), *ALLERGY.items()], default=str(val or ''),
                                   select_on_focus=True, open_character=' ', select_character='❯',
                                   close_character=' ', show_scrollbar=False)
            elif kind == 'outcome':
                widget = DecisionCards(str(val or ''), width)
            else:
                widget = TextArea(text='' if val is None else str(val), multiline=kind=='long',
                                  height=HEIGHTS.get(key, 3) if kind=='long' else 1,
                                  style='class:field', prompt='  > ', wrap_lines=True,
                                  scrollbar=kind=='long', read_only=read_only)
            self.widgets[key] = widget
            self.blocks[key] = HSplit([
                Window(FormattedTextControl(lambda k=key,l=label: self.label(k,l)),
                       dont_extend_height=True, wrap_lines=True),
                widget,
                ConditionalContainer(Window(FormattedTextControl(lambda k=key: self.hint(k)),
                       dont_extend_height=True, wrap_lines=True),
                       filter=Condition(lambda k=key: bool(self.hint(k)[0][1]))),
            ])
        self.content = self.build()

    def value(self, key):
        widget = self.widgets[key]
        return widget.current_value if self.kinds[key] in ('allergy','outcome') else widget.text

    def values(self):
        return {k: self.value(k) for k,_,_ in self.fields}

    def focused(self, fallback=0):
        return next((i for i,(k,_,_) in enumerate(self.fields)
                     if get_app().layout.has_focus(self.widgets[k])),fallback)

    def focus_widget(self, index):
        return self.widgets[self.fields[max(0,min(index,len(self.fields)-1))][0]]

    def label(self, key, label):
        focused = get_app().layout.has_focus(self.widgets[key])
        if key == 'allergy_note' and self.value('allergy_status') == 'KNOWN': label += ' *'
        return [('class:number' if focused else 'class:muted', ('❯ ' if focused else '  ')+label)]

    def hint(self, key):
        value = self.value(key)
        issue = field_issue(self.step,key,value)
        if issue: return [('class:error', issue)]
        if self.show_required and key in REQUIRED and not str(value).strip():
            return [('class:warning', 'Wajib diisi sebelum melanjutkan.')]
        if key == 'allergy_note' and self.value('allergy_status') == 'KNOWN' and not str(value).strip():
            return [('class:warning', 'Wajib jika ada riwayat alergi.')]
        if key == 'diastolic' and bool(str(self.value('systolic')).strip()) != bool(str(value).strip()):
            return [('class:warning', 'Isi sistolik dan diastolik bersama-sama atau kosongkan keduanya.')]
        if key == 'follow_up_note':
            tip={'CONTROL':'Catatan rencana kontrol (bukan jadwal otomatis).',
                 'REFERRAL':'Catatan rujukan (bukan pengalihan otomatis).'}
            return [('class:muted', tip.get(self.value('follow_up_kind'),'Catatan opsional.')+'  '+f'{len(value)}/2000')]
        if self.kinds[key] in ('long','text'):
            return [('class:muted', f'{len(value)}/2000')]
        return [('', '')]

    def group(self, title, keys, *, grid=False):
        blocks = [self.blocks[k] for k in keys]
        if grid:
            content = HSplit([VSplit(blocks[i:i+2],padding=2) for i in range(0,len(blocks),2)])
        else:
            content = HSplit(blocks)
        # Group titles live inside the frame: they can wrap at narrow widths.
        return Frame(HSplit([_line(title,'class:number'), content]),width=Dimension(weight=1))

    def build(self):
        groups = GROUPS[self.step]
        if self.step == 1:
            a,b,c = [self.group(title,keys) for title,keys in groups]
            wide=HSplit([VSplit([a,b],padding=1),c],padding=1)
            narrow=HSplit([a,b,c],padding=1)
            return DynamicContainer(lambda: wide if self.width()>=84 else narrow)
        if self.step == 2:
            # Physical and pressure panels become paired columns on wide screens;
            # vital cells form a 2-column grid. Preserve row-major focus order.
            a,b = [self.group(title,keys) for title,keys in groups[:2]]
            cwide=self.group(*groups[2],grid=True)
            cnarrow=self.group(*groups[2])
            wide=HSplit([VSplit([a,b],padding=1),cwide],padding=1)
            medium=HSplit([a,b,cwide],padding=1)
            narrow=HSplit([a,b,cnarrow],padding=1)
            return DynamicContainer(lambda: wide if self.width()>=84 else medium if self.width()>=64 else narrow)
        return HSplit([self.group(title,keys) for title,keys in groups],padding=1)


def actions(step, capture, finish, width, *, editing=False):
    """Primary actions stay on screen, shortcuts live in footer instead of six rows."""
    entries=[('Simpan & review' if step==5 or editing else 'Simpan & lanjutkan','next'),
             ('Simpan draft (F5)','save')]
    if step>1: entries.insert(1,('Sebelumnya','prev'))
    entries.append(('Keluar / lanjut nanti','exit'))
    buttons=[ActionButton(label,handler=lambda a=action:finish(capture(a)),width=len(label)+3)
             for label,action in entries]
    narrow=HSplit([_centered(b) for b in buttons])
    mid=HSplit([VSplit(buttons[i:i+2],padding=1) for i in range(0,len(buttons),2)])
    wide=VSplit(buttons,padding=1)
    needed=sum(len(label)+3 for label,_ in entries)+len(entries)-1
    return DynamicContainer(lambda: wide if width()>=needed else mid if width()>=49 else narrow)


def duration_text(snapshot, now):
    started = snapshot['patient'].get('started_at')
    if started is None: return '—'
    base = (snapshot['duty']['now']-started).total_seconds()
    seconds = max(0, int(base + now-snapshot.get('clock_anchor', now)))
    return f'{seconds//3600:02d}:{seconds//60%60:02d}:{seconds%60:02d}'


def reference_panel(record):
    """Brief saved-data sidebar; full untruncated values are available via F4."""
    from textwrap import shorten
    from ..services.exam_fields import display
    rows=[_line('REFERENSI TERSIMPAN','class:number')]
    for i, key in ((1,'chief_complaint'), (2,'temperature_c'), (3,'physical_findings')):
        done=bool(record['saved_mask'] & (1 << (i-1)))
        rows.append(_line(('✓ ' if done else '· ')+SHORT_STEPS[i-1],
                          'class:success' if done else 'class:muted'))
        if done:
            value=display(key,record.get(key))
            label={1:'Keluhan',2:'Suhu',3:'Temuan'}[i]
            if i==2 and record.get(key) is not None: value += ' °C'
            rows.append(_line(label+': '+shorten(value,width=64,placeholder='…'), 'class:field'))
    rows.append(_line('F4 · Lihat detail lengkap','class:number'))
    return Frame(HSplit(rows,padding=1),width=29)


def success_glyph(elapsed, enabled=True):
    if not enabled or elapsed>=1.0: return '   ✓   '
    return ('·  ✓  ·', '○  ✓  ○', '· ·✓· ·', '   ✓   ')[min(3,int(max(0,elapsed)/.25))]
