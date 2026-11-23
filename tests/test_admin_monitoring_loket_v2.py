"""UI Admin Loket V2: status berbasis snapshot, tanpa PostgreSQL atau audio nyata."""
from datetime import date, timedelta
from pathlib import Path
from importlib.util import module_from_spec, spec_from_file_location

import pytest
from prompt_toolkit.utils import get_cwidth

from app.ui.admin_monitor import loket_page, loket_operational_note, loket_substatus
from app.ui.admin_components import make_card, metric_card
from app.ui.admin_workspace import Page
from app.ui.animations import WAVES

DAY = date(2026, 11, 22)


def counter(ident, number, status, voice=None, *, day=DAY, active=True, category='REGULER'):
    return dict(id=ident, name=f'Loket {ident}', is_active=active,
                daily_number=number, category=category if number is not None else None,
                status=status, voice_state=voice, service_date=day if number is not None else None)


def duty(counter_id, state='AKTIF', *, in_shift=True):
    return dict(counter_id=counter_id, role='LOKET', staff=f'Petugas {counter_id}',
                state=state, in_shift=in_shift, assignment_status='TERJADWAL')


def data(*counters, attendance=None):
    return dict(day=DAY, counters=list(counters), attendance=attendance or [],
                groups=[dict(category='REGULER', status='MENUNGGU', count=5),
                        dict(category='PRIORITAS', status='MENUNGGU', count=0)],
                waiting=[], upcoming=[], blocked=False)


def visible(rows):
    return '\n'.join(''.join(value for _,value in row) for row in rows)


def test_summary_keeps_existing_metrics_and_card_positions():
    snap=data(counter(1,8,'DIPANGGIL','MENUNGGU'), counter(2,10,'DILAYANI',category='PRIORITAS'),
              counter(3,None,None),attendance=[duty(1),duty(2),duty(2),duty(3,'ISTIRAHAT')])
    page=loket_page(snap,0)
    assert page.metrics == {'REGULER':5,'PRIORITAS':0,'Ditangguhkan':0}
    assert page.cards[1][0]=='PERKIRAAN ANTREAN SELANJUTNYA'
    assert 'Siap 2' in page.cards[0][1][0]
    assert 'Dipanggil 1' in page.cards[0][1][0]
    assert 'Pendaftaran aktif 1' in page.cards[0][1][0]
    assert [x[0] for x in page.cards[2:]]==['Loket 1','Loket 2']
    assert page.pagination=='Halaman 1/2 · 3 data'
    assert page.choices[0][0]==('page',1)
    assert page.voice_cards=={2,3}  # Animasi TTS dan pendaftaran aktif.
    summary = metric_card(page.cards[0][0],page.card_metrics[0],page.cards[0][1],72)
    assert 'OPERASIONAL' in visible(summary)


@pytest.mark.parametrize('voice_state,expected,pending', [
    ('MENUNGGU', 'Menunggu giliran pengumuman suara',True),
    ('DIPROSES', 'Audio sedang diproses · fase belum pasti',True),
    ('DIPUTAR', '✓ Audio selesai · menunggu keputusan hadir',True),
    ('GAGAL', 'Pengumuman suara gagal',False),
    ('DILEWATI', 'Pengumuman suara dilewati',False),
    (None, 'Status suara tidak terverifikasi',False),
])
def test_voice_labels_do_not_fake_playback(voice_state,expected,pending):
    page=loket_page(data(counter(1,8,'DIPANGGIL',voice_state)),0)
    assert expected in page.cards[2][1][0]
    assert (2 in page.voice_cards) is pending
    rendered=make_card('Loket 1',page.cards[2][1],48,kind='status',voice_wave=WAVES[2] if pending else None)
    text=visible(rendered)
    assert 'DIPANGGIL' not in text  # V5: status bisnis diganti satu label fase.
    assert any(phase in text for phase in ('MENUNGGU', 'AUDIO', 'PANGGILAN', 'DILEWATI', 'GAGAL'))
    assert '▂▄▆█▆▄▂' not in text
    if voice_state == 'MENUNGGU':
        assert '⠄⡀⢀⠠⠐⠈⠁⠂' in text
    elif voice_state == 'DIPROSES':
        assert '▓█████▓' in text
    elif voice_state == 'DIPUTAR':
        assert 'MENUNGGU HADIR' in text and '✓ Audio selesai' not in text


def test_registration_is_not_claimed_as_live_typing():
    page=loket_page(data(counter(2,10,'DILAYANI',voice='DIPROSES',category='PRIORITAS')),0)
    text=visible(make_card('Loket 2',page.cards[2][1],48,kind='status'))
    assert 'PENDAFTARAN AKTIF' in text
    assert 'DILAYANI' not in text
    assert 'Form sedang diisi' not in text
    assert page.voice_cards == {2}  # Shimmer pada proses pendaftaran terverifikasi.


def test_old_claim_has_warning_and_not_counted_as_today():
    old=counter(1,5,'DIPANGGIL','DIPROSES',day=DAY-timedelta(days=1))
    p=loket_page(data(old,attendance=[duty(1)]),0)
    assert p.voice_cards==set()
    assert 'Dipanggil 0' in p.cards[0][1][0]
    assert 'Klaim tanggal lama' in p.cards[2][1][0]
    assert any('KLAIM TANGGAL LAMA' in line for line in p.cards[2][1])


def test_empty_idle_off_shift_and_missing_staff_not_invented():
    d=data(counter(1,None,None,active=True),counter(2,None,None,active=False),
           attendance=[duty(1,'ISTIRAHAT'),duty(2)])
    p=loket_page(d,0)
    assert 'Siap 0' in p.cards[0][1][0]
    assert p.cards[2][1][0]=='Belum ada pasien aktif'
    missing=data(counter(1,1,'DIPANGGIL'))
    del missing['attendance']
    assert 'Siap —' in loket_operational_note(missing)


def test_narrow_card_keeps_substatus_with_wrapping():
    p=loket_page(data(counter(1,8,'DIPANGGIL','DIPROSES')),0)
    rows=make_card('Loket 1',p.cards[2][1],21,kind='status',voice_wave=WAVES[2])
    txt=visible(rows)
    assert 'DIPANGGIL' not in txt
    assert 'MENYIAPKAN' in txt and 'AUDIO' in txt
    assert all(get_cwidth(''.join(x for _,x in row))==21 for row in rows)


def test_page_metadata_default_and_only_monitor_loket_changed():
    page=Page('HALAMAN LAIN')
    assert page.voice_cards==set()


def test_workspace_has_pending_indicator_without_changing_polling():
    source=Path('app/ui/admin_workspace.py').read_text(encoding='utf-8')
    assert 'voice_cards' in source
    assert 'voice_wave=voice_wave' in source
    # Sinkronisasi asli tetap menggunakan async poll; perubahan listener 001C
    # diuji oleh simulasi pemasangan terpisah.
    assert "voice_wave=WAVES" in source
    assert 'async def poll()' in source


def test_static_marker_is_configured_for_motion_off():
    p=loket_page(data(counter(1,8,'DIPANGGIL','MENUNGGU')),0)
    text=visible(make_card('Loket 1',p.cards[2][1],46,kind='status',voice_wave=WAVES[0]))
    assert 'MENUNGGU AUDIO' in text
    assert '⠁⠂⠄⡀⢀⠠⠐⠈' in text
    # Saat motion nonaktif workspace memakai frame statis.
    assert 'if self.motion.enabled else WAVES[0]' in Path('app/ui/admin_workspace.py').read_text(encoding='utf-8')
