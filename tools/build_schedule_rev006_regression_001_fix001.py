"""Update six stale test fixtures, not application validation. Exact audited source only."""
from hashlib import sha256
from difflib import unified_diff
from pathlib import Path
from build_schedule_rev006_regression_001 import build as build_previous, one

FIXTURES = {
    'tests/test_routine_allocation_003.py':'aa557b38545ac325a5a8d2d6e787a96a8fea7e9a8723f5aaca5aae907e860a7a',
    'tests/test_routine_publish_004.py':'f917726e8e42a555a60ed37aa020507b4435608e5f3ff8a182dc092586f94d6d',
    'tests/test_shift_append_004a.py':'92551ab87a420c1affd75b312956ce2575f348fe1396c8225f70df8612e2db57',
    'tests/test_staff_replacement_01f2a.py':'cdf1b0a0e0c0542f5e331fd5d738d8dddd9dbc424abd2b444d45606c20ce0806',
    'tests/test_staff_emergency_impact_01f3b1.py':'58affb8e8e19d2367ea4e4eadba58a4fc08dad4f91a16d3f6a4098d2f1ec72d4',
    'tests/test_loket_service.py':'8e37568bda2fec5af3d46fd2e1b995a8fe383b4bb36a5f55673e6f440d82d6ec',
}


def transform(path,s):
    name=Path(path).name
    if name=='test_routine_allocation_003.py':
        anchor="    monkeypatch.setattr(a.gen,'existing_assignments',lambda *x:[])"
        return one(s,anchor,anchor+"\n    monkeypatch.setattr(a.gen,'stored_windows',lambda c,b,e:[])")
    if name=='test_routine_publish_004.py':
        anchor="    monkeypatch.setattr(f.gen,'existing_assignments',lambda *x:[])"
        s=one(s,anchor,anchor+"\n    state['stored']=[]\n    monkeypatch.setattr(f.gen,'stored_windows',lambda c,b,e:[dict(r) for r in state['stored'] if b<=r['work_date']<=e])")
        return s+'''


def test_rev006_open_snapshot_without_staff_protects_date(db):
    _,state,calls=db
    state['stored']=[dict(work_date=DAY,shift_id=1,start_time=time(7),end_time=time(12))]
    plan=preview(DAY)
    assert not f.saveable(plan)
    assert not any(c[0] in ('period','daily','assignment') for c in calls)
'''
    if name=='test_shift_append_004a.py':
        anchor="    monkeypatch.setattr(a.gen,'existing_assignments',lambda *x:state['existing'])"
        s=one(s,anchor,anchor+'''
    state['neighbor_windows']=[]
    def stored(c,b,e):
        return [dict(r) for r in [*state['daily'],*state['neighbor_windows']]
                if r['status']=='TERBUKA' and b<=r['work_date']<=e]
    monkeypatch.setattr(a.gen,'stored_windows',stored)
    # This fixture represents the still-unmigrated DB: mismatched snapshots fail closed.
    monkeypatch.setattr(a.compat.edit_repo,'database_ready',lambda c:False)''')
        return s+'''


def test_rev006_append_neighbor_boundary(scenario):
    data,state,_=scenario
    state['neighbor_windows']=[dict(work_date=DAY-timedelta(days=1),shift_id=9,
        start_time=time(18),end_time='24:00',status='TERBUKA')]
    data['masters'][0]=master(1,'Dini hari',time(0,29),time(6))
    assert '30 menit' in candidate(1).reason
    data['masters'][0]=master(1,'Dini hari',time(0,30),time(6))
    assert candidate(1).reason==''
'''
    if name=='test_staff_replacement_01f2a.py':
        s=one(s,'has_attendance=False,has_session=False)','has_attendance=False,has_session=False,shift_active=True,daily_status=\'TERBUKA\')')
        anchor="    monkeypatch.setattr(s,'_load_week_snapshot',lambda *a:WeekInputs(DAY,DAY+timedelta(days=6),(d['slot'],),1,0,0))"
        s=one(s,anchor,'''    # Independent stored snapshot, not reconstructed from the current master or duty.
    d['stored']=[dict(work_date=DAY,shift_id=1,start_time=time(7),end_time=time(12))]
    monkeypatch.setattr(s.gen,'stored_windows',lambda c,b,e:deepcopy([r for r in d['stored'] if b<=r['work_date']<=e]))
    def load_week(conn,session,day,*,window_overrides):
        assert day==DAY
        assert window_overrides=={(DAY,1):WINDOW}
        return WeekInputs(DAY,DAY+timedelta(days=6),(d['slot'],),1,0,0)
    monkeypatch.setattr(s,'_load_week_snapshot',load_week)''')
        return s+'''


def test_rev006_missing_snapshot_rejected(db):
    db['stored']=[]
    with pytest.raises(s.leave.AvailabilityError,match='Snapshot'):
        preview()
    assert not db['writes']


def test_rev006_closed_snapshot_rejected(db):
    db['old']['daily_status']='DITUTUP'
    db['stored']=[]
    with pytest.raises(s.leave.AvailabilityError,match='ditutup'):
        preview()
    assert not db['writes']
'''
    if name=='test_staff_emergency_impact_01f3b1.py':
        s=one(s,"    monkeypatch.setattr(repo,'_rows',rows)\n    assert repo.duties(object(),START)==[]",'''    from app.repositories import scheduling_inputs_repo as inputs_repo
    monkeypatch.setattr(inputs_repo,'_rows',rows)
    assert repo.duties(object(),START)==[]''')
        s=one(s,"        assert params==(DAY,DAY,START.time());return []","        assert 'sh.end_time::text AS end_time' in sql\n        assert params==(DAY,DAY,START.time());return []")
        return s
    if name=='test_loket_service.py':
        s=one(s,'from datetime import date, time','from datetime import date, time, datetime, timedelta, timezone')
        s=one(s,'\n\ndef duty(**changes):','\n\nSERVICE_DAY = date(2026, 11, 21)\n\ndef duty(**changes):')
        s=one(s,'user_role="LOKET", user_active=True)','user_role="LOKET", user_active=True, work_date=SERVICE_DAY,\n                observed_at=datetime.combine(SERVICE_DAY,time(9),timezone(timedelta(hours=7))))')
        s=one(s,'"service_date": date(2026, 11, 16)','"service_date": SERVICE_DAY')
        s=one(s,'lambda c,q,cat: None','lambda c,q,cat,service_date: None')
        anchor='lambda c,q,cat:\n'
        if s.count(anchor)!=3:raise ValueError('Loket next_waiting fixture mismatch')
        s=s.replace(anchor,'lambda c,q,cat,service_date:\n')
        s=one(s,'{"queue_id":8,"ticket_id":9,"daily_number":3,"status":"DILAYANI"}','{"queue_id":8,"ticket_id":9,"daily_number":3,"status":"DILAYANI","service_date":SERVICE_DAY}')
        s=one(s,'{"queue_id":8,"ticket_id":9,"status":"DILAYANI"}','{"queue_id":8,"ticket_id":9,"status":"DILAYANI","service_date":SERVICE_DAY}')
        return s+'''


def test_rev006_missing_duty_date_still_rejected(env,monkeypatch):
    monkeypatch.setattr(s.repo,'lock_duty',lambda *a:duty(work_date=None))
    with pytest.raises(s.LoketValidationError,match='Tanggal penugasan'):
        s.issue_ticket(STAFF,5,'REGULER')
    assert not env[1]


def test_rev006_wrong_ticket_date_rolls_back(env,monkeypatch):
    monkeypatch.setattr(s.repo,'issue_ticket',lambda *a:dict(id=10,daily_number=1,category='REGULER',service_date=SERVICE_DAY+timedelta(days=1)))
    with pytest.raises(s.LoketValidationError,match='Tanggal tiket berbeda'):
        s.issue_ticket(STAFF,5,'REGULER')
    assert not env[1] and env[0].exit_args[0] is s.LoketValidationError


def test_rev006_service_date_forwarded_to_queue(env,monkeypatch):
    seen=[]
    def waiting(conn,q,category,service_date):
        seen.append(service_date)
        return None
    monkeypatch.setattr(s.repo,'next_waiting',waiting)
    with pytest.raises(s.LoketValidationError,match='Belum ada'):
        s.call_next(STAFF,5)
    assert seen==[SERVICE_DAY,SERVICE_DAY]
'''
    raise ValueError(path)


def build(target,expected):
    olddiff=build_previous(target,expected)
    chunks=[]
    for path,digest in FIXTURES.items():
        old=(target/path).read_bytes()
        if sha256(old).hexdigest()!=digest:raise ValueError('Fixture hash drift: '+path)
        a=old.decode('utf-8');b=transform(path,a)
        if a==b:raise ValueError('No fixture change: '+path)
        compile(b,path,'exec')
        chunks.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
        print('OK fixture hash',path,flush=True)
    return olddiff+''.join(chunks).encode('utf-8')
