"""Preview dan simpan penugasan 01E3 (entry point lama) melalui terminal; default read-only."""
from __future__ import annotations

import argparse
from datetime import date
from getpass import getpass

from app.services.scheduling_publication_service import (PublicationError,
    publication_blockers, publish_week, preview_week)
from app.services.scheduling_inputs_service import SchedulingInputError
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied


def main(argv=None):
    parser = argparse.ArgumentParser(description='SIRASA / Penugasan terbatas 01E3')
    parser.add_argument('--week', required=True, type=date.fromisoformat)
    parser.add_argument('--publish', action='store_true', help='Minta konfirmasi sebelum INSERT penugasan')
    args = parser.parse_args(argv)
    from app.config import ConfigurationError
    from app.db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
    from app.services.auth_service import login, InvalidCredentials
    try:
        session = login(input('Username Admin: '), getpass('Password: '))
        plan = preview_week(session, args.week)
        print(f'\nSIRASA / PENUGASAN 01E3 — {plan.begin} s.d. {plan.end}')
        for p in plan.slots:
            s = p.slot
            print(f'{s.day} | {s.duty_type} | {s.shift_name} | {s.location_name} | {p.state}')
            print(f'  Existing: {list(p.existing_ids)} | Usulan ID: {list(p.proposed_ids)}')
            for reason in p.reasons:
                print(f'  - {reason}')
        print('Lingkup: penugasan Loket/Poli/Dokter; bukan periode operasional lengkap.')
        for note in plan.notes:
            print(f'- {note}')
        blockers = publication_blockers(plan)
        if blockers:
            print('PUBLIKASI DITOLAK:')
            for reason in blockers:
                print(f'- {reason}')
            print('Tidak ada data diubah.')
            return 1 if args.publish else 0
        if not args.publish:
            print('PREVIEW READ-ONLY: tidak ada data diubah.')
            return 0
        count = sum(len(p.proposed_ids) for p in plan.slots)
        print(f'Akan menyimpan {count} penugasan nyata; penugasan lama tetap utuh.')
        print('Tidak membuka sesi Poli atau mengaktifkan pelayanan Dokter.')
        if input('Ketik SIMPAN untuk menyetujui, atau Enter untuk batal: ').strip() != 'SIMPAN':
            print('Dibatalkan; tidak ada data diubah.')
            return 0
        result = publish_week(session, plan, confirmed=True)
        print(f'BERHASIL: {len(result.assignment_ids)} penugasan disimpan. ID: {list(result.assignment_ids)}')
        return 0
    except (ConfigurationError, DatabaseConnectionError, DatabaseDependencyError,
            InvalidCredentials, AccessDenied, SchedulingRuleError, SchedulingInputError, PublicationError) as exc:
        print(f'Operasi tidak berhasil: {exc}')
        return 1
    except PsycopgError:
        print('Operasi PostgreSQL gagal atau hasil COMMIT belum diketahui. Periksa preview/daftar sebelum mencoba ulang.')
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\nOperasi dihentikan. Jika konfirmasi sudah diberikan, cek daftar penugasan sebelum mencoba ulang.')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
