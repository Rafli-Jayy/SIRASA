-- Read-only preflight; requires 01G2A and 002A installed for final SELECTs.
-- Run against sirasa_db. No DDL, updates, patient details, or secrets.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SELECT current_database() AS database_name,
       current_setting('TimeZone') AS timezone,
       to_regclass('sirasa.daily_shifts') AS daily_shifts,
       to_regclass('sirasa.routine_service_policy_shifts') AS routine_shifts;

SELECT c.relname AS table_name, p.conname AS constraint_name,
       pg_get_constraintdef(p.oid) AS definition
FROM pg_constraint p
JOIN pg_class c ON c.oid=p.conrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='sirasa'
  AND c.relname IN ('shifts','daily_shifts','routine_service_policy_shifts')
ORDER BY c.relname,p.conname;

SELECT c.relname AS table_name,t.tgname AS trigger_name,
       p.proname AS trigger_function, t.tgenabled AS enabled
FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
JOIN pg_namespace n ON n.oid=c.relnamespace
JOIN pg_proc p ON p.oid=t.tgfoid
WHERE n.nspname='sirasa' AND NOT t.tgisinternal
  AND c.relname IN ('shifts','daily_shifts','routine_service_policy_shifts','tickets','attendances','visits','duty_assignments')
ORDER BY c.relname,t.tgname;

WITH funcs AS MATERIALIZED (
    SELECT p.oid, p.proname, pg_get_function_identity_arguments(p.oid) AS arguments,
           pg_get_functiondef(p.oid) AS definition
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE n.nspname='sirasa' AND p.prokind='f'
)
SELECT proname,arguments,
       definition ~* '(start_time|end_time)' AS reads_hours,
       definition ~* '(current_date|v_today|service_date|work_date)' AS date_related
FROM funcs
WHERE definition ~* '(start_time|end_time|current_date|v_today|service_date|work_date)'
ORDER BY proname,arguments;

-- Aggregate references, not patient/staff records. No snapshot => master edit
-- must not be allowed to retroactively change the time of legacy assignments.
SELECT s.id,s.name,s.start_time,s.end_time,s.is_active,
       (SELECT count(*) FROM sirasa.duty_assignments a WHERE a.shift_id=s.id) AS assignments,
       (SELECT count(*) FROM sirasa.duty_assignments a WHERE a.shift_id=s.id
          AND NOT EXISTS (SELECT 1 FROM sirasa.daily_shifts d
                           WHERE d.work_date=a.work_date AND d.shift_id=a.shift_id)) AS assignments_without_daily_shift,
       (SELECT count(*) FROM sirasa.daily_shifts d WHERE d.shift_id=s.id) AS daily_shifts,
       (SELECT count(*) FROM sirasa.routine_service_policy_shifts r WHERE r.shift_id=s.id) AS routine_refs,
       (SELECT count(*) FROM sirasa.operational_weekly_demands w WHERE w.shift_id=s.id) AS legacy_patterns,
       (SELECT count(*) FROM sirasa.operational_day_overrides o WHERE o.shift_id=s.id) AS daily_overrides,
       (SELECT count(*) FROM sirasa.clinic_sessions c WHERE c.shift_id=s.id) AS clinic_sessions
FROM sirasa.shifts s ORDER BY s.start_time,s.id;

ROLLBACK;
