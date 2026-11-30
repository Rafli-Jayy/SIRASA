"""Export the installed SIRASA schema (no row data, no migration, no restore)."""
from __future__ import annotations
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'sql' / 'SIRASA_SCHEMA_FINAL.sql'


def need(ok, message):
    if not ok:
        raise RuntimeError(message)


def pg_env(conn):
    info = conn.info
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('PG')}
    env.update(PGHOST=info.host, PGPORT=str(info.port), PGUSER=info.user,
               PGPASSWORD=info.password or '', PGCONNECT_TIMEOUT='10',
               PGOPTIONS='-c default_transaction_read_only=on')
    return env


def run(argv, env):
    result = subprocess.run(argv, env=env, cwd=ROOT, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, timeout=600, check=False)
    need(result.returncode == 0, Path(argv[0]).name + ' gagal (exit ' +
         str(result.returncode) + '); periksa path, versi PostgreSQL, izin dan koneksi.')
    return result.stdout


def verify_toc(raw, expected):
    lines = [line.strip() for line in raw.decode('utf-8').splitlines()
             if line.strip() and not line.lstrip().startswith(';')]
    # TOC format: dump-id; catalog-oid object-oid DESCRIPTION schema name owner
    entries = [re.sub(r'^\d+;\s+\d+\s+\d+\s+', '', line) for line in lines]
    need(all(entry != line for entry, line in zip(entries, lines)), 'Format TOC tidak dikenal')
    need(not any(re.match(r'^(TABLE DATA|MATERIALIZED VIEW DATA|SEQUENCE SET|BLOB(?:S| DATA)?|LARGE OBJECT(?: DATA)?)\s', e) for e in entries),
         'Archive mengandung data atau nilai sequence')
    tables = [m.group(1) for e in entries if (m := re.match(r'^TABLE sirasa ([a-z_][a-z0-9_]*)\s', e))]
    need(len(tables) == len(expected) and set(tables) == set(expected), 'Inventory archive berbeda dari schema aktual')
    need(any(e.startswith('SCHEMA - sirasa ') for e in entries), 'CREATE SCHEMA sirasa tidak ditemukan di archive')
    return len(tables)


# Explicitly reviewed checkpoint dependency inventory. Unknown names, versions,
# or locations fail closed; never interpolate arbitrary catalog strings into SQL.
CHECKPOINT_EXTENSIONS = {
    ('plpgsql', '1.0', 'pg_catalog'),
    ('pgcrypto', '1.4', 'public'),
    ('btree_gist', '1.8', 'public'),
}
EXTENSION_SQL = b"""-- SIRASA checkpoint dependencies (PostgreSQL 18, reviewed inventory).
-- Install the matching extension binaries on the target server first.
CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public VERSION '1.4';
CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public VERSION '1.8';
DO $sirasa_extension_check$
BEGIN
    IF (SELECT count(*) FROM pg_catalog.pg_extension e
        JOIN pg_catalog.pg_namespace n ON n.oid = e.extnamespace
        WHERE (e.extname, e.extversion, n.nspname) IN
        (('plpgsql', '1.0', 'pg_catalog'), ('pgcrypto', '1.4', 'public'),
         ('btree_gist', '1.8', 'public'))) <> 3 THEN
        RAISE EXCEPTION 'SIRASA: extension version or schema mismatch';
    END IF;
END;
$sirasa_extension_check$;

"""


def extension_prelude(rows):
    need(len(rows) == len(CHECKPOINT_EXTENSIONS) and set(rows) == CHECKPOINT_EXTENSIONS,
         'Inventory extension berbeda dari checkpoint yang direview; kirim hasil query extension')
    return EXTENSION_SQL


def add_extensions(data, rows):
    prelude = extension_prelude(rows)
    matches = list(re.finditer(rb'(?m)^CREATE SCHEMA sirasa;[ \t]*\r?$', data))
    need(len(matches) == 1, 'Posisi CREATE SCHEMA sirasa tidak unik')
    need(not re.search(rb'(?mi)^CREATE EXTENSION\s', data), 'Dump sudah berisi extension; review sebelum menggabungkan')
    offset = matches[0].start()
    return data[:offset] + prelude + data[offset:]


def verify_sql(data):
    need(data.strip() and re.search(rb'(?m)^CREATE SCHEMA sirasa;\s*$', data), 'SQL tidak memuat CREATE SCHEMA sirasa')
    need(re.search(rb'(?m)^CREATE TABLE sirasa\.examination_records\s*\(', data), 'Tabel examination_records tidak ditemukan')
    need(not re.search(rb'(?m)^COPY sirasa\.[^\n]+ FROM stdin;\s*$', data), 'SQL berisi COPY data')
    need(not re.search(rb"(?m)^SELECT pg_catalog\.setval\(", data), 'SQL berisi nilai sequence aktual')
    # Do not strip INSERT/UPDATE from function bodies: those are required runtime definitions.


def output_once(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with path.open('xb') as f:
            created = True
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        if created:
            path.unlink(missing_ok=True)
        raise


def export(pg_bin=None):
    sys.path.insert(0, str(ROOT))
    import preflight_normal_integration_001 as normal
    import deploy_normal_001 as deploy
    from app.repositories import system_repo
    from app.services import system_service
    need(not DEST.exists(), 'SIRASA_SCHEMA_FINAL.sql sudah ada; arsipkan versi lama dahulu (tidak ditimpa)')
    for name in ('NORMAL_DEPLOY_001_IN_PROGRESS.json', 'UI_POLI_001_IN_PROGRESS.json', 'DOCTOR_EXAM_001_IN_PROGRESS.json'):
        need(not (ROOT / name).exists(), 'Deployment belum selesai: ' + name)
    dump = deploy.pg_executable('pg_dump', pg_bin)
    restore = deploy.pg_executable('pg_restore', str(Path(dump).parent))
    with tempfile.TemporaryDirectory(prefix='sirasa_schema_export_') as tmp, normal.connect_normal() as conn:
        archive = Path(tmp) / 'schema.dump'
        plain = Path(tmp) / 'schema.sql'
        env = pg_env(conn)
        with conn.transaction(force_rollback=True):
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            need(conn.execute('SELECT current_database()').fetchone() == ('sirasa_db',), 'Bukan database normal sirasa_db')
            expected = normal.tables(conn)
            need(len(expected) == 40 and 'examination_records' in expected, 'Schema aktual bukan checkpoint 40 tabel')
            ready = system_service._evaluate_inventory(system_repo.inspect_database(conn, 'sirasa'), 'sirasa')
            need(ready.ready and ready.table_count == 40, 'Kontrak schema source tidak lulus')
            need(not conn.execute("SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='sirasa' AND p.proname IN ('dev_now','dev_clock_change')").fetchone(), 'Clock DEV terdeteksi; ekspor dihentikan')
            extensions = conn.execute("SELECT e.extname, e.extversion, n.nspname FROM pg_catalog.pg_extension e JOIN pg_catalog.pg_namespace n ON n.oid=e.extnamespace ORDER BY e.extname").fetchall()
            extension_prelude(extensions)
            print('PASS extension checkpoint: plpgsql 1.0, pgcrypto 1.4, btree_gist 1.8', flush=True)
            print('PASS schema aktual: 40 tabel; kontrak source; database normal', flush=True)
            snapshot = conn.execute('SELECT pg_export_snapshot()').fetchone()[0]
            run([dump, '--dbname=sirasa_db', '--format=custom', '--schema-only', '--schema=sirasa',
                 '--no-privileges', '--no-password', '--file='+str(archive), '--snapshot='+snapshot], env)
            count = verify_toc(run([restore, '--list', str(archive)], env), expected)
            run([restore, '--schema-only', '--no-owner', '--no-privileges', '--no-tablespaces',
                 '--file='+str(plain), str(archive)], env)
            data = plain.read_bytes()
            verify_sql(data)
            data = add_extensions(data, extensions)
            verify_sql(data)
        print(f'PASS TOC {count} tabel; tidak ada TABLE DATA atau SEQUENCE SET', flush=True)
    output_once(DEST, data)
    print('OUTPUT '+DEST.relative_to(ROOT).as_posix())
    print('SHA256 '+hashlib.sha256(data).hexdigest())
    print('SCHEMA EXPORT PASS — restore database baru belum diuji')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pg-bin', help='Folder bin PostgreSQL jika tidak ditemukan otomatis')
    args = p.parse_args()
    try:
        export(args.pg_bin)
    except Exception as exc:
        print('BLOCKED '+type(exc).__name__ + (': '+str(exc) if isinstance(exc, RuntimeError) else ' (detail sensitif tidak dicetak)'), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
