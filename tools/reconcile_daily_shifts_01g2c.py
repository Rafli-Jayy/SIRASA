"""One-off Admin tool; default read-only. Use --apply for confirmed draft inserts."""
import argparse
from datetime import date
from getpass import getpass
from app.services.daily_shift_reconciliation_service import preview, apply, ReconciliationError
from app.services.scheduling_rules import SchedulingRuleError
from app.utils.permissions import AccessDenied


def show(plan):
    print('\nSIRASA 01G2C — PREVIEW REKONSILIASI')
    for w in plan.weeks:
        print(f'\n{w.begin} s.d. {w.end} | '+('DRAFT EXISTING' if w.period_id is not None else 'USULAN DRAFT' if w.rows else 'TIDAK ADA PENUGASAN'))
        for r in w.rows:
            print(f'  {r.day} | {r.name} | {r.start:%H:%M}–{r.end:%H:%M} | '+('EXISTING' if r.existing_id else 'USULAN'))
            print(f'    Aktif: {list(r.active_ids)} | Riwayat: {list(r.history_ids)}')
        for b in w.blockers:
            print(f'  DITAHAN: {b}')
    print(f'\nPeriode baru: {plan.new_periods} | Shift harian baru: {plan.new_shifts}')
    print('Hanya metadata draft; jam mengikuti master saat ini. Indeks tetap NULL.')
    print('Bukan validasi kelengkapan pelayanan atau publikasi resmi; penugasan lama tidak berubah.')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--week',type=date.fromisoformat,required=True,action='append')
    p.add_argument('--apply',action='store_true')
    args=p.parse_args(argv)
    from app.config import ConfigurationError
    from app.db import DatabaseConnectionError,DatabaseDependencyError,PsycopgError
    from app.services.auth_service import login,InvalidCredentials
    try:
        session=login(input('Username Admin: '),getpass('Password: '))
        plan=preview(session,args.week)
        show(plan)
        if plan.blockers:
            print('REKONSILIASI DITAHAN. Tidak ada data diubah.')
            return 1
        if not args.apply:
            print('PREVIEW READ-ONLY. Tidak ada data diubah.')
            return 0
        if not (plan.new_periods or plan.new_shifts):
            print('Tidak ada metadata baru; tidak ada data diubah.')
            return 0
        if input('Ketik SIMPAN DRAFT untuk menyimpan, atau Enter untuk batal: ').strip()!='SIMPAN DRAFT':
            print('Dibatalkan; tidak ada data diubah.')
            return 0
        result=apply(session,plan,confirmed=True)
        print(f'BERHASIL: periode DRAFT {list(result.period_ids)}; shift harian {list(result.daily_ids)}.')
        return 0
    except (ConfigurationError,DatabaseConnectionError,DatabaseDependencyError,InvalidCredentials,
            AccessDenied,SchedulingRuleError,ReconciliationError,ValueError) as exc:
        print(f'Operasi tidak berhasil: {exc}')
        return 1
    except PsycopgError:
        print('Operasi PostgreSQL gagal atau status COMMIT belum diketahui. Jalankan preview ulang sebelum mencoba lagi.')
        return 1
    except (KeyboardInterrupt,EOFError):
        print('\nOperasi dihentikan. Jika sudah konfirmasi, periksa preview sebelum mencoba ulang.')
        return 1

if __name__=='__main__':
    raise SystemExit(main())
