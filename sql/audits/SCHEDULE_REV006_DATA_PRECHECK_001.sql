-- REV-006: one SELECT only. No DDL/DML, no data reset, no personal records.
-- Open sirasa_db in pgAdmin and execute the whole file. Save the result grid as CSV.
WITH
master_invalid AS (
 SELECT id FROM sirasa.shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), daily_invalid AS (
 SELECT id FROM sirasa.daily_shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), routine_invalid AS (
 SELECT policy_id,weekday,shift_id FROM sirasa.routine_service_policy_shifts
 WHERE start_time >= end_time OR (start_time=time '00:00' AND end_time=time '24:00')
), daily_windows AS (
 SELECT work_date+start_time AS lo, work_date+end_time AS hi, id
 FROM sirasa.daily_shifts WHERE status='TERBUKA' AND start_time<end_time
), daily_gaps AS (
 SELECT lo, max(hi) OVER(ORDER BY lo,id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prior_end
 FROM daily_windows
), routine_windows AS (
 SELECT policy_id,weekday,shift_id,week_no,
   date '2000-01-03'+(weekday::integer-1+7*week_no)+start_time AS lo,
   date '2000-01-03'+(weekday::integer-1+7*week_no)+end_time AS hi
 FROM sirasa.routine_service_policy_shifts CROSS JOIN (VALUES(0),(1)) AS w(week_no)
 WHERE start_time<end_time
), routine_gaps AS (
 SELECT week_no, hi, lead(lo) OVER(PARTITION BY policy_id ORDER BY lo,shift_id) AS next_start
 FROM routine_windows
), active_duties AS (
 SELECT a.id,a.user_id,a.work_date,a.shift_id,d.id AS daily_id,d.status AS daily_status,
   coalesce(d.start_time,s.start_time) AS st,coalesce(d.end_time,s.end_time) AS en
 FROM sirasa.duty_assignments a JOIN sirasa.shifts s ON s.id=a.shift_id
 LEFT JOIN sirasa.daily_shifts d ON d.work_date=a.work_date AND d.shift_id=a.shift_id
 WHERE a.status='TERJADWAL'
), effective_staff AS (
 SELECT DISTINCT user_id,work_date,shift_id,work_date+st AS lo,work_date+en AS hi
 FROM active_duties WHERE st<en AND daily_status IS DISTINCT FROM 'DITUTUP'
), staff_gaps AS (
 SELECT lo,max(hi) OVER(PARTITION BY user_id ORDER BY lo,shift_id ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS prior_end
 FROM effective_staff
), extra_staff AS (
 SELECT user_id,work_date FROM effective_staff GROUP BY user_id,work_date HAVING count(*)>1
), expected_constraints(table_name, constraint_name, definition) AS (
 VALUES
 ('daily_shifts', 'ck_daily_shift_hours', 'CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('daily_shifts', 'ex_daily_shift_open_gap', 'EXCLUDE USING gist (tsrange((work_date + start_time), ((work_date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&) WHERE (((status)::text = ''TERBUKA''::text))'),
 ('routine_service_policy_shifts', 'ex_routine_shift_gap_002', 'EXCLUDE USING gist (policy_id WITH =, weekday WITH =, tsrange((''2000-01-03''::date + start_time), ((''2000-01-03''::date + end_time) + ''00:30:00''::interval), ''[)''::text) WITH &&)'),
 ('routine_service_policy_shifts', 'routine_service_policy_shifts_check', 'CHECK (((start_time >= ''07:00:00''::time without time zone) AND (end_time <= ''21:30:00''::time without time zone) AND (start_time < end_time)))'),
 ('shifts', 'shifts_check', 'CHECK ((start_time < end_time))')
), drift AS (
 SELECT e.constraint_name FROM expected_constraints e
 LEFT JOIN pg_namespace n ON n.nspname='sirasa'
 LEFT JOIN pg_class t ON t.relnamespace=n.oid AND t.relname=e.table_name
 LEFT JOIN pg_constraint c ON c.conrelid=t.oid AND c.conname=e.constraint_name
 WHERE c.oid IS NULL OR NOT c.convalidated OR pg_get_constraintdef(c.oid) IS DISTINCT FROM e.definition
), checks(no,kind,check_name,total) AS (
 SELECT 1,'INFO','database_is_sirasa_db',(current_database()='sirasa_db')::integer::bigint
 UNION ALL SELECT 2,'INFO','master_total',count(*) FROM sirasa.shifts
 UNION ALL SELECT 3,'INFO','daily_total',count(*) FROM sirasa.daily_shifts
 UNION ALL SELECT 4,'INFO','routine_total',count(*) FROM sirasa.routine_service_policy_shifts
 UNION ALL SELECT 5,'BLOCK','invalid_master_same_day',count(*) FROM master_invalid
 UNION ALL SELECT 6,'BLOCK','invalid_daily_same_day',count(*) FROM daily_invalid
 UNION ALL SELECT 7,'BLOCK','invalid_routine_same_day',count(*) FROM routine_invalid
 UNION ALL SELECT 8,'BLOCK','daily_open_gap_lt_30m',count(*) FROM daily_gaps WHERE lo<prior_end+interval '30 minutes'
 UNION ALL SELECT 9,'BLOCK','routine_gap_lt_30m_including_week_wrap',count(*) FROM routine_gaps WHERE week_no=0 AND next_start<hi+interval '30 minutes'
 UNION ALL SELECT 10,'BLOCK','staff_effective_gap_lt_30m',count(*) FROM staff_gaps WHERE lo<prior_end+interval '30 minutes'
 UNION ALL SELECT 11,'BLOCK','active_duty_on_closed_snapshot',count(*) FROM active_duties WHERE daily_status='DITUTUP'
 UNION ALL SELECT 12,'REVIEW','active_duty_without_daily_snapshot',count(*) FROM active_duties WHERE daily_id IS NULL
 UNION ALL SELECT 13,'REVIEW','staff_multiple_shifts_per_day',count(*) FROM extra_staff
 UNION ALL SELECT 14,'REVIEW','constraint_drift_from_previous_audit',count(*) FROM drift
 UNION ALL SELECT 15,'REVIEW','effective_helper_already_exists',(to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NOT NULL)::integer::bigint
 UNION ALL SELECT 16,'REVIEW','active_event_triggers',count(*) FROM pg_event_trigger WHERE evtenabled<>'D'
 UNION ALL SELECT 17,'INFO','open_attendances',count(*) FROM sirasa.attendances WHERE checked_out_at IS NULL
 UNION ALL SELECT 18,'INFO','master_ending_24',count(*) FROM sirasa.shifts WHERE end_time=time '24:00'
 UNION ALL SELECT 19,'INFO','guard_time_edit_marker_present',coalesce((obj_description(to_regprocedure('sirasa.guard_daily_shift_01g2a()'),'pg_proc')='SIRASA daily time edit 001')::integer,0)::bigint
)
SELECT no,kind,check_name,total FROM checks ORDER BY no;
