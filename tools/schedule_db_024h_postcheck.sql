-- Run separately after candidate execution. Read only.
SELECT current_database() AS database_name,
 to_regprocedure('sirasa.effective_shift_window_004b3(date,bigint)') IS NULL AS helper_absent,
 to_regprocedure('sirasa.schedule_week_gap_024h(smallint,time without time zone,time without time zone)') IS NULL AS week_helper_absent,
 NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='sirasa.tickets'::regclass AND tgname='require_loket_ticket_024h') AS new_trigger_absent,
 (SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='sirasa.shifts'::regclass AND conname='shifts_check') AS original_master_constraint;
