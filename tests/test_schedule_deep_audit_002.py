"""Regressions and bounded exhaustive oracle for allocation. No PostgreSQL."""
from datetime import datetime, time, timedelta
from itertools import product
import random
import pytest
from app.services import routine_allocation_service as a
from app.services.routine_schedule_service import RoutineShift
from app.services.scheduling_rules import WIB, ShiftWindow, validate_shift_gap
from test_routine_allocation_003 import DAY, NOW, fixture, chosen

ROLES=('LOKET','POLI','DOKTER')

def data_for_graph(graph):
    n=len(graph); data=fixture()
    data['locations']=[dict(duty_type=r,id=i,name=f'{r} {i}',is_active=True)
                       for r,ids in [('LOKET',[1]),('POLI',range(1,n+1)),('DOKTER',range(1,n+1))] for i in ids]
    data['room_clinics']={i:i for i in range(1,n+1)}
    data['staff']=[dict(id=i,role=r) for r,ids in [('LOKET',[3]),('POLI',range(100,100+n)),('DOKTER',range(200,200+n))] for i in ids]
    data['eligibility']={i+1:{200+j for j,allowed in enumerate(row) if allowed} for i,row in enumerate(graph)}
    return data

def oracle(graph):
    # Independent exhaustive enumeration: each clinic gets a unique doctor or none.
    n=len(graph)
    return max(sum(i>=0 for i in row) for row in product(range(-1,n),repeat=n)
               if len({i for i in row if i>=0})==sum(i>=0 for i in row)
               and all(i<0 or graph[c][i] for c,i in enumerate(row)))

def assert_integrity(plan,data):
    staff={r['id']:r['role'] for r in data['staff']}
    active={(r['duty_type'],r['id']) for r in data['locations'] if r['is_active']}
    ids=[]; windows=[]
    for s in plan.shifts:
        fs=[f for f in s.facilities if f.user_id is not None]
        if not fs: continue
        assert {f.role for f in fs}==set(ROLES)
        poli={f.location_id for f in fs if f.role=='POLI'}
        docs={data['room_clinics'][f.location_id] for f in fs if f.role=='DOKTER'}
        assert poli==docs
        w=ShiftWindow(plan.day,s.shift.start,s.shift.end);windows.append(w)
        assert len({(f.role,f.location_id) for f in fs})==len(fs)
        for f in fs:
            assert staff[f.user_id]==f.role and (f.role,f.location_id) in active
            if f.role=='DOKTER': assert f.user_id in data['eligibility'][f.location_id]
            assert not any(p['staff_user_id']==f.user_id and p['starts_at']<w.ends_at.replace(tzinfo=None) and p['ends_at']>w.starts_at.replace(tzinfo=None) for p in data['periods'])
            ids.append(f.user_id)
    assert len(ids)==len(set(ids))
    for x,y in zip(windows,windows[1:]):validate_shift_gap(x,y)

def test_exhaustive_three_clinics():
    for bits in product((False,True),repeat=9):
        graph=[bits[i:i+3] for i in range(0,9,3)]; data=data_for_graph(graph)
        p,=a.build_preview((DAY,),**data)
        assert_integrity(p,data)
        assert sum(f.role=='POLI' for f in chosen(p))==oracle(graph),graph

@pytest.mark.parametrize('role,flexible,restricted',[('LOKET',3,4),('POLI',7,8),('DOKTER',10,11)])
def test_seed_can_reassign_earlier_staff_for_later_shift(role,flexible,restricted):
    d=fixture();d['versions']=[(DAY,(RoutineShift(1,1,'Pagi',time(7),time(12)),RoutineShift(1,2,'Siang',time(12,30),time(17))))]
    # Two complete chains are possible, but restricted can work only Pagi.
    keep={3,4,7,8,10,11}; d['staff']=[r for r in d['staff'] if r['id'] in keep]
    d['locations']=[r for r in d['locations'] if r['id']==1]
    d['room_clinics']={1:1};d['eligibility']={1:{10,11}}
    d['periods']=[dict(staff_user_id=restricted,starts_at=datetime.combine(DAY,time(12,30)),ends_at=datetime.combine(DAY,time(17)))]
    p,=a.build_preview((DAY,),**d); assert_integrity(p,d)
    assert len(chosen(p))==6
    assert next(f.user_id for f in p.shifts[0].facilities if f.role==role)==restricted
    assert next(f.user_id for f in p.shifts[1].facilities if f.role==role)==flexible

def test_room_expansion_can_rematch_doctors():
    d=fixture();d['locations']=[r for r in d['locations'] if r['duty_type']!='POLI' or r['id']==1]
    d['room_clinics']={1:1,2:1,3:1};d['eligibility']={1:{10,11},2:{10,12},3:{10,12}}
    p,=a.build_preview((DAY,),**d);assert_integrity(p,d)
    assert sum(f.role=='DOKTER' for f in chosen(p))==3

@pytest.mark.parametrize('seed',range(64))
def test_randomized_reorder_and_invariants(seed):
    rng=random.Random(seed);d=fixture();d['versions']=[(DAY,(RoutineShift(1,1,'Pagi',time(7),time(12)),RoutineShift(1,2,'Siang',time(12,30),time(17))))]
    d['eligibility']={i:{uid for uid in (10,11,12) if rng.choice((True,False))} for i in (1,2,3)}
    d['staff']=[r for r in d['staff'] if rng.random()>.12];d['locations']=[r|{'is_active':rng.random()>.12} for r in d['locations']]
    d['periods']=[dict(staff_user_id=r['id'],starts_at=datetime.combine(DAY,time(12,30)),ends_at=datetime.combine(DAY,time(17))) for r in d['staff'] if rng.random()<.3]
    p,=a.build_preview((DAY,),**d);assert_integrity(p,d)
    for key in ('staff','locations','masters','periods'):rng.shuffle(d[key])
    assert (p,)==a.build_preview((DAY,),**d)

def test_exact_boundary_30_minutes_and_midnight():
    d=fixture();d['masters']=[dict(id=4,name='Malam',start_time=time(19),end_time='24:00',is_active=True),dict(id=5,name='Dini',start_time=time(0,30),end_time=time(4),is_active=True)]
    d['versions']=[(DAY,(RoutineShift(1,4,'Malam',time(19),'24:00'),RoutineShift(2,5,'Dini',time(0,30),time(4))))]
    plans=a.build_preview((DAY,DAY+timedelta(days=1)),**d)
    assert all(chosen(p) for p in plans)
    d['masters'][1]['start_time']=time(0,29);d['versions']=[(DAY,(d['versions'][0][1][0],RoutineShift(2,5,'Dini',time(0,29),time(4))))]
    plans=a.build_preview((DAY,DAY+timedelta(days=1)),**d)
    assert chosen(plans[0]) and plans[1].state=='PERLU DIPERIKSA'

@pytest.mark.parametrize('seed',range(32))
def test_three_shift_seed_preserves_earlier_chains(seed):
    """Compare against independent brute force on the chronological policy.

    Each shift has one facility per role; arbitrary availability per shift.
    This oracle tests the exact seed policy, not global optimization.
    """
    rng=random.Random(seed);d=fixture()
    masters=d['masters'];d['versions']=[(DAY,tuple(RoutineShift(1,r['id'],r['name'],r['start_time'],r['end_time']) for r in masters))]
    d['locations']=[r for r in d['locations'] if r['id']==1];d['room_clinics']={1:1};d['eligibility']={1:{10,11,12}}
    pools={r:[x['id'] for x in d['staff'] if x['role']==r] for r in ROLES}
    availability={role:[{uid for uid in pools[role] if rng.random()>.35} for _ in masters] for role in ROLES}
    d['periods']=[dict(staff_user_id=uid,starts_at=datetime.combine(DAY,m['start_time']),ends_at=datetime.combine(DAY,m['end_time']))
                  for i,m in enumerate(masters) for role in ROLES for uid in pools[role] if uid not in availability[role][i]]
    expected=[]
    for i in range(len(masters)):
        subset=expected+[i]
        if all(any(len(set(row))==len(subset) for row in product(*(availability[role][j] for j in subset))) for role in ROLES):
            expected.append(i)
    p,=a.build_preview((DAY,),**d);assert_integrity(p,d)
    assert [i for i,s in enumerate(p.shifts) if any(f.user_id is not None for f in s.facilities)]==expected


def test_weekly_rotation_keeps_preference():
    d=data_for_graph([(True,True),(True,True)])
    # One clinic, one room, one counter, two doctors and two Poli staff.
    d['locations']=[r for r in d['locations'] if r['id']==1]
    d['versions']=[(DAY,tuple(RoutineShift(i,1,'Pagi',time(7),time(12)) for i in range(1,8)))]
    days=tuple(DAY+timedelta(days=i) for i in range(7))
    plans=a.build_preview(days,**d)
    for role in ('POLI','DOKTER'):
        users=[f.user_id for p in plans for f in chosen(p) if f.role==role]
        assert len(users)==7 and len(set(users))==2
        assert abs(users.count(users[0])-users.count(next(u for u in users if u!=users[0])))==1


@pytest.mark.parametrize('n',[12,24,48])
def test_dense_clinic_allocation(n):
    """Larger deterministic graphs with all qualified, no database required."""
    d=data_for_graph([tuple(True for _ in range(n)) for _ in range(n)])
    p,=a.build_preview((DAY,),**d)
    assert_integrity(p,d)
    assert sum(f.role=='POLI' for f in chosen(p))==n

# Reuse the existing transaction fixture. These assertions exercise the real
# preview/publish services and inspect their writes to repository doubles.
from test_routine_publish_004 import db
from app.services import routine_publish_service as publish
from test_routine_allocation_003 import ADMIN


def configure_seed_conflict(data):
    data['locations']=[r for r in data['locations'] if r['id']==1]
    data['room_clinics']={1:1};data['eligibility']={1:{10,11}}
    data['staff']=[r for r in data['staff'] if r['id'] in {3,4,7,8,10,11}]
    data['periods']=[dict(staff_user_id=uid,starts_at=datetime.combine(DAY,time(12,30)),ends_at=datetime.combine(DAY,time(17))) for uid in (4,8,11)]
    return publish.Request((DAY,),((DAY,(1,2)),))


def test_publish_matches_preview_after_rematch(db):
    data,state,calls=db;req=configure_seed_conflict(data)
    plan=publish.preview(ADMIN,req); assert_integrity(plan.days[0],data)
    expected={(s.shift_id,f.role,f.location_id,f.user_id) for s,f in publish.proposed(plan.days[0])}
    assert len(expected)==6
    calls.clear();result=publish.publish(ADMIN,plan,confirmed=True)
    writes=[v for kind,*rest in calls if kind=='assignment' for v in rest]
    assert {(v['shift_id'],v['role'],v['location_id'],v['user_id']) for v in writes}==expected
    assert len(result.assignment_ids)==6 and len(result.daily_ids)==2
    assert calls[:2]==[('begin',),('lock',)] and calls[-2:]==[('notify',),('commit',)]


def test_stale_qualification_blocks_rematched_publish(db):
    data,state,calls=db;req=configure_seed_conflict(data)
    plan=publish.preview(ADMIN,req);calls.clear();data['eligibility']={1:{10}}
    with pytest.raises(publish.FlowError):publish.publish(ADMIN,plan,confirmed=True)
    assert calls[-1]==('rollback',)
    assert not any(c[0] in ('period','daily','need','assignment','notify') for c in calls)


def test_rematched_publish_writer_failure_rolls_back(db):
    data,state,calls=db;req=configure_seed_conflict(data)
    plan=publish.preview(ADMIN,req);calls.clear();state['fail']=True
    with pytest.raises(RuntimeError):publish.publish(ADMIN,plan,confirmed=True)
    assert calls[-1]==('rollback',) and ('notify',) not in calls
