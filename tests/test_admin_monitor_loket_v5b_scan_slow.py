"""V5H regression: animasi fase baru, perbedaan audio dan layout tetap aman."""
from datetime import date
import pytest
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.data_structures import Size
from prompt_toolkit.input import DummyInput
from prompt_toolkit.output import DummyOutput
from app.ui.admin_components import LOKET_FRAME_SECONDS, make_card
from app.ui.admin_monitor import loket_page
from app.ui.admin_workspace import AdminWorkspace
import app.ui.admin_workspace as ws

DAY=date(2026,11,22)

def snapshot(*,ready=False,state='DIPUTAR'):
    c=dict(id=1,name='Loket 1',is_active=True,daily_number=None if ready else 8,
           category=None if ready else 'REGULER',status=None if ready else 'DIPANGGIL',
           service_date=None if ready else DAY,voice_state=state)
    attendance=[dict(counter_id=1,staff='Petugas',state='AKTIF',role='LOKET',
                     in_shift=True,assignment_status='TERJADWAL')]
    return loket_page(dict(day=DAY,now=None,groups=[],upcoming=[],blocked=False,
                           counters=[c],attendance=attendance),0)

def view(ready=False,state='DIPUTAR',motion_enabled=True):
    v=AdminWorkspace('Admin',input=DummyInput(),output=DummyOutput(),motion_enabled=motion_enabled)
    class Out:
        def get_size(self):return Size(rows=35,columns=100)
    v.app.output=Out();v.page=snapshot(ready=ready,state=state);v.live=False
    return v

def visible(rows):return '\n'.join(''.join(t for _,t in row) for row in rows)

def test_final_animations_clock_and_no_old_orbit():
    assert LOKET_FRAME_SECONDS['pending_braille']==.5
    assert LOKET_FRAME_SECONDS['registering_chevron']==.45
    assert 'orbit' not in LOKET_FRAME_SECONDS
    assert 'diamond' not in LOKET_FRAME_SECONDS
    p=snapshot(state='DIPROSES');title,lines=p.cards[2]
    a=visible(make_card(title,lines,49,kind='status',motion_time=.01))
    b=visible(make_card(title,lines,49,kind='status',motion_time=.51))
    assert a!=b and '░▒▓█▓▒░' in a and '▒▓███▓▒' in b

@pytest.mark.parametrize('width',[21,28,38,49,60,80])
def test_ripple_hadir_constant_height(width):
    p=snapshot();title,lines=p.cards[2]
    cards=[make_card(title,lines,width,kind='status',motion_time=t) for t in [0,.1,.9,4]]
    assert len({visible(x) for x in cards})>1
    assert len({len(x) for x in cards})==1
    assert all(get_cwidth(''.join(t for _,t in row))==width for f in cards for row in f)

def test_workspace_ready_and_finished_move(monkeypatch):
    for ready in [True,False]:
        v=view(ready=ready)
        def draw(t):
            monkeypatch.setattr(ws,'monotonic',lambda:t)
            return visible(v._rows()[0])
        assert draw(.1)!=draw(.9)
    assert 'SIAP MELAYANI' in visible(view(ready=True)._rows()[0])

def test_workspace_motion_pending_dots(monkeypatch):
    v=view(state='DIPROSES')
    monkeypatch.setattr(ws,'monotonic',lambda:0.0)
    a=visible(v._rows()[0])
    monkeypatch.setattr(ws,'monotonic',lambda:.51)
    b=visible(v._rows()[0])
    assert a!=b and '░▒▓█▓▒░' in a and '▒▓███▓▒' in b
    v=view(state='DIPROSES',motion_enabled=False)
    monkeypatch.setattr(ws,'monotonic',lambda:0)
    a=visible(v._rows()[0]);monkeypatch.setattr(ws,'monotonic',lambda:3)
    assert a==visible(v._rows()[0])
