"""SQL terpusat DEV-023. Worker memegang advisory lock TTS yang sudah ada."""
import json


def one(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        return dict(zip((c.name for c in cur.description), row)) if row is not None else None


def execute(conn, sql, params=()):
    with conn.cursor() as cur:
        cur.execute(sql, params)


def available(conn):
    row = one(conn, "SELECT to_regclass('sirasa.voice_settings') IS NOT NULL AND to_regclass('sirasa.voice_test_requests') IS NOT NULL AND EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='sirasa' AND table_name='display_terminals' AND column_name='voice_runtime') AS ready")
    return bool(row and row['ready'])


def multi_available(conn):
    row = one(conn, "SELECT count(*)=4 AS ready FROM information_schema.columns WHERE table_schema='sirasa' AND table_name IN ('voice_settings','voice_test_requests') AND column_name IN ('engine_name','engine_options')")
    return bool(row and row['ready'])


def sherpa_available(conn):
    row = one(conn, """SELECT count(*)=2 AS ready FROM pg_constraint
        WHERE contype='c' AND convalidated AND (
        (conrelid=to_regclass('sirasa.voice_settings') AND conname='voice_settings_engine_023e_check') OR
        (conrelid=to_regclass('sirasa.voice_test_requests') AND conname='voice_test_requests_engine_023e_check'))""")
    return bool(row and row['ready'])


def settings(conn, *, lock=False):
    return one(conn, 'SELECT * FROM sirasa.voice_settings WHERE id=1' + (' FOR UPDATE' if lock else ''))


def initialize(conn, profile):
    execute(conn, '''INSERT INTO sirasa.voice_settings (id,model_name,length_scale,volume)
        VALUES (1,%s,%s,%s) ON CONFLICT (id) DO NOTHING''', profile)


def update(conn, profile, version, actor):
    if len(profile)==3:
        return one(conn, """UPDATE sirasa.voice_settings SET model_name=%s,length_scale=%s,volume=%s,
            engine_name='piper',engine_options='{}'::jsonb,version=version+1,updated_by=%s,updated_at=clock_timestamp()
            WHERE id=1 AND version=%s RETURNING version""", (*profile,actor,version))
    return one(conn, """UPDATE sirasa.voice_settings SET model_name=%s,length_scale=%s,volume=%s,
        engine_name=%s,engine_options=%s::jsonb,version=version+1,updated_by=%s,updated_at=clock_timestamp()
        WHERE id=1 AND version=%s RETURNING version""", (*profile[:4],json.dumps(profile[4]),actor,version))


def controller(conn):
    return one(conn, '''SELECT id,code,name,last_heartbeat_at,voice_runtime,
        EXTRACT(EPOCH FROM (clock_timestamp()-last_heartbeat_at)) AS age
        FROM sirasa.display_terminals WHERE is_active AND is_tts_controller''')


def register_controller(conn):
    # Existing designated controller is reused, never deactivate or replace another row.
    row = controller(conn)
    if row:
        return row['id']
    row = one(conn, '''INSERT INTO sirasa.display_terminals (code,name,is_tts_controller)
        VALUES ('VOICE-SIRASA','Pusat suara SIRASA',TRUE) ON CONFLICT (code) DO NOTHING RETURNING id''')
    return row['id'] if row else None


def heartbeat(conn, terminal_id, payload):
    execute(conn, '''UPDATE sirasa.display_terminals SET last_heartbeat_at=clock_timestamp(),voice_runtime=%s::jsonb
        WHERE id=%s AND is_active AND is_tts_controller''', (json.dumps(payload),terminal_id))


def latest_test(conn):
    return one(conn, '''SELECT *
        FROM sirasa.voice_test_requests ORDER BY id DESC LIMIT 1''')


def add_test(conn, actor, profile):
    if len(profile)==3:
        return one(conn, """INSERT INTO sirasa.voice_test_requests (requested_by,model_name,length_scale,volume)
            VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""", (actor,*profile))
    return one(conn, """INSERT INTO sirasa.voice_test_requests (requested_by,model_name,length_scale,volume,engine_name,engine_options)
        VALUES (%s,%s,%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING RETURNING id""", (actor,*profile[:4],json.dumps(profile[4])))


def expire_tests(conn, *, recover=False):
    execute(conn, '''UPDATE sirasa.voice_test_requests SET state='DILEWATI',finished_at=clock_timestamp(),failure_note='Permintaan kedaluwarsa'
        WHERE state='MENUNGGU' AND created_at<clock_timestamp()-interval '5 minutes' ''')
    if recover:
        execute(conn, '''UPDATE sirasa.voice_test_requests SET state='GAGAL',finished_at=clock_timestamp(),failure_note='Worker terputus; tidak diulang'
            WHERE state='DIPROSES' ''')


def claim_test(conn):
    return one(conn, '''UPDATE sirasa.voice_test_requests SET state='DIPROSES' WHERE id=(
        SELECT id FROM sirasa.voice_test_requests WHERE state='MENUNGGU'
        AND NOT EXISTS (SELECT 1 FROM sirasa.tts_events WHERE state='MENUNGGU')
        ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *''')


def finish_test(conn, ident, state, note=None):
    execute(conn, '''UPDATE sirasa.voice_test_requests SET state=%s,failure_note=%s,finished_at=clock_timestamp()
        WHERE id=%s AND state='DIPROSES' ''', (state,note,ident))


def patients_waiting(conn):
    return one(conn,"SELECT EXISTS (SELECT 1 FROM sirasa.tts_events WHERE state='MENUNGGU') AS waiting")['waiting']


def heartbeat_owned(conn, terminal_id, payload, owner_pid):
    """Koneksi terpisah hanya boleh menerbitkan status pemilik speaker lock."""
    from .tts_repo import _ADVISORY_KEY
    with conn.cursor() as cur:
        cur.execute("SET LOCAL statement_timeout = '3000ms'")
        cur.execute('''UPDATE sirasa.display_terminals SET last_heartbeat_at=clock_timestamp(),voice_runtime=%s::jsonb
            WHERE id=%s AND is_active AND is_tts_controller AND EXISTS (
                SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted
                AND pid=%s AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
                AND classid=%s::oid AND objid=%s::oid AND objsubid=2 AND mode='ExclusiveLock')''',
            (json.dumps(payload), terminal_id, owner_pid, *_ADVISORY_KEY))
        if cur.rowcount != 1:
            raise RuntimeError('Terminal atau lock speaker tidak tersedia')
