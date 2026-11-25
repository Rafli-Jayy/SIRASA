"""Preview input penjadwalan 01B; login Admin asli, tanpa penulisan DB."""
from __future__ import annotations

import argparse
from datetime import date
from getpass import getpass

from app.config import ConfigurationError
from app.db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from app.services.auth_service import InvalidCredentials, login
from app.services.scheduling_inputs_service import SchedulingInputError, read_week
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied


def main(argv=None):
    parser = argparse.ArgumentParser(description='Preview input jadwal SIRASA 01B (read-only)')
    parser.add_argument('--week', type=date.fromisoformat, required=True,
                        help='Tanggal apa pun dalam minggu yang ingin diperiksa, YYYY-MM-DD')
    args = parser.parse_args(argv)
    try:
        session = login(input('Username Admin: '), getpass('Password: '))
        data = read_week(session, args.week)
    except (InvalidCredentials, AccessDenied, SchedulingInputError, SchedulingRuleError,
            ConfigurationError, DatabaseConnectionError, DatabaseDependencyError) as exc:
        print(f'Preview gagal: {exc}')
        return 1
    except PsycopgError:
        print('Preview gagal: pembacaan PostgreSQL tidak berhasil. Periksa schema dan izin DB.')
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nPreview dibatalkan.')
        return 1
    print(f'\nSIRASA / INPUT PENJADWALAN — {data.begin} s.d. {data.end}')
    print(f'Pola aktif relevan: {data.weekly_count} | Override: {data.override_count} | '
          f'Periode tidak tersedia: {data.unavailability_count}')
    for slot in data.slots:
        print(f'{slot.day} | {slot.duty_type} | {slot.shift_name} | {slot.location_name} | '
              f'{slot.needed} | {slot.source} | {slot.state} | '
              f'Kandidat awal se-role: {len(slot.role_available_ids)}')
        for reason in slot.blockers:
            print(f'  - {reason}')
    print(f'Total slot: {len(data.slots)} | Terblokir: '
          f'{sum(s.state == "TERBLOKIR" for s in data.slots)} | Ditutup: '
          f'{sum(s.state == "TUTUP" for s in data.slots)}')
    print('Kandidat awal bukan hasil penugasan. Belum cek konflik, spesialisasi, H-8, atau publikasi.')
    print('READ-ONLY: tidak membuat jadwal dan tidak mengubah data.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
