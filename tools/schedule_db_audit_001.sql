-- SIRASA SCHEDULE-DB-AUDIT-001
-- Single read-only SELECT of PostgreSQL catalog definitions. No application rows.
-- Run in pgAdmin Query Tool connected to sirasa_db. No migration / no reset.
WITH schema_objects AS (
    SELECT c.oid, c.relname, c.relkind
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'sirasa' AND c.relkind IN ('r','p','v','m','f')
), schema_routines AS (
    SELECT p.oid, p.proname, p.prokind, p.prosecdef, p.provolatile
    FROM pg_catalog.pg_proc AS p
    JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
    WHERE n.nspname = 'sirasa' AND p.prokind IN ('f','p','w')
)
SELECT jsonb_pretty(jsonb_build_object(
    'audit', 'SCHEDULE-DB-AUDIT-001',
    'database', current_database(),
    'server_version', current_setting('server_version'),
    'session_timezone', current_setting('TimeZone'),
    'schema_exists', EXISTS (SELECT 1 FROM pg_catalog.pg_namespace WHERE nspname = 'sirasa'),
    'objects', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'name', s.relname, 'kind', s.relkind,
        'columns', COALESCE((SELECT jsonb_agg(jsonb_build_object(
            'name', a.attname, 'type', pg_catalog.format_type(a.atttypid, a.atttypmod),
            'not_null', a.attnotnull, 'identity', a.attidentity,
            'generated', a.attgenerated,
            'default_or_expression', pg_catalog.pg_get_expr(d.adbin, d.adrelid)
        ) ORDER BY a.attnum)
        FROM pg_catalog.pg_attribute AS a
        LEFT JOIN pg_catalog.pg_attrdef AS d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
        WHERE a.attrelid = s.oid AND a.attnum > 0 AND NOT a.attisdropped), '[]'::jsonb)
    ) ORDER BY s.relname) FROM schema_objects AS s), '[]'::jsonb),
    'constraints', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'table', s.relname, 'name', c.conname, 'type', c.contype,
        'validated', c.convalidated, 'deferrable', c.condeferrable,
        'initially_deferred', c.condeferred,
        'definition', pg_catalog.pg_get_constraintdef(c.oid, false)
    ) ORDER BY s.relname, c.conname)
    FROM pg_catalog.pg_constraint AS c JOIN schema_objects AS s ON s.oid = c.conrelid), '[]'::jsonb),
    'indexes', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'table', s.relname, 'name', idx.relname, 'unique', i.indisunique,
        'valid', i.indisvalid, 'ready', i.indisready,
        'definition', pg_catalog.pg_get_indexdef(i.indexrelid)
    ) ORDER BY s.relname, idx.relname)
    FROM pg_catalog.pg_index AS i JOIN schema_objects AS s ON s.oid = i.indrelid
    JOIN pg_catalog.pg_class AS idx ON idx.oid = i.indexrelid), '[]'::jsonb),
    'triggers', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'table', s.relname, 'name', t.tgname, 'enabled', t.tgenabled,
        'internal', t.tgisinternal,
        'function_schema', n.nspname, 'function_name', p.proname,
        'function_arguments', pg_catalog.pg_get_function_identity_arguments(p.oid),
        'definition', pg_catalog.pg_get_triggerdef(t.oid, false)
    ) ORDER BY s.relname, t.tgname)
    FROM pg_catalog.pg_trigger AS t JOIN schema_objects AS s ON s.oid = t.tgrelid
    JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
    JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace), '[]'::jsonb),
    'views', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'name', s.relname, 'kind', s.relkind,
        'definition', pg_catalog.pg_get_viewdef(s.oid, false)
    ) ORDER BY s.relname) FROM schema_objects AS s WHERE s.relkind IN ('v','m')), '[]'::jsonb),
    'routines', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'name', p.proname, 'kind', p.prokind,
        'arguments', pg_catalog.pg_get_function_identity_arguments(p.oid),
        'security_definer', p.prosecdef, 'volatility', p.provolatile,
        'definition', pg_catalog.pg_get_functiondef(p.oid)
    ) ORDER BY p.proname, pg_catalog.pg_get_function_identity_arguments(p.oid))
    FROM schema_routines AS p), '[]'::jsonb),
    'enum_types', COALESCE((SELECT jsonb_agg(jsonb_build_object(
        'name', t.typname, 'labels', (SELECT jsonb_agg(e.enumlabel ORDER BY e.enumsortorder)
            FROM pg_catalog.pg_enum AS e WHERE e.enumtypid = t.oid)
    ) ORDER BY t.typname) FROM pg_catalog.pg_type AS t
    JOIN pg_catalog.pg_namespace AS n ON n.oid = t.typnamespace
    WHERE n.nspname = 'sirasa' AND t.typtype = 'e'), '[]'::jsonb)
)) AS schedule_db_audit;
