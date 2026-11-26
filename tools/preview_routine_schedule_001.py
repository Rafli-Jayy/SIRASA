"""Prototype pengaturan pelayanan rutin. Default simulasi; --live membaca master Admin."""
from __future__ import annotations

import argparse
from datetime import date, datetime, time, timedelta
from getpass import getpass

from app.services.routine_schedule_service import DAYS, available_masters, build_routine, preview_calendar
from app.services.scheduling_rules import WIB, SchedulingRuleError, week_bounds


def demo_masters():
    return [dict(id=i, name=name, start_time=start, end_time=end, is_active=True)
            for i, name, start, end in ((1, 'Pagi', time(7), time(12)),
                                       (2, 'Siang', time(12, 30), time(17)),
                                       (3, 'Sore', time(17, 30), time(21)))]


def parse_ids(raw):
    raw = raw.strip()
    if not raw:
        return ()
    return tuple(int(s.strip()) for s in raw.split(','))


def select_routine(masters, *, ask=input, show=print):
    """Same shift set across selected days, then optional per-day adjustments."""
    usable = available_masters(masters)
    if not usable:
        raise SchedulingRuleError('Tidak ada master normal aktif.')
    show('\nSIRASA — PENGATURAN PELAYANAN RUTIN (PREVIEW)')
    for m in usable:
        show(f"  {m['id']}  {m['name']}  {m['start_time']:%H:%M}–{m['end_time']:%H:%M}")
    show('Hari: 1 Senin | 2 Selasa | 3 Rabu | 4 Kamis | 5 Jumat | 6 Sabtu | 7 Minggu')
    days = parse_ids(ask('Hari rutin, mis. 1,2,3,4,5: '))
    if not days or len(days) != len(set(days)) or any(d not in range(1,8) for d in days):
        raise SchedulingRuleError('Pilih hari 1–7 tanpa duplikasi.')
    ids = parse_ids(ask('ID shift untuk hari tersebut, pisahkan koma: '))
    selection = {d: ids for d in days}
    build_routine(selection, masters)
    while True:
        routine = build_routine(selection, masters)
        for d, name in enumerate(DAYS, 1):
            text = ', '.join(f'{r.name} {r.start:%H:%M}–{r.end:%H:%M}' for r in routine if r.weekday == d)
            show(f'  {name:7} : {text or "Tidak ada shift rutin"}')
        day = ask('Ubah hari (1–7), atau Enter untuk lihat kalender: ').strip()
        if not day:
            return routine
        d = int(day)
        if d not in range(1,8):
            show('Hari harus 1–7.'); continue
        try:
            updated = {**selection, d: parse_ids(ask('ID shift baru; Enter = kosongkan hari: '))}
            build_routine(updated, masters)
        except (ValueError, SchedulingRuleError) as exc:
            show(f'Pilihan ditolak: {exc}'); continue
        selection = updated


def read_live_masters():
    from app.services.auth_service import login
    from app.services import scheduling_management_service as management
    from app.repositories import scheduling_inputs_repo as inp, scheduling_generator_repo as gen
    from app.utils.permissions import require_role
    session = login(input('Username Admin: '), getpass('Password: '))
    require_role(session, 'ADMIN')
    with management._connect() as conn:
        inp.begin_read_only(conn)
        management._authorized(conn, session)
        return inp.shifts(conn), gen.database_now(conn).astimezone(WIB)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Baca master aktual; tidak menyimpan konfigurasi.')
    parser.add_argument('--week', type=date.fromisoformat, help='Tanggal dalam minggu yang ingin dilihat.')
    args = parser.parse_args(argv)
    try:
        if args.live:
            from app.db import PsycopgError, DatabaseConnectionError, DatabaseDependencyError
            from app.config import ConfigurationError
            from app.services.auth_service import InvalidCredentials
            from app.utils.permissions import AccessDenied
            try:
                masters, now = read_live_masters()
            except (PsycopgError, DatabaseConnectionError, DatabaseDependencyError, ConfigurationError, InvalidCredentials, AccessDenied):
                print('Pembacaan master gagal. Periksa akun Admin, koneksi dan konfigurasi.')
                return 1
            print('MODE MASTER AKTUAL (READ-ONLY UNTUK JADWAL)')
        else:
            masters, now = demo_masters(), datetime.now(WIB)
            print('MODE SIMULASI — MASTER FIKTIF, TANPA DATABASE')
        routine = select_routine(masters)
        target = args.week or now.date()+timedelta(days=7)
        begin,end=week_bounds(target)
        print(f'\nCALON WAKTU PELAYANAN {begin} s.d. {end}')
        for row in preview_calendar(target, routine, now=now):
            print(f'{row.day} | {row.shift.name} | {row.shift.start:%H:%M}–{row.shift.end:%H:%M} | {row.state}')
        print('Hanya rancangan kalender dan batas 3 jam sebelum shift; belum memeriksa penugasan, konflik existing atau petugas.')
        print('Tidak ada konfigurasi/jadwal yang disimpan.')
        return 0
    except (ValueError, KeyboardInterrupt, EOFError) as exc:
        print(f'Preview dibatalkan/ditolak: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
