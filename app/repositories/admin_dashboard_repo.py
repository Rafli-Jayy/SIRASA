"""Agregasi dashboard Admin, tanpa mutasi atau informasi pasien."""
from .admin_monitor_repo import HISTORY, fetch

# Hanya ekspresi internal. Basis dan batas tanggal identik dengan daftar riwayat.
DIMENSIONS = {
    'service': ('result',), 'calls': ('call_type', 'stage'),
    'tts': ('state',), 'activity': ('entity_name',),
    'attendance': ('assignment_status', "CASE WHEN check_out IS NOT NULL THEN 'CHECK-OUT' WHEN check_in IS NOT NULL THEN 'CHECK-IN' ELSE 'BELUM CHECK-IN' END"),
}


def history_counts(connection, kind, day):
    base = HISTORY[kind].rsplit(' ORDER BY ', 1)[0]
    dimensions = DIMENSIONS[kind]
    select = ', '.join(f'{expr} AS group{i}' for i, expr in enumerate(dimensions))
    group = ', '.join(str(i+1) for i in range(len(dimensions)))
    return fetch(connection, f'SELECT {select}, count(*) AS count FROM ({base}) AS history GROUP BY {group}', (day, day))


def queue_counts(connection, day):
    return fetch(connection, '''SELECT q.stage, q.status, count(*) AS count
        FROM sirasa.queue_entries q JOIN sirasa.tickets t ON t.id=q.ticket_id
        WHERE t.service_date=%s AND q.stage IN ('LOKET','POLI')
        GROUP BY q.stage,q.status''', (day,))


def old_claims(connection,day):
    return fetch(connection, """SELECT count(*) AS count FROM sirasa.queue_entries q
      JOIN sirasa.tickets t ON t.id=q.ticket_id
      WHERE t.service_date<%s AND q.stage IN ('LOKET','POLI')
      AND q.status IN ('DIPANGGIL','DILAYANI')
      AND (q.claimed_counter_id IS NOT NULL OR q.claimed_room_id IS NOT NULL)""", (day,))[0]['count']
