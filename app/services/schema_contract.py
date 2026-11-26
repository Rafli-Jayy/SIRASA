"""Objek wajib baseline 14 November + migrasi DEV-004B dan DEV-023."""

EXPECTED_TABLES = frozenset({
    "users", "clinics", "rooms", "counters", "ticket_stations",
    "shifts", "weekly_schedules", "duty_assignments", "attendances",
    "patients", "clinic_sessions", "daily_ticket_sequences", "tickets",
    "queue_controls", "queue_entries", "counter_services", "visits",
    "call_events", "display_terminals", "tts_events", "examinations",
    "exam_transfers", "activity_logs", "voice_settings", "voice_test_requests",
    # Actual scheduling dependencies audited on REV-006 (not Holiday).
    "daily_shifts", "scheduling_periods", "doctor_clinic_eligibility",
    "operational_day_overrides", "operational_weekly_demands",
    "routine_service_policies", "routine_service_policy_shifts", "staff_unavailability",
    "operational_holidays", "operational_holiday_replan_details", "ticket_capacity_reservations", "staff_readiness_history", "operational_checkout_countdowns", "hsc_action_log", "examination_records",
})

EXPECTED_VIEWS = frozenset({
    "v_public_active_calls",
    "v_queue_monitor",
    "v_staff_attendance",
    "v_tts_pending_relevant",
})

EXPECTED_FUNCTIONS = frozenset({
    "check_staff_role",
    "validate_attendance",
    "guard_active_work_on_checkout",
    "create_clinic_queue",
    "allocate_queue_order",
    "add_loket_queue_entry",
    "available_clinic_slots",
    "validate_new_visit",
    "finish_loket_and_enter_poli",
    "add_tts_job",
    "keep_activity_logs_immutable",
    "issue_ticket",  # fungsi historis Kios, dipertahankan untuk tiket lama
    "issue_counter_ticket",  # tiket baru dari Loket
    "effective_shift_window_004b3", "schedule_week_gap_rev006",
    "guard_daily_shift_01g2a", "require_loket_ticket_024h",
    "guard_holiday_record_rev006", "block_holiday_schedule_rev006",
    "guard_holiday_completion_rev006",
    "guard_holiday_detail_rev006", "capture_holiday_detail_rev006",
    "holiday_replan_candidates_rev006", "validate_holiday_replan_rev006",
    "guard_holiday_replan_completion_rev006",
    "capacity_lock_rev006", "capacity_units_rev006", "capacity_quote_rev006",
    "capacity_loket_context_rev006", "guard_capacity_reservation_rev006",
    "require_capacity_reservation_rev006", "guard_reserved_identity_rev006",
    "record_readiness_rev006", "capture_readiness_rev006", "guard_readiness_history_rev006",
    "clinical_availability_rev006", "clinical_ready_since_rev006", "guard_clinical_busy_rev006", "guard_clinical_exam_rev006",
    "operational_pending_rev006", "operational_clear_rev006", "operational_status_rev006", "operational_countdown_step_rev006",
    "guard_operational_checkout_rev006", "clear_operational_countdown_rev006", "operational_tick_rev006", "guard_operational_call_rev006",
    "exam_record_create_001", "exam_record_guard_001", "exam_record_close_guard_001", "exam_record_final_guard_001",
    "guard_hsc_action_rev006", "guard_hsc_complete_rev006", "hsc_force_rev006", "hsc_reset_blocked_rev006", "hsc_snapshot_rev006", "hsc_reset_rev006",
    "lock_holiday_day_rev006", "holiday_opening_rev006", "holiday_cancel_clear_rev006",
})

EXPECTED_TRIGGERS = frozenset({
    "check_weekly_role",
    "check_assignment_role",
    "check_attendance",
    "guard_checkout",
    "create_queue_on_clinic",
    "allocate_queue_order_before_insert",
    "ticket_to_loket",
    "validate_visit_before_insert",
    "auto_enter_clinic_queue",
    "auto_tts_job",
    "no_edit_activity_log",
    "require_loket_ticket_024h",
    "check_holiday_record_rev006", "block_holiday_daily_rev006", "block_holiday_duty_rev006",
    "check_holiday_completion_rev006",
    "check_holiday_detail_rev006", "capture_holiday_detail_rev006",
    "check_holiday_replan_completion_rev006",
    "check_capacity_reservation_rev006", "require_capacity_reservation_rev006",
    "guard_reserved_ticket_rev006", "guard_reserved_session_rev006", "guard_reserved_visit_rev006",
    "check_readiness_history_rev006", "capture_readiness_rev006", "check_clinical_busy_rev006", "check_clinical_exam_rev006",
    "check_operational_checkout_rev006", "clear_operational_countdown_rev006", "check_operational_call_rev006",
    "exam_record_create_001", "exam_record_guard_001", "exam_record_close_guard_001", "exam_record_final_guard_001",
    "check_hsc_action_rev006", "check_hsc_complete_rev006",
    "block_holiday_override_rev006", "block_holiday_session_rev006", "block_holiday_ticket_rev006",
    "block_holiday_attendance_rev006",
})
