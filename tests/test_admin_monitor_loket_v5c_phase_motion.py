"""V5G: classic V4A animation model, minimal V5 card and unchanged listener."""
from datetime import date,timedelta
import inspect
import pytest
from prompt_toolkit.utils import get_cwidth
from app.services.admin_monitor_service import annotate_voice_playback
from app.ui.admin_components import (LOKET_FRAME_SECONDS, loket_animation_kind,
    loket_motion_signature, make_card)
from app.ui.admin_monitor import loket_page
from app.ui.admin_workspace import Page,AdminWorkspace
from app.ui.animations import WAVES
import app.ui.admin_workspace as ws
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.data_structures import Size

DAY=date(2026,11,22)

def snapshot(status='DIPANGGIL',voice='DIPUTAR',*,staff='AKTIF',service_date=DAY):
    c=dict(id=1,name='Loket 1',daily_number=8 if status else None,
           category='REGULER' if status else None,status=status,voice_state=voice,
           voice_tts_id=41,service_date=service_date if status else None,is_active=True)
    attendance=[dict(counter_id=1,role='LOKET',staff='Petugas Fiktif',state=staff,
                     in_shift=True,assignment_status='TERJADWAL')]
    return loket_page(dict(day=DAY,now=None,counters=[c],groups=[],upcoming=[],
                           blocked=False,attendance=attendance),0)

def render(p,at,width=49,voice_wave=None):
    title,lines=p.cards[2]
    rows=make_card(title,lines,width,kind='status',motion_time=at,
                   voice_wave=voice_wave if voice_wave is not None else WAVES[0])
    assert all(get_cwidth(''.join(t for _,t in row))==width for row in rows)
    return '\n'.join(''.join(t for _,t in r) for r in rows),len(rows)

@pytest.mark.parametrize('status,voice,staff,phase,kind,indicator',[
    (None,None,'AKTIF','SIAP MELAYANI','ready_rails','━━────────────━━'),
    (None,None,'ISTIRAHAT','BELUM SIAP','unready_fade','(((◉)))'),
    ('DIPANGGIL','DIPUTAR','AKTIF','MENUNGGU HADIR','waiting_ripple','─────◎─────'),
    ('DIPANGGIL','MENUNGGU','AKTIF','MENUNGGU AUDIO','pending_braille','⠁⠂⠄⡀⢀⠠⠐⠈'),
    ('DIPANGGIL','DIPROSES','AKTIF','MENYIAPKAN AUDIO','preparing_morph','░▒▓█▓▒░'),
    ('DILAYANI',None,'AKTIF','PENDAFTARAN AKTIF','registering_chevron','≫≫──────────────'),
    ('DIPANGGIL','GAGAL','AKTIF','AUDIO GAGAL','audio_failed_collapse','(((×)))'),
    ('DIPANGGIL','DILEWATI','AKTIF','AUDIO DILEWATI','audio_skipped_ripple','◉ ◎ ◌ ◌'),
    ('DIPANGGIL',None,'AKTIF','PANGGILAN AKTIF',None,'—'),
])
def test_each_phase_matches_v4a_model(status,voice,staff,phase,kind,indicator):
    p=snapshot(status,voice,staff=staff)
    assert loket_animation_kind(p.cards[2][1])==kind
    a,ah=render(p,.01);b,bh=render(p,(LOKET_FRAME_SECONDS[kind]+.01) if kind else .11)
    assert ah==bh==10 and phase in a and phase in b and indicator in a
    assert (a!=b) == (kind is not None)
    assert '✓ Audio selesai' not in a
    assert not any(legacy in a for legacy in ('◴','◇','▰'))
    assert 'Fasilitas aktif' in a and 'Petugas Fiktif' in a

@pytest.mark.parametrize('status,voice',[(None,None),('DIPANGGIL','DIPUTAR'),('DIPANGGIL','GAGAL')])
def test_idle_and_completed_have_distinct_non_voice_motion(status,voice):
    p=snapshot(status,voice)
    kind=loket_animation_kind(p.cards[2][1])
    a=render(p,0)[0]; b=render(p,LOKET_FRAME_SECONDS[kind])[0]
    assert a != b and not any(wave in a for wave in WAVES)


def test_audio_playing_wave_requires_verified_speaker():
    row=dict(id=1,name='Loket 1',daily_number=8,category='REGULER',status='DIPANGGIL',
             voice_state='DIPROSES',voice_tts_id=41,service_date=DAY,is_active=True)
    annotate_voice_playback([row],dict(fresh=False,phase='PLAYING',event_id=41),DAY)
    p=loket_page(dict(day=DAY,now=None,counters=[row],groups=[],upcoming=[],blocked=False,attendance=[]),0)
    assert loket_animation_kind(p.cards[2][1])=='preparing_morph'
    assert 'MEMANGGIL PASIEN' not in render(p,0)[0]
    annotate_voice_playback([row],dict(fresh=True,phase='PLAYING',event_id=41),DAY)
    p=loket_page(dict(day=DAY,now=None,counters=[row],groups=[],upcoming=[],blocked=False,attendance=[]),0)
    assert loket_animation_kind(p.cards[2][1])=='wave'
    a,_=render(p,0,voice_wave=WAVES[0]);b,_=render(p,.1,voice_wave=WAVES[1])
    assert 'MEMANGGIL PASIEN' in a and a!=b and WAVES[0] in a and WAVES[1] in b


def test_old_claim_does_not_animate():
    p=snapshot('DIPANGGIL','DIPUTAR',service_date=DAY-timedelta(days=1))
    assert loket_animation_kind(p.cards[2][1]) is None
    assert render(p,0)[0]==render(p,3)[0]
    assert 'PERLU PEMERIKSAAN' in render(p,0)[0]

@pytest.mark.parametrize('width',[21,28,38,49,60,80])
def test_layout_dimensions_stable(width):
    for p in [snapshot(None,None),snapshot('DIPANGGIL','DIPUTAR'),
              snapshot('DIPANGGIL','MENUNGGU'),snapshot('DILAYANI',None)]:
        heights={render(p,t,width)[1] for t in [0,.1,.25,1.2]}
        assert len(heights)==1

def test_motion_signature_only_animated_fases():
    p=snapshot(None,None)
    assert loket_motion_signature(p.cards,p.card_kinds,0)==((2,'ready_rails',0),)
    p=snapshot('DIPANGGIL','DIPUTAR')
    assert loket_motion_signature(p.cards,p.card_kinds,0)==((2,'waiting_ripple',0),)
    p=snapshot('DIPANGGIL','MENUNGGU')
    assert loket_motion_signature(p.cards,p.card_kinds,0)==((2,'pending_braille',0),)
    assert loket_motion_signature(p.cards,p.card_kinds,.51)==((2,'pending_braille',1),)
    other=Page('LAIN',cards=[('LAIN',['001 · REGULER · DIPANGGIL'])],card_kinds={0:'status'})
    assert loket_motion_signature(other.cards,other.card_kinds,1)==()

def test_workspace_listener_unmodified():
    assert 'listen_changes(self._realtime)' in inspect.getsource(AdminWorkspace.run)


def test_motion_disabled_freezes_dots(monkeypatch):
    v=AdminWorkspace('Admin',input=DummyInput(),output=DummyOutput(),motion_enabled=False)
    class Out:
        def get_size(self): return Size(rows=35,columns=100)
    v.app.output=Out();v.page=snapshot('DIPANGGIL','MENUNGGU')
    monkeypatch.setattr(ws,'monotonic',lambda:0.0)
    a='\n'.join(''.join(t for _,t in row) for row in v._rows()[0])
    monkeypatch.setattr(ws,'monotonic',lambda:1.3)
    b='\n'.join(''.join(t for _,t in row) for row in v._rows()[0])
    assert a==b
