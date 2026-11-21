"""POLISH-014: spasi hanya di sekitar glyph, efek tipis dan idle terukur."""
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.utils import get_cwidth
import pytest

from app.ui.animations import Motion, LOGO, INTRO_SECONDS, LOGO_REVEAL_SECONDS
from app.ui.loket_workspace import Workspace, info_rows, queue_is_empty
from app.ui.motion_preview import preview_page
from test_loket_workspace_009 import ScreenOutput
from test_loket_motion_011 import Clock
from app.ui.menu_loket import queue_page
from workspace_fakes import info


def body(rows):
    return [''.join(t for _, t in row).strip(' │') for row in rows]


@pytest.mark.parametrize('kind,number', [('call','002'), ('ticket','012')])
def test_spacing_only_around_art(kind,number):
    page=preview_page(kind)
    small=body(info_rows(page.lines,80,tall=False))
    large=body(info_rows(page.lines,80,tall=True))
    idx=large.index(number)
    assert large[idx-1] == large[idx-7] == ''
    assert all('█' in r for r in large[idx-6:idx-1])
    assert large[:idx-7]+large[idx:] == small


@pytest.mark.parametrize('cols,rows',[(100,34),(60,24),(48,18)])
def test_opening_full_logo_and_fallback(cols,rows):
    clock=Clock()
    with create_pipe_input() as pipe:
        v=Workspace('Rafli',input=pipe,output=ScreenOutput(rows,cols))
        v.motion=Motion(clock=clock); v.motion.start(); v.mode='intro'
        clock.now=LOGO_REVEAL_SECONDS+.1
        rendered=''.join(t for _,t in v._status_text()).splitlines()
        card=[r for r in rendered if r.startswith('│')]
        assert all(get_cwidth(r)<=cols for r in rendered)
        assert get_cwidth(card[0]) == get_cwidth(card[-1])
        content=[r[1:-1].strip() for r in card]
        assert content[1]==''
        if cols>=60 and rows>=20:
            assert content[2:8]==[r.strip() for r in LOGO]
            assert content[8]==''
        else:
            assert content[2]=='S I R A S A' and content[3]==''
        assert INTRO_SECONDS-LOGO_REVEAL_SECONDS>=.5


def test_success_glyph_thin_no_blocks_and_static_height():
    c=Clock(); m=Motion(clock=c); m.announce('success'); page=preview_page('success')
    frames=[]
    for t in (0,.25,.5,.7,1.,3.):
        c.now=t
        rows=info_rows(page.lines,80,motion=m,effect=m.active_effect(),effect_slot='success',tall=True)
        assert not any('█' in text for row in rows for _,text in row)
        assert '002' in body(rows)
        frames.append(body(rows))
    assert len({tuple(r) for r in frames})>=4
    assert len({len(r) for r in frames})==1
    assert '✓' in frames[-1]


def test_empty_effect_only_when_no_waiting_and_no_local_patient():
    c=Clock(); m=Motion(clock=c)
    page=preview_page('empty'); assert queue_is_empty(page.lines)
    start=body(info_rows(page.lines,80,motion=m)); c.now=.5
    end=body(info_rows(page.lines,80,motion=m))
    assert start!=end and len(start)==len(end)
    assert 'Menunggu pasien berikutnya' in end
    waiting=queue_page(info(waiting_reguler=2)); assert not queue_is_empty(waiting.lines)
    assert 'Menunggu pasien berikutnya' not in body(info_rows(waiting.lines,80,motion=m))
    m.enabled=False
    first=m.idle_mark(); c.now=10; assert m.idle_mark()==first
