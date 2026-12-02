"""Compact UI contract, on the actual prompt_toolkit workspaces."""
import pytest
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth

from app.ui.admin_controller import AdminController
from app.ui.admin_preview import PreviewService
from app.ui.admin_workspace import AdminWorkspace
from app.ui.loket_workspace import Workspace, MenuState
from app.ui import menu_loket
from test_admin_workspace_019 import SESSION, View
from test_loket_workspace_009 import ScreenOutput
from workspace_fakes import info, current


def line(row):
    return ''.join(t for _, t in row)


@pytest.mark.parametrize('cols', [60, 80, 120, 160])
def test_loket_dashboard_content_dibatasi(cols):
    with create_pipe_input() as pipe:
        v = Workspace('Petugas fiktif', input=pipe, output=ScreenOutput(40, cols))
        assert v._content_width() == min(cols-2, 90)
        v.state = MenuState(menu_loket.queue_page(info(waiting_reguler=5, current=current())))
        rows, cursor = v._menu_rows()
        rendered = [line(r) for r in rows]
        assert all(get_cwidth(r) <= cols for r in rendered)
        cards = [r.strip() for r in rendered if r.strip().startswith(('┌', '└'))]
        assert cards and all(get_cwidth(r) <= min(cols-2, 90) for r in cards)
        assert '001' in '\n'.join(rendered)
        assert 'Pasien Hadir' in rendered[cursor]
        assert sum('❯' in r for r in rendered) == 1


@pytest.mark.parametrize('cols', [60, 80, 120, 160])
def test_admin_dashboard_content_dibatasi(cols):
    with create_pipe_input() as pipe:
        v = AdminWorkspace('Admin fiktif', input=pipe, output=ScreenOutput(40, cols), motion_enabled=False)
        v.page = AdminController(SESSION, View(), PreviewService()).dashboard()
        v.mode = 'menu'
        pages = v._dashboard_pages()
        assert pages
        rendered = [line(r) for page in pages for r in page]
        assert all(get_cwidth(r) <= cols for r in rendered)
        assert any('┌' in r for r in rendered)
        for row in rendered:
            if '┌' in row and '┐' in row:
                assert get_cwidth(row[row.index('┌'):row.rindex('┐')+1]) <= min(cols-2, 100)
        assert 'Jadwal' in line(v._menu_text())
        assert 'Logout' in line(v._menu_text())
