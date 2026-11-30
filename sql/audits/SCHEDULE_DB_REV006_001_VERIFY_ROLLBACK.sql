-- Run separately after the candidate reports ROLLBACK (or after manual ROLLBACK on error).
-- Read-only. Expected all booleans true; this verifies schema markers, not a backup restore.
WITH expected(table_name,constraint_name,definition) AS (VALUES
 ('shifts','shifts_check','CHECK ((start_time < end_time))'),
 ('daily_shifts','ck_daily_shift_hours','CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('daily_shifts','ex_daily_shift_open_gap','EXCLUDE USING gist (tsrange((work_date + start_time), ((work_date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&) WHERE (((status)::text = ''TERBUKA''::text))'),
 ('routine_service_policy_shifts','routine_service_policy_shifts_check','CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('routine_service_policy_shifts','ex_routine_shift_gap_002','EXCLUDE USING gist (policy_id WITH =, weekday WITH =, tsrange((''2000-01-03''::date + start_time), ((''2000-01-03''::date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&)')
), drift AS (
 SELECT e.constraint_name FROM expected e
 LEFT JOIN pg_catalog.pg_namespace n ON n.nspname='sirasa'
 LEFT JOIN pg_catalog.pg_class t ON t.relnamespace=n.oid AND t.relname=e.table_name
 LEFT JOIN pg_catalog.pg_constraint c ON c.conrelid=t.oid AND c.conname=e.constraint_name
 WHERE c.oid IS NULL OR NOT c.convalidated OR pg_catalog.pg_get_constraintdef(c.oid) IS DISTINCT FROM e.definition
)
SELECT current_database()='sirasa_db' AS database_ok,
 NOT EXISTS(SELECT 1 FROM drift) AS original_constraints_restored,
 to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NULL AS effective_helper_absent,
 to_regprocedure('sirasa.schedule_week_gap_rev006(smallint,time,time)') IS NULL AS weekly_helper_absent,
 to_regprocedure('sirasa.require_loket_ticket_024h()') IS NULL AS issuer_guard_absent,
 NOT EXISTS(SELECT 1 FROM pg_catalog.pg_trigger WHERE tgrelid='sirasa.tickets'::regclass AND tgname='require_loket_ticket_024h') AS issuer_trigger_absent,
 coalesce(position('perubahan jam harian belum dibuka pada tahap fondasi' IN (SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.guard_daily_shift_01g2a()')))>0,false) AS original_edit_guard_restored,
 coalesce(position('effective_shift_window_004b3' IN (SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.issue_counter_ticket(character varying,bigint,bigint)')))=0,false) AS original_issuer_restored,
 coalesce(position('effective_shift_window_004b3' IN (SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.available_clinic_slots(bigint)')))=0,false) AS original_capacity_restored,
 coalesce(position('PENERBIT_TIKET' IN (SELECT prosrc FROM pg_catalog.pg_proc WHERE oid=to_regprocedure('sirasa.issue_ticket(character varying,bigint,bigint)')))>0,false) AS original_legacy_function_restored,
 NOT EXISTS (SELECT 1 FROM sirasa.shifts WHERE id=-900006 OR name='__REV006_ROLLBACK_FIXTURE__') AS fixture_absent,
 (SELECT count(*) FROM sirasa.shifts) AS master_total,
 (SELECT count(*) FROM sirasa.daily_shifts) AS daily_total,
 (SELECT count(*) FROM sirasa.routine_service_policy_shifts) AS routine_total;
