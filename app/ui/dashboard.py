"""Kompatibilitas modul lama; buka ``ui/menu_dashboard.py`` untuk alur yang jelas.

File ini tidak mengandung logika bisnis agar tidak ada dua alur berbeda.
"""
import sys
from importlib import import_module

sys.modules[__name__] = import_module("app.ui.menu_dashboard")
