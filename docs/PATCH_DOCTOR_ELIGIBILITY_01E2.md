# SIRASA — 01E2 Doctor Eligibility Management

Baseline: main `ac662e5db1da4fa19687865b78e4be126ca7ff15`, 01D2 + applied SQL 01E1 (7 rollback checks reported passing). 00_KONTEKS_SIRASA.md unavailable; actual source and schema take precedence. No additional migration, account modification, deletion, or reset.

## Install
1. Ensure 01E1 migration succeeded, stop CLI, inspect `git status --short`. Back up DB before testing mutations.
2. Extract only these files into the SIRASA root. Keep existing 01A–01E1 files.
3. `git apply --check patches/DOCTOR_01E2_admin_controller.patch`
4. If successful, `git apply patches/DOCTOR_01E2_admin_controller.patch` once. If failed, stop and send output. The hunk targets the existing `manage()` method from 01D2; do not replace the controller wholesale.
5. `python -m pytest -q tests/test_scheduling_rules_01a.py tests/test_scheduling_inputs_01b.py tests/test_scheduling_generator_01c.py tests/test_scheduling_publication_01d1.py tests/test_scheduling_management_01d2.py tests/test_doctor_eligibility_01e2.py`
6. `python -m app.launcher`. Admin > Manajemen Petugas > Kualifikasi Dokter. Inspect empty list and back navigation. Add one real intended pairing (no assumptions about specialties); confirm explicitly. Check list/by clinic. Cancel a second pairing and confirm it was not added. If no duty depends on the first pairing, disable/reactivate it; audit must show all changes. Leave only desired qualifications active. Do not generate or publish doctor duties yet.
7. Optional: run `sql/diagnostics/verify_doctor_eligibility_01e2.sql` in pgAdmin on sirasa_db, read only. Expected accounts 13 and preserved assignment IDs 61–65 count 5 if unchanged. Review audit entries and effective mappings.

## Files
- `app/repositories/doctor_eligibility_repo.py`: parameterized SQL, locks, audit old/new JSON, notify.
- `app/services/doctor_eligibility_service.py`: ADMIN/session validation, explicit confirmation, stale version check, preserve scheduled duties/open attendance. One connection/transaction per action.
- `app/ui/admin_doctor_eligibility.py`: existing Page/Field workspace, 4 submenus, lists paginated, mutation only after confirmation.
- `patches/DOCTOR_01E2_admin_controller.patch`: small route into existing users submenu.
- `tests/test_doctor_eligibility_01e2.py`: 25 unit/mock tests.
- `sql/diagnostics/verify_doctor_eligibility_01e2.sql`: optional read-only checks.
- this guide.

## Decisions and limitations
No automatic mapping. Effective eligibility requires active mapping, active doctor with role DOKTER, active clinic. A current/future TERJADWAL duty in the clinic, or any open attendance associated with a duty there, blocks deactivation until handled separately; historical closed attendance alone does not block. Audit entity_id is doctor user ID; composite identity is in JSON old/new. No direct SQL writes bypassing service recommended. Lock order begins with duty_assignments as in 01D1/01D2; possible timeout/deadlock must rollback, then retry after fresh preview. No DB trigger for duty qualification yet, no integration with generator or publication, no schema contract change. Existing unrelated role/account administration is unchanged. 149 tests passed in isolated Python using mocks for DB and UI; initial test collection failed because tools from 01C were absent in the test workspace, fixed by restoring those files. No PostgreSQL transaction, actual prompt_toolkit session, full repository regression, or concurrent client test executed here. Source hunk verified against GitHub context; local git apply check required. No commit/push done by assistant.
