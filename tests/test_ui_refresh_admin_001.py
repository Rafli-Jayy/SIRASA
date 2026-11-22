"""Regresi polling Admin UI-RSP-001 (headless, tanpa PostgreSQL/voice)."""
import asyncio
from types import SimpleNamespace

from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput

from app.ui.admin_workspace import AdminWorkspace, Page


class FakeApp:
    def __init__(self):
        self.layout = SimpleNamespace(focus=lambda _: None)
        self.invalidations = 0

    def invalidate(self):
        self.invalidations += 1


async def until(predicate, timeout=1.0):
    async def poll():
        while not predicate():
            await asyncio.sleep(.005)
    await asyncio.wait_for(poll(), timeout)


def view(interval=0.015):
    workspace = AdminWorkspace(
        'Petugas uji',
        interval=interval,
        motion_enabled=False,
        input=DummyInput(),
        output=DummyOutput(),
    )
    workspace.app = FakeApp()
    return workspace


def test_default_refresh_interval_admin():
    w = AdminWorkspace(
        'Petugas uji',
        motion_enabled=False,
        input=DummyInput(),
        output=DummyOutput(),
    )
    assert w.interval == 1.5


def test_identical_snapshot_does_not_force_redraw():
    async def scenario():
        w = view()
        page = Page('MONITORING', choices=[('back', 'Kembali')], metrics={'Tiket': 2})
        reads = [0]

        def load():
            reads[0] += 1
            return Page('MONITORING', choices=[('back', 'Kembali')], metrics={'Tiket': 2})

        task = asyncio.create_task(w.menu(page, load=load))
        await until(lambda: reads[0] >= 3)
        w.finish('back')
        assert await task == 'back'
        assert reads[0] >= 2
        # Hanya render awal dan saat keluar, bukan setiap polling.
        assert w.app.invalidations == 2

    asyncio.run(scenario())


def test_changed_snapshot_redraws_and_preserves_menu_choice():
    async def scenario():
        w = view()
        reads = [0]
        page = Page('MONITORING', choices=[('a', 'A'), ('b', 'B')], metrics={'Tiket': 2})

        def load():
            reads[0] += 1
            return Page('MONITORING', choices=[('b', 'B'), ('a', 'A')],
                        metrics={'Tiket': 3})

        task = asyncio.create_task(w.menu(page, load=load))
        await asyncio.sleep(0)
        w.index = 1  # Pengguna sedang memilih menu B
        await until(lambda: reads[0] >= 2 and w.page.metrics["Tiket"] == 3)
        assert reads[0] >= 1
        assert w.page.metrics['Tiket'] == 3
        assert w.page.choices[w.index][0] == 'b'
        assert w.app.invalidations == 2  # awal + satu update
        w.finish('back')
        assert await task == 'back'

    asyncio.run(scenario())


def test_error_snapshot_is_displayed_and_can_recover():
    async def scenario():
        w = view()
        reads = [0]
        page = Page('MONITORING', choices=[('back', 'Kembali')])

        def load():
            reads[0] += 1
            if reads[0] == 1:
                return Page('MONITORING TIDAK TERSEDIA', error=True,
                            notice='Koneksi gagal', choices=[('back', 'Kembali')])
            return Page('MONITORING', choices=[('back', 'Kembali')])

        task = asyncio.create_task(w.menu(page, load=load))
        await until(lambda: reads[0] >= 2 and w.app.invalidations >= 3)
        assert reads[0] >= 2
        assert not w.page.error
        assert w.app.invalidations >= 3  # awal + error + recovery
        w.finish('back')
        assert await task == 'back'

    asyncio.run(scenario())
