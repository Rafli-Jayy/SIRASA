"""Build candidate 23 after exact candidate 22; never write to active source."""
from difflib import unified_diff

def replace_once(s,a,b):
    if s.count(a)!=1:raise ValueError('Anchor drift: '+a[:120])
    return s.replace(a,b)

def build(target,test_src):
    changes={
      'app/services/holiday_service.py':[(
        '        for plan in fresh.closures:\n            single.write_plan(conn,session.user_id,plan)\n        hid=repo.insert(conn,fresh.day,fresh.reason,session.user_id)',
        '        # SQL records the same opening cutoff before closures. Deferred guard\n        # rejects a partially closed day at transaction completion.\n        hid=repo.insert(conn,fresh.day,fresh.reason,session.user_id)\n        for plan in fresh.closures:\n            single.write_plan(conn,session.user_id,plan)')],
      'app/services/schema_contract.py':[(
        '    "guard_holiday_record_rev006", "block_holiday_schedule_rev006",',
        '    "guard_holiday_record_rev006", "block_holiday_schedule_rev006",\n    "guard_holiday_completion_rev006",'),(
        '    "check_holiday_record_rev006", "block_holiday_daily_rev006", "block_holiday_duty_rev006",',
        '    "check_holiday_record_rev006", "block_holiday_daily_rev006", "block_holiday_duty_rev006",\n    "check_holiday_completion_rev006",')],
      'tests/test_holiday_001.py':[("['begin','lock',('close',99),('close',100),'holiday','audit','notify','commit']", "['begin','lock','holiday',('close',99),('close',100),'audit','notify','commit']"),(
        'def test_insert_failure_rolls_back_closures(tx,monkeypatch):','def test_insert_failure_prevents_closures(tx,monkeypatch):'),(
        "['begin','lock',('close',99),('close',100),'rollback']", "['begin','lock','rollback']")],
    }
    result=[]
    for path,edits in changes.items():
        a=(target/path).read_bytes().decode('utf-8');b=a
        for x,y in edits:b=replace_once(b,x,y)
        compile(b,path,'exec')
        result.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(a.splitlines(True),b.splitlines(True),fromfile='a/'+path,tofile='b/'+path)))
    path='tests/test_holiday_cutoff_rev006_001.py'
    if (target/path).exists():raise ValueError('New test already exists')
    compile(test_src,path,'exec')
    result.append(f'diff --git a/{path} b/{path}\nnew file mode 100644\n'+''.join(unified_diff([],test_src.splitlines(True),fromfile='/dev/null',tofile='b/'+path)))
    return ''.join(result).encode('utf-8')
