"""V5D: Animasi hasil berbasis data read-only, bukan snapshot kosong.

Offline tests: render terminal/SQL shape, no DB or speaker.
"""
from datetime import date
from types import SimpleNamespace
import pytest
from prompt_toolkit.utils import get_cwidth
from app.ui.admin_monitor import loket_page
from app.ui.admin_components import make_card, loket_animation_kind, LOKET_FRAME_SECONDS
from app.repositories import admin_monitor_repo as repo
from app.services import admin_monitor_service as service

DAY = date(2026, 11, 22)
KIND_LABELS = {
    'BERHASIL': ('PENDAFTARAN BERHASIL', 'result_success'),
    'DIBATALKAN': ('PENDAFTARAN DIBATALKAN', 'result_cancel'),
    'KAPASITAS': ('PENDAFTARAN GAGAL', 'result_capacity'),
    'DIKEMBALIKAN': ('ANTREAN DIKEMBALIKAN', 'result_return'),
    'DITANGGUHKAN': ('PASIEN DITANGGUHKAN', 'result_suspended'),
    'TIDAK_HADIR': ('TIDAK HADIR', 'result_absent'),
}


def page_for(result=None, active=False):
    c = {'id': 9, 'name': 'Loket 9', 'is_active': True,
         'status': 'DILAYANI' if active else None,
         'daily_number': 22 if active else None,
         'category': 'REGULER' if active else None,
         'service_date': DAY if active else None,
         'voice_state': None}
    data = {'day': DAY, 'now': None, 'counters': [c], 'groups': [],
            'upcoming': [], 'blocked': False, 'attendance': [],
            'recent_results': [] if not result else [{
                'counter_id': 9, 'daily_number': 8, 'category': 'REGULER',
                'result_kind': result, 'event_key': 'SERVICE-1', 'event_at': None,
            }]}
    return loket_page(data, 0)


def rendered(p, when=0, width=49):
    card = p.cards[2]
    rows = make_card(*card,width,kind='status',motion_time=when)
    assert all(get_cwidth(''.join(text for _,text in row))==width for row in rows)
    return '\n'.join(''.join(t for _,t in r) for r in rows),len(rows)


@pytest.mark.parametrize('outcome', list(KIND_LABELS))
def test_result_is_short_animated_overlay_from_event(outcome):
    p=page_for(outcome)
    label, kind=KIND_LABELS[outcome]
    assert p.cards[2][1][0].startswith('008 · REGULER · HASIL · ')
    assert loket_animation_kind(p.cards[2][1])==kind
    a,ha=rendered(p,0.01)
    b,hb=rendered(p,LOKET_FRAME_SECONDS[kind]+0.01)
    assert label in a and label in b and a != b
    assert ha == hb == 10
    assert 'Fasilitas aktif' in a
    assert 'Aktivitas:' not in a and 'Durasi:' not in a
    assert 'DIPANGGIL' not in a and 'DILAYANI' not in a


@pytest.mark.parametrize('width', [25,38,49,60,80])
def test_result_width_and_height_stay_stable(width):
    for kind in KIND_LABELS:
        p=page_for(kind)
        heights={rendered(p,t,width)[1] for t in [0.0,0.3,1.6,6.6]}
        assert len(heights)==1


def test_active_claim_wins_over_earlier_result():
    p=page_for('DITANGGUHKAN',active=True)
    text,_=rendered(p)
    assert 'PENDAFTARAN AKTIF' in text
    assert 'PASIEN DITANGGUHKAN' not in text


def test_result_does_not_invent_data_when_no_db_event():
    p=page_for()
    text,_=rendered(p)
    assert 'BELUM SIAP' in text
    assert 'PENDAFTARAN BERHASIL' not in text


def test_result_belongs_to_correct_counter():
    p=page_for('BERHASIL')
    assert 'PENDAFTARAN BERHASIL' in rendered(p)[0]
    # A result from a different counter must never appear here.
    p_other = loket_page({
        'day': DAY, 'now': None, 'counters': [{'id': 10, 'name': 'Loket 10',
        'is_active': True, 'status': None, 'daily_number': None,
        'category': None, 'service_date': None}],
        'groups': [], 'upcoming': [], 'blocked': False, 'attendance': [],
        'recent_results': [{'counter_id': 9, 'daily_number': 8,
        'category': 'REGULER', 'result_kind': 'BERHASIL'}],
    }, 0)
    assert 'PENDAFTARAN BERHASIL' not in rendered(p_other)[0]


def test_readonly_query_filters_recent_results_without_mutation(monkeypatch):
    calls=[]
    def query(_conn, sql, params):
        calls.append((sql,params))
        return []
    monkeypatch.setattr(repo, 'fetch', query)
    assert repo.recent_loket_results(object(),DAY)==[]
    sql,params=calls[0]
    assert params==(DAY,DAY)
    assert 'DISTINCT ON (counter_id)' in sql
    assert 'cs.finished_at' in sql
    assert "al.action='LOKET_MISSED'" in sql
    assert 'ce.called_at <= al.created_at' in sql
    assert "interval '7 seconds'" in sql
    assert all(word not in sql.upper() for word in ['INSERT INTO', 'UPDATE SIRASA', 'DELETE FROM', 'DROP TABLE'])


def test_result_visuals_do_not_trigger_voice_playback():
    for kind in KIND_LABELS:
        p=page_for(kind)
        assert 2 not in p.voice_cards


def test_readonly_snapshot_integration_contract(monkeypatch):
    # Service must only enrich loket view, not other tabs.
    conn=object()
    class Connection:
        def __enter__(self): return conn
        def __exit__(self,*a): pass
    monkeypatch.setattr(service,'open_connection',lambda _settings: Connection())
    monkeypatch.setattr(service,'readonly_snapshot',lambda _conn: None)
    monkeypatch.setattr(service.admin,'_authorize',lambda *_a: None)
    monkeypatch.setattr(service.repo,'clock',lambda _conn:__import__('datetime').datetime(2026,11,22,14,30))
    monkeypatch.setattr(service.repo,'attendance',lambda _conn,_day:[])
    monkeypatch.setattr(service.repo,'active_service_dates',lambda _conn,_day:[])
    monkeypatch.setattr(service.repo,'loket',lambda _conn,_day:{'counters':[],'groups':[], 'waiting':[], 'streak':None})
    seen=[]
    monkeypatch.setattr(service.repo,'recent_loket_results',lambda _conn,_day:(seen.append(_day) or []))
    monkeypatch.setattr(service,'speaker_snapshot',lambda _conn:{'fresh':False})
    session=SimpleNamespace(role='ADMIN')
    data=service.snapshot(session,'loket')
    assert data['recent_results']==[] and seen==[data['day']]
    monkeypatch.setattr(service.repo,'totals',lambda _conn,_day:{'issued':0})
    service.snapshot(session,'dashboard')
    assert seen==[data['day']]
