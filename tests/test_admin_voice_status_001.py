"""ADMIN-VOICE-002/V2: status TTS tidak boleh mengaku PLAYING hanya dari DIPROSES."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.repositories import admin_monitor_repo as repo
from app.ui.admin_monitor import loket_page
from app.ui.admin_components import make_card
from app.ui.admin_workspace import Page

DAY = date(2026, 11, 22)


def snapshot(*, status='DIPANGGIL', voice_state='DIPROSES', number=2, day=DAY):
    return dict(day=DAY, groups=[], upcoming=[], blocked=False, attendance=[], counters=[
        dict(id=2, name='Loket 2', is_active=True, status=status, voice_state=voice_state,
             daily_number=number, category='REGULER', service_date=day)])


@pytest.mark.parametrize('voice_state,pending', [
    ('MENUNGGU',True), ('DIPROSES',True), ('DIPUTAR',True),
    ('GAGAL',False), ('DILEWATI',False), (None,False),
])
def test_voice_pending_is_not_playback(voice_state, pending):
    page=loket_page(snapshot(voice_state=voice_state),0)
    assert page.cards[2][1][0].startswith('002 · REGULER · DIPANGGIL · ')
    assert (2 in page.voice_cards) == pending  # DIPUTAR = scanning MENUNGGU HADIR, bukan playback.
    assert page.card_kinds[2]=='status'


@pytest.mark.parametrize('kwargs', [
    {'status':'DILAYANI','voice_state':'DIPROSES'},
    {'day':DAY-timedelta(days=1),'voice_state':'DIPROSES'},
    {'number':None,'status':None,'voice_state':'DIPROSES'},
])
def test_no_voice_animation_for_inactive_claims(kwargs):
    page=loket_page(snapshot(**kwargs),0)
    assert page.voice_cards == ({2} if kwargs.get('status') == 'DILAYANI' else set())


def test_status_colors_and_wave_use_existing_theme_classes():
    rows=make_card('Loket 2',['002 · REGULER · DIPANGGIL','Fasilitas aktif'],48,
                   kind='status',voice_wave='▂▄▆█▆▄▂')
    visible='\n'.join(''.join(t for _,t in row) for row in rows)
    assert 'DIPANGGIL  ▂▄▆█▆▄▂' in visible
    assert any(style=='class:warning' and txt=='DIPANGGIL' for row in rows for style,txt in row)
    assert any(style=='class:number' and txt=='▂▄▆█▆▄▂' for row in rows for style,txt in row)
    no_wave=make_card('Loket 2',['002 · REGULER · DIPANGGIL'],48,kind='status')
    assert not any('▂▄▆' in t for row in no_wave for _,t in row)
    served=make_card('Loket 2',['002 · REGULER · DILAYANI'],48,kind='status')
    assert any(style=='class:success' and txt.strip()=='DILAYANI' for row in served for style,txt in row)


def test_narrow_card_wraps_wave_without_clipping():
    rows=make_card('Loket',['002 · PRIORITAS · DIPANGGIL'],21,kind='status',voice_wave='▂▄▆█▆▄▂')
    visible='\n'.join(''.join(t for _,t in row) for row in rows)
    assert 'DIPANGGIL' in visible and '▂▄▆█▆▄▂' in visible
    assert all(len(''.join(t for _,t in row))==21 for row in rows)


def test_page_default_keeps_other_admin_pages_compatible():
    assert Page('LAINNYA').voice_cards==set()


class Cursor:
    def __init__(self,log):self.log=log;self.description=[];self.data=[]
    def __enter__(self):return self
    def __exit__(self,*_):return False
    def execute(self,sql,params=()):
        self.log.append((sql,params))
        assert sql.lstrip().upper().startswith('SELECT')
        if 'FROM sirasa.counters c' in sql:
            names=('id','name','is_active','status','daily_number','category','service_date','voice_state')
            self.description=[SimpleNamespace(name=n) for n in names]
            self.data=[(2,'Loket 2',True,'DIPANGGIL',2,'REGULER',DAY,'DIPROSES')]
        else:self.description=[];self.data=[]
    def fetchall(self):return self.data


class Connection:
    def __init__(self):self.log=[]
    def cursor(self):return Cursor(self.log)


def test_repo_readonly_parameterized_current_voice():
    conn=Connection()
    result=repo.loket(conn,DAY)
    assert result['counters'][0]['voice_state']=='DIPROSES'
    sql,params=conn.log[0]
    assert 'LEFT JOIN LATERAL' in sql and 'sirasa.tts_events' in sql
    assert 'ce.cycle_number=q.call_cycles' in sql
    assert params==(DAY,)
