"""01D2 — konfigurasi prospektif. Tidak mengubah schema, akun, atau jadwal terbit."""
from __future__ import annotations
from datetime import date, datetime, time, timedelta
from ..repositories import scheduling_management_repo as repo
from ..repositories import scheduling_inputs_repo as inputs
from ..repositories import scheduling_generator_repo as gen
from ..repositories import scheduling_publication_repo as pub
from ..utils.permissions import require_role, AccessDenied
from .scheduling_rules import WIB, ShiftWindow, validate_normal_shift, validate_normal_change


class ManagementError(ValueError):
    pass


def _authorized(conn, session):
    require_role(session, 'ADMIN')
    if inputs.account_status(conn,session.user_id) != ('ADMIN', True):
        raise AccessDenied('Akun Admin tidak aktif atau role berubah.')


def _connect():
    from ..config import load_settings
    from ..db import open_connection
    return open_connection(load_settings())


def _snapshot(conn):
    now=gen.database_now(conn).astimezone(WIB)
    return {'today':now.date(), 'shifts':inputs.shifts(conn), 'locations':inputs.locations(conn),
            'patterns':repo.relevant_patterns(conn,now.date())}


def snapshot(session):
    require_role(session,'ADMIN')
    with _connect() as conn:
        inputs.begin_read_only(conn)
        _authorized(conn,session)
        return _snapshot(conn)


def _shift(shifts, shift_id):
    for s in shifts:
        if s['id']==shift_id and s['is_active']:
            return s
    raise ManagementError('Shift tidak ditemukan atau tidak aktif.')


def _day(value):
    if isinstance(value,date) and not isinstance(value,datetime):
        return value
    raise ManagementError('Tanggal wajib valid.')


def _first_occurrence(start, weekday, end):
    if type(weekday) is not int or not 1<=weekday<=7:
        raise ManagementError('Hari harus 1–7.')
    first=start+timedelta(days=(weekday-start.isoweekday())%7)
    if end is not None and first>end:
        raise ManagementError('Periode tidak memuat hari pilihan.')
    return first


def _validate_row(row, data, now, *, old_shift=None):
    start=_day(row['valid_from']); end=row['valid_until']
    if start<=now.date() or (end is not None and _day(end)<start):
        raise ManagementError('Pola baru harus mulai tanggal mendatang dan periode valid.')
    first=_first_occurrence(start,row['weekday'],end)
    role=row['duty_type']; needed=row['needed']
    field={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}.get(role)
    if field is None or type(needed) is not int or not 1<=needed<=(3 if role=='POLI' else 1):
        raise ManagementError('Role atau jumlah kebutuhan tidak valid.')
    fields=('counter_id','clinic_id','room_id')
    if any(row[k] is not None for k in fields if k!=field):
        raise ManagementError('Lokasi tidak sesuai role.')
    if not any(l['id']==row[field] and l['duty_type']==role and l['is_active'] for l in data['locations']):
        raise ManagementError('Lokasi tidak ditemukan atau tidak aktif.')
    shift=_shift(data['shifts'],row['shift_id'])
    new=ShiftWindow(first,shift['start_time'],shift['end_time'])
    old=ShiftWindow(first,old_shift['start_time'],old_shift['end_time']) if old_shift else None
    validate_normal_change(now,old=old,new=new)


def _require_confirmed(session, confirmed):
    require_role(session,'ADMIN')
    if confirmed is not True:
        raise ManagementError('Konfirmasi Admin diperlukan.')


def create_shift(session,name,start,end,*,confirmed=False):
    _require_confirmed(session,confirmed)
    if not isinstance(name,str) or not 1<=len(name.strip())<=40 or not name.isprintable():
        raise ManagementError('Nama shift wajib 1–40 karakter yang dapat ditampilkan.')
    validate_normal_shift(ShiftWindow(date(2000,1,1),start,end))
    with _connect() as conn:
        repo.lock_configuration(conn); _authorized(conn,session)
        if any(s['name'].casefold()==name.strip().casefold() for s in inputs.shifts(conn)):
            raise ManagementError('Nama shift sudah digunakan.')
        sid=repo.insert_shift(conn,name.strip(),start,end)
        repo.audit(conn,session.user_id,'CREATE','shifts',sid,'SCHED-01D2: master shift normal dibuat')
        pub.notify_admin(conn)
    return sid


def add_patterns(session, *, weekdays, role, shift_id, location_id, needed, start, end=None, confirmed=False):
    _require_confirmed(session,confirmed)
    days=tuple(weekdays)
    if not days or any(type(d) is not int or not 1<=d<=7 for d in days) or len(set(days))!=len(days):
        raise ManagementError('Pilih hari 1–7 tanpa duplikasi.')
    field={'LOKET':'counter_id','POLI':'clinic_id','DOKTER':'room_id'}.get(role)
    if field is None:
        raise ManagementError('Role tidak valid.')
    rows=[dict(weekday=d,duty_type=role,shift_id=shift_id,needed=needed,valid_from=start,valid_until=end,
               **{k:location_id if k==field else None for k in ('counter_id','clinic_id','room_id')}) for d in sorted(days)]
    with _connect() as conn:
        repo.lock_configuration(conn); _authorized(conn,session)
        data=_snapshot(conn); now=gen.database_now(conn).astimezone(WIB)
        for row in rows:
            _validate_row(row,data,now)
        if repo.has_dependencies(conn,shift_id,start,end):
            raise ManagementError('Ada penugasan/override pada rentang shift; tidak diubah.')
        ids=[]
        for row in rows:
            pid=repo.insert_pattern(conn,row,session.user_id); ids.append(pid)
            repo.audit(conn,session.user_id,'CREATE','operational_weekly_demands',pid,'SCHED-01D2: pola mingguan dibuat')
        now=gen.database_now(conn).astimezone(WIB)
        for row in rows: _validate_row(row,data,now)
        pub.notify_admin(conn)
    return tuple(ids)


def move_patterns(session, expected_rows, target_shift_id, *, confirmed=False):
    """Ganti seluruh pilihan eksplisit yang belum mulai; riwayat tetap ada."""
    _require_confirmed(session,confirmed)
    expected=tuple(expected_rows)
    if not expected or len({r['id'] for r in expected})!=len(expected):
        raise ManagementError('Pilih pola unik yang akan dipindah.')
    with _connect() as conn:
        repo.lock_configuration(conn); _authorized(conn,session)
        data=_snapshot(conn); now=gen.database_now(conn).astimezone(WIB)
        fresh={r['id']:r for r in repo.future_patterns(conn,now.date())}
        prepared=[]
        for old in expected:
            if fresh.get(old['id'])!=old or old['shift_id']==target_shift_id:
                raise ManagementError('Pola berubah, sudah berlaku, atau shift tujuan sama. Muat ulang.')
            # Allow moving legacy invalid hours, but enforce old 3 jam sebelum shift as well.
            original=next((s for s in data['shifts'] if s['id']==old['shift_id']),None)
            if original is None: raise ManagementError('Shift lama tidak ditemukan.')
            new={**old,'shift_id':target_shift_id}
            _validate_row(new,data,now,old_shift=original)
            for sid in (old['shift_id'],target_shift_id):
                if repo.has_dependencies(conn,sid,old['valid_from'],old['valid_until']):
                    raise ManagementError('Ada penugasan/override pada rentang shift; tidak diubah.')
            prepared.append((old,new,original))
        ids=[]
        for old,new,original in prepared:
            repo.retire_pattern(conn,old['id'])
            pid=repo.insert_pattern(conn,new,session.user_id); ids.append(pid)
            repo.audit(conn,session.user_id,'UPDATE','operational_weekly_demands',old['id'],f'SCHED-01D2: pola dinonaktifkan, pengganti #{pid}')
            repo.audit(conn,session.user_id,'CREATE','operational_weekly_demands',pid,f'SCHED-01D2: pengganti pola #{old["id"]}')
        now=gen.database_now(conn).astimezone(WIB)
        for _,new,original in prepared: _validate_row(new,data,now,old_shift=original)
        pub.notify_admin(conn)
    return tuple(ids)
