"""Regresi V3: dashboard Admin Loket ringkas, fakta tercatat dan lebar stabil."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from prompt_toolkit.utils import get_cwidth

from app.ui.admin_monitor import loket_page, loket_live_activity
from app.ui.admin_components import make_card, metric_card
from app.repositories import admin_monitor_repo as repo

DAY = date(2026, 11, 22)
NOW = datetime(2026, 11, 22, 15, 0, 0)


def data():
    return dict(
        day=DAY, now=NOW,
        counters=[
            dict(id=1, name='Loket 1', is_active=True, status='DIPANGGIL',
                 daily_number=8, category='REGULER', service_date=DAY,
                 voice_state='DIPUTAR', last_called_at=NOW-timedelta(seconds=82),
                 last_call_type='AWAL'),
            dict(id=2, name='Loket 2', is_active=True, status='DILAYANI',
                 daily_number=13, category='PRIORITAS', service_date=DAY,
                 voice_state=None, registration_started_at=NOW-timedelta(seconds=189)),
        ],
        attendance=[
            dict(counter_id=1, staff='Raka Saputra', state='AKTIF', role='LOKET',
                 in_shift=True, assignment_status='TERJADWAL'),
            dict(counter_id=2, staff='Rafli Wijaya', state='AKTIF', role='LOKET',
                 in_shift=True, assignment_status='TERJADWAL'),
        ],
        groups=[dict(category='REGULER', status='MENUNGGU', count=5)],
        upcoming=[], blocked=False,
    )


def visible(rows):
    return '\n'.join(''.join(part for _,part in row) for row in rows)


def test_operational_cards_and_summary_return_to_original_bands():
    page=loket_page(data(),0)
    assert page.card_bands[:3] == [(0,), (1,), (2,3)]
    assert page.cards[1][0] == 'PERKIRAAN ANTREAN SELANJUTNYA'
    assert page.metrics == {'REGULER':5,'PRIORITAS':0,'Ditangguhkan':0}
    card1=' '.join(page.cards[2][1])
    card2=' '.join(page.cards[3][1])
    assert 'Panggilan awal · 14:58:38 WIB' in card1
    assert 'Durasi: 1 menit' in card1
    assert 'Mulai daftar · 14:56:51 WIB' in card2
    assert 'Durasi: 3 menit' in card2
    assert 'Form sedang diisi' not in card2


@pytest.mark.parametrize('width', [21, 28, 38, 48, 49, 58, 78])
def test_every_card_border_stays_intact_and_long_text_wraps(width):
    page=loket_page(data(),0)
    for i in (2,3):
        rows=make_card(page.cards[i][0], page.cards[i][1], width, kind='status')
        assert rows[0][0][1].startswith('┌')
        assert rows[-1][0][1].startswith('└')
        assert all(get_cwidth(''.join(text for _,text in row)) == width for row in rows)
        assert 'menit' not in visible(rows)  # Detail waktu tidak di card utama.
        assert ('Raka Saputra' if i == 2 else 'Rafli Wijaya') in visible(rows) or width == 21


@pytest.mark.parametrize('width', [37, 49, 58, 72, 99])
def test_summary_keeps_original_divided_metrics(width):
    p=loket_page(data(),0)
    rows=metric_card(p.cards[0][0], p.card_metrics[0], p.cards[0][1], width)
    assert all(get_cwidth(''.join(t for _,t in row)) == width for row in rows)
    txt=visible(rows)
    assert 'OPERASIONAL' in txt and 'REGULER' in txt and 'PRIORITAS' in txt
    assert len(rows) <= 12


def test_tts_processing_does_not_claim_playing():
    d=data()
    d['counters'][0]['voice_state']='DIPROSES'
    p=loket_page(d,0)
    rows=make_card('Loket 1',p.cards[2][1],49,kind='status',voice_wave='▂▄▆█▆▄▂')
    txt=visible(rows)
    assert 'MENYIAPKAN AUDIO' in txt
    assert '░▒▓█▓▒░' in txt
    assert '▂▄▆█▆▄▂' not in txt


def test_no_time_inference_if_not_recorded_or_old_ticket():
    d=data()
    called=d['counters'][0]
    called['last_called_at']=None
    assert loket_live_activity(called, NOW, DAY)[1]=='Durasi: —'
    called['last_called_at']=NOW-timedelta(hours=2)
    called['service_date']=DAY-timedelta(days=1)
    assert loket_live_activity(called, NOW, DAY)[1]=='Durasi: —'
    called['service_date']=DAY
    called['last_called_at']=NOW+timedelta(seconds=5)
    assert loket_live_activity(called, NOW, DAY)[1]=='Durasi: —'


def test_repository_reads_timestamps_and_remains_select_only(monkeypatch):
    seen=[]
    def fake_fetch(connection, sql, params=()):
        seen.append((sql,params))
        assert sql.strip().upper().startswith('SELECT')
        return []
    monkeypatch.setattr(repo,'fetch',fake_fetch)
    monkeypatch.setattr(repo,'_DAILY_STREAK',"(clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date")
    repo.loket(object(),DAY)
    first=seen[0][0]
    assert 'AS last_called_at' in first
    assert 'AS last_call_type' in first
    assert 'AS registration_started_at' in first
    assert 'cs.queue_entry_id=q.id' in first
    assert seen[0][1] == (DAY,)
    assert not any(keyword in first.upper() for keyword in ('INSERT INTO', 'DELETE FROM', 'UPDATE SIRASA', 'PG_NOTIFY'))


def test_minute_tick_does_not_invalidate_each_second():
    d=data();called=d['counters'][0]
    first=loket_live_activity(called, NOW, DAY)[1]
    assert first==loket_live_activity(called, NOW+timedelta(seconds=2), DAY)[1]
    assert first!=loket_live_activity(called, NOW+timedelta(seconds=40), DAY)[1]


@pytest.mark.parametrize('columns', [60, 80, 100, 180])
def test_workspace_card_groups_do_not_exceed_terminal_width(columns):
    from app.ui.admin_workspace import AdminWorkspace
    from prompt_toolkit.input import DummyInput
    from prompt_toolkit.output import DummyOutput
    from prompt_toolkit.data_structures import Size
    view=AdminWorkspace('Admin',input=DummyInput(),output=DummyOutput())
    class SizedOutput:
        def get_size(self):
            return Size(rows=38,columns=columns)
    view.app.output=SizedOutput()
    view.page=loket_page(data(),0)
    rows,_=view._rows()
    assert rows
    assert all(get_cwidth(''.join(t for _,t in row))<=columns for row in rows)
    flat='\n'.join(''.join(t for _,t in row) for row in rows)
    assert 'MENUNGGU HADIR' in flat and 'Halaman 1/1' in flat
