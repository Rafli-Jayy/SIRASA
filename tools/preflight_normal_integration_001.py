"""Stage normal SIRASA candidate 28, dry-run the eight original SQL fragments, always rollback."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback
from datetime import datetime
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
BASE = 'b38cfb8e184c1582119a02b37ca70b620e10be9c'
BASE28 = '85a83b512b9c014c6fe0dcbad42ca367bd9302c374196609204d61ff1619cffa'
STAGES = ('REV006', 'Holiday', 'Cutoff', 'Replan', 'Capacity', 'Poli-Dokter', 'Operational', 'HSC')


def need(condition, message):
    if not condition:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return data.replace(b'\r\n', b'\n')


def inventory(root):
    return {p.relative_to(root).as_posix(): p for folder in ('app', 'tests')
            for p in (root/folder).rglob('*') if p.is_file()
            and '__pycache__' not in p.parts and p.suffix not in ('.pyc', '.pyo')
            and not any(x.startswith('.') for x in p.relative_to(root).parts)}


def plan_source(original, candidate, local, emit):
    old, new, active = (inventory(p) for p in (original, candidate, local))
    need(not set(old) - set(new), 'Candidate deletes tracked source; manual review required')
    changes, conflicts = {}, []
    for name, path in sorted(new.items()):
        desired = path.read_bytes()
        before = old[name].read_bytes() if name in old else None
        current = active[name].read_bytes() if name in active else None
        # Only newline normalization; no merging, no silently accepting local edits.
        if current is not None and canonical(current) == canonical(desired):
            continue
        if (before is None and current is None) or (before is not None and current is not None and canonical(current) == canonical(before)):
            changes[name] = {'before_sha256': sha(current) if current is not None else None, 'after_sha256': sha(desired)}
        else:
            conflicts.append(name)
    extras = sorted(set(active) - set(new))
    for name in extras:
        emit('LOCAL EXTRA '+name)
    for name in conflicts:
        emit('LOCAL CONFLICT '+name)
    need(not conflicts and not extras, 'Source lokal berbeda dari baseline/kandidat; jangan overwrite. Kirim laporan untuk review.')
    for name in changes:
        emit('STAGE '+name)
    emit(f'PASS source comparison: {len(changes)} changed/new files; no local conflict')
    return changes


def reconstruct(target, original, scratch, emit):
    import preflight_batch_hsc_001 as hsc
    import preflight_batch_operational_001 as op
    import preflight_batch_poli_dokter_001 as p
    import preflight_batch_capacity_loket_001 as batch
    import preflight_schedule_holiday_replan_rev006_001 as r
    import preflight_schedule_holiday_cutoff_rev006_001 as c
    import preflight_schedule_holiday_rev006_001 as h
    import preflight_schedule_rev006_postgresql_001 as bridge
    import preflight_schedule_legacy_compat_24h_001 as legacy
    for module in (hsc, op, p, batch):
        for path in module.PIN:
            module.checked(path)
    items = hsc.snapshot(op,p,batch,r,c,h,target,scratch,emit)
    need(sha(items[-1]) == BASE28 and (ROOT/hsc.PATCH).read_bytes() == items[-1], 'Candidate 28 hash differs from PASS')
    base = legacy.operational.snapshot.adapter.core.audit.prev.base
    need(base.git(ROOT,'rev-parse','HEAD').decode().strip() == BASE, 'Git HEAD changed')
    base.extract_sources(ROOT,BASE,original)
    hsc.offline(h,target,scratch,items[-1],emit)
    raw = bridge.candidate_body(bridge.checked(bridge.SQL))
    marker = '-- Test range arithmetic and existing effective snapshots without modifying rows.'
    need(raw.count(marker)==1, 'REV006 DDL boundary differs')
    raw = raw.split(marker)[0]
    need(raw.count('\nBEGIN;\n')==1, 'REV006 wrapper differs')
    first = raw.split('\nBEGIN;\n',1)[1]
    tx = 'SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE;'
    need(first.startswith(tx+'\n'), 'REV006 transaction header differs')
    first = first.removeprefix(tx+'\n')
    fragments = [first,h.sql_body(),c.extra_sql(),r.sql_body(),batch.sql_body(),p.sql_body(),op.sql_body(),hsc.sql_body()]
    for name, body in zip(STAGES,fragments):
        need(not any(line.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for line in body.splitlines()), 'Unexpected transaction statement in '+name)
        emit('PIN SQL '+name+' '+sha(body.encode('utf-8')))
    return fragments


def connect_normal():
    from dotenv import dotenv_values
    import psycopg
    need((ROOT/'.env').is_file(), 'File .env normal tidak ditemukan')
    e = {k:v for k,v in dotenv_values(ROOT/'.env').items() if v is not None}
    e.update({k:v for k,v in os.environ.items() if k.startswith('DB_')})
    need(e.get('DB_NAME','sirasa_db')=='sirasa_db', 'DB_NAME harus sirasa_db; jangan ubah .env')
    return psycopg.connect(host=e.get('DB_HOST','localhost'), port=int(e.get('DB_PORT','5432')),
                           dbname='sirasa_db', user=e.get('DB_USER','postgres'), password=e.get('DB_PASSWORD',''),
                           connect_timeout=int(e.get('DB_CONNECT_TIMEOUT','5')), autocommit=True,
                           options='-c search_path=pg_catalog -c lock_timeout=3000 -c statement_timeout=120000')


def tables(conn):
    return [r[0] for r in conn.execute("SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' AND c.relkind IN ('r','p') ORDER BY c.relname").fetchall()]


def rows_state(conn, names):
    from psycopg import sql
    # All row digests are computed inside PostgreSQL, never printed or saved.
    out = {}
    for name in names:
        query = sql.SQL("SELECT count(*),md5(coalesce(string_agg(h,'' ORDER BY h),'')) FROM (SELECT md5(to_jsonb(t)::text) AS h FROM sirasa.{} t) x").format(sql.Identifier(name))
        out[name] = conn.execute(query).fetchone()
    return out


def catalog_state(conn):
    queries = (
        "SELECT c.relname,c.relkind,a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attidentity,a.attgenerated,pg_get_expr(d.adbin,d.adrelid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum WHERE n.nspname='sirasa' ORDER BY c.relname,a.attnum",
        "SELECT p.oid::regprocedure::text,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='sirasa' AND p.prokind IN ('f','p') ORDER BY 1",
        "SELECT c.relname,pg_get_viewdef(c.oid) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' AND c.relkind IN ('v','m') ORDER BY 1",
        "SELECT c.relname,x.conname,pg_get_constraintdef(x.oid),x.convalidated,x.condeferrable,x.condeferred FROM pg_constraint x JOIN pg_class c ON c.oid=x.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' ORDER BY 1,2",
        "SELECT c.relname,t.tgname,t.tgenabled,pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' ORDER BY 1,2",
        "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='sirasa' ORDER BY 1",
        "SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='sirasa' ORDER BY 1",
    )
    return tuple(conn.execute(q).fetchall() for q in queries)


def maintenance_gate(conn, emit):
    need(conn.execute('SELECT current_database()').fetchone()==('sirasa_db',),'Wrong database')
    need(not conn.execute("SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend' LIMIT 1").fetchone(), 'Masih ada koneksi lain ke sirasa_db; tutup semua CLI, worker dan Query Tool')
    need(not conn.execute("SELECT 1 FROM pg_event_trigger WHERE evtenabled<>'D' LIMIT 1").fetchone(), 'Active event trigger: review required')
    checks = {
        'active tickets': "SELECT count(*) FROM sirasa.tickets WHERE final_status='AKTIF'",
        'open attendance': "SELECT count(*) FROM sirasa.attendances WHERE checked_out_at IS NULL",
        'open visits': "SELECT count(*) FROM sirasa.visits WHERE ended_at IS NULL",
        'open examinations': "SELECT count(*) FROM sirasa.examinations WHERE ended_at IS NULL",
        'active counter services': "SELECT count(*) FROM sirasa.counter_services WHERE result='SEDANG_PROSES'",
        'active queue entries': "SELECT count(*) FROM sirasa.queue_entries WHERE status IN ('MENUNGGU','DIPANGGIL','DILAYANI','DITANGGUHKAN')",
        'pending/in-progress TTS': "SELECT count(*) FROM sirasa.tts_events WHERE state IN ('MENUNGGU','DIPROSES')",
    }
    blocked = []
    for label,q in checks.items():
        n = conn.execute(q).fetchone()[0]
        emit(f'GATE {label}: {n}')
        if n:
            blocked.append(label)
    need(not blocked, 'Kewajiban pelayanan/kehadiran lama belum kosong; selesaikan melalui CLI normal. Tidak ada reset.')


def dry_run(fragments, emit):
    import psycopg
    from psycopg import sql
    from app.repositories import system_repo
    from app.services import system_service
    before_rows = before_catalog = names = None
    with connect_normal() as conn:
        try:
            with conn.transaction(force_rollback=True):
                conn.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE')
                names = tables(conn)
                need(len(names)==33, 'Schema normal bukan baseline 33 tabel; stop')
                conn.execute(sql.SQL('LOCK TABLE {} IN ACCESS EXCLUSIVE MODE NOWAIT').format(sql.SQL(', ').join(sql.Identifier('sirasa',n) for n in names)))
                maintenance_gate(conn, emit)
                before_rows, before_catalog = rows_state(conn,names), catalog_state(conn)
                emit('PASS baseline inventory + all 33 table row fingerprints captured internally')
                for i,(name,body) in enumerate(zip(STAGES,fragments),1):
                    with psycopg.ClientCursor(conn) as cur:
                        cur.execute(body)
                        while cur.nextset():
                            pass
                    emit(f'PASS rollback DDL {i}/8 {name}')
                conn.execute('SET CONSTRAINTS ALL IMMEDIATE')
                result = system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa')
                need(result.ready and result.table_count==39, 'Candidate normal schema contract not ready: '+','.join(result.missing_tables+result.missing_views+result.missing_functions+result.missing_triggers))
                need(rows_state(conn,names)==before_rows, 'Existing row data changed during DDL dry-run')
                need(all(conn.execute(sql.SQL('SELECT count(*) FROM {}').format(sql.Identifier('sirasa',n))).fetchone()==(0,) for n in set(tables(conn))-set(names)), 'New table not empty')
                emit('PASS candidate schema contract: 39 tables; all existing rows unchanged; new tables empty')
        finally:
            if before_rows is not None and before_catalog is not None:
                # Same connection, fresh transaction after forced rollback. No changes applied.
                with conn.transaction(force_rollback=True):
                    conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
                    need(tables(conn)==names and rows_state(conn,names)==before_rows and catalog_state(conn)==before_catalog, 'ROLLBACK VERIFICATION FAILED: stop all clients and investigate')
                emit('PASS ROLLBACK: original tables, rows, routines, views, constraints, indexes, triggers and sequence values match')
    return True


def stage_archive(destination, target, changes, fragments):
    manifest={'baseline':BASE,'candidate28':BASE28,'database':'sirasa_db','files':changes,
              'sql_stages':{n:sha(b.encode('utf-8')) for n,b in zip(STAGES,fragments)},'release_ready':False}
    with destination.open('xb') as out:
        with ZipFile(out,'w',ZIP_DEFLATED) as z:
            for name in changes:
                z.write(target/name, 'source_delta/'+name)
            z.writestr('MANIFEST.json',json.dumps(manifest,indent=2))
            z.writestr('MIGRATION_REVIEW_ROLLBACK_ONLY.txt','-- REVIEW ONLY. NOT FOR MANUAL COMMIT.\nBEGIN;\nSET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE;\n'+'\n'.join('-- STAGE '+n+'\n'+b for n,b in zip(STAGES,fragments))+'\nROLLBACK;\n')
            z.writestr('README.txt','Staging only; do NOT extract source_delta into active project, or run migration manually. No release approval. Positive patient/checkout/HSC/concurrency/CLI tests remain.\n')
    with ZipFile(destination) as z:
        need(z.testzip() is None,'Stage archive corrupt')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-normal',action='store_true',required=True,help='Confirm backup and all normal clients/worker/executor/Query Tools closed; rollback only')
    parser.parse_args()
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    report=ROOT/f'NORMAL_INTEGRATION_001_REPORT_{stamp}.txt'
    with report.open('x',encoding='utf-8',newline='\n') as f:
        def emit(m):
            print(m,flush=True); f.write(m+'\n'); f.flush()
        try:
            with tempfile.TemporaryDirectory(prefix='sirasa_normal28_') as tmp:
                scratch=Path(tmp); target=scratch/'candidate'; target.mkdir(); original=scratch/'original'; original.mkdir()
                env_hash=sha((ROOT/'.env').read_bytes())
                fragments=reconstruct(target,original,scratch,emit)
                changes=plan_source(original,target,ROOT,emit)
                need(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Normal app imported before staging')
                sys.path.insert(0,str(target))
                dry_run(fragments,emit)
                need(sha((ROOT/'.env').read_bytes())==env_hash,'.env changed externally')
                need(plan_source(original,target,ROOT,lambda _:None)==changes,'Source changed during preflight')
                path=ROOT/f'SIRASA_NORMAL_STAGE_001_{stamp}.zip'
                stage_archive(path,target,changes,fragments)
                emit('OUTPUT '+path.name)
            emit('NORMAL INTEGRATION PREPARATION PASS — staging only, NOT RELEASE PASS')
            emit('NOT TESTED: actual CLI with normal clock, positive patient/reservation/exam, auto checkout, HSC after cutoff, concurrent clients, real COMMIT, actual hardware. No installation.')
            return 0
        except Exception as exc:
            emit(f'BLOCKED {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,FileNotFoundError,ImportError,ValueError)):
                emit(str(exc)[:400])
            elif getattr(exc,'diag',None) is not None:
                emit((exc.diag.message_primary or 'SQL error')[:350])
            for frame in traceback.extract_tb(exc.__traceback__):
                emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('STOP. Do not deploy. No automatic reset, source overwrite, or commit.')
            return 1
        finally:
            print('OUTPUT '+report.name,flush=True)


if __name__=='__main__':
    raise SystemExit(main())
