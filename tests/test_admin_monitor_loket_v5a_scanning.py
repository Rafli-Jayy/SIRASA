"""V5G rollback visual: old V5A/V5C scanner-orbit is no longer rendered."""
from datetime import date, timedelta
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.animations import WAVES
from app.ui.admin_components import make_card
from app.ui.admin_monitor import loket_page

DAY=date(2026,11,22)

def loket(state='DIPUTAR', *, ident=1, day=DAY):
    return dict(id=ident,name=f'Loket {ident}',is_active=True,daily_number=8+ident-1,
                category='REGULER',status='DIPANGGIL',service_date=day,voice_state=state)

def page(*items):
    return loket_page(dict(day=DAY,now=None,counters=list(items),groups=[],upcoming=[],blocked=False,attendance=[]),0)

def render(card,frame,width=49):
    title,lines=card
    rows=make_card(title,lines,width,kind='status',voice_wave=frame)
    assert all(get_cwidth(''.join(t for _,t in row))==width for row in rows)
    return '\n'.join(''.join(t for _,t in row) for row in rows),len(rows)

def test_waiting_hadir_is_ripple_without_voice_wave():
    p=page(loket())
    frames=[render(p.cards[2],wave) for wave in WAVES]
    assert len({s for s,_ in frames})>1
    assert all('MENUNGGU HADIR' in s for s,_ in frames)
    assert all('◴' not in s and '▰' not in s and '✓ Audio selesai' not in s for s,_ in frames)
    assert all(not any(w in s for w in WAVES) for s,_ in frames)

def test_other_loket_pending_dots_not_wave():
    p=page(loket(),loket('DIPROSES',ident=2))
    a,_=render(p.cards[2],WAVES[2]); b,_=render(p.cards[3],WAVES[2])
    assert 'MENUNGGU HADIR' in a
    assert 'MENYIAPKAN AUDIO' in b and '▓█████▓' in b
    assert not any(w in b for w in WAVES)
    assert p.card_bands==[(0,),(1,),(2,3)]

def test_old_claim_remains_warning():
    p=page(loket(day=DAY-timedelta(days=1)))
    assert 'PERLU PEMERIKSAAN' in render(p.cards[2],WAVES[1])[0]

@pytest.mark.parametrize('width',[21,38,49,60,80])
def test_static_indicator_no_overflow(width):
    p=page(loket())
    frames=[render(p.cards[2],wave,width) for wave in WAVES]
    assert len({h for _,h in frames})==1
