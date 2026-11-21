"""Login satu layar; controller memberi callback autentikasi, tanpa SQL di UI."""
from __future__ import annotations

import asyncio
import os
from time import monotonic

from dotenv import load_dotenv
from ..config import PROJECT_ROOT

from prompt_toolkit.application import Application
from prompt_toolkit.clipboard import DummyClipboard
from prompt_toolkit.filters import Condition
from prompt_toolkit.history import DummyHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import (Dimension, DynamicContainer, HSplit, Layout,
                                   ScrollablePane, VSplit, Window)
from prompt_toolkit.layout.containers import WindowAlign
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import Frame, TextArea
from prompt_toolkit.utils import get_cwidth

from .animations import Motion, LOGO, INTRO_SECONDS, LOGO_REVEAL_SECONDS, reveal
from .ui_theme import STYLE, ActionButton

SUCCESS_HOLD = 1.2
ROLES = {'ADMIN': 'ADMINISTRATOR', 'LOKET': 'PETUGAS LOKET',
         'POLI': 'PETUGAS POLI', 'DOKTER': 'DOKTER'}


def safe_text(value):
    """Nama dari DB adalah teks, bukan escape sequence terminal."""
    return ''.join(c if c.isprintable() else ' ' for c in str(value))


class AuthWorkspace:
    def __init__(self, authenticate, *, opening=True, input=None, output=None,
                 motion_enabled=None, preview=False):
        self.authenticate = authenticate
        self.preview = preview
        if motion_enabled is None:
            load_dotenv(PROJECT_ROOT / '.env', override=False)
            motion_enabled = os.getenv('SIRASA_NO_MOTION', '').strip().lower() not in ('1', 'true', 'yes')
        self.motion = Motion(enabled=motion_enabled)
        self.show_opening = opening and motion_enabled
        self.mode = 'intro' if self.show_opening else 'form'
        self.notice = ''
        self.error_at = None
        self.session = None
        self.started = monotonic()
        self.modal = FormattedTextControl(self._stage_text, focusable=True, show_cursor=False)
        self.stage_window = Window(self.modal, wrap_lines=True, align=WindowAlign.CENTER,
                                   always_hide_cursor=True, dont_extend_height=True)
        busy = Condition(lambda: self.mode != 'form')
        self.username = TextArea(multiline=False, style='class:field',
                                 prompt=lambda: self._prompt(self.username),
                                 read_only=busy, history=DummyHistory())
        self.password = TextArea(multiline=False, password=True, style='class:field',
                                 prompt=lambda: self._prompt(self.password),
                                 read_only=busy, history=DummyHistory())
        self.submit_button = ActionButton('Masuk', handler=self._submit, width=22)
        self.exit_button = ActionButton('Keluar Aplikasi', handler=self._exit, width=22)
        self.form = self._frame(HSplit([
            self._line('LOGIN PETUGAS', 'title'),
            self._line('Masuk menggunakan akun SIRASA', 'muted'),
            Window(char='─', style='class:rule', height=1),
            Window(FormattedTextControl(self._notice_text), wrap_lines=True,
                   dont_extend_height=True, align=WindowAlign.CENTER),
            self._label('Username', self.username), self.username,
            self._label('Password', self.password), self.password,
            Window(height=1), self.submit_button, self.exit_button,
        ]), form=True)
        self.stage = self._frame(self.stage_window)
        self.header = Window(FormattedTextControl(self._header_text),
                             align=WindowAlign.CENTER, dont_extend_height=True,
                             wrap_lines=False, always_hide_cursor=True)
        root = HSplit([self.header,
                       Window(height=Dimension(min=0, preferred=0, weight=1)),
                       DynamicContainer(lambda: self.form if self.mode in ('form', 'busy') else self.stage),
                       Window(height=Dimension(min=0, preferred=0, weight=1)),
                       Window(FormattedTextControl(self._footer), height=1,
                              align=WindowAlign.CENTER, wrap_lines=False)])
        kb = KeyBindings()
        form = Condition(lambda: self.mode == 'form')
        stage = Condition(lambda: self.mode in ('intro', 'success'))
        pending = Condition(lambda: self.mode == 'busy')

        @kb.add('tab', filter=form)
        @kb.add('down', filter=form)
        def next_field(event):
            event.app.layout.focus_next()

        @kb.add('s-tab', filter=form)
        @kb.add('up', filter=form)
        def previous_field(event):
            event.app.layout.focus_previous()

        @kb.add('enter', filter=form & Condition(lambda: self.app.layout.has_focus(self.username)))
        def username_enter(event):
            event.app.layout.focus(self.password)

        @kb.add('enter', filter=form & Condition(lambda: self.app.layout.has_focus(self.password)))
        def password_enter(event):
            self._submit()

        @kb.add('escape', filter=form, eager=True)
        @kb.add('c-c', filter=form, eager=True)
        @kb.add('c-d', filter=form, eager=True)
        def exit_form(event):
            self._exit()

        @kb.add('enter', filter=stage, eager=True)
        @kb.add('escape', filter=stage, eager=True)
        def skip(event):
            self._advance()

        @kb.add('c-c', filter=stage, eager=True)
        def exit_stage(event):
            self._exit()

        # Permintaan yang sedang berjalan tidak boleh dikirim dua kali.
        @kb.add('<any>', filter=pending, eager=True)
        @kb.add('enter', filter=pending, eager=True)
        @kb.add('tab', filter=pending, eager=True)
        @kb.add('escape', filter=pending, eager=True)
        @kb.add('c-c', filter=pending, eager=True)
        def ignore_pending(event):
            pass

        self.app = Application(layout=Layout(root, focused_element=self.modal if self.show_opening else self.username),
                               key_bindings=kb, style=STYLE, full_screen=True,
                               clipboard=DummyClipboard(), input=input, output=output,
                               mouse_support=False)

    def _width(self):
        return max(8, min(60, self.app.output.get_size().columns - 2))

    def _frame(self, body, *, form=False):
        # Isi melebar sampai padding kanan agar judul/tombol benar-benar di tengah.
        body.width = lambda: Dimension.exact(self._width()-6)
        pane = ScrollablePane(VSplit([Window(width=2), body, Window(width=2)]),
                              width=lambda: Dimension.exact(self._width()-2),
                              show_scrollbar=False, display_arrows=False)
        frame = Frame(pane, width=lambda: Dimension.exact(self._width()))
        frame.container.style = lambda: 'class:frame ' + self._frame_style(form)
        def height():
            natural = pane.preferred_height(self._width()-2, pane.max_available_height).preferred + 2
            return Dimension(min=0, preferred=natural, max=natural)
        return VSplit([Window(), frame, Window()], height=height)

    def _frame_style(self, form):
        if form:
            pulse = self.error_at is not None and (not self.motion.enabled or monotonic()-self.error_at < 1.3)
            return 'class:auth-form' + (' class:auth-error' if pulse else '')
        return 'class:auth-success' if self.mode == 'success' else ''

    def _line(self, text, style):
        return Window(FormattedTextControl([(f'class:{style}', text)]),
                      align=WindowAlign.CENTER, wrap_lines=True, dont_extend_height=True)

    def _label(self, text, area):
        return Window(FormattedTextControl(lambda: [('class:number' if self.app.layout.has_focus(area) else 'class:muted', text)]), height=1)

    def _prompt(self, area):
        focused = self.mode == 'form' and self.app.layout.has_focus(area)
        return [('class:number' if focused else 'class:muted', '❯ ' if focused else '  ')]

    def _header_text(self):
        suffix = ' · PREVIEW TANPA DATABASE' if self.preview else ''
        if self.mode == 'intro':
            return [('class:brand', 'S I R A S A' + suffix)]
        size = self.app.output.get_size()
        if self.mode in ('form', 'busy') and size.rows >= 30 and size.columns >= 54:
            art = '\n'.join(reveal(LOGO, 1.0))
            return [('class:brand', '\n' + art + '\n\n'),
                    ('class:muted', 'Sistem Informasi Pelayanan Rawat Jalan' + suffix)]
        return [('class:brand', 'S I R A S A' + suffix + '\n'), ('class:muted', 'Sistem Informasi Pelayanan Rawat Jalan')]

    def _notice_text(self):
        if self.mode == 'busy':
            spinner = self.motion.spinner()
            return [('class:number', (spinner + ' ' if spinner else '') + 'Memverifikasi akun...')]
        if self.notice:
            return [('class:error', self.notice)]
        return [('class:muted', 'Contoh: demo / sirasa-demo' if self.preview else 'Akses khusus petugas terdaftar')]

    def _stage_text(self):
        if self.mode == 'intro':
            fraction = self.motion.fraction(LOGO_REVEAL_SECONDS, intro=True)
            logo = reveal(LOGO, fraction) if self._width()-6 >= max(map(get_cwidth, LOGO)) else ('S I R A S A',)
            return [('class:title', 'SELAMAT DATANG\n\n'),
                    ('class:art', '\n'.join(logo)),
                    ('class:muted', '\n\nSistem Informasi Pelayanan Rawat Jalan\n'),
                    ('class:title', 'Akses Pelayanan Petugas')]
        name = safe_text(self.session.full_name) if self.session else ''
        role = ROLES.get(self.session.role, safe_text(self.session.role)) if self.session else ''
        # Nilai nama tidak dimanipulasi; hanya reveal visual.
        elapsed = monotonic()-self.started
        count = min(len(name), int(len(name)*elapsed/.55)) if self.motion.enabled else len(name)
        return [('class:title', 'AUTENTIKASI BERHASIL\n\n'),
                ('class:checkart', self.motion.confirm_glyph() + '\n\n'),
                ('class:muted', 'Selamat bertugas,\n'),
                ('class:number', name[:count] + ' '*(len(name)-count) + '\n'),
                ('class:title', role + '\n'),
                ('class:success', 'Akses berhasil diverifikasi')]

    def _footer(self):
        if self.mode == 'intro':
            text = 'Enter / Esc Lewati opening'
        elif self.mode == 'success':
            text = 'Enter / Esc Lanjutkan'
        elif self.mode == 'busy':
            text = 'Input terkunci selama verifikasi'
        else:
            text = 'Tab / ↑ ↓ Pindah | Enter Pilih | Esc Keluar'
        return [('class:muted', text)]

    def _advance(self):
        if self.mode == 'intro':
            self.mode = 'form'
            self.app.layout.focus(self.username)
            self.app.invalidate()
        elif self.mode == 'success':
            self.app.exit(result=self.session)

    def _exit(self):
        if self.mode == 'busy':
            return
        self.password.buffer.reset()
        self.app.exit(result=None)

    def _submit(self):
        if self.mode != 'form':
            return
        username, password = self.username.text.strip(), self.password.text
        self.password.buffer.reset()
        if not username or not password:
            self._failure('Username dan password wajib diisi.', focus=self.username if not username else self.password)
            return
        self.mode = 'busy'
        self.notice = ''
        self.error_at = None
        self.motion.begin_busy()
        self.app.invalidate()
        self.app.create_background_task(self._verify(username, password))

    def _failure(self, message, *, focus=None):
        self.mode = 'form'
        self.notice = safe_text(message)
        self.error_at = monotonic()
        self.password.buffer.reset()
        self.app.layout.focus(focus if focus is not None else self.password)
        self.app.invalidate()

    async def _verify(self, username, password):
        try:
            session, error = await asyncio.to_thread(self.authenticate, username, password)
        except Exception:
            # Jangan memunculkan traceback atau detail kredensial pada layar login.
            session, error = None, 'Login gagal karena kesalahan sistem. Coba kembali.'
        finally:
            password = None
        if session is None:
            self._failure(error or 'Username atau password tidak valid.')
            return
        self.session = session
        if not self.motion.enabled:
            self.app.exit(result=session)
            return
        self.mode = 'success'
        self.started = monotonic()
        self.motion.announce('success')
        self.app.layout.focus(self.modal)
        self.app.invalidate()

    async def _animate(self):
        previous = None
        while True:
            if self.mode == 'intro' and monotonic()-self.started >= INTRO_SECONDS:
                self._advance()
            elif self.mode == 'success' and monotonic()-self.started >= SUCCESS_HOLD:
                self._advance()
                return
            key = (self.mode, self._frame_style(True),
                   tuple(self._stage_text()) if self.mode in ('intro', 'success') else (),
                   self.motion.spinner() if self.mode == 'busy' else '')
            if key != previous:
                previous = key
                self.app.invalidate()
            await asyncio.sleep(.1)

    def run(self):
        def start():
            self.started = monotonic()
            self.motion.start()
            if self.motion.enabled:
                self.app.create_background_task(self._animate())
        try:
            return self.app.run(pre_run=start)
        finally:
            self.password.buffer.reset()
