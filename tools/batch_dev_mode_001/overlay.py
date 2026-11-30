"""Build a DEV-only overlay. No modifications to the normal tree."""
from pathlib import Path
import re, ast, io, tokenize

SQL_CLOCK=re.compile(r'(?<![\w.])(?:pg_catalog\s*\.\s*)?(clock_timestamp|statement_timestamp|transaction_timestamp|now)\s*\(\s*\)|(?<![\w.])(CURRENT_DATE|CURRENT_TIMESTAMP|LOCALTIMESTAMP|CURRENT_TIME|LOCALTIME)\b',re.I)
CALLS={'clock_timestamp':'sirasa.dev_now()','statement_timestamp':'sirasa.dev_statement_now()','transaction_timestamp':'sirasa.dev_transaction_now()','now':'sirasa.dev_transaction_now()','current_date':'sirasa.dev_date()','current_timestamp':'sirasa.dev_transaction_now()','localtimestamp':"(sirasa.dev_transaction_now() AT TIME ZONE 'Asia/Jakarta')",'current_time':"(sirasa.dev_transaction_now() AT TIME ZONE 'Asia/Jakarta')::time",'localtime':"(sirasa.dev_transaction_now() AT TIME ZONE 'Asia/Jakarta')::time"}
# These are real wall-clock technical processes, not clinical business rules.
REAL_FILES={'app/repositories/voice_config_repo.py','app/services/voice_config_service.py','app/services/voice_runtime_service.py','app/voice_worker.py','app/services/voice_launcher_service.py','app/realtime.py'}

def sql_clock(s):
    return SQL_CLOCK.sub(lambda m:CALLS[(m.group(1) or m.group(2)).lower()],s)

def one(s,a,b):
    if s.count(a)!=1:raise ValueError('DEV anchor drift: '+a[:100])
    return s.replace(a,b)

def transform_sql_strings(s):
    # Tokenize so Python datetime calls and identifiers are not mistaken for SQL.
    tokens=[]
    for t in tokenize.generate_tokens(io.StringIO(s).readline):
        if t.type==tokenize.STRING or tokenize.tok_name[t.type]=='FSTRING_MIDDLE':
            if re.search(r'\b(?:SELECT|UPDATE|INSERT|DELETE|WHERE|JOIN|FROM|CURRENT_DATE)\b',t.string,re.I) or SQL_CLOCK.search(t.string):
                t=t._replace(string=sql_clock(t.string))
        tokens.append(t)
    return tokenize.untokenize(tokens)

def python_clock(s):
    # Only recognized imported datetime/date methods; no replacement in comments or literals.
    tree=ast.parse(s); lines=s.splitlines(True); changes=[]
    for n in ast.walk(tree):
        if not isinstance(n,ast.Call) or not isinstance(n.func,ast.Attribute):continue
        name=ast.unparse(n.func)
        if name not in ('datetime.now','datetime.datetime.now','date.today','datetime.date.today'):continue
        if n.func.lineno!=n.func.end_lineno:raise ValueError('Multiline clock method needs manual review')
        row=lines[n.func.lineno-1]; b=row.encode(); start,end=n.func.col_offset,n.func.end_col_offset
        changes.append((n.func.lineno-1,start,end,b[start:end],b'dev_now_python' if name.endswith('.now') else b'dev_today_python'))
    if not changes:return s
    for i,start,end,old,new in sorted(changes,reverse=True):
        b=lines[i].encode(); assert b[start:end]==old;lines[i]=(b[:start]+new+b[end:]).decode()
    # Insert import after docstring and future imports.
    k=0
    for n in tree.body:
        if isinstance(n,ast.Expr) and isinstance(n.value,ast.Constant) and isinstance(n.value.value,str) and k==0:k=n.end_lineno
        elif isinstance(n,ast.ImportFrom) and n.module=='__future__':k=n.end_lineno
        else:break
    lines.insert(k,'from app.dev_clock import dev_now_python, dev_today_python\n')
    return ''.join(lines)

def transform(path,s):
    if path=='app/config.py':
        s=one(s,'    port = _positive_int(env.get("DB_PORT", "5432"), "DB_PORT")','    if env.get("SIRASA_DEV_MODE") != "1" or env.get("DB_NAME") != "sirasa_dev_db":\n        raise ConfigurationError("Workspace DEV hanya boleh membuka sirasa_dev_db.")\n    port = _positive_int(env.get("DB_PORT", "5432"), "DB_PORT")')
        return one(s,'        return {\n            "host": self.db_host,','        if self.db_name != "sirasa_dev_db" or self.db_schema != "sirasa":\n            raise ConfigurationError("Target DEV tidak valid.")\n        return {\n            "host": self.db_host,')
    if path=='app/db.py':
        return one(s,'        return psycopg.connect(**settings.connection_params())','''        if settings.db_name != "sirasa_dev_db":
            raise DatabaseConnectionError("Koneksi DEV ditolak.")
        conn = psycopg.connect(**settings.connection_params())
        try:
            if conn.execute("SELECT current_database(), to_regclass('sirasa.dev_virtual_clock') IS NOT NULL").fetchone() != ('sirasa_dev_db', True):
                raise DatabaseConnectionError("Marker database DEV tidak ditemukan.")
            conn.rollback()
            return conn
        except BaseException:
            conn.close()
            raise''')
    if path=='app/launcher.py':
        return one(s,'    if args.client:\n','    if not args.client:\n        parser.error("Workspace DEV wajib --client; suara asli dinonaktifkan.")\n    if args.client:\n')
    if path=='app/voice_worker.py':
        return one(s,'    args = build_parser().parse_args(argv)','    print("Voice Worker audio asli dinonaktifkan pada DEV Mode.")\n    return 2\n    args = build_parser().parse_args(argv)')
    if path=='app/ui/auth_workspace.py':
        s=one(s,"Masuk menggunakan akun SIRASA","DEV MODE · Masuk menggunakan akun simulasi")
    if path=='app/ui/admin_workspace.py':
        s=one(s,"self.user = safe_text(user)","self.user = safe_text('[DEV MODE] '+user)")
    if path=='app/ui/loket_workspace.py':
        s=one(s,'self.user = user',"self.user = '[DEV MODE] '+user")
        # Do not block renderer on a network call; show marker instead of real date.
        s=one(s,"f'{now:%d/%m/%Y} WIB'","'WAKTU VIRTUAL · DEV'")
        return s
    if path=='app/ui/admin_monitor.py':
        s=one(s,"('logout','Logout')]","('devclock','11  DEV Mode · Waktu Virtual'),('logout','Logout')]")
    if path=='app/ui/admin_controller.py':
        s=one(s,"                    elif action=='hsc':","                    elif action=='devclock':\n                        from app.dev_clock import show_clock\n                        await show_clock(self)\n                    elif action=='hsc':")
    if path=='app/services/schema_contract.py':
        s=one(s,'"hsc_action_log",','"hsc_action_log", "dev_virtual_clock", "dev_clock_history",')
    if path not in REAL_FILES and not (Path(path).name.startswith('voice_') and path not in ('app/services/voice_call_service.py',)):
        s=python_clock(transform_sql_strings(s))
    return s

def build(target,templates):
    changes=[]
    for p in sorted((target/'app').rglob('*.py')):
        rel=p.relative_to(target).as_posix();a=p.read_text(encoding='utf-8'); b=transform(rel,a)
        if b!=a:
            compile(b,rel,'exec');p.write_text(b,encoding='utf-8',newline='\n');changes.append(rel)
    p=target/'app/dev_clock.py';assert not p.exists();p.write_bytes((templates/'dev_clock.py').read_bytes());compile(p.read_text(encoding='utf-8'),str(p),'exec');changes.append('app/dev_clock.py')
    return changes
