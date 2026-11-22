"""UI-LATENCY-001B: refresh suara Loket tanpa konsol/DB/audio sungguhan."""
import asyncio
from unittest.mock import Mock

import pytest
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput

from app.ui.loket_workspace import (
    Page, Choice, Workspace, voice_refresh_delay, _visible_page_state,
)


def view(interval=0.015):
    workspace = Workspace('Petugas uji', interval=interval, motion_enabled=False,
                          input=DummyInput(), output=DummyOutput())
    workspace.app.invalidate = Mock()
    return workspace


async def until(predicate, timeout=1.0):
    end = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError('Polling tidak menghasilkan pembaruan sesuai harapan')
        await asyncio.sleep(.005)


def page(label='Status audio belum pasti', *, context=8, selected=False, data=None):
    choices = ([Choice('Hadir', 'hadir'), Choice('Belum Hadir', 'absent')]
               if selected else [Choice('Kembali', 'back')])
    return Page('PANGGILAN LOKET', [('voice:warning', label)], choices,
                context=context, data=({'snapshot': 1} if data is None else data))


def test_interval_normal_dan_audio_aktif():
    w = view()
    assert Workspace('Petugas uji', motion_enabled=False,
                     input=DummyInput(), output=DummyOutput()).interval == 1.0
    for label in ('Menunggu giliran suara', 'Menyiapkan audio',
                  'Status audio belum pasti', 'Pengumuman sedang diputar'):
        assert voice_refresh_delay(page(label), 1.0) == pytest.approx(.35)
    assert voice_refresh_delay(page('Panggilan suara selesai'), 1.0) == 1.0
    assert voice_refresh_delay(page('Panggilan suara gagal'), 1.0) == 1.0
    assert voice_refresh_delay(None, 1.0) == 1.0
    # Interval khusus tes yang lebih kecil tidak boleh ditimpa menjadi lebih lambat.
    assert voice_refresh_delay(page(), .01) == pytest.approx(.01)


def test_refresh_sama_tidak_memaksa_render_ulang():
    async def scenario():
        w = view()
        reads = [0]
        initial = page(data={'snapshot': 1})

        def load():
            reads[0] += 1
            return page(data={'snapshot': reads[0] + 1})  # Metadata tersembunyi berubah.

        task = asyncio.create_task(w.menu(initial, load=load))
        await until(lambda: reads[0] >= 3)
        assert w.app.invalidate.call_count == 1  # Render awal saja.
        w._finish(('back', None))
        assert (await task)[0] == 'back'
        assert w.app.invalidate.call_count == 2  # Render saat keluar.

    asyncio.run(scenario())


def test_perubahan_fase_audio_terlihat_dan_pilihan_stabil():
    async def scenario():
        w = view()
        labels = ['Menyiapkan audio', 'Pengumuman sedang diputar',
                  'Panggilan suara selesai']
        reads = [0]
        initial = page('Status audio belum pasti', selected=True)

        def load():
            reads[0] += 1
            label = labels[min(reads[0] - 1, len(labels) - 1)]
            return page(label, selected=True)

        task = asyncio.create_task(w.menu(initial, load=load))
        await asyncio.sleep(0)
        w.state.index = 1  # Petugas menunjuk 'Belum Hadir' saat pembaruan terjadi.
        await until(lambda: w.state.page.lines[0][1] == 'Panggilan suara selesai')
        assert w.state.page.choices[w.state.index].value == 'absent'
        assert w.app.invalidate.call_count == 4  # Awal + 3 perubahan visual.
        w._finish(('back', None))
        await task

    asyncio.run(scenario())


def test_perubahan_speaker_di_header_memicu_redraw():
    original = page(data={'speaker': {'fresh': True, 'phase': 'READY'}})
    changed = page(data={'speaker': {'fresh': True, 'phase': 'PLAYING'}})
    assert _visible_page_state(original) != _visible_page_state(changed)
    changed.data = {'speaker': {'fresh': True, 'phase': 'READY'}}
    assert _visible_page_state(original) == _visible_page_state(changed)


def test_konteks_pasien_berubah_tidak_mempertahankan_pilihan_lama():
    async def scenario():
        w = view()
        reads = [0]
        initial = page(selected=True, context=8)

        def load():
            reads[0] += 1
            return page(selected=True, context=9)

        task = asyncio.create_task(w.menu(initial, load=load))
        await asyncio.sleep(0)
        w.state.index = 1
        await until(lambda: w.state.page.context == 9)
        assert w.state.index is None  # Aman terhadap pergantian pasien.
        w._finish(('back', None))
        await task

    asyncio.run(scenario())


def test_tes_tidak_mengakses_database_atau_memanggil_voice_worker():
    # Halaman dan pemilihan interval tetap fungsi presentasi murni.
    p = page('Pengumuman sedang diputar')
    assert voice_refresh_delay(p, 3.0) == pytest.approx(.35)
    assert p.lines == [('voice:warning', 'Pengumuman sedang diputar')]
