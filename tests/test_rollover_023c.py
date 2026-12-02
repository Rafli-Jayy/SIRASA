from datetime import date
from contextlib import nullcontext
from unittest.mock import Mock
import pytest
from app.session import UserSession
from app.utils.permissions import AccessDenied
from app.services import rollover_service as s
from app.repositories import rollover_repo as r, loket_repo
from app.ui.admin_rollover import plan_page

DAY=date(2026,11,20)
TODAY=date(2026,11,21)
ADMIN=UserSession(1,'demo','Admin Demo','ADMIN')
LOKET=UserSession(2,'demo2','Loket Demo','LOKET')


def item(**kw):
    row=dict(ticket_id=1,service_date=DAY,daily_number=1,final_status='AKTIF',
        loket_id=10,loket_status='DIPANGGIL',claimed_counter_id=1,counter_name='Loket 1',
        poli_id=None,poli_status=None,claimed_room_id=None,room_name=None,
        service_id=None,service_result=None,visit_id=None,visit_status=None,
        active_exam=False,active_transfer=False,has_exam=False,service_matches=True,visit_matches=True)
    row.update(kw)
    return row


def registration(**kw):
    return item(**dict(dict(loket_status='DILAYANI',service_id=20,service_result='SEDANG_PROSES'),**kw))


def poli(**kw):
    return item(**dict(dict(loket_status='SELESAI',service_id=20,service_result='BERHASIL',poli_id=11,
        poli_status='DIPANGGIL',visit_id=30,visit_status='DIPANGGIL_POLI'),**kw))


@pytest.mark.parametrize('row,want',[(item(),s.SAFE),(item(loket_status='MENUNGGU'),s.SAFE),
    (item(loket_status='DITANGGUHKAN'),s.SAFE),(registration(),s.REGISTRATION),
    (poli(),s.SAFE),(poli(poli_status='MENUNGGU',visit_status='MENUNGGU_POLI'),s.SAFE),
    (poli(poli_status='DITANGGUHKAN',visit_status='MENUNGGU_POLI'),s.SAFE),
    (poli(poli_status='DILAYANI'),s.PROTECTED),(poli(visit_status='SEDANG_DIPERIKSA'),s.PROTECTED),
    (poli(active_exam=True),s.PROTECTED),(poli(active_transfer=True),s.PROTECTED),
    (poli(has_exam=True),s.PROTECTED),(poli(visit_matches=False),s.PROTECTED),
    (registration(service_matches=False),s.PROTECTED),(item(final_status='SELESAI'),s.PROTECTED),
    (item(loket_status='DILAYANI'),s.PROTECTED)])
def test_classification(row,want): assert s.classify(row)==want


@pytest.fixture
def env(monkeypatch):
    conn=Mock(); conn.cursor.return_value=nullcontext(Mock())
    monkeypatch.setattr(s,'open_connection',lambda _:nullcontext(conn))
    monkeypatch.setattr(s,'load_settings',lambda:None)
    monkeypatch.setattr(s,'_authorize',Mock())
    monkeypatch.setattr(r,'today',lambda _:TODAY)
    monkeypatch.setattr(r,'lock_for_closure',Mock())
    monkeypatch.setattr(s.shift_guard,'protected_dates',Mock(return_value=set()))
    monkeypatch.setattr(s.shift_guard,'lock_schedule',Mock())
    rows=[item(),registration(ticket_id=2,daily_number=2),poli(ticket_id=3,daily_number=3,active_exam=True)]
    monkeypatch.setattr(r,'items',lambda *_:rows)
    monkeypatch.setattr(r,'audio',lambda *_:((10,'MENUNGGU'),(11,'DIPROSES')))
    monkeypatch.setattr(r,'close_item',Mock())
    monkeypatch.setattr(r,'skip_audio',Mock())
    monkeypatch.setattr(s.admin_repo,'log_action',Mock())
    return conn,rows


def test_preview_is_read_only(env):
    p=s.preview(ADMIN,DAY)
    assert (len(p.safe),len(p.registrations),len(p.protected),p.pending)==(1,1,1,(10,))
    r.close_item.assert_not_called();r.skip_audio.assert_not_called();r.lock_for_closure.assert_not_called()


def test_close_safe_only(env):
    conn,rows=env
    p=s.preview(ADMIN,DAY)
    assert s.close(ADMIN,p)==(1,1)
    r.lock_for_closure.assert_called_once_with(conn)
    r.close_item.assert_called_once_with(conn,rows[0]);r.skip_audio.assert_called_once_with(conn,(10,))
    assert s.admin_repo.log_action.call_count==2


def test_registration_explicit(env):
    conn,rows=env
    assert s.close(ADMIN,s.preview(ADMIN,DAY),2)==(1,0)
    r.close_item.assert_called_once_with(conn,rows[1],registration=True)
    r.skip_audio.assert_not_called()


def test_protected_never_close(env):
    with pytest.raises(s.AdminValidationError): s.close(ADMIN,s.preview(ADMIN,DAY),3)
    r.close_item.assert_not_called()


def test_stale_plan_aborts(env):
    p=s.preview(ADMIN,DAY)
    env[1].append(item(ticket_id=4,daily_number=4))
    with pytest.raises(s.AdminValidationError,match='berubah'): s.close(ADMIN,p)
    r.close_item.assert_not_called();r.skip_audio.assert_not_called()


@pytest.mark.parametrize('value',[TODAY,'2026-11-22','bad'])
def test_day_guard(env,value):
    with pytest.raises(s.AdminValidationError): s.preview(ADMIN,value)
    r.close_item.assert_not_called()


def test_role_guard(env):
    with pytest.raises(AccessDenied): s.preview(LOKET,DAY)
    with pytest.raises(AccessDenied): s.close(LOKET,s.Plan(DAY,(),()))
    r.lock_for_closure.assert_not_called()


def test_menu_choices(env):
    page=plan_page(s.preview(ADMIN,DAY))
    assert {x[0] for x in page.choices}=={'detail','close','registration','back'}
    assert {x[0] for x in plan_page(s.Plan(DAY,(poli(active_exam=True),),())).choices}=={'detail','back'}


def test_repo_updates_keep_history():
    cur=Mock(rowcount=1); conn=Mock();conn.cursor.return_value=nullcontext(cur)
    r.close_item(conn,poli())
    queries=cur.execute.call_args_list
    assert len(queries)==3
    assert 'UPDATE sirasa.visits' in queries[0].args[0]
    assert queries[1].args[1]==('DIBATALKAN',11,'DIPANGGIL')
    assert 'claimed_room_id=NULL' in queries[1].args[0]
    assert all('DELETE' not in x.args[0] for x in queries)
    cur.reset_mock();r.close_item(conn,registration(),registration=True)
    assert 'counter_services' in cur.execute.call_args_list[0].args[0]
    assert cur.execute.call_args_list[-1].args[1]==('GAGAL_DAFTAR',1)


def test_lock_and_audio_only_waiting():
    cur=Mock(rowcount=1);conn=Mock();conn.cursor.return_value=nullcontext(cur)
    r.lock_for_closure(conn);assert 'EXCLUSIVE MODE NOWAIT' in cur.execute.call_args.args[0]
    r.skip_audio(conn,[10]);assert "state='MENUNGGU'" in cur.execute.call_args.args[0]
    assert cur.execute.call_args.args[1]==(10,)


def test_daily_streak_queries():
    cur=Mock();cur.fetchone.side_effect=[(1,),(1,0)];conn=Mock();conn.cursor.return_value=nullcontext(cur)
    assert loket_repo.queue_control_for_update(conn,DAY)==(1,0)
    assert 'FOR UPDATE' in cur.execute.call_args_list[0].args[0]
    assert "ce.call_type='AWAL'" in cur.execute.call_args_list[1].args[0]
    assert 'ELSE 0 END' in cur.execute.call_args_list[1].args[0]
