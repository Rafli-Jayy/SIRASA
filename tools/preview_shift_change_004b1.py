"""Authenticated dry run only. No schedule mutations."""
import argparse
from datetime import date, time
from getpass import getpass

from app.services.shift_change_service import preview


def main(argv=None):
    p = argparse.ArgumentParser(description='Periksa perubahan jam shift (belum dapat menyimpan).')
    p.add_argument('--date', required=True, type=date.fromisoformat)
    p.add_argument('--daily-id', required=True, type=int)
    p.add_argument('--start', required=True, type=time.fromisoformat)
    p.add_argument('--end', required=True, type=time.fromisoformat)
    a = p.parse_args(argv)
    from app.config import ConfigurationError
    from app.db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
    from app.services.auth_service import login, InvalidCredentials
    from app.utils.permissions import AccessDenied
    try:
        s = login(input('Username Admin: '), getpass('Password: '))
        plan = preview(s, a.date, a.daily_id, a.start, a.end)
        print(f'\nSIRASA / PERIKSA PERUBAHAN JAM · {plan.day}')
        print(f'Jam lama : {plan.old.start_time:%H:%M}–{plan.old.end_time:%H:%M}')
        print(f'Jam baru : {plan.new.start_time:%H:%M}–{plan.new.end_time:%H:%M}')
        print(f'Batas    : {plan.deadline:%d/%m/%Y %H:%M} WIB')
        print(f'Penugasan terdampak: {len(plan.assignment_ids)}')
        for reason in plan.blockers:
            print(f'- {reason}')
        print('Validasi awal lulus.' if plan.valid else 'Perubahan tidak memenuhi validasi awal.')
        print('Hanya pemeriksaan. Jadwal tidak diubah. Penyimpanan belum tersedia.')
        return 0 if plan.valid else 1
    except (ConfigurationError, DatabaseConnectionError, DatabaseDependencyError,
            InvalidCredentials, AccessDenied, ValueError) as exc:
        print(f'Pemeriksaan gagal: {exc}')
        return 1
    except PsycopgError:
        print('Pemeriksaan PostgreSQL gagal. Periksa schema dan koneksi.')
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nPemeriksaan dibatalkan.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
