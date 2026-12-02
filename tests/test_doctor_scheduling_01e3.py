"""01E3 unit tests with real planning logic; database I/O is mocked."""
from datetime import timedelta
from dataclasses import replace
from types import SimpleNamespace
import pytest

from app.services import scheduling_generator_service as gen
from app.services import scheduling_publication_service as pub
from app.repositories import scheduling_generator_repo as grepo
from app.repositories import scheduling_publication_repo as prepo
from app.services.scheduling_inputs_service import WeekInputs
from test_scheduling_generator_01c import ADMIN, MON, NOW, slot, run, duty


def doctors(*slots):
    return WeekInputs(MON, MON+timedelta(days=6), slots, 0, 0, 0)


def test_effective_mapping_query_and_empty_rooms(monkeypatch):
    conn = object()
    def rows(c, sql, params=()):
        assert c is conn and params == ()
        normalized = ' '.join(sql.split())
        assert 'r.is_active' in normalized and 'c.is_active' in normalized
        assert 'e.is_active AND u.is_active AND u.role=\'DOKTER\'' in normalized
        assert 'q.clinic_id=c.id' in normalized and 'c.id=r.clinic_id' in normalized
        return [{'room_id': 1, 'doctor_user_id': 12}, {'room_id': 1, 'doctor_user_id': 13},
                {'room_id': 2, 'doctor_user_id': 12}, {'room_id': 2, 'doctor_user_id': 13},
                {'room_id': 3, 'doctor_user_id': 10}, {'room_id': 4, 'doctor_user_id': None}]
    monkeypatch.setattr(grepo, '_rows', rows)
    assert grepo.doctor_room_eligibility(conn) == {1: frozenset({12,13}), 2: frozenset({12,13}),
        3: frozenset({10}), 4: frozenset()}


def test_four_rooms_and_same_day_unique_doctors():
    inputs = doctors(*(slot(role='DOKTER',loc=r,candidates=(10,11,12,13)) for r in range(1,5)))
    result = gen.build_schedule_preview(inputs,now=NOW,doctor_room_eligibility={1:{12,13},2:{12,13},3:{10},4:{11}})
    assert all(p.state=='USULAN' for p in result.slots)
    assert [p.proposed_ids for p in result.slots]==[(12,),(13,),(10,),(11,)]


def test_no_qualified_candidate_is_shortage_not_random():
    p, = run(slot(role='DOKTER',candidates=(10,11)),mapping={1:[]}).slots
    assert p.state=='KURANG' and p.proposed_ids==()


def test_qualified_but_unavailable_not_selected():
    p, = run(slot(role='DOKTER',candidates=(11,12)),mapping={1:[10]}).slots
    assert p.state=='KURANG' and p.proposed_ids==()


def test_existing_doctor_without_qualification_review():
    s=slot(role='DOKTER',candidates=(10,11))
    p=run(s,existing=[duty(s,11)],mapping={1:[10]})
    assert p.slots[0].state=='REVIEW' and pub.publication_blockers(p)


def test_one_doctor_two_rooms_same_day_not_double_booked():
    p=run(slot(role='DOKTER',loc=1),slot(role='DOKTER',loc=2),mapping={1:[2],2:[2]})
    assert sorted(x.state for x in p.slots)==['KURANG','USULAN']
    assert pub.publication_blockers(p)


def test_preview_loads_mapping_on_same_connection(monkeypatch):
    c=object(); events=[]
    data=doctors(slot(role='DOKTER',candidates=(10,11)))
    monkeypatch.setattr(gen,'_read_week_on_connection',lambda conn,*_: data if conn is c else pytest.fail('wrong connection'))
    monkeypatch.setattr(grepo,'database_now',lambda conn: NOW if conn is c else pytest.fail('wrong connection'))
    monkeypatch.setattr(grepo,'existing_assignments',lambda conn,*_: () if conn is c else pytest.fail('wrong connection'))
    monkeypatch.setattr(grepo,'stored_windows',lambda conn,*_: () if conn is c else pytest.fail('wrong connection'))
    def mapping(conn):
        assert conn is c; events.append('mapping'); return {1:{11}}
    monkeypatch.setattr(grepo,'doctor_room_eligibility',mapping)
    assert gen._preview_on_connection(c,ADMIN,MON).slots[0].proposed_ids==(11,)
    assert events==['mapping']


@pytest.fixture
def pipeline(monkeypatch):
    c=object(); events=[]
    data=doctors(slot(role='DOKTER',candidates=(10,11)),slot(role='LOKET',candidates=(3,4)))
    mapping={1:{10}}
    expected=gen.build_schedule_preview(data,now=NOW,doctor_room_eligibility=mapping)
    monkeypatch.setattr(prepo,'lock_publication',lambda conn: events.append('lock'))
    monkeypatch.setattr(pub,'_load_week_snapshot',lambda conn,*_: events.append('snapshot') or data)
    monkeypatch.setattr(grepo,'database_now',lambda conn: NOW)
    monkeypatch.setattr(grepo,'existing_assignments',lambda conn,*_: ())
    monkeypatch.setattr(grepo,'stored_windows',lambda conn,*_: () if conn is c else pytest.fail('wrong connection'))
    def read(conn):
        assert conn is c and events[:2]==['lock','snapshot']; events.append('mapping'); return mapping
    monkeypatch.setattr(grepo,'doctor_room_eligibility',read)
    def insert(conn,**kw):
        assert conn is c; events.append(('insert',kw)); return len(events)
    monkeypatch.setattr(prepo,'insert_assignment',insert)
    monkeypatch.setattr(prepo,'log_assignment',lambda conn,*_: events.append('audit'))
    monkeypatch.setattr(prepo,'notify_admin',lambda conn: events.append('notify'))
    return c,expected,mapping,events


def test_publish_mixed_roles_from_real_builder(pipeline):
    conn,expected,mapping,events=pipeline
    result=pub._publish_on_connection(conn,ADMIN,expected)
    assert len(result.assignment_ids)==2
    assert events[:3]==['lock','snapshot','mapping'] and events[-1]=='notify'
    assert [(e[1]['role'],e[1]['user_id'],e[1]['location_id']) for e in events if isinstance(e,tuple)]==[('DOKTER',10,1),('LOKET',3,1)]


@pytest.mark.parametrize('new_mapping',[set(),{11}])
def test_qualification_changed_before_publication_no_insert(pipeline,new_mapping):
    conn,expected,mapping,events=pipeline
    mapping[1]=new_mapping
    with pytest.raises(pub.PublicationError,match='berubah'):
        pub._publish_on_connection(conn,ADMIN,expected)
    assert events==['lock','snapshot','mapping']


def test_forged_preview_rejected_before_insert(pipeline):
    conn,expected,mapping,events=pipeline
    forged=replace(expected,slots=tuple(replace(p,proposed_ids=(11,)) if p.slot.duty_type=='DOKTER' else p for p in expected.slots))
    with pytest.raises(pub.PublicationError,match='berubah'):
        pub._publish_on_connection(conn,ADMIN,forged)
    assert events==['lock','snapshot','mapping']


def test_defense_in_depth_checks_doctor_before_insert(pipeline,monkeypatch):
    conn,expected,mapping,events=pipeline
    mapping[1]={11}
    monkeypatch.setattr(pub,'build_schedule_preview',lambda *a,**k: expected)
    with pytest.raises(pub.PublicationError,match='Kualifikasi'):
        pub._publish_on_connection(conn,ADMIN,expected)
    assert events==['lock','snapshot','mapping']


def test_publication_locks_eligibility_before_reads():
    calls=[]
    class Cursor:
        def __enter__(self): return self
        def __exit__(self,*_): pass
        def execute(self,sql,params=()): calls.append(' '.join(sql.split()))
    prepo.lock_publication(SimpleNamespace(cursor=lambda: Cursor()))
    assert 'duty_assignments IN SHARE ROW EXCLUSIVE MODE' in calls[2]
    assert 'sirasa.doctor_clinic_eligibility' in calls[3] and calls[3].endswith(' IN SHARE MODE')
    assert 'sirasa.daily_shifts' in calls[3]
