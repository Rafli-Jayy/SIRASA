"""Build a deterministic incremental diff from the pinned REV-006 snapshot.
No source writes here, no DB access. Preflight owns the temporary tree.
"""
from pathlib import Path
from hashlib import sha256
from difflib import unified_diff
import re


def replace(text, old, new, count=1):
    actual = text.count(old)
    if actual != count:
        raise ValueError(f'Expected {count}, got {actual}: {old[:100]}')
    return text.replace(old, new)


def cursor_reader(text, anchor, old, new):
    text = replace(text, anchor, anchor+'\nfrom .scheduling_inputs_repo import _decode_shift_ends')
    return replace(text, old, new)


def strict_date(text):
    # Only the DUTIES reader, not old attendance reconciliation.
    pattern = (r"\(da\.work_date=\(statement_timestamp\(\) AT TIME ZONE 'Asia/Jakarta'\)::date\n"
               r"\s+OR \(da\.work_date=\(statement_timestamp\(\) AT TIME ZONE 'Asia/Jakarta'\)::date-1\n"
               r"\s+AND sh\.starts_at <= statement_timestamp\(\)\n"
               r"\s+AND statement_timestamp\(\) < sh\.ends_at\n"
               r"\s+AND sh\.daily_status IS DISTINCT FROM 'DITUTUP'\)\)")
    text,n=re.subn(pattern,"da.work_date=(statement_timestamp() AT TIME ZONE 'Asia/Jakarta')::date",text)
    if n!=1: raise ValueError('DUTIES date contract mismatch')
    return text


def transform(path, text):
    p=Path(path).name
    if p=='scheduling_inputs_repo.py':
        return replace(text, '\n\ndef _shift_rows(conn, sql, params=()):', '''\n\ndef _decode_shift_ends(rows):
    """Decode explicit end_time::text projections only; never coerce 24:00 to 00:00."""
    for row in rows:
        if 'end_time' in row:
            row['end_time'] = parse_shift_clock(row['end_time'], end=True)
    return rows


def _shift_rows(conn, sql, params=()):''')
    if p in ('loket_repo.py','poli_repo.py'):
        if p=='loket_repo.py':
            text=cursor_reader(text,'from ..realtime import publish_change','return [dict(zip(columns, row)) for row in cursor.fetchall()]','return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])')
            text=replace(text,'sh.start_time, sh.end_time,','sh.start_time, sh.end_time::text AS end_time,')
        else:
            text=cursor_reader(text,'from ..realtime import publish_change','return [dict(zip(keys, row)) for row in cursor.fetchall()]','return _decode_shift_ends([dict(zip(keys, row)) for row in cursor.fetchall()])')
            text=replace(text,'sh.start_time,sh.end_time,','sh.start_time,sh.end_time::text AS end_time,')
        return strict_date(text)
    if p=='checkout_repo.py':
        text=replace(text,'\n\ndef _rows(cur):','\nfrom .scheduling_inputs_repo import _decode_shift_ends\n\n\ndef _rows(cur):')
        text=replace(text,'return [dict(zip(keys, r)) for r in cur.fetchall()]','return _decode_shift_ends([dict(zip(keys, r)) for r in cur.fetchall()])')
        return replace(text,'sh.name AS shift_name, sh.end_time,','sh.name AS shift_name, sh.end_time::text AS end_time,')
    if p=='admin_monitor_repo.py':
        text=cursor_reader(text,'from .loket_repo import _DAILY_STREAK','return [dict(zip(columns, row)) for row in cursor.fetchall()]','return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])')
        text=replace(text,'s.start_time, s.end_time,','s.start_time, s.end_time::text AS end_time,')
        text=replace(text,'s.start_time,s.end_time,','s.start_time,s.end_time::text AS end_time,',2)
        text=replace(text,'work_date IN (%s::date, %s::date - 1)','work_date=%s::date')
        return replace(text,'""", (day,)*2)','""", (day,))')
    if p=='admin_repo.py':
        text=cursor_reader(text,'from ..realtime import publish_change','return [dict(zip(columns, row)) for row in cursor.fetchall()]','return _decode_shift_ends([dict(zip(columns, row)) for row in cursor.fetchall()])')
        return replace(text,'SELECT id, name, start_time, end_time, is_active','SELECT id, name, start_time, end_time::text AS end_time, is_active')
    if p in ('staff_availability_repo.py','staff_emergency_impact_repo.py','staff_replacement_repo.py'):
        text=replace(text,'from .scheduling_inputs_repo import _rows','from .scheduling_inputs_repo import _rows, _shift_rows')
        if p=='staff_availability_repo.py':
            text=replace(text,"return _rows(conn, '''SELECT d.id,d.work_date", "return _shift_rows(conn, '''SELECT d.id,d.work_date")
            return replace(text,'s.start_time,s.end_time FROM','s.start_time,s.end_time::text AS end_time FROM')
        if p=='staff_replacement_repo.py':
            text=replace(text,"rows = _rows(conn, '''SELECT d.id,d.user_id", "rows = _shift_rows(conn, '''SELECT d.id,d.user_id")
            return replace(text,'s.start_time,s.end_time,s.is_active','s.start_time,s.end_time::text AS end_time,s.is_active')
        text=replace(text,'return _rows(conn, """\n        SELECT d.id, d.work_date','return _shift_rows(conn, """\n        SELECT d.id, d.work_date')
        text=replace(text,'sh.name AS shift_name, sh.start_time, sh.end_time,','sh.name AS shift_name, sh.start_time, sh.end_time::text AS end_time,')
        # Keep old open attendances; remove previous-day active-window admission.
        text=replace(text,"""               OR (d.status='TERJADWAL' AND sh.is_active
                   AND sh.daily_status IS DISTINCT FROM 'DITUTUP'
                   AND (sh.starts_at AT TIME ZONE 'Asia/Jakarta') <= %s
                   AND (sh.ends_at AT TIME ZONE 'Asia/Jakarta') > %s)
""",'')
        text=replace(text,'local_now.date(), local_now.date(), local_now.time(), local_now, local_now','local_now.date(), local_now.date(), local_now.time()')
        text=replace(text,'Tugas hari ini yang sudah mulai, shift lintas malam yang masih berjalan,','Tugas hari ini yang sudah mulai, tugas dengan riwayat hari ini,')
        return text
    if p=='admin_monitor_service.py':
        text=replace(text,'from datetime import datetime, timedelta','from datetime import datetime, timedelta\nfrom .scheduling_rules import ShiftWindow, WIB')
        return replace(text,"    start = datetime.combine(day, row['start_time'], tzinfo=now.tzinfo)\n    end = datetime.combine(day, row['end_time'], tzinfo=now.tzinfo)\n    if row['end_time'] < row['start_time']:\n        end += timedelta(days=1)\n    return start, end", "    window = ShiftWindow(day, row['start_time'], row['end_time'])\n    # repo.clock returns naive WIB; also support explicitly aware observations.\n    if now.utcoffset() is None:\n        return window.starts_at.replace(tzinfo=None), window.ends_at.replace(tzinfo=None)\n    return window.starts_at, window.ends_at")
    if p=='menu_loket.py':
        text=replace(text,'from ..services import checkout_service as checkout','from ..services import checkout_service as checkout\nfrom ..services.scheduling_rules import ShiftWindow')
        return replace(text,'        start = datetime.combine(d.work_date, d.start_time, tzinfo=WIB)\n        end = datetime.combine(d.work_date, d.end_time, tzinfo=WIB)\n        if d.end_time < d.start_time:\n            end += timedelta(days=1)', '        window = ShiftWindow(d.work_date, d.start_time, d.end_time)\n        start, end = window.starts_at, window.ends_at')
    if p=='admin_dashboards.py':
        text=replace(text,'from ..utils.formatters import date_label','from ..utils.formatters import date_label\nfrom ..services.scheduling_rules import parse_shift_clock, shift_clock_key, format_shift_clock')
        return replace(text,'''                a,b=time.fromisoformat(str(r['start_time'])),time.fromisoformat(str(r['end_time']))
                if r['is_active'] and a<=now<b:running.append(r)
                # Jam 24h, skala tetap. Tidak menyiratkan kehadiran.
                start=(a.hour*60+a.minute)//60;end=(b.hour*60+b.minute+59)//60
                lines.append(f'{r["name"]}: {a:%H:%M}–{b:%H:%M}  '+('░'*start+'━'*max(0,end-start)+'░'*max(0,24-end)))''','''                a=parse_shift_clock(str(r['start_time']))
                b=parse_shift_clock(str(r['end_time']), end=True)
                first,last=shift_clock_key(a),shift_clock_key(b,end=True)
                if r['is_active'] and first<=shift_clock_key(now)<last:running.append(r)
                # Jam 24h, skala tetap. Tidak menyiratkan kehadiran.
                hour=3_600_000_000
                start=first//hour;end=(last+hour-1)//hour
                lines.append(f'{r["name"]}: {a:%H:%M}–{format_shift_clock(b,end=True)}  '+('░'*start+'━'*max(0,end-start)+'░'*max(0,24-end)))''')
    if p in ('loket_service.py','poli_service.py'):
        text=replace(text,'from . import voice_call_service as voice','from . import voice_call_service as voice\nfrom .scheduling_rules import ShiftEnd')
        return replace(text,'    end_time: time\n','    end_time: ShiftEnd\n')
    if p=='staff_emergency_service.py':
        # Only format the end marker, never change emergency eligibility.
        text=replace(text,'from .scheduling_rules import ', 'from .scheduling_rules import format_shift_clock, ',1) if 'from .scheduling_rules import ' in text else text
        if 'format_shift_clock' not in text: raise ValueError('Import staff emergency clock not found')
        return replace(text,"{row['end_time']:%H:%M}","{format_shift_clock(row['end_time'],end=True)}")
    raise ValueError(f'No transform: {path}')


def build(root, expected):
    chunks=[]
    for path,digest in expected.items():
        raw=(root/path).read_bytes()
        if sha256(raw).hexdigest()!=digest:
            raise ValueError(f'Hash mismatch {path}')
        old=raw.decode('utf-8')
        new=transform(path,old)
        if old==new: raise ValueError(f'No change: {path}')
        compile(new,path,'exec')
        chunks.append(f'diff --git a/{path} b/{path}\n'+''.join(unified_diff(old.splitlines(True),new.splitlines(True),fromfile=f'a/{path}',tofile=f'b/{path}')))
    return ''.join(chunks).encode('utf-8')
