"""Weekly policy editor: fixed weekdays, dynamic shift rows; draft only."""
from dataclasses import dataclass
from datetime import date
import asyncio

from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, VSplit, Window, Dimension, ScrollablePane, DynamicContainer
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.layout.containers import HorizontalAlign, ConditionalContainer
from prompt_toolkit.filters import Condition
from prompt_toolkit.widgets import Frame, TextArea, Button
from prompt_toolkit.utils import get_cwidth
from .admin_schedule_layout import CONTENT_WIDTH
from ..services.routine_schedule_service import DAYS, build_routine, available_masters
from ..services.scheduling_rules import ShiftWindow, validate_normal_shift, SchedulingRuleError


@dataclass
class WeeklyDraft:
    masters: tuple
    selection: dict
    batch: set
    effective: str

    def __post_init__(self):
        self.selection = {i: set(self.selection.get(i, ())) for i in range(1, 8)}
        self.ids = tuple(r['id'] for r in self.masters)
        if not self.ids:
            raise ValueError('Belum ada pilihan jam shift aktif.')
        self.usable_ids = {r['id'] for r in available_masters(self.masters)}
        # Initial focus only; prefer an available shift, even if the first row is blocked.
        first = next((i for i, sid in enumerate(self.ids) if sid in self.usable_ids), 0)
        self.row = next((i for i, sid in enumerate(self.ids)
                         if sid in self.batch and sid in self.usable_ids), first)
        self.col = 0

    @property
    def active(self):
        return self.masters[self.row]

    def blocked_reason(self, row=None):
        master = self.masters[self.row if row is None else row]
        if master['id'] in self.usable_ids:
            return ''
        if master['is_active'] is not True:
            return 'Master nonaktif.'
        try:
            validate_normal_shift(ShiftWindow(date(2000, 1, 3), master['start_time'], master['end_time']))
        except SchedulingRuleError as exc:
            return str(exc)
        return 'Master belum dapat digunakan.'

    def move(self, dr=0, dc=0):
        self.row = max(0, min(len(self.ids)-1, self.row + dr))
        self.col = max(0, min(6, self.col + dc))

    def toggle(self):
        chosen = self.selection[self.col + 1]
        sid = self.ids[self.row]
        if sid in chosen:
            chosen.remove(sid)
        elif sid in self.usable_ids:
            chosen.add(sid)
        else:
            return False
        return True

    def apply(self, days):
        """Replace the selected shift's weekdays, leaving all other shifts intact."""
        days = set(days)
        sid = self.ids[self.row]
        if days and sid not in self.usable_ids:
            return False
        for day, chosen in self.selection.items():
            if day in days:
                chosen.add(sid)
            else:
                chosen.discard(sid)
        return True

    def validate(self, effective, earliest):
        try:
            starts = date.fromisoformat(effective.strip())
        except ValueError:
            raise ValueError('Tanggal mulai berlaku harus YYYY-MM-DD.') from None
        if starts < earliest:
            raise ValueError(f'Mulai berlaku paling awal {earliest}.')
        build_routine(self.selection, self.masters)
        return starts, {i: set(s) for i, s in self.selection.items()}


def plain(value):
    return ''.join(ch for ch in str(value) if ch.isprintable())


def fit(value, width):
    value = plain(value)
    if get_cwidth(value) > width:
        while value and get_cwidth(value)+1 > width:
            value = value[:-1]
        value = value + '…' if width else ''
    return value + ' ' * max(0, width-get_cwidth(value))


def hours(master):
    return (f"{master['start_time']:%H:%M}–{master['end_time']:%H:%M}"
            + (' (+1)' if master['end_time'] < master['start_time'] else ''))


def cell_width(width):
    return 5 if width >= 64 else 4


def viewport(draft, width, max_rows):
    # Seven fixed weekday columns when space permits; focus-following fallback.
    cell = cell_width(width)
    count = max(1, min(7, (width-5)//cell))
    label = width-count*cell
    day_start = min(max(0, draft.col-count+1), 7-count)
    size = max(1, min(len(draft.ids), max_rows))
    row_start = min((draft.row//size)*size, len(draft.ids)-size)
    return label, range(day_start, day_start+count), range(row_start,row_start+size)


def grid_fragments(draft, width, focused=True, max_rows=8):
    label, days, rows = viewport(draft, width, max_rows)
    cell = cell_width(width)
    # Fixed name and time origins; an overnight time never pushes day columns.
    split = label >= 29
    name_width = label-17 if split else label
    header = fit('Shift', name_width) + (fit('Jam', 17) if split else '')
    fragments = [('class:muted', header)]
    for c in days:
        fragments.append(('class:muted', ' '+fit(DAYS[c][:3],cell-1)))
    for r in rows:
        master = draft.masters[r]
        blocked = master['id'] not in draft.usable_ids
        fragments.append(('', '\n'))
        tone = 'class:muted' if blocked else 'class:number' if r == draft.row else ''
        text = fit(master['name'], name_width) + (fit(hours(master),16)+' ' if split else '')
        fragments.append((tone, text))
        for c in days:
            active = focused and r == draft.row and c == draft.col
            checked = draft.ids[r] in draft.selection[c+1]
            if active:
                fragments.append(('[SetCursorPosition]', ''))
            mark = ('[!]' if checked else ' — ') if blocked else ('[x]' if checked else '[ ]')
            style = 'class:selected' if active else 'class:warning' if blocked and checked else 'class:muted' if blocked else 'class:success' if checked else ''
            fragments.append((style, ('❯' if active else ' ')+mark+' '*(cell-4)))
    return fragments


async def weekly_grid(view, *, masters, selection, batch, effective, earliest,
                      breadcrumb, notice='', submit_label='Gunakan pengaturan mingguan'):
    from .admin_workspace import Page
    draft = WeeklyDraft(tuple(masters), selection, batch, str(effective))
    view.page = Page('ATUR JAM PELAYANAN MINGGUAN', breadcrumb=breadcrumb)
    view.live = False
    view.mode = 'form'
    view.future = asyncio.get_running_loop().create_future()
    view.motion.announce('')
    error = [notice]
    kb = KeyBindings()

    def width():
        return max(12, min(CONTENT_WIDTH, 72, view.app.output.get_size().columns-4))

    def margin():
        return 1 if width() >= 60 else 0

    def grid_width():
        return width()-2-2*margin()

    def max_rows():
        return max(1, min(8, view.app.output.get_size().rows-19))

    def line(text, style='muted'):
        return Window(FormattedTextControl(lambda:[('class:'+style, text() if callable(text) else text)]),
                      wrap_lines=True, dont_extend_height=True)

    control = FormattedTextControl(lambda: grid_fragments(draft, grid_width(),
        view.app.layout.has_focus(control), max_rows()), focusable=True, show_cursor=False, key_bindings=kb)
    @kb.add('up')
    def up(event): draft.move(dr=-1)
    @kb.add('down')
    def down(event): draft.move(dr=1)
    @kb.add('left')
    def left(event): draft.move(dc=-1)
    @kb.add('right')
    def right(event): draft.move(dc=1)
    @kb.add('pageup')
    def pageup(event): draft.move(dr=-max_rows())
    @kb.add('pagedown')
    def pagedown(event): draft.move(dr=max_rows())
    @kb.add('enter')
    @kb.add(' ')
    def toggle(event):
        draft.toggle()
        error[0] = ""

    field = TextArea(text=draft.effective,multiline=False,height=1,style='class:field',prompt='  > ')
    def apply(days):
        draft.apply(days)
        error[0] = ""
        view.app.layout.focus(control)

    def submit():
        try:
            result=draft.validate(field.text,earliest)
        except ValueError as exc:
            error[0]=str(exc)
            view.app.invalidate()
        else:
            view.finish(result)

    def active_info():
        _, days, rows = viewport(draft,grid_width(),max_rows())
        scope = f' · baris {rows.start+1}–{rows.stop}/{len(draft.ids)}' if len(rows)<len(draft.ids) else ''
        if len(days)<7:
            scope += f' · {DAYS[days.start]}–{DAYS[days.stop-1]}'
        return f"{plain(draft.active['name'])} · {hours(draft.active)} · {DAYS[draft.col]}{scope}"

    bulk = [Button('Senin–Jumat',handler=lambda:apply(range(1,6)),width=17),
            Button('Semua hari',handler=lambda:apply(range(1,8)),width=16),
            Button('Kosongkan',handler=lambda:apply(()),width=15)]
    wide_bulk = VSplit(bulk,padding=1,align=HorizontalAlign.CENTER)
    narrow_bulk = HSplit(bulk)
    bulk_actions=DynamicContainer(lambda:wide_bulk if width()>=54 else narrow_bulk)
    def master_summary():
        blocked = len(draft.ids)-len(draft.usable_ids)
        return f'{len(draft.ids)} master · {len(draft.usable_ids)} dapat dipilih' + (' · — tidak tersedia' if blocked else '')

    def active_reason():
        reason = draft.blocked_reason()
        if reason and any(draft.active['id'] in ids for ids in draft.selection.values()):
            return reason + ' Hapus centang lama [!] sebelum menyimpan.'
        return reason

    items = [line(master_summary),
             Window(control,height=lambda:Dimension.exact(1+min(max_rows(),len(draft.ids))),
                    wrap_lines=False,always_hide_cursor=True),
             line(active_info,'number'),
             ConditionalContainer(line(active_reason,'warning'),filter=Condition(lambda:bool(draft.blocked_reason()))),
             line('Terapkan shift terpilih:'),bulk_actions,
             line(f'Mulai berlaku (min. {earliest})'),field,
             line('Jadwal tersimpan tidak berubah.'),
             line(lambda: f'{sum(bool(s) for s in draft.selection.values())} hari · {sum(map(len,draft.selection.values()))} shift per minggu'),
             ConditionalContainer(line(lambda:error[0],'error'),filter=Condition(lambda:bool(error[0]))),
             Button(submit_label,handler=submit,width=max(22,get_cwidth(submit_label)+4)),
             Button('Batal',handler=lambda:view.finish(None),width=22)]
    # One brief instruction; the workspace footer handles form navigation.
    items.insert(1,line('Panah: pilih · Enter/Spasi: centang · PgUp/PgDn: gulir'))
    content=VSplit([Window(width=lambda:Dimension.exact(margin())), HSplit(items),
                    Window(width=lambda:Dimension.exact(margin()))])
    pane=ScrollablePane(content,width=lambda:Dimension.exact(width()-2),
                        show_scrollbar=False,display_arrows=False)
    frame=Frame(pane,width=lambda:Dimension.exact(width()))
    def height():
        preferred=pane.preferred_height(width()-2,pane.max_available_height).preferred+2
        return Dimension(min=0,preferred=preferred,max=preferred)
    view.body=HSplit([VSplit([Window(),frame,Window()],height=height),
                      Window(height=Dimension(min=0,preferred=0))])
    view.app.layout.focus(control)
    view.app.invalidate()
    try:
        return await view.future
    finally:
        view.mode='busy'
