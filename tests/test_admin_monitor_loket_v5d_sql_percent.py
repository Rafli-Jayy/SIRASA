"""Regresi SQL V5D: psycopg wajib menerima hanya %s atau %% dalam query.

Tidak perlu PostgreSQL: memeriksa query aktual di source dan format placeholder.
"""
import ast
from pathlib import Path
import re

SOURCE = (Path(__file__).resolve().parents[1] / 'app' / 'repositories' / 'admin_monitor_repo.py')
SERVICE = (Path(__file__).resolve().parents[1] / 'app' / 'services' / 'admin_monitor_service.py')


def _query():
    module=ast.parse(SOURCE.read_text(encoding='utf8'))
    func=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=='recent_loket_results')
    sql=[node.value for node in ast.walk(func) if isinstance(node,ast.Constant) and isinstance(node.value,str) and 'WITH result_events AS' in node.value]
    assert len(sql)==1
    return sql[0]


def _placeholders(sql):
    # Replikasi validasi token '%' pada client psycopg, bukan tes driver PostgreSQL.
    tokens=[]
    i=0
    while i < len(sql):
        if sql[i] != '%':
            i+=1
            continue
        if i+1>=len(sql) or sql[i+1] not in ('s','b','t','%'):
            raise AssertionError(f'Unescaped percent at SQL offset {i}')
        tokens.append(sql[i:i+2])
        i+=2
    return tokens


def test_sql_placeholders_escape_like_wildcards():
    sql=_query()
    tokens=_placeholders(sql)
    assert tokens.count('%s')==2
    assert tokens.count('%%')==3
    assert len(tokens)==5
    assert "LIKE 'Nomor dipindahkan setelah lima antrean%%'" in sql
    assert "LIKE 'Nomor ditangguhkan%%'" in sql
    assert "LIKE 'Tiket ditutup sebagai Tidak Hadir%%'" in sql


def test_sql_remains_read_only_and_parameterized():
    sql=_query()
    assert 'DISTINCT ON (counter_id)' in sql
    assert 'cs.finished_at' in sql
    assert 'al.created_at' in sql
    assert 't.service_date=%s' in sql
    assert "interval '7 seconds'" in sql
    assert re.search(r'\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE)\b', sql, re.I) is None


def test_optional_service_can_restore_v5d_results():
    source=SERVICE.read_text(encoding='utf8')
    assert "data['recent_results'] = repo.recent_loket_results(connection, day)" in source
    assert "elif kind=='loket'" in source
