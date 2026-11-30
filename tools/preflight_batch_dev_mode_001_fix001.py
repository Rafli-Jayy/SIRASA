"""Candidate 29: create a NEW isolated DEV database/workspace; normal DB schema read-only."""
from __future__ import annotations
import argparse, getpass, hashlib, json, os, shutil, subprocess, sys, tempfile, traceback
from pathlib import Path
from datetime import datetime, timedelta, timezone
from batch_dev_mode_001.overlay import build, sql_clock, SQL_CLOCK
ROOT=Path(__file__).resolve().parents[1]
T=Path(__file__).resolve().parent/'batch_dev_mode_001'
WORK=ROOT/'sirasa_dev_workspace'
DB='sirasa_dev_db'; NORMAL='sirasa_db'
BASE28='85a83b512b9c014c6fe0dcbad42ca367bd9302c374196609204d61ff1619cffa'
WIB=timezone(timedelta(hours=7))
PAYLOAD={'sql/candidates/BATCH_DEV_MODE_001.sql': 'bd1ed5e646e5bfdde6fd3145d95ccea60309dd2eeed3de6ea5b5eda4d9be07fc', 'tools/batch_dev_mode_001/__init__.py': 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855', 'tools/batch_dev_mode_001/dev_clock.py': 'a6de0841bba2cc17deeb1c78443bdff81604853a8abcc032c4fd9a152a353413', 'tools/batch_dev_mode_001/overlay.py': '237d9bf415f6c2d2a035f2ce52cac65521705bdaa1b49bdfd24c6cfa4a17e560', 'tools/batch_dev_mode_001/test_dev_overlay.py': '0cb8be8a0192bfa2acb88e2b79975554c059f378a7c4bfae612a3f3737db860e', 'tools/run_dev_mode_001.py': '5fbc20e7eb3bf115a3a4c762d2fb9cec85c177fee1f4c53bf97cd415e7547da1'}

def need(ok,msg):
    if not ok:raise RuntimeError(msg)

def sha(data):return hashlib.sha256(data).hexdigest()

def source_settings():
    from dotenv import dotenv_values
    need((ROOT/'.env').is_file(),'.env normal tidak tersedia')
    e={k:v for k,v in dotenv_values(ROOT/'.env').items() if v is not None}
    e.update({k:v for k,v in os.environ.items() if k.startswith('DB_')})
    need(e.get('DB_NAME',NORMAL)==NORMAL,'DB_NAME pada konfigurasi normal wajib sirasa_db; jangan mengganti .env')
    return dict(host=e.get('DB_HOST','localhost'),port=int(e.get('DB_PORT','5432')),user=e.get('DB_USER','postgres'),password=e.get('DB_PASSWORD',''),connect_timeout=int(e.get('DB_CONNECT_TIMEOUT','5')))

def pg_executable(name,folder):
    if folder:
        p=Path(folder)/(name+('.exe' if os.name=='nt' else ''))
        need(p.is_file(),name+' tidak ditemukan dalam --pg-bin');return str(p)
    p=shutil.which(name)
    if p:return p
    if os.name=='nt':
        base=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'PostgreSQL'
        for version in sorted(base.glob('*'),key=lambda p:tuple(int(x) if x.isdigit() else 0 for x in p.name.split('.')),reverse=True):
            p=version/'bin'/(name+'.exe')
            if p.is_file():return str(p)
    raise RuntimeError(name+' tidak ditemukan. Gunakan --pg-bin "C:\\Program Files\\PostgreSQL\\18\\bin"')

def pg_env(params,readonly):
    e={k:v for k,v in os.environ.items() if not k.upper().startswith('PG')}
    e.update(PGHOST=str(params['host']),PGPORT=str(params['port']),PGUSER=str(params['user']),PGPASSWORD=params['password'],PGCONNECT_TIMEOUT=str(params['connect_timeout']),PGOPTIONS='-c default_transaction_read_only='+('on' if readonly else 'off'))
    return e

def run_tool(argv,params,readonly):
    # Do not echo argv, stderr, schema, passwords, or connection strings to report.
    r=subprocess.run(argv,env=pg_env(params,readonly),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=180,check=False)
    need(r.returncode==0,Path(argv[0]).name+' gagal (exit '+str(r.returncode)+'); periksa versi PostgreSQL, hak akses dan path')

def snapshot(target,scratch,emit):
    import preflight_batch_hsc_001 as hsc
    import preflight_batch_operational_001 as op
    import preflight_batch_poli_dokter_001 as p
    import preflight_batch_capacity_loket_001 as batch
    import preflight_schedule_holiday_replan_rev006_001 as r
    import preflight_schedule_holiday_cutoff_rev006_001 as c
    import preflight_schedule_holiday_rev006_001 as h
    import preflight_schedule_rev006_postgresql_001 as bridge
    for module in (hsc,op,p,batch):
        for path in module.PIN:module.checked(path)
    items=hsc.snapshot(op,p,batch,r,c,h,target,scratch,emit)
    need(sha(items[-1])==BASE28 and (ROOT/hsc.PATCH).read_bytes()==items[-1],'Kandidat 28 harus identik dengan laporan PASS 467 tes')
    base=bridge.candidate_body(bridge.checked(bridge.SQL))
    marker='-- Test range arithmetic and existing effective snapshots without modifying rows.'
    need(base.count(marker)==1,'Batas DDL REV006 berbeda')
    base=base.split(marker)[0]
    need(base.count('\nBEGIN;\n')==1,'Wrapper REV006 berbeda')
    # Original DDL guards explicitly name normal database; adapted ONLY for new DEV DB.
    base=base.split('\nBEGIN;\n',1)[1].replace("'sirasa_db'","'sirasa_dev_db'")
    holiday=h.sql_body()
    need(holiday.count("current_database() <> 'sirasa_db'")==1,'Holiday DEV gate drift')
    holiday=holiday.replace("current_database() <> 'sirasa_db'","current_database() <> 'sirasa_dev_db'")
    # Holiday Cutoff (23) exposes extra_sql, not sql_body. Explicit stage APIs.
    fragments=[base,holiday,c.extra_sql(),r.sql_body(),batch.sql_body(),p.sql_body(),op.sql_body(),hsc.sql_body()]
    emit('PASS 8 SQL fragments collected: REV006, Holiday, Cutoff, Replan, Capacity, Poli-Dokter, Operational, HSC')
    for body in fragments:need(not any(line.strip().upper() in ('BEGIN;','COMMIT;','ROLLBACK;','END TRANSACTION;') for line in body.splitlines()),'Unexpected transaction statement')
    return fragments

def verify_target(conn):
    need(conn.execute('SELECT current_database()').fetchone()==(DB,),'Target bukan database DEV')

def rewrite_database(conn,emit):
    from psycopg import sql
    conn.execute("ALTER TABLE sirasa.operational_checkout_countdowns ADD COLUMN dev_real_seen_at timestamptz NOT NULL DEFAULT pg_catalog.clock_timestamp()")
    # Actual catalog after every approved DDL applied. Preserve routine identity and attributes.
    funcs=conn.execute("""SELECT p.oid::regprocedure::text,p.proname,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='sirasa' AND p.prokind='f' AND p.proname NOT LIKE 'dev_%' ORDER BY p.oid""").fetchall()
    count=0
    for ident,name,definition in funcs:
        new=sql_clock(definition)
        # Countdown elapsed time follows virtual time; executor freshness remains real.
        if name=='operational_status_rev006':
            old="cd.last_seen_at>=sirasa.dev_statement_now()-interval '10 seconds'"
            need(new.count(old)==2,'Operational freshness anchor drift')
            new=new.replace(old,"cd.dev_real_seen_at>=pg_catalog.statement_timestamp()-interval '10 seconds'")
        if name=='operational_tick_rev006':
            pairs=(('timer.started_at,timer.last_seen_at,n,',"timer.started_at,CASE WHEN timer.dev_real_seen_at<pg_catalog.clock_timestamp()-interval '10 seconds' THEN NULL ELSE timer.last_seen_at END,n,"),
                ('INSERT INTO sirasa.operational_checkout_countdowns VALUES(p_att,n,n)','INSERT INTO sirasa.operational_checkout_countdowns(attendance_id,started_at,last_seen_at,dev_real_seen_at) VALUES(p_att,n,n,pg_catalog.clock_timestamp())'),
                ('started_at=excluded.started_at,last_seen_at=excluded.last_seen_at','started_at=excluded.started_at,last_seen_at=excluded.last_seen_at,dev_real_seen_at=excluded.dev_real_seen_at'),
                ('SET last_seen_at=n WHERE','SET last_seen_at=n,dev_real_seen_at=pg_catalog.clock_timestamp() WHERE'))
            for old,repl in pairs:
                need(new.count(old)==1,'Operational tick anchor drift: '+old);new=new.replace(old,repl)
        if new!=definition:
            conn.execute(new);count+=1;emit('CLOCK SQL FUNCTION '+ident)
    views=conn.execute("""SELECT c.relname,pg_get_viewdef(c.oid,true) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='sirasa' AND c.relkind='v' ORDER BY c.relname""").fetchall()
    vc=0
    for name,query in views:
        new=sql_clock(query)
        if new!=query:
            conn.execute(sql.SQL('CREATE OR REPLACE VIEW sirasa.{} AS ').format(sql.Identifier(name))+sql.SQL(new));vc+=1;emit('CLOCK SQL VIEW '+name)
    defaults=conn.execute("""SELECT c.relname,a.attname,pg_get_expr(d.adbin,d.adrelid) FROM pg_attrdef d JOIN pg_class c ON c.oid=d.adrelid JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=d.adnum WHERE n.nspname='sirasa' AND c.relname NOT LIKE 'dev_%' AND a.attgenerated='' ORDER BY c.relname,a.attname""").fetchall()
    dc=0
    for name,column,expr in defaults:
        # Voice control/technical timestamps remain real. Call and TTS queue events use simulation time.
        if name in ('display_terminals','voice_settings','voice_test_requests') or column=='dev_real_seen_at':continue
        new=sql_clock(expr)
        if new!=expr:
            conn.execute(sql.SQL('ALTER TABLE sirasa.{} ALTER COLUMN {} SET DEFAULT ').format(sql.Identifier(name),sql.Identifier(column))+sql.SQL(new));dc+=1;emit('CLOCK SQL DEFAULT '+name+'.'+column)
    need(count>0 and dc>0,'Tidak menemukan sumber waktu SQL')
    emit(f'CLOCK SQL replacements functions={count} views={vc} defaults={dc}')

def seed(conn,password,day):
    verify_target(conn)
    # Brand-new database; no reset and no source data copied. One password for fictitious demo accounts only.
    from app.utils.security import hash_password
    h=hash_password(password)
    def insert(q,args):return conn.execute(q,args).fetchone()[0]
    actors={}
    for username,name,role in [('dev_admin','Administrator DEV','ADMIN'),('dev_loket1','Loket DEV 1','LOKET'),('dev_loket2','Loket DEV 2','LOKET'),('dev_poli','Poli DEV','POLI'),('dev_dokter','Dokter DEV','DOKTER')]:
        actors[username]=insert('INSERT INTO sirasa.users(username,full_name,role,password_hash) VALUES(%s,%s,%s,%s) RETURNING id',(username,name,role,h))
    admin=actors['dev_admin']
    conn.execute("INSERT INTO sirasa.queue_controls(queue_kind) VALUES('LOKET')")
    clinic=insert('INSERT INTO sirasa.clinics(code,name,estimated_exam_minutes,buffer_minutes) VALUES(%s,%s,%s,%s) RETURNING id',('DEV-UMUM','Poli Umum DEV',15,10))
    room=insert('INSERT INTO sirasa.rooms(clinic_id,code,name) VALUES(%s,%s,%s) RETURNING id',(clinic,'DEV-R1','Ruang Dokter DEV'))
    counters=[insert('INSERT INTO sirasa.counters(code,name) VALUES(%s,%s) RETURNING id',(f'DEV-L{i}',f'Loket DEV {i}')) for i in (1,2)]
    conn.execute('INSERT INTO sirasa.doctor_clinic_eligibility(doctor_user_id,clinic_id,created_by) VALUES(%s,%s,%s)',(actors['dev_dokter'],clinic,admin))
    pagi=insert('INSERT INTO sirasa.shifts(name,start_time,end_time) VALUES(%s,%s::time,%s::time) RETURNING id',('DEV Pagi','07:00','12:00'))
    malam=insert('INSERT INTO sirasa.shifts(name,start_time,end_time) VALUES(%s,%s::time,%s::time) RETURNING id',('DEV Malam','20:00','24:00'))
    period=insert('INSERT INTO sirasa.scheduling_periods(week_start,week_end,created_by) VALUES(%s,%s,%s) RETURNING id',(day,day+timedelta(days=6),admin))
    duties=[('dev_loket1','LOKET',counters[0],None,None),('dev_loket2','LOKET',counters[1],None,None),('dev_poli','POLI',None,clinic,None),('dev_dokter','DOKTER',None,None,room)]
    for offset,shift,start,end in [(0,pagi,'07:00','12:00'),(1,malam,'20:00','24:00'),(2,pagi,'07:00','12:00')]:
        d=day+timedelta(days=offset)
        conn.execute('INSERT INTO sirasa.daily_shifts(period_id,shift_id,work_date,shift_index,start_time,end_time,created_by) VALUES(%s,%s,%s,1,%s::time,%s::time,%s)',(period,shift,d,start,end,admin))
        for username,role,co,cl,ro in duties:
            conn.execute('INSERT INTO sirasa.duty_assignments(user_id,work_date,shift_id,duty_type,counter_id,clinic_id,room_id,created_by) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',(actors[username],d,shift,role,co,cl,ro,admin))
            conn.execute('INSERT INTO sirasa.operational_day_overrides(service_date,duty_type,shift_id,counter_id,clinic_id,room_id,needed,change_note,created_by) VALUES(%s,%s,%s,%s,%s,%s,1,%s,%s)',(d,role,shift,co,cl,ro,'Seed DEV fiktif',admin))
    conn.execute("UPDATE sirasa.scheduling_periods SET status='PUBLISHED',published_from=%s,published_by=%s WHERE id=%s",(day,admin,period))
    conn.execute("INSERT INTO sirasa.patients(simulated_nik,full_name) VALUES('990001','Pasien Simulasi Satu'),('990002','Pasien Simulasi Dua')")
    return admin

def smoke(params,admin,emit):
    import psycopg
    with psycopg.connect(**params,dbname=DB,autocommit=True) as a, psycopg.connect(**params,dbname=DB,autocommit=True) as b:
        verify_target(a);verify_target(b)
        q='SELECT sirasa.dev_now(),paused,revision FROM sirasa.dev_virtual_clock WHERE id=1'
        initial=a.execute(q).fetchone();need(initial==b.execute(q).fetchone() and initial[1], 'Clock paused/shared failed')
        emit('PASS two real DEV connections agree on paused clock')
        with a.transaction(force_rollback=True):
            n=a.execute('SELECT sirasa.dev_clock_change(%s,%s,%s,%s,%s)',(admin,'ADVANCE',300,None,initial[2])).fetchone()[0]
            current=a.execute(q).fetchone();need(n==initial[2]+1 and current[0]==initial[0]+timedelta(minutes=5),'Advance failed')
            need(b.execute(q).fetchone()==initial,'Uncommitted clock leaked to other connection')
            try:
                b.execute('SELECT sirasa.dev_clock_change(%s,%s,%s,%s,%s)',(admin,'ADVANCE',1,None,initial[2]))
            except psycopg.Error:pass
            else:raise RuntimeError('Concurrent clock write not rejected')
            try:
                with a.transaction():a.execute('SELECT sirasa.dev_clock_change(%s,%s,%s,%s,%s)',(admin,'SET',None,initial[0],n))
            except psycopg.Error:pass
            else:raise RuntimeError('Clock rewind accepted')
        need(a.execute(q).fetchone()==b.execute(q).fetchone()==initial,'Rollback of virtual time failed')
        need(a.execute('SELECT count(*) FROM sirasa.dev_clock_history').fetchone()==(0,),'Clock test audit remained')
        for name in ('tickets','daily_ticket_sequences','queue_entries','visits','attendances','counter_services','examinations','call_events','tts_events'):
            need(a.execute('SELECT count(*) FROM sirasa.'+name).fetchone()==(0,),'Seed must have no service rows: '+name)
        from app.repositories import system_repo
        from app.services import system_service
        need(system_service._evaluate_inventory(system_repo.inspect_database(a,'sirasa'),'sirasa').ready,'DEV schema contract incomplete')
        emit('PASS virtual +5m, concurrent clock write refused, rewind refused, rollback; seed contains no tickets/attendance')
        emit('PASS DEV schema contract; start '+initial[0].astimezone(WIB).isoformat())

def provision(target,scratch,fragments,pg_bin,emit):
    import psycopg
    from psycopg import sql
    params=source_settings()
    dump=pg_executable('pg_dump',pg_bin);restore=pg_executable('pg_restore',pg_bin)
    # Real normal connection is explicitly read-only, only schema inventory. Never use original password hashes or patients.
    with psycopg.connect(**params,dbname=NORMAL,options='-c default_transaction_read_only=on',autocommit=True) as source:
        need(source.execute("SELECT current_database(),current_setting('transaction_read_only')").fetchone()==(NORMAL,'on'),'Normal read-only guard failed')
        count=source.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='sirasa' AND table_type='BASE TABLE'").fetchone()[0]
        need(count==33,'Normal schema no longer matches pre-candidate audit (33 tables); stop, no DEV DB created')
        ext=source.execute("SELECT e.extname,n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname<>'plpgsql' ORDER BY e.extname").fetchall()
        need(all(n=='public' and name in ('btree_gist','pgcrypto') for name,n in ext),'External extensions need review')
    # Do not create DB if source reconstruction or schema dump failed. --schema-only: no data dump.
    archive=scratch/'schema_only.dump'
    run_tool([dump,'--dbname='+NORMAL,'--schema=sirasa','--schema-only','--format=custom','--no-owner','--no-privileges','--file='+str(archive)],params,True)
    emit('PASS normal schema-only dump; no normal rows copied')
    with psycopg.connect(**params,dbname='postgres',autocommit=True) as maintenance:
        need(maintenance.execute('SELECT current_database()').fetchone()==('postgres',),'Maintenance target invalid')
        need(not maintenance.execute('SELECT 1 FROM pg_database WHERE datname=%s',(DB,)).fetchone(),'sirasa_dev_db sudah ada; tidak akan ditimpa atau dihapus')
        password=getpass.getpass('Buat password akun demo DEV (min 12 karakter, bukan password normal): ')
        need(password==getpass.getpass('Ulangi password DEV: '),'Password tidak sama')
        from app.utils.security import validate_new_password
        validate_new_password(password)
        maintenance.execute(sql.SQL('CREATE DATABASE {} TEMPLATE template0').format(sql.Identifier(DB)))
    emit('CREATED isolated sirasa_dev_db; on failure leave intact for inspection, never drop automatically')
    with psycopg.connect(**params,dbname=DB,autocommit=True) as conn:
        verify_target(conn)
        for name,_ in ext:conn.execute(sql.SQL('CREATE EXTENSION {} WITH SCHEMA public').format(sql.Identifier(name)))
    run_tool([restore,'--dbname='+DB,'--single-transaction','--exit-on-error','--no-owner','--no-privileges',str(archive)],params,False)
    with psycopg.connect(**params,dbname=DB,autocommit=True) as conn:
        verify_target(conn)
        # DDL + virtual-time transformation + fresh seed all in one DEV transaction.
        with conn.transaction():
            for i,body in enumerate(fragments,1):
                with psycopg.ClientCursor(conn) as cur:
                    cur.execute(body)
                    while cur.nextset():pass
                emit('APPLIED DEV-only approved SQL stage '+str(i))
            with psycopg.ClientCursor(conn) as cur:
                cur.execute((ROOT/'sql/candidates/BATCH_DEV_MODE_001.sql').read_text(encoding='utf-8'))
                while cur.nextset():pass
            real_day=conn.execute("SELECT (pg_catalog.clock_timestamp() AT TIME ZONE 'Asia/Jakarta')::date").fetchone()[0]
            day=real_day+timedelta(days=7-real_day.weekday())
            initial=datetime.combine(day,datetime.min.time(),WIB)+timedelta(hours=3)
            conn.execute('INSERT INTO sirasa.dev_virtual_clock(id,virtual_anchor,real_anchor,paused) VALUES(1,%s,pg_catalog.clock_timestamp(),true)',(initial,))
            rewrite_database(conn,emit)
            admin=seed(conn,password,day)
        del password
    smoke(params,admin,emit)

def main():
    parser=argparse.ArgumentParser(description=__doc__);modes=parser.add_mutually_exclusive_group(required=True);modes.add_argument('--prepare-dev',action='store_true',help='Create new sirasa_dev_db and local DEV workspace');modes.add_argument('--attach-dev',action='store_true',help='Build local workspace for existing prepared DEV database (read only)');parser.add_argument('--pg-bin');args=parser.parse_args()
    report=ROOT/('BATCH_DEV_MODE_001_FIX001_REPORT_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.txt')
    with report.open('x',encoding='utf-8') as f:
        def emit(m):print(m,flush=True);f.write(m+'\n');f.flush()
        try:
            need(not WORK.exists(),'Workspace DEV sudah ada; tidak ditimpa')
            for path,digest in PAYLOAD.items():need(sha((ROOT/path).read_bytes())==digest,'DEV payload hash berbeda: '+path)
            child=subprocess.run([sys.executable,'-B','-m','pytest','-q',str(T/'test_dev_overlay.py')],cwd=T.parent,env={**os.environ,'PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1'},stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=60,check=False)
            emit(child.stdout.decode('utf-8',errors='replace'))
            need(child.returncode==0,'DEV overlay tests failed')
            original_env=sha((ROOT/'.env').read_bytes())
            with tempfile.TemporaryDirectory(prefix='sirasa_dev29_') as tmp:
                scratch=Path(tmp);target=scratch/'source';target.mkdir()
                fragments=snapshot(target,scratch,emit)
                changes=build(target,T)
                for name in changes:emit('CLOCK/ISOLATION PYTHON '+name)
                for path in (target/'app').rglob('*.py'):compile(path.read_text(encoding='utf-8'),str(path),'exec')
                emit('PASS DEV overlay compilation; normal 467 regression reused (candidate 28 unchanged); DEV full regression not run')
                need(not any(n=='app' or n.startswith('app.') for n in sys.modules),'Normal app imported unexpectedly')
                sys.path.insert(0,str(target))
                if args.prepare_dev:provision(target,scratch,fragments,args.pg_bin,emit)
                else:
                    import psycopg
                    from app.repositories import system_repo
                    from app.services import system_service
                    with psycopg.connect(**source_settings(),dbname=DB,options='-c default_transaction_read_only=on') as conn:
                        verify_target(conn)
                        need(system_service._evaluate_inventory(system_repo.inspect_database(conn,'sirasa'),'sirasa').ready,'Existing DEV schema incomplete')
                        need(conn.execute('SELECT count(*) FROM sirasa.dev_virtual_clock WHERE id=1').fetchone()==(1,),'Existing DEV clock missing')
                    emit('PASS attached to existing DEV database read-only; no database creation or seed')
                need(sha((ROOT/'.env').read_bytes())==original_env,'.env changed during preparation')
                WORK.mkdir(exist_ok=False)
                shutil.copytree(target/'app',WORK/'app',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
                manifest={p.relative_to(WORK).as_posix():sha(p.read_bytes()) for p in (WORK/'app').rglob('*.py')}
                (WORK/'manifest.json').write_text(json.dumps({'base28':BASE28,'files':manifest},indent=2),encoding='utf-8')
            emit('DEV MODE PREPARATION PASS — isolated database and source workspace; NOT A RELEASE PASS')
            emit('NEXT: python tools/run_dev_mode_001.py')
            emit('NOT TESTED: full positive CLI patient lifecycle, resume across real time, comprehensive clock audit, live voice hardware, full concurrency and release')
            return 0
        except Exception as exc:
            emit(f'BLOCKED {type(exc).__name__}; SQLSTATE={getattr(exc,"sqlstate",None)}')
            if isinstance(exc,(RuntimeError,ValueError,FileNotFoundError,ImportError)):emit(str(exc)[:350])
            elif isinstance(exc,AttributeError):emit('Missing attribute: '+str(getattr(exc,'name',None)))
            elif getattr(exc,'diag',None) is not None:emit((exc.diag.message_primary or 'SQL error')[:350])
            for frame in traceback.extract_tb(exc.__traceback__):emit(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}')
            emit('STOP. No automatic DROP/reset/overwrite. If DEV database was created, retain for inspection.')
            return 1
        finally:print('OUTPUT '+report.name,flush=True)

if __name__=='__main__':raise SystemExit(main())
