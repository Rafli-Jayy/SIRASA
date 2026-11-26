"""Renderer Loket: satu Application, satu alternate screen selama sesi.

Hanya mengelola tampilan dan input. Controller memberi data dan callback baca.
Tidak menggunakan print, clear, atau prompt terminal bersarang.
"""
from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable
from datetime import datetime, timezone, timedelta

from prompt_toolkit.application import Application
from prompt_toolkit.filters import Condition
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, HSplit, VSplit, Window, DynamicContainer, ScrollablePane, Dimension
from prompt_toolkit.layout.containers import WindowAlign
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea, RadioList, Frame
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.data_structures import Point
from ..services.voice_launcher_service import local_status
from ..services.voice_call_service import speaker_label
from ..realtime import ChangeSignal, listen_changes
from .animations import Motion, FRAME_SECONDS, INTRO_SECONDS, LOGO_REVEAL_SECONDS, LOGO, number_art, reveal, WAVES

from .ui_theme import STYLE, ActionButton
from . import poli_motion as pm
from . import doctor_motion as dm

# Penanda struktur visual; bukan style terminal atau status bisnis.
CARD, END_CARD, METRICS = 'card:start', 'card:end', 'card:metrics'


def card_lines(title, lines):
    return [(CARD, title), *lines, (END_CARD, '')]


def metric_lines(title, lines):
    return [(METRICS, title), *lines, (END_CARD, '')]


def _width(text):
    return get_cwidth(text)


def _wrap(text, width):
    """Pecah berdasarkan lebar sel terminal, termasuk karakter lebar Unicode."""
    width = max(1, width)
    result = []
    for logical in text.split('\n'):
        current = ''
        for char in logical:
            if current and _width(current + char) > width:
                # Utamakan batas kata, tanpa membuang teks.
                cut = current.rfind(' ')
                if cut > 0 and current[cut+1:]:
                    result.append(current[:cut])
                    current = current[cut+1:] + char
                else:
                    result.append(current.rstrip())
                    current = char.lstrip(' ')
            else:
                current += char
        result.append(current.rstrip())
    return result


def _center(text, width):
    return ' ' * max(0, (width - _width(text)) // 2)


def _fr_center(row, width):
    text = ''.join(t for _, t in row)
    return [('', _center(text, width)), *row]


def _card_rows(title, lines, width, border='class:rule', sweep=None):
    """Card tanpa background; isi ditengah, border tetap sejajar."""
    inner = max(1, width - 4)
    rows = [[(border, '┌' + '─' * (width-2) + '┐')]]
    content = [('class:muted', title)] + lines if title else lines
    # Daftar berikutnya rata kiri sebagai satu blok di tengah card.
    # Judul, keterangan, dan card lain tetap memakai perataan lama.
    aligned = {}
    block_left = 0
    if title == 'ANTREAN SELANJUTNYA':
        entries = {}
        for _, text in lines:
            match = re.fullmatch(r'(\d+\.)  (\d+)  ·  (REGULER|PRIORITAS)', text)
            if match:
                entries[text] = match.groups()
        if entries:
            rank_width = max(len(rank) for rank, _, _ in entries.values())
            number_width = max(3, max(len(number) for _, number, _ in entries.values()))
            block_width = rank_width + number_width + 7 + len('PRIORITAS')
            if block_width <= inner:
                for text, (rank, number, category) in entries.items():
                    aligned[text] = f'{rank:<{rank_width}}  {number:<{number_width}}  ·  {category}'
                block_left = (width - 2 - block_width) // 2
    for style, text in content:
        if text in aligned:
            parts = [aligned[text]]
        elif style in ('class:art', 'class:checkart') and _width(text) <= inner:
            parts = [text]
        else:
            parts = _wrap(text.strip(), inner)
        for part in parts:
            left = block_left if text in aligned else (width-2-_width(part)) // 2
            right = width-2-_width(part)-left
            rows.append([(border, '│'), ('', ' '*left), (style, part),
                         ('', ' '*right), (border, '│')])
    rows.append([(border, '└' + '─' * (width-2) + '┘')])
    if sweep is not None:
        top = rows[0][0][1]
        start = int(sweep * max(0, len(top)-5))
        rows[0] = [('class:rule', top[:start]), ('class:number', top[start:start+5]), ('class:rule', top[start+5:])]
    return rows


def _metric_rows(title, lines, width, deltas=None):
    deltas = deltas or {}
    # 3 card sejajar jika muat, lalu 2 / 1 kolom untuk terminal sempit.
    rows = [[('class:muted', t)] for t in _wrap(title, width)]
    count = min(len(lines), max(1, (width+1)//19)) if lines else 1
    count = min(3, count)
    cell = (width - (count-1)) // count
    for start in range(0, len(lines), count):
        cards = []
        for style, text in lines[start:start+count]:
            label, sep, value = text.partition(': ')
            delta = deltas.get((title, label)) if sep else None
            border = 'class:number' if delta else 'class:rule'
            display = f'{value} ({delta:+d})' if delta and _width(f'{value} ({delta:+d})') <= cell-4 else value
            content = [(style, display)] if sep else [(style, text)]
            cards.append(_card_rows(label if sep else '', content, cell, border))
        height = max(map(len, cards))
        # Samakan tinggi border pada satu baris, termasuk label yang wrap.
        for card in cards:
            while len(card) < height:
                card.insert(-1, [(card[0][0][0], '│'+' '*(cell-2)+'│')])
        for i in range(height):
            row = []
            for j, card in enumerate(cards):
                if j: row.append(('', ' '))
                row.extend(card[i])
            rows.append(row)
    return rows


def info_rows(lines, width, *, deltas=None, effect='', effect_slot='', effect_text='', motion=None, tall=False):
    """Render data presentasi terstruktur tanpa bergantung pada isi pesan."""
    rows, i = [], 0
    idle = queue_idle_state(lines)
    dashboard = any(s == CARD and t == "ANTREAN SELANJUTNYA" for s,t in lines)
    pair = dashboard and width >= 72
    shift_pair = width >= 72 and any(s == CARD and t == "IDENTITAS PETUGAS" for s,t in lines)
    left_titles = ({"NOMOR AKTIF DI LOKET INI", pm.ACTIVE} if pair else set()) | ({"IDENTITAS PETUGAS", "KEHADIRAN PETUGAS"} if shift_pair else set())
    right_titles = ({"ANTREAN SELANJUTNYA"} if pair else set()) | ({"INFORMASI PENUGASAN", "PROGRES WAKTU SHIFT"} if shift_pair else set())
    # Pasangkan hanya jika card kanan memang tersedia.
    if not any(s == CARD and t == "PROGRES WAKTU SHIFT" for s,t in lines):
        left_titles.discard("KEHADIRAN PETUGAS")
    active_block = None
    changed = motion.dashboard_effect() if dashboard and motion else (False, False)
    while i < len(lines):
        style, text = lines[i]
        if style in (CARD, METRICS):
            end = i + 1
            while end < len(lines) and lines[end][0] != END_CARD:
                end += 1
            group = lines[i+1:end]
            border = 'class:rule'
            if effect == 'call' and text in ('NOMOR AKTIF DI LOKET INI', pm.ACTIVE):
                border = 'class:number'
            elif effect == 'success' and text in ('PASIEN TERDAFTAR', 'TIKET TERBIT DI LOKET INI', 'INFORMASI PENUGASAN', pm.RECEIPT):
                border = 'class:success'
            # Angka asli tetap tampil utuh. Glyph hanya duplikasi visual.
            is_ticket = text == 'TIKET TERBIT DI LOKET INI'
            is_call = text in ('NOMOR AKTIF DI LOKET INI', pm.ACTIVE)
            is_done = text == 'PASIEN TERDAFTAR'
            is_next = text == 'ANTREAN SELANJUTNYA'
            card_width = (width-1)//2 if text in left_titles or text in right_titles else min(width, 54)
            if is_call and changed[0] or is_next and changed[1]:
                border = 'class:number'
            if is_next and changed[1] and group and group[0][1].startswith('1.'):
                group = [('class:number', group[0][1]), *group[1:]]
            if style == CARD and tall and (is_ticket or is_call or is_done or text in (pm.RECEIPT, dm.ACTIVE, dm.DONE)):
                number = next((v for _, v in group if v.isascii() and v.isdigit()), '')
                art = number_art(number)
                if art and not is_done and max(map(len, art)) <= card_width-4:
                    progress = (motion.dashboard_fraction() if is_call and changed[0] else
                                motion.fraction(.65) if motion and effect and (is_ticket or is_call) else 1.0)
                    group = [('', ''), *[('class:art', row) for row in reveal(art, progress)], ('', ''), *group]
            if style == CARD and is_done:
                group = [('class:checkart', motion.confirm_glyph() if motion and effect == 'success' else '✓'), *group]
            # Efek satu kali berada di dalam card yang relevan, bukan footer.
            if style == CARD and is_call and idle:
                mark = (motion.idle_mark() if motion else '· · · · · · ·') if idle == 'empty' else (motion.ready_mark() if motion else '› · · · ·')
                group = [(s, mark) if v == '— — —' else (s, v) for s, v in group]
                group = [*group, ('class:muted', 'Menunggu pasien berikutnya' if idle == 'empty' else 'Pasien menunggu panggilan')]
            if text in (pm.ACTIVE, pm.RECEIPT, pm.ABSENCE):
                group = [pm.render_marker(s,v,motion) if s.startswith(pm.PREFIX) else (s,v) for s,v in group]
            if text in (dm.ACTIVE, dm.DONE):
                group = [dm.render_marker(s,v,motion) if s.startswith(dm.PREFIX) else (s,v) for s,v in group]
                if text == dm.DONE and effect == 'success':
                    border = 'class:success'
            has_voice = any(s.startswith('voice:') for s, _ in group)
            if has_voice:
                def audio_line(s, v):
                    if not s.startswith('voice:'): return s, v
                    if v == 'Pengumuman sedang diputar':
                        mark = (pm.glyph('voice',motion) if text == pm.ACTIVE else
                                WAVES[int(motion.clock()/FRAME_SECONDS)%len(WAVES)] if motion and motion.enabled else '───────')
                    elif v in ('Menunggu giliran suara','Menyiapkan audio','Status audio belum pasti'):
                        mark = motion.idle_mark().replace(' ', '') if motion else '·······'
                    else:
                        mark = ('✓' if v == 'Panggilan suara selesai' else '—').center(7)
                    return 'class:'+s.split(':',1)[1], mark+'  '+v
                group = [audio_line(s,v) for s,v in group]
            if style == CARD and not has_voice and effect_slot == 'call' and text == 'NOMOR AKTIF DI LOKET INI':
                group = [*group, ('class:number', effect_text or 'Panggilan tercatat')]
            elif style == CARD and effect_slot == 'success' and text in ('PASIEN TERDAFTAR', 'TIKET TERBIT DI LOKET INI', 'INFORMASI PENUGASAN'):
                group = [*group, ('class:success', effect_text or '✓ Berhasil')]
            block = (_metric_rows(text, group, width, deltas) if style == METRICS else
                     _card_rows(text, group, card_width, border, sweep=(motion.dashboard_fraction() if is_call and changed[0] and motion.dashboard_fraction()<1 else motion.fraction(.8) if is_ticket and motion and effect == 'success' and motion.fraction(.8) < 1 else None)))
            if text in left_titles:
                active_block = block
            elif text in right_titles and active_block is not None:
                height = max(len(active_block), len(block))
                for card in (active_block, block):
                    while len(card)<height:
                        card.insert(-1, [(card[0][0][0], '│'+' '*(card_width-2)+'│')])
                rows.extend(a+[('', ' ')]+b for a,b in zip(active_block, block))
                active_block = None
            else:
                rows.extend(block)
            i = end + 1
        elif style == END_CARD:
            i += 1
        else:
            rows.extend([[(style, part)] for part in _wrap(text.strip(), width)])
            i += 1
    return rows


def queue_idle_state(lines):
    """Bedakan Loket idle dengan antrean benar-benar kosong.

    Ditangguhkan bukan antrean siap dipanggil; data hilang bukan nol.
    """
    if not any(t == 'Belum ada pasien aktif' for _, t in lines):
        return ''
    values = {label: value for (_, label), value in metric_values(lines).items()}
    regular = values.get('Reguler menunggu', values.get('Reguler'))
    priority = values.get('Prioritas menunggu', values.get('Prioritas'))
    if regular is None or priority is None:
        return ''
    return 'empty' if regular == priority == 0 else 'ready'


def queue_is_empty(lines):
    return queue_idle_state(lines) == 'empty'


def dashboard_signature(page):
    """Bandingkan fakta dari card, bukan posisi pilihan/efek render."""
    if page.failed or not any(s == CARD and t == 'ANTREAN SELANJUTNYA' for s,t in page.lines):
        return None
    groups = {}
    title = None
    for style, text in page.lines:
        if style == CARD:
            title = text
            groups[title] = []
        elif style == END_CARD:
            title = None
        elif title is not None:
            groups[title].append(text)
    return (tuple(groups.get('NOMOR AKTIF DI LOKET INI', groups.get(pm.ACTIVE, []))), tuple(groups.get('ANTREAN SELANJUTNYA', [])))


def metric_values(lines):
    """Hitung delta hanya dari statistik numerik dalam grup METRICS."""
    values, group = {}, None
    for style, text in lines:
        if style == METRICS:
            group = text
        elif style in (CARD, END_CARD):
            group = None
        elif group is not None:
            label, sep, value = text.partition(': ')
            if sep and value.isascii() and value.isdigit():
                values[group, label] = int(value)
    return values


def flatten(rows):
    out = []
    for i, row in enumerate(rows):
        if i: out.append(('', '\n'))
        out.extend(row)
    return out


@dataclass(frozen=True)
class Choice:
    title: str
    value: Any


@dataclass
class Page:
    title: str
    lines: list[tuple[str, str]]
    choices: list[Choice] = field(default_factory=list)
    context: Any = None
    data: Any = None
    notice: str = ''
    failed: bool = False
    motion: str = ''  # sinyal visual satu kali, bukan status bisnis
    speaker: dict | None = None  # snapshot pusat, bukan status subprocess lokal


# Sinkronisasi visual: label di bawah berasal dari call_label(service),
# bukan dari tebakan berdasarkan waktu pemutaran audio.
_VOICE_TRANSIENT = frozenset((
    'Menunggu giliran suara', 'Menyiapkan audio',
    'Status audio belum pasti', 'Pengumuman sedang diputar',
))
_VOICE_FAST_POLL = 0.35  # Hanya ketika panggilan belum mencapai status akhir.


def voice_refresh_delay(page: Page | None, normal_interval: float) -> float:
    """Polling singkat hanya selama fase audio masih berubah."""
    if page is not None and any(
        style.startswith('voice:') and text in _VOICE_TRANSIENT
        for style, text in page.lines
    ):
        return min(normal_interval, _VOICE_FAST_POLL)
    return normal_interval


def _visible_page_state(page: Page) -> tuple:
    """Bedakan perubahan tampilan dari metadata read-only internal."""
    speaker = page.speaker
    if speaker is None and isinstance(page.data, dict):
        speaker = page.data.get('speaker')
    return (page.title, page.lines, page.choices, page.context,
            page.notice, page.failed, speaker)


class MenuState:
    def __init__(self, page: Page):
        self.page = page
        self.index = 0 if page.choices else None

    def update(self, page: Page):
        old = self.page
        value = old.choices[self.index].value if self.index is not None else None
        self.page = page
        # Konteks pasien berubah / aksi hilang: Enter tidak memilih aksi lain.
        self.index = next((i for i, c in enumerate(page.choices) if c.value == value), None) \
            if old.context == page.context else None

    def move(self, step):
        n = len(self.page.choices)
        if n:
            self.index = ((self.index + step) % n if self.index is not None
                          else (0 if step > 0 else n - 1))

    def selection(self):
        if self.index is not None:
            return self.page.choices[self.index].value, self.page.data
        return None


class Workspace:
    def __init__(self, user: str, *, input=None, output=None, interval=1.0, motion_enabled=None, role_label="Loket"):
        self.user = user
        self.role_label = role_label
        if motion_enabled is None:
            motion_enabled = os.getenv("SIRASA_NO_MOTION", "").strip().lower() not in ("1", "true", "yes")
        self.motion = Motion(enabled=motion_enabled)
        self.location = role_label.upper()
        self.shift = ''
        self.interval = interval
        self._realtime = ChangeSignal()
        self.title = self.role_label
        self.footer = ''
        self.state = None
        self.future = None
        self.mode = 'busy'
        self.effect_slot = ''
        self.busy_label = 'Memuat penugasan...'
        self.intro_done = None
        self.processing = False
        self.control = FormattedTextControl(self._menu_text, focusable=True,
                                            show_cursor=False, get_cursor_position=self._cursor)
        self.menu_window = Window(self.control, wrap_lines=False, always_hide_cursor=True)
        self.status_control = FormattedTextControl(self._status_text, focusable=True, show_cursor=False)
        self.status_window = Window(self.status_control, wrap_lines=False, always_hide_cursor=True, align=WindowAlign.CENTER)
        self.body = self.menu_window
        kb = KeyBindings()
        menu = Condition(lambda: self.mode == 'menu')
        form = Condition(lambda: self.mode == 'form')

        intro = Condition(lambda: self.mode == 'intro')
        busy = Condition(lambda: self.mode == 'busy')

        @kb.add('<any>', filter=busy, eager=True)
        @kb.add('enter', filter=busy, eager=True)
        @kb.add('tab', filter=busy, eager=True)
        @kb.add('up', filter=busy, eager=True)
        @kb.add('down', filter=busy, eager=True)
        def ignore_busy(event):
            pass

        @kb.add('enter', filter=intro, eager=True)
        @kb.add('escape', filter=intro, eager=True)
        def skip_intro(event):
            if self.intro_done is not None:
                self.intro_done.set()

        @kb.add('up', filter=menu)
        def up(event):
            self.state.move(-1)

        @kb.add('down', filter=menu)
        def down(event):
            self.state.move(1)

        @kb.add('enter', filter=menu)
        def enter(event):
            selection = self.state.selection()
            if selection is not None:
                self._finish(selection)

        @kb.add('tab', filter=form)
        def tab(event):
            event.app.layout.focus_next()

        @kb.add('s-tab', filter=form)
        def previous(event):
            event.app.layout.focus_previous()

        @kb.add('escape', filter=menu | form, eager=True)
        @kb.add('c-c', filter=menu | form, eager=True)
        def cancel(event):
            self._finish((None, None) if self.mode == 'menu' else None)

        root = HSplit([
            Window(FormattedTextControl(self._header), height=4, wrap_lines=False, align=WindowAlign.CENTER),
            DynamicContainer(lambda: self.body),
            Window(FormattedTextControl(self._footer), height=1, align=WindowAlign.CENTER),
        ])
        self.app = Application(layout=Layout(root, focused_element=self.control),
                               key_bindings=kb, style=STYLE, full_screen=True,
                               input=input, output=output, mouse_support=False)

    def _columns(self):
        return max(8, self.app.output.get_size().columns)

    def _content_width(self):
        return max(8, min(self._columns()-2, 90))

    def _header(self):
        now = datetime.now(timezone(timedelta(hours=7)))
        width = self._content_width()
        identity = ' · '.join(x for x in (self.user, self.location, self.shift, f'{now:%d/%m/%Y} WIB') if x)
        logo = 'S I R A S A'
        cut = len(logo)  # animasi opening kini ada di tengah, header stabil
        title = [('class:title', _wrap(self.title, width)[0])]
        page = self.state.page if self.state is not None else None
        data = page.data if page else None
        snapshot = page.speaker if page and page.speaker is not None else (data.get('speaker') if isinstance(data, dict) else None)
        voice = speaker_label(snapshot) if snapshot is not None else None
        if voice and _width(self.title + ' · ' + voice[1]) <= width:
            title += [('class:muted', ' · '), ('class:' + voice[0], voice[1])]
        return [('class:brand', logo[:cut]), ('class:muted', logo[cut:] + '\n'),
                ('class:muted', _wrap(identity, width)[0] + '\n'),
                ('class:rule', '─' * width + '\n'),
                *title]

    def _footer(self):
        # Footer hanya navigasi. Semua animasi di area kerja.
        if self.mode == 'intro':
            return [('class:muted', 'Enter / Esc Lewati opening')]
        if self.mode == 'busy':
            return [('class:muted', _wrap(self.footer, self._content_width())[0])]
        text = self.footer
        if _width(text) > self._content_width():
            text = ('Tab Pindah | Panah Poli | Enter Pilih | Esc Batal' if self.mode == 'form'
                    else '↑ ↓ Pilih | Enter | Esc Kembali' + (' | Auto' if 'Data otomatis' in text else ''))
        return [('class:muted', _wrap(text, self._content_width())[0])]

    def _status_text(self):
        width = min(self._content_width(), 60)
        if self.mode == 'intro':
            if width >= max(map(_width, LOGO))+4 and self.app.output.get_size().rows >= 20:
                art = [('class:art', row) for row in reveal(LOGO, self.motion.fraction(LOGO_REVEAL_SECONDS, intro=True))]
            else:
                art = [('class:brand', 'S I R A S A'[:min(11, 2*self.motion.logo_count())])]
            rows = _card_rows('SELAMAT DATANG', [('', ''), *art, ('', ''),
                ('class:muted', 'Sistem Informasi Pelayanan Rawat Jalan'),
                ('class:title', f'Ruang Kerja {self.role_label}'), ('class:muted', self.user)], width, 'class:number')
        else:
            rows = [[('class:muted', f'Menyiapkan ruang kerja {self.role_label}')]]
        available = max(1, self.app.output.get_size().rows - 5)
        return flatten([[] for _ in range(max(0, (available-len(rows))//2))] + rows)

    def _show_status(self):
        self.body = self.status_window
        self.app.layout.focus(self.status_control)
        self.app.invalidate()

    def _menu_rows(self):
        width, columns = self._content_width(), self._columns()
        if self.state is None:
            return [[]], 0
        p = self.state.page
        rows = [_fr_center(row, columns) for row in info_rows(p.lines, width, deltas=self.motion.active_deltas() if self.mode == 'menu' else {},
                                                              effect=self.motion.active_effect() if self.mode == 'menu' else '',
                                                              motion=self.motion, tall=self.app.output.get_size().rows >= 30 and width >= 68,
                                                              effect_slot=self.effect_slot if self.mode == 'menu' else '',
                                                              effect_text=(self.motion.wave() + '  Panggilan tercatat' if self.motion.wave() else self.motion.success_mark()))]
        if any(s == METRICS for s, _ in p.lines):
            rows.append(_fr_center([('class:success' if self.motion.live_pulse() else 'class:muted', 'Data terbaru ●' if not p.failed else 'Data belum tersedia')], columns))
        if self.processing and self.motion.spinner():
            rows.append(_fr_center([('class:number', self.motion.spinner() + '  ' + self.busy_label)], columns))
        if p.notice:
            rows.extend(_fr_center([('class:error' if p.failed else 'class:success', part)], columns)
                        for part in _wrap(p.notice, width))
        if rows: rows.append([])
        group_width = min(width, max([_width(c.title)+2 for c in p.choices] or [1]))
        indent = ' ' * max(0, (columns-group_width)//2)
        cursor = 0
        for i, c in enumerate(p.choices):
            selected = i == self.state.index
            if selected: cursor = len(rows)
            parts = _wrap(c.title, max(1, group_width-2))
            for j, part in enumerate(parts):
                rows.append([('', indent), ('class:selected' if selected else '',
                            ('❯ ' if selected and j == 0 else '  ') + part)])
        if len(rows) + 1 <= self.app.output.get_size().rows - 5:
            rows.insert(0, [])
            cursor += 1
        return rows, cursor

    def _menu_text(self):
        return flatten(self._menu_rows()[0])

    def _cursor(self):
        return Point(0, self._menu_rows()[1])

    def _finish(self, result):
        if self.future is not None and not self.future.done():
            # Kunci pilihan, pertahankan halaman sampai controller siap.
            # Tidak ada layar loading atau jeda buatan antarhalaman.
            self.mode = 'busy'
            self.motion.announce('')
            self.motion.clear_metrics()
            self.future.set_result(result)
            self.app.invalidate()

    def processing_start(self, label):
        self.processing = True
        self.busy_label = label
        self.motion.begin_busy()

    def processing_end(self):
        self.processing = False
        self.app.invalidate()

    async def menu(self, page: Page, load: Callable[[], Page] | None = None):
        self.title = page.title
        self.state = MenuState(page)
        self.motion.announce(page.motion if not page.failed else '')
        self.effect_slot = self.motion.effect
        self.motion.clear_metrics()
        self.motion.sync_at = None
        self.motion.dashboard_at = None
        signature = dashboard_signature(page)
        if signature:
            self.motion.dashboard_observe(any(t.isascii() and t.isdigit() for t in signature[0]), True)
        self.body = self.menu_window
        self.app.layout.focus(self.control)
        self.footer = '↑ ↓ Pilih | Enter Konfirmasi | Esc Kembali' + (' | Data otomatis' if load else '')
        self.mode = 'menu'
        self.future = asyncio.get_running_loop().create_future()
        self.app.invalidate()

        async def poll():
            seen = self._realtime.version
            while True:
                delay = voice_refresh_delay(self.state.page if self.state else None, self.interval)
                seen = await self._realtime.wait(seen, delay)
                updated = await asyncio.to_thread(load)
                if self.mode != 'menu':
                    return
                previous = self.state.page
                visible_changed = _visible_page_state(previous) != _visible_page_state(updated)
                if not previous.failed and not updated.failed and previous.title == updated.title:
                    self.motion.observe(metric_values(previous.lines), metric_values(updated.lines))
                else:
                    self.motion.clear_metrics()
                if updated.failed or previous.context != updated.context:
                    self.motion.announce('')
                    self.effect_slot = ''
                old_sig, new_sig = dashboard_signature(previous), dashboard_signature(updated)
                if old_sig is not None and new_sig is not None and previous.context == updated.context:
                    self.motion.dashboard_observe(old_sig[0] != new_sig[0], old_sig[1] != new_sig[1])
                elif new_sig is None or previous.context != updated.context:
                    self.motion.dashboard_at = None
                if visible_changed and not updated.failed:
                    self.motion.synced()
                self.state.update(updated)
                self.title = updated.title
                if visible_changed:
                    self.app.invalidate()

        task = asyncio.create_task(poll()) if load else None
        if task:
            def failed(t):
                if not t.cancelled() and t.exception() is not None and not self.future.done():
                    self.future.set_exception(t.exception())
            task.add_done_callback(failed)
        try:
            return await self.future
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.mode = 'busy'

    async def form(self, title, lines, fields, *, clinics=None, selected=None, notice=''):
        """Form tunggal; Tab berpindah field, pilihan Poli dan tombol.

        Tidak melakukan polling di form. Nilai dikembalikan untuk validasi service.
        """
        self.title = title
        self.footer = ('Tab / Shift+Tab Pindah | Panah Pilih Poli | Enter Pilih | Esc Batal pengisian' if clinics else 'Tab / Shift+Tab Pindah | Enter Pilih | Esc Batal pengisian')
        self.mode = 'form'
        self.motion.announce('')
        self.motion.clear_metrics()
        self.future = asyncio.get_running_loop().create_future()
        areas = [TextArea(text=value, multiline=False, height=1, style='class:field', prompt='  > ', read_only=Condition(lambda: self.mode != 'form'))
                 for _, value in fields]
        def top():
            width = max(4, min(self._content_width()-6, 56))
            # Header pasien berada dalam card formulir yang sama, tanpa border ganda.
            summary = [('class:muted' if style == CARD else style, text)
                       for style, text in lines if style != END_CARD]
            rows = info_rows(summary, width)
            if notice:
                rows.extend([[('class:error', part)] for part in _wrap(notice, width)])
            rows.append([('class:rule', '─' * width)])
            return flatten([_fr_center(row, width) for row in rows])
        # Card formulir terpusat; field dan daftar Poli rata kiri di dalam card.
        items = [Window(FormattedTextControl(top), dont_extend_height=True, wrap_lines=True)]
        for (label, _), area in zip(fields, areas):
            items.extend([Window(FormattedTextControl([('class:muted', label)]), height=1, wrap_lines=True), area])
        radio = None
        if clinics:
            radio = RadioList([(None, 'Pilih Poli...'), *clinics], default=selected, select_on_focus=True,
                              open_character=' ', select_character='❯', close_character=' ', show_scrollbar=False)
            items.extend([Window(FormattedTextControl([('class:muted', 'Poli tujuan')]), height=1), radio])
        def submit():
            self._finish(([a.text for a in areas], radio.current_value if radio else None))
        items.extend([Window(height=1), ActionButton('Periksa / lanjut', handler=submit, width=23),
                      ActionButton('Batal pengisian', handler=lambda: self._finish(None), width=23)])
        def frame_width():
            return max(10, min(self._content_width(), 62))

        pane = ScrollablePane(VSplit([Window(width=2), HSplit(items), Window(width=2)]),
                              width=lambda: Dimension.exact(frame_width()-2),
                              show_scrollbar=False, display_arrows=False)

        def form_height():
            # Batasi tinggi card pada kebutuhan konten, bukan tinggi terminal.
            # Min 0 memungkinkan pane menyusut dan scroll pada layar pendek.
            natural = pane.preferred_height(frame_width()-2, pane.max_available_height).preferred + 2
            return Dimension(min=0, preferred=natural, max=natural)

        card = VSplit([Window(), Frame(pane, width=lambda: Dimension.exact(frame_width())), Window()],
                      height=form_height)
        self.body = HSplit([card, Window(height=Dimension(min=0, preferred=0))])
        self.app.layout.focus(areas[0])
        self.app.invalidate()
        return await self.future

    async def opening(self):
        if not self.motion.enabled:
            return
        self.motion.start()
        self.mode = 'intro'
        self.title = 'Selamat datang'
        self.intro_done = asyncio.Event()
        self._show_status()
        try:
            await asyncio.wait_for(self.intro_done.wait(), INTRO_SECONDS)
        except asyncio.TimeoutError:
            pass
        finally:
            self.mode = 'busy'
            self.intro_done = None

    def run(self, controller, *, show_opening=True):
        async def flow():
            try:
                if show_opening:
                    await self.opening()
                self.mode = 'busy'
                self.title = self.role_label
                self.body = self.menu_window
                self.app.layout.focus(self.control)
                self.app.invalidate()
                await controller()
            except Exception as exc:
                self.app.exit(exception=exc)
            else:
                self.app.exit()
        async def animate():
            previous = None
            while True:
                idle = queue_idle_state(self.state.page.lines) if self.state is not None else ""
                voice = next((v for s, v in self.state.page.lines if s.startswith('voice:')), None) if self.state else None
                # Gelombang 10 fps hanya ketika status PLAYING benar-benar terkonfirmasi.
                # Status menunggu/sintesis cukup memakai animasi titik yang lebih ringan.
                voice_frame = (int(self.motion.clock()/FRAME_SECONDS) if voice == 'Pengumuman sedang diputar'
                               else int(self.motion.clock()/.25) if voice in _VOICE_TRANSIENT
                               else None) if self.motion.enabled else None
                key = (self.motion.frame_key(self.mode, empty=idle=="empty", ready=idle=="ready"),
                       self.motion.spinner() if self.processing else '', voice_frame,
                       pm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else (),
                       dm.frame_key(self.state.page.lines,self.motion) if self.state and self.mode == 'menu' else ())
                if key != previous:
                    self.app.invalidate()
                    previous = key
                await asyncio.sleep(FRAME_SECONDS)

        def start():
            self.motion.start()
            if self.motion.enabled or local_status() is not None:
                self.app.create_background_task(animate())
            self.app.create_background_task(flow())
            self.app.create_background_task(listen_changes(self._realtime))

        return self.app.run(pre_run=start)
