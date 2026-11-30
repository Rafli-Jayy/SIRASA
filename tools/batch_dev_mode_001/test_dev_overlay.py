"""Offline checks for DEV overlay mechanics, not the full app or live database."""
from .overlay import sql_clock, transform_sql_strings, python_clock, transform, one
import pytest

@pytest.mark.parametrize('source,want',[
    ('SELECT clock_timestamp()', 'SELECT sirasa.dev_now()'),
    ('SELECT pg_catalog.statement_timestamp()', 'SELECT sirasa.dev_statement_now()'),
    ('SELECT now(),transaction_timestamp(),CURRENT_TIMESTAMP','SELECT sirasa.dev_transaction_now(),sirasa.dev_transaction_now(),sirasa.dev_transaction_now()'),
    ('SELECT CURRENT_DATE','SELECT sirasa.dev_date()'),
    ('SELECT date_column, foo_now(), sirasa.dev_now()','SELECT date_column, foo_now(), sirasa.dev_now()'),
    ('SELECT (clock_timestamp() AT TIME ZONE \'Asia/Jakarta\')::date',"SELECT (sirasa.dev_now() AT TIME ZONE 'Asia/Jakarta')::date"),
])
def test_sql(source,want):assert sql_clock(source)==want

def test_python_and_sql_separate():
    source='"""Demo."""\nfrom __future__ import annotations\nfrom datetime import datetime,date\nquery="SELECT now()"\ndef run():\n    return datetime.now(),date.today()\n'
    result=python_clock(transform_sql_strings(source))
    assert 'from __future__ import annotations\nfrom app.dev_clock import' in result
    assert 'SELECT sirasa.dev_transaction_now()' in result
    assert 'return dev_now_python(),dev_today_python()' in result
    compile(result,'demo','exec')

def test_unicode_ast():
    src='from datetime import datetime\nn="waktu é"; x=datetime.now()\n'
    assert 'x=dev_now_python()' in python_clock(src)

def test_real_technical_clock():
    src='query="SELECT clock_timestamp()"\n'
    assert transform('app/repositories/voice_config_repo.py',src)==src

def test_anchor_fail_closed():
    with pytest.raises(ValueError):one('missing','anchor','new')

def test_db_guard():
    src='def connect(settings):\n    try:\n        return psycopg.connect(**settings.connection_params())\n    except Exception:raise\n'
    result=transform('app/db.py',src)
    assert 'settings.db_name != "sirasa_dev_db"' in result and 'current_database()' in result and 'conn.close()' in result
    compile(result,'db','exec')

def test_source_no_normal_fallback():
    src='def load(env):\n    port = _positive_int(env.get("DB_PORT", "5432"), "DB_PORT")\nclass Settings:\n    def connection_params(self):\n        return {\n            "host": self.db_host,\n        }\n'
    result=transform('app/config.py',src)
    assert 'env.get("DB_NAME") != "sirasa_dev_db"' in result and 'self.db_name != "sirasa_dev_db"' in result
    compile(result,'config','exec')
