"""Workspace Admin, satu Application; renderer tanpa akses database."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field, replace
from typing import Any
from time import monotonic
import re
from prompt_toolkit.application import Application
from prompt_toolkit.clipboard import DummyClipboard
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import DummyHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Dimension, DynamicContainer, HSplit, Layout, ScrollablePane, VSplit, Window
from prompt_toolkit.layout.containers import WindowAlign
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import Frame, RadioList, TextArea
from prompt_toolkit.utils import get_cwidth
from .ui_theme import STYLE, ActionButton
from .animations import Motion, WAVES, FRAME_SECONDS
from .auth_workspace import safe_text
from .admin_schedule_layout import (CONTENT_WIDTH, menu_label, schedule_table_widths,
                                    schedule_status_style, schedule_metric_card)
from ..realtime import ChangeSignal, listen_changes
from .admin_components import clip, pad, wrap_cells, make_card, equal_height, table_columns, value_style, metric_card, compact_metric_card, calendar_card, loket_animation_kind, loket_motion_signature


class AdminActionButton(ActionButton):
    """Form actions share one label origin while keeping keyboard bindings."""
    def _get_text_fragments(self):
        parts=super()._get_text_fragments()
        style,_,handler=parts[2]
        parts[2]=(style,pad(self.text,self.width-get_cwidth(self.left_symbol)-get_cwidth(self.right_symbol)),handler)
        return parts


@dataclass
class Field:
    key: str
    label: str
    default: Any = ''
    options: list | None = None
    secret: bool = False


@dataclass
class Page:
    title: str
    cards: list[tuple[str, list[str]]] = field(default_factory=list)
    choices: list[tuple[Any, str]] = field(default_factory=list)
    notice: str = ''
    error: bool = False
    success: bool = False
    metrics: dict = field(default_factory=dict)
    columns_header: str = ""
    empty: bool = False
    # Presentation only. Existing choices and cards remain compatible.
    card_bands: list[tuple[int, ...]] = field(default_factory=list)
    card_kinds: dict[int, str] = field(default_factory=dict)
    summary: str = ''
    table_columns: list = field(default_factory=list)
    table_rows: dict = field(default_factory=dict)
    breadcrumb: str = ''
    card_metrics: dict = field(default_factory=dict)
    pagination: str = ''
    compact: bool = False
    pinned: bool = False
    voice_cards: set[int] = field(default_factory=set)
    schedule_compact: bool = False



class AdminWorkspace:
    def __init__(self, user, *, input=None, output=None, interval=1.5, motion_enabled=None):
        self.user = safe_text(user)
        self.interval = interval
        self._realtime = ChangeSignal()
        if motion_enabled is None:
            motion_enabled = os.getenv('SIRASA_NO_MOTION','').lower().strip() not in ('1','true','yes')
        self.motion = Motion(enabled=motion_enabled)
        self.page = Page('Administrator')
        self.index = 0
        self.review_row = None
        self.mode = 'busy'
        self.future = None
        self.control = FormattedTextControl(self._menu_text, focusable=True, show_cursor=False,
                                            get_cursor_position=self._cursor_position)
        self.menu_window = Window(self.control, wrap_lines=False, always_hide_cursor=True, height=self._menu_height)
        self.body = self.menu_window
        self.dashboard_index = 0
        self.table_layout = 0
        self.dashboard_control = FormattedTextControl(self._dashboard_text, show_cursor=False)
        self.dashboard_window = Window(self.dashboard_control, wrap_lines=False, always_hide_cursor=True,
                                       height=self._dashboard_height)
        self.pinned_body = HSplit([self.dashboard_window, self.menu_window,
                                   Window(height=Dimension(min=0, preferred=0))])
        self.live = False
        self.error_until = 0.0
        self.changed_cards = set()
        self.change_until = 0.0
        self.menu_group = 48
        kb = KeyBindings()
        menu = Condition(lambda: self.mode == 'menu')
        form = Condition(lambda: self.mode == 'form')
        busy = Condition(lambda: self.mode == 'busy')
        @kb.add('up', filter=menu)
        def up(e):
            self.review_row=None
            if self.page.choices: self.index = (self.index-1) % len(self.page.choices)
        @kb.add('down', filter=menu)
        def down(e):
            self.review_row=None
            if self.page.choices: self.index = (self.index+1) % len(self.page.choices)
        @kb.add('enter', filter=menu)
        def enter(e):
            if self.review_row is not None:
                self.review_row=None
                return
            if self.page.choices: self.finish(self.page.choices[self.index][0])
        @kb.add('left', filter=menu)
        @kb.add('right', filter=menu)
        def adjacent_page(e):
            direction='prev' if e.key_sequence[0].key=='left' else 'next'
            label='Halaman sebelumnya' if direction=='prev' else 'Halaman berikutnya'
            for key,text in self.page.choices:
                if key==direction or (isinstance(key,tuple) and key[0]=='page' and text==label):
                    self.finish(key);return
        @kb.add('pageup', filter=menu)
        def review_up(e):
            if self._pinned():
                self.dashboard_index=max(0,min(self.dashboard_index,len(self._dashboard_pages())-1)-1);return
            self.review_row=max(0,self.menu_window.vertical_scroll-max(1,self.app.output.get_size().rows-6))
        @kb.add('pagedown', filter=menu)
        def review_down(e):
            if self._pinned():
                self.dashboard_index=min(len(self._dashboard_pages())-1,self.dashboard_index+1);return
            rows, selected=self._rows()
            target=self.menu_window.vertical_scroll+2*max(1,self.app.output.get_size().rows-6)-1
            self.review_row=None if target>=selected else min(len(rows)-1,target)
        @kb.add('tab', filter=form)
        def next_field(e): e.app.layout.focus_next()
        @kb.add('s-tab', filter=form)
        def prev_field(e): e.app.layout.focus_previous()
        @kb.add('escape', filter=menu | form, eager=True)
        @kb.add('c-c', filter=menu | form, eager=True)
        def back(e): self.finish(None)
        @kb.add('<any>', filter=busy, eager=True)
        @kb.add('enter', filter=busy, eager=True)
        @kb.add('escape', filter=busy, eager=True)
        @kb.add('c-c', filter=busy, eager=True)
        def ignore(e): pass
        root = HSplit([
            Window(FormattedTextControl(self._header), height=4, align=WindowAlign.CENTER, wrap_lines=False),
            DynamicContainer(lambda: self.body),
            Window(FormattedTextControl(self._footer), height=1, align=WindowAlign.CENTER, wrap_lines=False),
        ])
        self.app = Application(layout=Layout(root, focused_element=self.control), key_bindings=kb,
                               style=STYLE, full_screen=True, clipboard=DummyClipboard(),
                               input=input, output=output, mouse_support=False)

    @staticmethod
    def _breadcrumb(title):
        title=title.upper()
        if 'MONITORING' in title or 'RUANG & PETUGAS' in title:return 'Admin / Monitoring'
        if 'KEHADIRAN' in title or 'KESIAPAN' in title:return 'Admin / Kehadiran'
        if 'RIWAYAT' in title or 'AKTIVITAS' in title:return 'Admin / Riwayat'
        if 'AKUN' in title or 'PETUGAS' in title:return 'Admin / Manajemen Petugas'
        if 'SHIFT' in title or 'JADWAL' in title or 'PENUGASAN' in title or 'JENIS TUGAS' in title:return 'Admin / Jadwal & Penugasan'
        if 'LOKET' in title or 'POLI' in title or 'RUANG' in title or 'FASILITAS' in title:return 'Admin / Manajemen Fasilitas'
        return 'Admin'

    def _header(self):
        cols=self.app.output.get_size().columns
        path=self.page.breadcrumb or self._breadcrumb(self.page.title)
        rule_width = max(4, min(CONTENT_WIDTH, cols-2)) if self.page.schedule_compact else min(100,cols)
        return [('class:brand','S I R A S A\n'), ('class:muted',clip(self.user+' · '+path,cols)+'\n'),
                ('class:rule','─'*rule_width+'\n'), ('class:title',clip(self.page.title,cols))]

    def _footer(self):
        cols=self.app.output.get_size().columns
        if self.mode=='form':
            full='Tab Pindah | ↑ ↓ Pilih | Enter Pilih | Esc Batal'
            short='Tab | ↑ ↓ | Enter | Esc Batal'
        else:
            full='PgUp/PgDn Baca | ↑ ↓ Pilih | Enter | ← → Halaman | Esc Kembali'+(' | Data otomatis' if self.live else '')
            short='PgUp/Dn | ↑ ↓ | Enter | ← → Hal | Esc' if cols>=42 else 'PgUp/Dn | ↑ ↓ | Enter | Esc'
        return [('class:muted',clip(full if get_cwidth(full)<=cols else short,cols))]

    def _pinned(self):
        return self.mode=='menu' and self.page.pinned and not self.page.table_rows and self.app.output.get_size().rows>=18

    def _menu_height(self):
        if not self._pinned():return Dimension(min=0)
        rows,_=self._rows()
        return Dimension.exact(min(len(rows)-self._menu_start, max(1,self.app.output.get_size().rows-7)))

    def _dashboard_pages(self):
        rows,_=self._rows()
        budget=max(1,self.app.output.get_size().rows-5-self._menu_height().preferred)
        blocks=[];start=0
        for end in self._card_ends:
            blocks.append(rows[start:end]);start=end
        if start<self._menu_start:blocks.append(rows[start:self._menu_start])
        blocks=[b for b in blocks if any(b)]
        if sum(map(len,blocks))<=budget:return [sum(blocks,[])]
        budget=max(1,budget-1)
        pages=[];current=[]
        for block in blocks:
            while block and not block[-1]:block=block[:-1]
            if len(block)>budget:
                if current:pages.append(current);current=[]
                # On very short displays keep content, not half of a border.
                plain=[]
                for row in block:
                    text=''.join(t for _,t in row).strip()
                    if not text or all(c in '┌┐└┘├┤┬┴┼─━ │' for c in text):continue
                    plain.append([('class:muted',text.replace('│',' ').strip())])
                pages.extend(plain[i:i+budget] for i in range(0,len(plain),budget));continue
            if current and len(current)+len(block)>budget:pages.append(current);current=[]
            current.extend(block)
        if current:pages.append(current)
        return pages or [[]]

    def _dashboard_height(self):
        """Fit the information, not the viewport; keep menu stable across info pages."""
        pages = self._dashboard_pages()
        # Reserve only the tallest information page and its pagination caption.
        # HSplit leaves any remaining terminal space below the menu.
        return Dimension.exact(max(1, max(map(len, pages)) + int(len(pages) > 1)))

    @staticmethod
    def _fragments(rows):
        return [fragment for row in rows for fragment in [*row,('', '\n')]]

    def _dashboard_text(self):
        pages=self._dashboard_pages();i=min(self.dashboard_index,len(pages)-1)
        rows=pages[i]
        if len(pages)>1:
            cols=self.app.output.get_size().columns
            rows=rows+[[('class:muted',pad(f'Info {i+1}/{len(pages)} · PgUp/PgDn',cols,'center'))]]
        return self._fragments(rows)

    def _cursor_position(self):
        rows, selected = self._rows()
        if self._pinned():return Point(0,max(0,selected-self._menu_start))
        return Point(0,selected if self.review_row is None else min(self.review_row,len(rows)-1))

    def _rows(self):
        cols = max(1,self.app.output.get_size().columns)
        width = max(4,min(CONTENT_WIDTH if self.page.schedule_compact else 100,cols-2))
        rows=[]
        self._card_ends=[]
        def append(fragments, span=None):
            n=sum(get_cwidth(t) for _,t in fragments) if span is None else span
            rows.append([('', ' '*max(0,(cols-n)//2)),*fragments])
        def centered(text,style=''):
            append([(style,clip(text,cols))])
        cards=list(self.page.cards)
        kinds=dict(self.page.card_kinds)
        if self.page.success:
            kinds[len(cards)]='feedback';cards.append(('DATA TERSIMPAN',[self.motion.confirm_glyph(),self.page.notice]))
        if self.page.empty:cards.append(('BELUM ADA DATA',[self.motion.idle_mark()]))
        bands=list(self.page.card_bands)
        used={i for band in bands for i in band}
        bands.extend((i,) for i in range(len(cards)) if i not in used)
        now=monotonic()
        delta=self.motion.active_deltas() if self.live and not self.page.error else {}
        for band in bands:
            if len(band)>1 and width<78:
                groups=[(i,) for i in band]
            else:groups=[band]
            for group in groups:
                if not group:continue
                base,extra=divmod(width-2*(len(group)-1),len(group))
                widths=[base+(i<extra) for i in range(len(group))]
                rendered=[];accents=[]
                for pos,n in enumerate(group):
                    card_width=widths[pos]
                    title,lines=cards[n]
                    if len(group)==1:
                        if n in self.page.card_metrics and not self.page.schedule_compact: card_width=widths[pos]=min(card_width,76)
                        elif kinds.get(n)=='queue': card_width=widths[pos]=min(card_width,60)
                        elif title in ('DAFTAR DATA','INFORMASI') or title.startswith('RIWAYAT ·'):
                            card_width=widths[pos]=min(card_width,70 if title=='INFORMASI' else 60)
                    kind=kinds.get(n,'info' if title=='INFORMASI' else 'center')
                    # Voice hanya memengaruhi render; status DIPANGGIL tidak diubah.
                    voice_wave=(WAVES[int(now/FRAME_SECONDS) % len(WAVES)]
                                if self.motion.enabled else WAVES[0]) if n in self.page.voice_cards else None
                    changed=self.motion.enabled and now<self.change_until and n in self.changed_cards
                    accent='class:number' if changed else 'class:success' if kind=='feedback' else 'class:rule'
                    phase=max(0,min(1,1-(self.change_until-now)/2)) if changed else 0
                    reveal=None
                    if kind=='status' and lines:
                        if re.match(r'^\d{3,} ·',lines[0]):
                            reveal=lines[0].split(' ·',1)[0]
                        elif lines[0]=='Belum ada pasien aktif':reveal=self.motion.idle_mark()
                    if n in self.page.card_metrics:
                        if self.page.schedule_compact:
                            rendered.append(schedule_metric_card(title,self.page.card_metrics[n],lines,card_width,accent=accent))
                        elif self.page.compact:
                            rendered.append(compact_metric_card(title,self.page.card_metrics[n],lines,card_width,accent=accent,columns=1 if self.page.pinned and self.page.title.startswith('RIWAYAT') and len(group)>1 else 3))
                        else:rendered.append(metric_card(title,self.page.card_metrics[n],lines,card_width,accent=accent,deltas=delta,phase=phase))
                    elif kind=='calendar':
                        rendered.append(calendar_card(title,lines,card_width,accent=accent))
                    else:
                        # Clock monotonic per fase; tidak mengubah suara atau DB.
                        rendered.append(make_card(title,lines,card_width,kind=kind,accent=accent,changed=changed,phase=phase,number_reveal=reveal,voice_wave=voice_wave,motion_time=now if self.motion.enabled else 0.0))
                    accents.append(accent)
                height=max(map(len,rendered))
                rendered=[equal_height(r,height,w,a) for r,w,a in zip(rendered,widths,accents)]
                for line in zip(*rendered):
                    fragments=[]
                    for i,r in enumerate(line):
                        if i:fragments.append(('','  '))
                        fragments.extend(r)
                    append(fragments)
                if not self.page.compact:rows.append([])
                self._card_ends.append(len(rows))
        if self.page.pagination: centered(self.page.pagination,'class:muted')
        summary=self.page.summary
        metric_keys={k for group in self.page.card_metrics.values() for k,_,_ in group}
        other_delta={k:v for k,v in delta.items() if k not in metric_keys}
        live_text=(' · '.join(f'{k} {v:+d}' for k,v in other_delta.items()) or 'Data terbaru ●') if self.live and not self.page.error else ''
        if summary:
            for part in wrap_cells(summary,width):centered(part,'class:muted')
        if live_text:
            centered(clip(live_text,width),'class:success' if delta or self.motion.live_pulse() else 'class:muted')
        if self.page.notice and not self.page.success:
            for part in wrap_cells(self.page.notice,width):centered(part,'class:error' if self.page.error else 'class:warning')
        if not rows or rows[-1]:rows.append([])
        self._menu_start=len(rows)
        group=width if self.page.schedule_compact else min(width,self.menu_group)
        cursor=len(rows);action_num=0; was_data=False
        digits=max([2 if self.page.schedule_compact else 3]+[len(str(n)) for n,_ in self.page.table_rows.values()])
        cols_spec=table_columns(self.page.table_columns,width-7-digits,gap=3) if self.page.table_columns else []
        if self.page.schedule_compact:
            cols_spec=schedule_table_widths(cols_spec,width,digits)
        table_width=sum(n for _,_,n in cols_spec)+3*len(cols_spec)+4+digits if cols_spec else width
        data_group=min(width,table_width)
        def table_text(values,header=False):
            return [('class:muted' if header else value_style(values.get(k,'')),pad(values.get(k,label if header else ''),n,'right' if k in ('estimated_exam_minutes','daily_number') else 'left')) for k,label,n in cols_spec]
        def bordered(fragments):
            append([('class:rule','│'),*fragments,('class:rule','│')],data_group)
        data_exists=bool(self.page.table_rows)
        def table_border(top):
            left,join,right=('┌','┬','┐') if top else ('└','┴','┘')
            if cols_spec:
                line=left+join.join(['─'*(digits+3)]+['─'*(n+2) if j<len(cols_spec)-1 else '─'*(n+1) for j,(_,_,n) in enumerate(cols_spec)])+right
            else:line=left+'─'*(data_group-2)+right
            append([('class:rule',line)],data_group)
        if data_exists:
            table_border(True)
            if cols_spec:
                fragments=[('class:muted','  '+pad('No.',digits,'right'))]
                for style,t in table_text({},True):fragments.extend([('class:rule',' │ '),(style,t)])
                bordered(fragments)
                sep='├'+'┼'.join(['─'*(digits+3)]+['─'*(n+2) if j<len(cols_spec)-1 else '─'*(n+1) for j,(_,_,n) in enumerate(cols_spec)])+'┤'
                append([('class:rule',sep)],data_group)
        elif self.page.columns_header:
            append([('class:muted','  '+clip(self.page.columns_header,width-2))],width)
        for i,(key,title) in enumerate(self.page.choices):
            selected=i==self.index
            style='class:selected' if selected else ''
            mark='❯ ' if selected else '  '
            if (isinstance(key,int) or self.page.schedule_compact) and key in self.page.table_rows:
                was_data=True
                number,values=self.page.table_rows[key]
                if self.page.schedule_compact:
                    action_num=max(action_num,number)
                    number=str(number).zfill(2)
                if selected:cursor=len(rows)
                if cols_spec:
                    cells=[wrap_cells(values.get(k,''),n) for k,_,n in cols_spec]
                    for line_index in range(max(map(len,cells))):
                        prefix=mark+pad(str(number),digits,'right') if line_index==0 else ' '*(2+digits)
                        fragments=[(style,prefix)]
                        for (k,_,n),parts in zip(cols_spec,cells):
                            t=pad(parts[line_index] if line_index<len(parts) else '',n,'right' if k in ('estimated_exam_minutes','daily_number') else 'left')
                            tone=(style or (schedule_status_style(values.get(k,'')) if k=='status' else '')) if self.page.schedule_compact else (value_style(values.get(k,'')) or style)
                            fragments.extend([('class:rule',' │ '),(tone,t)])
                        bordered(fragments)
                else:
                    # On narrow screens show all fields in stacked rows instead of clipping status.
                    first=True
                    for k,label,_,_,_ in self.page.table_columns:
                        for part in wrap_cells(f'{label}: {values.get(k, "")}',data_group-5-digits):
                            prefix=mark+pad(str(number),digits,'right')+' ' if first else ' '*(3+digits)
                            bordered([(style,prefix+pad(part,data_group-5-digits))]);first=False
                continue
            if was_data:
                table_border(False);rows.append([]);was_data=False
                if cols_spec and len(cols_spec)<len(self.page.table_columns):
                    centered('Kolom lain tersedia pada rincian.','class:muted')
            if key in ('back','logout') and i>0:
                append([('class:rule','─'*group)],group)
            if self.page.schedule_compact:
                prefix,title,action_num=menu_label(key,title,action_num)
            elif isinstance(key,int): # legacy history: wrap full text
                prefix=''
            elif key in ('back','logout','prev','next') or isinstance(key,tuple) and key[0]=='page':prefix='     '
            else:
                action_num+=1
                prefix=f'{action_num:02d}   '
                title=re.sub(r'^\d{2}\s+','',title)
            if selected:cursor=len(rows)
            for j,part in enumerate(wrap_cells(title,max(1,group-2-len(prefix)))):
                append([(style or ('class:muted' if key in ('back','logout') else ''),pad((mark+prefix if j==0 else ' '*(2+len(prefix)))+part,group))],group)
        if was_data:table_border(False)
        return rows,cursor

    def _menu_text(self):
        rows,_=self._rows()
        return self._fragments(rows[self._menu_start:] if self._pinned() else rows)

    def _table_variant(self, page, level):
        if not level:return page
        title,notes=page.cards[0] if page.cards else ('',[])
        heading=' · '.join(x for x in (title if title.startswith('RIWAYAT') else '',notes[0] if notes else '') if x)
        choices=list(page.choices)
        choices.insert(max(0,len(choices)-1),('stats','Ringkasan & statistik'))
        cols=page.table_columns
        if level>=2 and len(cols)>2:
            priority=('staff','full_name','clinic','name','daily_number','action','date','code','location','at')
            states=('state','status','result','call_type','check_in','role','shift')
            first=next((c for key in priority for c in cols if c[0]==key),cols[0])
            second=next((c for key in states for c in cols if c[0]==key and c!=first),None)
            cols=[(c[0],c[1],c[2],min(c[3],8),False) for c in (first,second) if c is not None]
        return replace(page,cards=[],card_metrics={},card_bands=[],card_kinds={},summary=heading,
                       choices=choices,table_columns=cols,empty=False,compact=True,
                       notice='Enter: rincian lengkap.' if level>=2 else '')

    def table_capacity(self, factory, count):
        """Measure actual wrapped rows; separate statistics on short terminals."""
        old,index=self.page,self.index
        budget=max(1,self.app.output.get_size().rows-5)
        def fit(level):
            for cap in range(min(12,max(1,count)),0,-1):
                for start in range(0,max(1,count),cap):
                    self.page=self._table_variant(factory(start,min(count,start+cap),cap),level);self.index=0
                    if len(self._rows()[0])>budget:break
                else:return cap
            return 0
        try:
            best=fit(0);self.table_layout=0
            if best<3 and count>0:
                for level in (1,2):
                    capacity=fit(level)
                    if capacity>best:best=capacity;self.table_layout=level
                    if best>=3:break
            return max(1,best)
        finally:self.page,self.index=old,index

    async def table_menu(self, page):
        """Keep full statistics one action away when list-only mode is necessary."""
        layout=self.table_layout
        while True:
            action=await self.menu(self._table_variant(page,layout))
            if action!='stats':return action
            stats=replace(page,title='RINGKASAN & STATISTIK',choices=[('back','Kembali')],
                          table_columns=[],table_rows={},empty=False,pinned=True,compact=True)
            await self.menu(stats)

    def finish(self, value):
        if self.future is not None and not self.future.done():
            self.mode='busy'
            self.future.set_result(value)
            self.app.invalidate()

    async def menu(self, page, load=None):
        self.page, self.index, self.live = page, 0, load is not None
        self.review_row=None
        self.menu_window.vertical_scroll=0
        self.motion.clear_metrics()
        self.changed_cards.clear()
        self.change_until=0.0
        self.motion.announce('success' if page.success else '')
        self.dashboard_index=0
        self.dashboard_window.vertical_scroll=0
        self.mode='menu'
        self.body=DynamicContainer(lambda: self.pinned_body if self._pinned() else self.menu_window)
        self.future=asyncio.get_running_loop().create_future()
        self.app.layout.focus(self.control)
        self.app.invalidate()
        async def poll():
            seen = self._realtime.version
            while True:
                # Khusus monitoring Loket: tangkap event voice yang cepat selesai.
                delay=min(self.interval,1.0) if self.page.title=='MONITORING SELURUH LOKET' else self.interval
                seen = await self._realtime.wait(seen, delay)
                updated=await asyncio.to_thread(load)
                if self.mode!='menu': return
                previous=self.page
                # Tetap baca snapshot untuk memvalidasi state, tetapi render hanya
                # bila konten halaman berubah. Render animasi diurus loop motion.
                page_changed=updated!=previous
                if not page_changed:
                    continue
                key=previous.choices[self.index][0] if previous.choices else None
                if not updated.error and not previous.error:
                    self.motion.observe(previous.metrics,updated.metrics)
                    changed={i for i in range(max(len(previous.cards),len(updated.cards)))
                             if i>=len(previous.cards) or i>=len(updated.cards)
                             or previous.cards[i]!=updated.cards[i]
                             or previous.card_metrics.get(i)!=updated.card_metrics.get(i)}
                    if changed:
                        self.changed_cards=changed
                        self.change_until=monotonic()+2.0
                else:
                    self.motion.clear_metrics()
                    self.changed_cards.clear()
                    self.change_until=0.0
                if not updated.error: self.motion.synced()
                self.page=updated
                self.index=next((i for i,(k,_) in enumerate(updated.choices) if k==key),0)
                self.app.invalidate()
        task=asyncio.create_task(poll()) if load else None
        if task:
            def failed(t):
                if not t.cancelled() and t.exception() and not self.future.done():
                    self.future.set_exception(t.exception())
            task.add_done_callback(failed)
        try: return await self.future
        finally:
            if task:
                task.cancel(); await asyncio.gather(task,return_exceptions=True)
            self.mode='busy'

    async def form(self,title,fields,*,notice=''):
        self.page=Page(title)
        self.live=False
        self.mode='form'
        self.future=asyncio.get_running_loop().create_future()
        self.motion.announce('')
        items=[]; widgets={}; secrets=[]
        def line(s,style='muted',align=WindowAlign.LEFT):
            return Window(FormattedTextControl([('class:'+style,safe_text(s))]),wrap_lines=True,
                          align=align,dont_extend_height=True)
        items.append(line(title,'title',WindowAlign.CENTER))
        if notice: items.append(line(notice,'error',WindowAlign.CENTER))
        items.append(Window(char='─',style='class:rule',height=1))
        account_form=any(f.secret for f in fields)
        for i,f in enumerate(fields):
            if account_form and i==0:items.append(line('IDENTITAS PETUGAS','title'))
            if f.secret and (i==0 or not fields[i-1].secret):
                items.extend([Window(char='─',style='class:rule',height=1),line('KEAMANAN AKUN','title')])
            items.append(line(f.label))
            if f.options is not None:
                w=RadioList([(k,safe_text(label)) for k,label in f.options],default=f.default,select_on_focus=True,open_character=' ',select_character='❯',close_character=' ',show_scrollbar=False)
            else:
                w=TextArea(text='' if f.secret else str(f.default),multiline=False,height=1,
                           password=f.secret,history=DummyHistory(),style='class:field',prompt='  > ',
                           read_only=Condition(lambda:self.mode!='form'))
                if f.secret: secrets.append(w)
            widgets[f.key]=w; items.append(w)
        def submit():
            self.finish({f.key:(widgets[f.key].current_value if f.options is not None else widgets[f.key].text) for f in fields})
        items += [Window(char='─',style='class:rule',height=1),AdminActionButton('Periksa / lanjut',handler=submit,width=24),
                  AdminActionButton('Batal pengisian',handler=lambda:self.finish(None),width=24)]
        def width(): return max(10,min(62,self.app.output.get_size().columns-2))
        pane=ScrollablePane(VSplit([Window(width=2),HSplit(items),Window(width=2)]),
                            width=lambda:Dimension.exact(width()-2),show_scrollbar=False,display_arrows=False)
        frame=Frame(pane,width=lambda:Dimension.exact(width()))
        self.error_until=monotonic()+1.3 if notice else 0.0
        frame.container.style=lambda: 'class:frame class:auth-form'+(' class:auth-error' if notice and (not self.motion.enabled or monotonic()<self.error_until) else '')
        def height():
            n=pane.preferred_height(width()-2,pane.max_available_height).preferred+2
            return Dimension(min=0,preferred=n,max=n)
        self.body=HSplit([VSplit([Window(),frame,Window()],height=height),Window(height=Dimension(min=0,preferred=0))])
        self.app.layout.focus(next(iter(widgets.values())))
        self.app.invalidate()
        try: return await self.future
        finally:
            for w in secrets: w.buffer.reset()
            self.mode='busy'

    def run(self,controller):
        async def flow():
            try: await controller()
            except Exception as exc: self.app.exit(exception=exc)
            else: self.app.exit()
        async def animate():
            prev=None
            while True:
                now=monotonic()
                is_loket=self.mode=='menu' and self.page.title=='MONITORING SELURUH LOKET'
                calling=self.mode=='menu' and bool(self.page.voice_cards)
                if is_loket:
                    # Voice wave hanya untuk playback yang benar-benar PLAYING;
                    # Orbit/Diamond/Shimmer/Dots tidak perlu redraw tiap 0,1 dtk.
                    calling=any(i < len(self.page.cards) and
                                loket_animation_kind(self.page.cards[i][1]) == 'wave'
                                for i in self.page.voice_cards)
                voice_wave=WAVES[int(now/FRAME_SECONDS) % len(WAVES)] if calling else ''
                loket_frames=(loket_motion_signature(self.page.cards,self.page.card_kinds,now)
                              if is_loket else ())
                key=(loket_frames,self.motion.confirm_glyph(),tuple(self.motion.active_deltas().items()),self.motion.live_pulse(),self.motion.idle_mark() if self.mode=='menu' and (self.page.empty or any(self.page.card_kinds.get(i)=='status' and lines and lines[0]=='Belum ada pasien aktif' for i,(_,lines) in enumerate(self.page.cards))) else '',monotonic()<self.error_until if self.mode=='form' else False,int(max(0,self.change_until-monotonic())*10) if self.mode=='menu' else 0,voice_wave)
                if key!=prev:
                    self.app.invalidate();prev=key
                await asyncio.sleep(.1)
        def start():
            self.app.create_background_task(flow())
            self.app.create_background_task(listen_changes(self._realtime))
            if self.motion.enabled: self.app.create_background_task(animate())
        return self.app.run(pre_run=start)
