"""Kendali khusus (HSC) uses Admin workspace. Password field is masked, never included in preview/audit."""
import asyncio
from datetime import date, datetime, timedelta
from .admin_workspace import Field
from .admin_schedule_layout import schedule_page as Page
from ..services import hsc_service as hsc
from ..services import hsc_priority_service as priority
from ..services.scheduling_rules import format_shift_clock
from ..db import PsycopgError, DatabaseConnectionError, DatabaseDependencyError
from ..config import ConfigurationError
from ..utils.permissions import AccessDenied

BACK = ('back', 'Kembali')
BREAD = 'Admin / Kendali Khusus'
DAYS_ID = ('Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu')
SHIFT_COLUMNS = [
    ('sid', 'ID Shift', 10, 8, False),
    ('hours', 'Jam layanan', 16, 11, False),
    ('status', 'Status', 14, 8, False),
]
ISSUE_COLUMNS = [
    ('day', 'Tanggal', 16, 12, False),
    ('shift', 'Shift', 18, 12, False),
    ('issue', 'Masalah terdeteksi', 36, 18, False),
]
ACTION_LABELS = {
    'PRIORITY': 'Prioritas · Perbaikan Masalah',
    'CLEAR_DAY': 'Batalkan & Kosongkan Jadwal → Belum Terjadwal',
    'FORCE_SHIFT': 'Force Scheduling · edit jam harian',
    'FORCE_HOLIDAY': 'Force Holiday · tetapkan libur',
    'FORCE_CANCEL': 'Force Holiday · batalkan / replan',
    'SOFT_RESET': 'Soft Reset',
    'FULL_RESET': 'Full Operational Reset',
}
CHOICES = [
    ('PRIORITY', f"01  {ACTION_LABELS['PRIORITY']}"),
    ('CLEAR_DAY', f"02  {ACTION_LABELS['CLEAR_DAY']}"),
    ('FORCE_SHIFT', f"03  {ACTION_LABELS['FORCE_SHIFT']}"),
    ('FORCE_HOLIDAY', f"04  {ACTION_LABELS['FORCE_HOLIDAY']}"),
    ('FORCE_CANCEL', f"05  {ACTION_LABELS['FORCE_CANCEL']}"),
    ('SOFT_RESET', f"06  {ACTION_LABELS['SOFT_RESET']}"),
    ('FULL_RESET', f"07  {ACTION_LABELS['FULL_RESET']}"),
    ('history', '08  Riwayat Kendali khusus'),
    BACK,
]


def _day_choices(today):
    items = []
    for offset in range(7):
        d = today + timedelta(days=offset)
        tag = 'Hari ini' if offset == 0 else ('Besok' if offset == 1 else DAYS_ID[d.weekday()])
        items.append((d, f'{offset+1:02d}  {tag:<9} · {DAYS_ID[d.weekday()]}, {d:%d/%m/%Y}'))
    items.append(('manual', '08  Ketik tanggal lain (YYYY-MM-DD)'))
    return items


def _build_date_page(action, info):
    d = info['day']
    shifts = info['shifts']
    open_shifts = [s for s in shifts if s.get('status') == 'TERBUKA']
    holidays = info['holidays']

    metrics = [
        ('Shift terbuka', len(open_shifts), 'class:success' if open_shifts else 'class:warning'),
        ('Petugas aktif', info['duties_active'], 'class:number'),
        ('Tiket', info['tickets'], 'class:number'),
        ('Sesi poli', info['sessions'], 'class:number'),
        ('Hadir terbuka', info['attendance_open'], 'class:warning' if info['attendance_open'] else 'class:muted'),
    ]

    holiday_text = f"Aktif ({holidays[0].get('reason') or '-'})" if holidays else "Tidak ada (hari kerja normal)"
    detail_lines = [
        f"Aksi          : {ACTION_LABELS.get(action, action)}",
        f"Tanggal       : {DAYS_ID[d.weekday()]}, {d:%d/%m/%Y}",
        f"Status libur  : {holiday_text}",
    ]
    if not shifts:
        detail_lines.append("Shift harian  : Belum ada shift tercatat pada tanggal ini.")

    table_rows = {}
    for idx, s in enumerate(shifts, 1):
        st = str(s.get('start_time', ''))[:5]
        en = str(s.get('end_time', ''))[:5]
        table_rows[('shift', s.get('id', idx))] = (idx, {
            'sid': f"#{s.get('id')}",
            'hours': f"{st}–{en} WIB",
            'status': str(s.get('status', '-')),
        })

    warning = ''
    if action == 'FORCE_SHIFT' and not open_shifts:
        warning = 'Belum ada shift TERBUKA pada tanggal ini; Force Scheduling tidak memiliki target.'
    elif action == 'FORCE_CANCEL' and not holidays:
        warning = 'Tidak ada hari libur aktif pada tanggal ini untuk dibatalkan.'
    elif action in ('SOFT_RESET', 'FULL_RESET') and d != info['today']:
        warning = 'Reset operasional hanya dapat dijalankan untuk tanggal hari ini.'
    elif action in ('SOFT_RESET', 'FULL_RESET') and info['blocked']:
        warning = 'Tanggal ini masih memiliki kewajiban pasien atau audio aktif; reset akan ditolak.'
    elif action == 'CLEAR_DAY' and not shifts and info['duties_active'] == 0:
        warning = 'Tanggal ini belum memiliki jadwal tercatat.'
    elif action == 'CLEAR_DAY' and (info['tickets'] or info['sessions'] or info['attendance_open']):
        warning = 'Tanggal sudah memiliki tiket, sesi poli, atau kehadiran; tidak bisa dikosongkan.'

    return Page(
        'KONFIRMASI TANGGAL · KENDALI KHUSUS',
        cards=[('RINGKASAN OPERASIONAL', []), ('DETAIL TANGGAL', detail_lines)],
        card_metrics={0: metrics},
        card_kinds={1: 'info'},
        table_columns=SHIFT_COLUMNS if table_rows else [],
        table_rows=table_rows,
        choices=[
            ('confirm', '01  Lanjutkan dengan tanggal ini'),
            ('change', '02  Pilih tanggal lain'),
            BACK,
        ],
        notice=warning,
        error=bool(warning),
        breadcrumb=BREAD,
    )


async def _pick_day(view, session, action, today):
    while True:
        picked = await view.menu(Page(
            'PILIH TANGGAL · KENDALI KHUSUS',
            cards=[('TANGGAL TARGET', [
                f"Aksi   : {ACTION_LABELS.get(action, action)}",
                'Pilih tanggal cepat di bawah atau ketik manual.',
            ])],
            card_kinds={0: 'info'},
            choices=_day_choices(today) + [BACK],
            breadcrumb=BREAD,
        ))
        if picked in (None, 'back'):
            return None
        if picked == 'manual':
            form = await view.form('TANGGAL TARGET', [Field('day', 'Tanggal (YYYY-MM-DD)', str(today))])
            if form is None:
                continue
            day = date.fromisoformat(form['day'].strip())
        else:
            day = picked
        info = await asyncio.to_thread(hsc.day_summary, session, day)
        confirm = await view.menu(_build_date_page(action, info))
        if confirm == 'confirm':
            return day
        if confirm in (None, 'back'):
            return None


async def _priority_flow(view, session):
    while True:
        issues = await asyncio.to_thread(priority.scan_issues, session)
        incomplete = sum(1 for i in issues if i.kind == 'INCOMPLETE_SHIFT')
        empty = sum(1 for i in issues if i.kind == 'EMPTY_SHIFT')
        conflicts = sum(1 for i in issues if i.kind == 'LEAVE_CONFLICT')
        metrics = [
            ('Total masalah', len(issues), 'class:warning' if issues else 'class:success'),
            ('Belum lengkap', incomplete, 'class:warning' if incomplete else 'class:muted'),
            ('Shift kosong', empty, 'class:warning' if empty else 'class:muted'),
            ('Bentrok izin', conflicts, 'class:warning' if conflicts else 'class:muted'),
        ]
        rows = {}
        choices = []
        for idx, iss in enumerate(issues, 1):
            rows[idx - 1] = (idx, {
                'day': f"{DAYS_ID[iss.day.weekday()][:3]}, {iss.day:%d/%m/%Y}",
                'shift': f"{iss.shift_name} ({iss.start_time:%H:%M}–{format_shift_clock(iss.end_time, end=True)})",
                'issue': iss.summary,
            })
            choices.append((idx - 1, f"{idx:02d}  {iss.day:%d/%m} · {iss.shift_name} · {iss.summary}"))

        info_lines = (
            ['Pilih salah satu masalah di bawah untuk langsung diperbaiki.']
            if issues else ['Tidak ada masalah jadwal terdeteksi untuk 14 hari ke depan.']
        )
        picked = await view.menu(Page(
            'PRIORITAS · PERBAIKAN MASALAH',
            cards=[('RINGKASAN MASALAH', []), ('TINDAKAN CEPAT', info_lines)],
            card_metrics={0: metrics},
            card_kinds={1: 'info'},
            table_columns=ISSUE_COLUMNS if rows else [],
            table_rows=rows,
            choices=choices + [BACK],
            breadcrumb=BREAD,
        ))
        if picked in (None, 'back'):
            return
        issue = issues[picked]
        l, p, d = issue.counts
        detail = [
            f"Tanggal   : {DAYS_ID[issue.day.weekday()]}, {issue.day:%d/%m/%Y}",
            f"Shift     : {issue.shift_name} ({issue.start_time:%H:%M}–{format_shift_clock(issue.end_time, end=True)} WIB)",
            f"Petugas   : Loket {l} · Poli {p} · Dokter {d}",
            f"Masalah   : {issue.summary}",
        ]
        if issue.kind == 'LEAVE_CONFLICT':
            fix_choices = [('CANCEL_CONFLICT', '01  Batalkan tugas & cari pengganti otomatis'), BACK]
        else:
            fix_choices = [
                ('AUTO_FILL', '01  Lengkapi petugas otomatis'),
                ('CLOSE_SHIFT', '02  Tutup shift bermasalah'),
                BACK,
            ]
        fix_mode = await view.menu(Page(
            'PILIH PERBAIKAN · PRIORITAS',
            cards=[('DETAIL MASALAH', detail)],
            card_kinds={0: 'info'},
            choices=fix_choices,
            breadcrumb=BREAD,
        ))
        if fix_mode in (None, 'back'):
            continue
        reason_form = await view.form(
            'ALASAN PERBAIKAN PRIORITAS',
            [Field('reason', 'Alasan tindakan', f'Perbaikan prioritas: {issue.shift_name}')],
        )
        if reason_form is None:
            continue
        plan = await asyncio.to_thread(priority.preview_fix, session, issue, fix_mode, reason_form['reason'])
        confirmed = await view.menu(Page(
            'KONFIRMASI PERBAIKAN PRIORITAS',
            cards=[('DAMPAK PERBAIKAN', plan.lines())],
            card_kinds={0: 'info'},
            choices=[('confirm', 'Lanjut reautentikasi'), BACK],
            breadcrumb=BREAD,
        ))
        if confirmed != 'confirm':
            continue
        credentials = await view.form('REAUTENTIKASI ADMIN', [Field('password', 'Password Admin', secret=True)])
        if credentials is None:
            continue
        try:
            ident = await asyncio.to_thread(priority.execute_fix, session, plan, credentials['password'], confirmed=True)
        finally:
            credentials.clear()
        await view.menu(Page(
            'PERBAIKAN PRIORITAS BERHASIL',
            notice=f'Perbaikan {ident} tersimpan dan diaudit.',
            success=True,
            choices=[BACK],
            breadcrumb=BREAD,
        ))


async def show(controller):
    view = controller.view
    session = controller.session
    while True:
        action = await view.menu(Page(
            'KENDALI KHUSUS',
            cards=[('PENGAMAN', [
                'Gunakan Prioritas untuk mendeteksi dan memperbaiki jadwal pincang atau bentrok izin.',
                'Hanya cutoff sebelum pembukaan yang dapat dilewati; reset ditolak jika ada kewajiban pasien.',
                'Semua tindakan wajib alasan, reautentikasi password Admin, dan tercatat di audit.',
            ])],
            card_kinds={0: 'info'},
            choices=CHOICES,
            breadcrumb=BREAD,
        ))
        if action in (None, 'back'):
            return
        try:
            if action == 'PRIORITY':
                await _priority_flow(view, session)
                continue
            if action == 'CLEAR_DAY':
                today = datetime.now(hsc.WIB).date()
                day = await _pick_day(view, session, action, today)
                if day is None:
                    continue
                v = await view.form(
                    f'KOSONGKAN JADWAL · {day:%d/%m/%Y}',
                    [Field('reason', 'Alasan pembatalan', 'Reset jadwal ke belum terjadwal')],
                )
                if v is None:
                    continue
                plan = await asyncio.to_thread(priority.preview_clear_day, session, day, v['reason'])
                selected = await view.menu(Page(
                    'KONFIRMASI KOSONGKAN JADWAL',
                    cards=[('DAMPAK PENGOSONGAN', plan.lines())],
                    card_kinds={0: 'info'},
                    choices=[('confirm', 'Lanjut reautentikasi'), BACK],
                    breadcrumb=BREAD,
                ))
                if selected != 'confirm':
                    continue
                credentials = await view.form('REAUTENTIKASI ADMIN', [Field('password', 'Password Admin', secret=True)])
                if credentials is None:
                    continue
                try:
                    ident = await asyncio.to_thread(priority.execute_clear_day, session, plan, credentials['password'], confirmed=True)
                finally:
                    credentials.clear()
                await view.menu(Page(
                    'JADWAL DIKOSONGKAN',
                    notice=f'Jadwal {day:%d/%m/%Y} kembali Belum terjadwal ({ident}).',
                    success=True,
                    choices=[BACK],
                    breadcrumb=BREAD,
                ))
                continue
            if action == 'history':
                rows = await asyncio.to_thread(hsc.history, session)
                hist_cards = [
                    (f'{x[1]} · {x[2]}', [f'Admin #{x[3]} · target #{x[4]}', x[5], str(x[6])])
                    for x in rows
                ] or [('RIWAYAT', ['Belum ada tindakan.'])]
                await view.menu(Page(
                    'RIWAYAT KENDALI KHUSUS',
                    cards=hist_cards,
                    card_kinds={i: 'info' for i in range(len(hist_cards))},
                    choices=[BACK],
                    breadcrumb=BREAD,
                ))
                continue
            today = datetime.now(hsc.WIB).date()
            day = await _pick_day(view, session, action, today)
            if day is None:
                continue
            fields = [Field('reason', 'Alasan tindakan')]
            if action == 'FORCE_SHIFT':
                fields += [Field('start', 'Jam mulai HH:MM'), Field('end', 'Jam akhir HH:MM / 24:00')]
            v = await view.form(f'RANCANGAN KENDALI KHUSUS · {day:%d/%m/%Y}', fields)
            if v is None:
                continue
            target = 0
            if action in ('FORCE_SHIFT', 'FORCE_CANCEL'):
                rows = await asyncio.to_thread(hsc.targets, session, day, action)
                if not rows:
                    raise ValueError('Target tidak tersedia.')
                target = await view.menu(Page('PILIH TARGET KENDALI KHUSUS', choices=rows + [BACK], breadcrumb=BREAD))
                if target in (None, 'back'):
                    continue
            plan = await asyncio.to_thread(
                hsc.preview, session, action, day, target, v['reason'], v.get('start', ''), v.get('end', '')
            )
            selected = await view.menu(Page(
                'KONFIRMASI KENDALI KHUSUS',
                cards=[('DAMPAK', plan.lines())],
                card_kinds={0: 'info'},
                choices=[('confirm', 'Lanjut reautentikasi'), BACK],
                breadcrumb=BREAD,
            ))
            if selected != 'confirm':
                continue
            credentials = await view.form('REAUTENTIKASI ADMIN', [Field('password', 'Password Admin', secret=True)])
            if credentials is None:
                continue
            try:
                ident = await asyncio.to_thread(hsc.execute, session, plan, credentials['password'], confirmed=True)
            finally:
                credentials.clear()
            await view.menu(Page(
                'KENDALI KHUSUS BERHASIL',
                notice=f'Audit transaksi {ident} tersimpan.',
                success=True,
                choices=[BACK],
                breadcrumb=BREAD,
            ))
        except (ValueError, AccessDenied, ConfigurationError, DatabaseConnectionError, DatabaseDependencyError, PsycopgError) as exc:
            if isinstance(exc, PsycopgError):
                diag = getattr(getattr(exc, 'diag', None), 'message_primary', None)
                detail = diag or str(exc).splitlines()[0]
                msg = f'Database menolak tindakan: {detail}'
            else:
                msg = str(exc)
            await view.menu(Page('KENDALI KHUSUS DITOLAK', notice=msg, error=True, choices=[BACK], breadcrumb=BREAD))
