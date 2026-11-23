"""UI-ADMIN-LOKET-V4: bentuk awal terjaga, fase nyata, animasi tanpa status palsu."""
from datetime import date, datetime, timedelta

import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_monitor import loket_page
from app.ui.admin_components import make_card
from app.ui.animations import WAVES

DAY = date(2026, 11, 22)
NOW = datetime(2026, 11, 22, 15, 0)


def counter(status='DIPANGGIL', voice='DIPUTAR', *, index=1, when=DAY):
    return dict(id=index,name=f'Loket {index}',is_active=True,status=status,
                daily_number=8+index-1,category='REGULER',service_date=when,
                voice_state=voice,last_call_type='AWAL',
                last_called_at=NOW-timedelta(minutes=1),
                registration_started_at=NOW-timedelta(minutes=3))


def snapshot(*counters):
    return dict(day=DAY,now=NOW,counters=list(counters),groups=[],upcoming=[],blocked=False,
                attendance=[dict(counter_id=c['id'],role='LOKET',state='AKTIF',
                    in_shift=True,assignment_status='TERJADWAL',staff=f"Petugas {c['id']}")
                    for c in counters])


def content(rows):
    return '\n'.join(''.join(t for _,t in row) for row in rows)


def card(page, index=2, width=48, frame=WAVES[0]):
    name, lines = page.cards[index]
    return make_card(name,lines,width,kind='status',voice_wave=frame)


def test_original_structure_kept_two_cards_and_menu():
    p=loket_page(snapshot(counter(index=1),counter('DILAYANI',index=2)),0)
    assert p.card_bands==[(0,),(1,),(2,3)]
    assert p.cards[0][0].startswith('ANTREAN LOKET')
    assert p.cards[1][0]=='PERKIRAAN ANTREAN SELANJUTNYA'
    assert [title for title,_ in p.cards[2:]]==['Loket 1','Loket 2']
    assert (('loket_detail',1),'Rincian Loket 1') in p.choices
    assert p.metrics=={'REGULER':0,'PRIORITAS':0,'Ditangguhkan':0}


@pytest.mark.parametrize('status,voice,phase,description,animated',[
    ('DIPANGGIL','MENUNGGU','MENUNGGU AUDIO','⠁⠂⠄⡀⢀⠠⠐⠈',True),
    ('DIPANGGIL','DIPROSES','MENYIAPKAN AUDIO','░▒▓█▓▒░',True),
    ('DIPANGGIL','DIPUTAR','MENUNGGU HADIR','─────◎─────',True),
    ('DIPANGGIL','GAGAL','AUDIO GAGAL','(((×)))',False),
    ('DIPANGGIL','DILEWATI','AUDIO DILEWATI','◉ ◎ ◌ ◌',False),
    ('DIPANGGIL',None,'PANGGILAN AKTIF','—',False),
    ('DILAYANI',None,'PENDAFTARAN AKTIF','≫≫──────────────',True),
])
def test_phase_observes_real_status(status,voice,phase,description,animated):
    p=loket_page(snapshot(counter(status,voice)),0)
    assert (2 in p.voice_cards)==animated
    text=content(card(p))
    assert phase in text
    assert description in text
    assert 'Form sedang diisi' not in text
    if voice=='DIPROSES':
        assert '▂▄▆█▆▄▂' not in text


def test_waiting_and_registration_are_different_motions():
    waiting=loket_page(snapshot(counter(voice='MENUNGGU')),0)
    finished=loket_page(snapshot(counter(voice='DIPUTAR')),0)
    registering=loket_page(snapshot(counter('DILAYANI')),0)
    waiting1=content(card(waiting,frame=WAVES[0]))
    waiting2=content(card(waiting,frame=WAVES[2]))
    finished1=content(card(finished,frame=WAVES[0]))
    finished2=content(card(finished,frame=WAVES[2]))
    registering1=content(card(registering,frame=WAVES[0]))
    registering2=content(card(registering,frame=WAVES[2]))
    assert waiting1!=waiting2 and '⠁⠂⠄⡀⢀⠠⠐⠈' in waiting1 and '⠄⡀⢀⠠⠐⠈⠁⠂' in waiting2
    assert finished1!=finished2 and 'MENUNGGU HADIR' in finished1
    assert registering1!=registering2 and '≫≫──────────────' in registering1 and '────≫≫──────────' in registering2
    assert '▂▄▆█▆▄▂' not in registering1


@pytest.mark.parametrize('width',[21,28,38,48,49,58,78])
def test_centered_border_stays_intact_and_no_overflow(width):
    p=loket_page(snapshot(counter(),counter('DILAYANI', index=2)),0)
    for n in [2,3]:
        rows=card(p,n,width)
        assert all(get_cwidth(''.join(t for _,t in row))==width for row in rows)
        t=content(rows)
        assert t.startswith('┌') and t.endswith('┘')
        assert 'Fasilitas aktif' in t
        assert 'Petugas' in t
        assert t.count('├')==1


def test_no_voice_wave_for_stale_and_idle():
    stale=counter('DIPANGGIL','DIPUTAR',when=DAY-timedelta(days=1))
    p=loket_page(snapshot(stale),0)
    assert not p.voice_cards
    assert 'PERLU PEMERIKSAAN' in content(card(p))
    idle=counter(None,None)
    idle.update(daily_number=None,service_date=None,category=None)
    p=loket_page(snapshot(idle),0)
    assert not p.voice_cards
    assert 'SIAP MELAYANI' in content(card(p))


def test_static_first_frame_suitable_for_motion_off():
    p=loket_page(snapshot(counter('DILAYANI')),0)
    a=content(card(p,frame=WAVES[0]))
    b=content(card(p,frame=WAVES[0]))
    assert a==b and 'PENDAFTARAN AKTIF' in a
