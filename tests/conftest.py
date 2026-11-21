"""Fallback Questionary minimal HANYA untuk unit test tanpa terminal interaktif.

Di Windows dengan dependensi asli, modul asli tetap dipakai.
"""
from __future__ import annotations

import sys
import types

try:
    import questionary  # noqa: F401
except ImportError:
    mod = types.ModuleType("questionary")

    class Choice:
        def __init__(self, title, value=None, **kwargs):
            self.title = title
            self.value = value if value is not None else title

    class Prompt:
        def ask(self):
            return None

    def prompt(*args, **kwargs):
        return Prompt()

    mod.Choice = Choice
    mod.Style = lambda *args, **kwargs: None
    mod.select = prompt
    mod.text = prompt
    mod.password = prompt
    mod.confirm = prompt
    sys.modules["questionary"] = mod
