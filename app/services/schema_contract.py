"""Objek wajib baseline 14 November + migrasi DEV-004B dan DEV-023."""

EXPECTED_TABLES = frozenset({
    "users", "clinics", "rooms", "counters", "ticket_stations",
    "shifts", "weekly_schedules", "duty_assignments", "attendances",
    "patients", "clinic_sessions", "daily_ticket_sequences", "tickets",
    "queue_controls", "queue_entries", "counter_services", "visits",
    "call_events", "display_terminals", "tts_events", "examinations",
    "exam_transfers", "activity_logs", "voice_settings", "voice_test_requests",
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
})
