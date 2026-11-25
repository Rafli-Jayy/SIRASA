"""Preview generator 01C. --demo tidak menyentuh database."""
import argparse
from datetime import date, datetime, time, timedelta
from getpass import getpass
from app.services.scheduling_generator_service import build_schedule_preview, preview_week
from app.services.scheduling_inputs_service import DemandSlot, WeekInputs, SchedulingInputError
from app.services.scheduling_rules import WIB, ShiftWindow, SchedulingRuleError
from app.utils.permissions import AccessDenied


def demo():
    monday = date(2026, 11, 30)
    slots = []
    for i in range(5):
        day = monday + timedelta(days=i)
        for loc in (1, 2):
            slots.append(DemandSlot(day, 'LOKET', 1, loc, 1, 'DEMO', loc, 'Pagi',
                f'Loket {loc}', ShiftWindow(day, time(7), time(12)), (), (1, 2, 3, 4)))
    return build_schedule_preview(WeekInputs(monday, monday+timedelta(days=6), tuple(slots), 0, 0, 0),
                                  now=datetime(2026, 11, 25, 12, tzinfo=WIB))


def main(argv=None):
    parser = argparse.ArgumentParser(description='SIRASA / Preview generator 01C (read-only)')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--week', type=date.fromisoformat)
    group.add_argument('--demo', action='store_true')
    args = parser.parse_args(argv)
    if args.demo:
        result = demo()
        print('DEMO FIKTIF — tanpa database/login.')
    else:
        from app.config import ConfigurationError
        from app.db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
        from app.services.auth_service import InvalidCredentials, login
        try:
            session = login(input('Username Admin: '), getpass('Password: '))
            result = preview_week(session, args.week)
        except (ConfigurationError, DatabaseConnectionError, DatabaseDependencyError,
                InvalidCredentials, AccessDenied, SchedulingRuleError, SchedulingInputError) as exc:
            print(f'Preview gagal: {exc}')
            return 1
        except PsycopgError:
            print('Preview gagal: pembacaan PostgreSQL tidak berhasil.')
            return 1
        except (KeyboardInterrupt, EOFError):
            print('\nPreview dibatalkan.')
            return 1
    print(f'\nSIRASA / GENERATOR PREVIEW — {result.begin} s.d. {result.end}')
    for p in result.slots:
        s = p.slot
        print(f'{s.day} | {s.duty_type} | {s.shift_name} | {s.location_name} | {s.needed} | {p.state}')
        print(f'  Existing ID petugas: {list(p.existing_ids)} | Usulan ID petugas: {list(p.proposed_ids)}')
        for reason in p.reasons:
            print(f'  - {reason}')
    print(f'Total slot: {len(result.slots)} | Usulan slot penuh: {sum(p.state == "USULAN" for p in result.slots)} | '
          f'Terblokir/review: {sum(p.state in ("TERBLOKIR", "REVIEW") for p in result.slots)} | '
          f'Kurang: {sum(p.state == "KURANG" for p in result.slots)}')
    for note in result.notes:
        print(f'- {note}')
    print('READ-ONLY: tidak menerbitkan jadwal dan tidak mengubah data.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
