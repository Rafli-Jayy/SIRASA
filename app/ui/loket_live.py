"""Menu Loket yang diperbarui saat menunggu input. Tidak menjalankan aksi layanan.

Questionary tetap dipakai untuk formulir dan konfirmasi. Prompt toolkit (mesin
input Questionary) dipakai langsung di menu dinamis agar pilihan dan informasi
bisa berubah dalam satu render, tanpa Rich mencetak dari thread lain.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable

from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl


@dataclass
class MenuFrame:
    info: Any
    lines: list[str]
    choices: list
    context: Any = None


class MenuState:
    def __init__(self, frame: MenuFrame):
        self.frame = frame
        self.index = 0 if frame.choices else None

    def update(self, frame: MenuFrame) -> None:
        """Jangan pindahkan kursor ke aksi berbeda jika pilihan lama hilang."""
        previous = self.frame
        value = previous.choices[self.index].value if self.index is not None else None
        self.frame = frame
        if previous.context != frame.context:
            self.index = None
        else:
            self.index = next((i for i, c in enumerate(frame.choices)
                               if c.value == value), None)

    def move(self, step: int) -> None:
        size = len(self.frame.choices)
        if size:
            self.index = ((self.index + step) % size if self.index is not None
                          else (0 if step > 0 else size - 1))

    def selection(self):
        if self.index is not None:
            return self.frame.choices[self.index].value, self.frame.info
        return None


def select_live(prompt: str, initial: MenuFrame, load: Callable[[], MenuFrame],
                *, interval: float = 3.0, style=None, input=None, output=None):
    """Poll satu kali per interval, tidak paralel; berhenti ketika menu keluar.

    `load` hanya membaca data. Tidak ada auto-call, auto-check-in atau reset.
    Fungsi load dipanggil di thread agar keyboard tetap responsif. Render dan
    perubahan state hanya di event loop UI. Exception diteruskan ke pemanggil.
    """
    state = MenuState(initial)
    bindings = KeyBindings()

    def fragments():
        result = [('class:instruction', line + '\n') for line in state.frame.lines]
        result.append(('class:question', '\n' + prompt + '\n'))
        for i, choice in enumerate(state.frame.choices):
            selected = i == state.index
            result.append(('class:highlighted' if selected else '',
                           ('> ' if selected else '  ') + str(choice.title) + '\n'))
        result.append(('class:instruction', 'Panah ↑ ↓ · Enter · Esc kembali'))
        return result

    @bindings.add('up')
    def up(event):
        state.move(-1)

    @bindings.add('down')
    def down(event):
        state.move(1)

    @bindings.add('enter')
    def enter(event):
        selection = state.selection()
        if selection is not None:
            event.app.exit(result=selection)

    @bindings.add('escape')
    @bindings.add('c-c')
    def cancel(event):
        event.app.exit(result=(None, state.frame.info))

    async def poll():
        while True:
            await asyncio.sleep(interval)
            try:
                frame = await asyncio.to_thread(load)
            except Exception as exc:
                # Gagal membaca: jangan menawarkan aksi berdasarkan data lama.
                if app.is_running:
                    app.exit(exception=exc)
                return
            state.update(frame)
            app.invalidate()

    app = Application(layout=Layout(Window(FormattedTextControl(fragments),
                                            dont_extend_height=True, wrap_lines=True,
                                            always_hide_cursor=True)),
                      key_bindings=bindings, style=style, full_screen=False,
                      erase_when_done=True, input=input, output=output)
    return app.run(pre_run=lambda: app.create_background_task(poll()))
