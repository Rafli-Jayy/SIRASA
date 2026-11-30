"""Alur Loket WORKSPACE-009. UI -> service -> repository; tanpa SQL di UI.

Mulai dari run_loket_dashboard. Controller mengatur perpindahan halaman,
Workspace mengatur satu layar dan keyboard. Semua transaksi tetap di service.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..session import UserSession
from ..services import loket_service as loket
from ..services import checkout_service as checkout
from ..services.scheduling_rules import ShiftWindow
from ..services.voice_call_service import call_label
from ..utils.formatters import date_label, time_label
from ..utils.permissions import AccessDenied
from .loket_workspace import Choice, Page, Workspace, card_lines, metric_lines

ERRORS = (loket.LoketValidationError, checkout.CheckoutValidationError, ConfigurationError, DatabaseConnectionError,
          DatabaseDependencyError, PsycopgError, AccessDenied)
BACK = Choice('Kembali ke Dashboard Loket', 'back')
LOGOUT = Choice('Logout', 'logout')


class PatientChanged(loket.LoketValidationError):
    """Draft tidak boleh dikirim untuk pasien aktif yang berbeda."""


def message(exc):
    if isinstance(exc, PsycopgError):
        code = getattr(exc, 'sqlstate', None)
        if code == 'P0001':
            return 'Database menolak tindakan. Periksa jadwal, kapasitas Poli atau status antrean.'
        if code in ('23505', '23514', '23503'):
            return 'Data berubah atau tidak memenuhi aturan. Periksa status terbaru.'
        return 'Operasi database gagal. Periksa koneksi dan status terakhir.'
    return str(exc)


def line(text, style=''):
    return (f'class:{style}' if style else '', text)


def duty_status(d):
    if not d.counter_active or not d.shift_active:
        return 'Loket / shift nonaktif'
    if d.checked_out:
        return 'Sudah check-out'
    if d.soft_closing:return 'Soft Closing · selesaikan tiket shift asal'
    if d.checkout_seconds is not None:return f'Auto check-out: {d.checkout_seconds} detik'
    if d.preparation:return 'Persiapan H-15 · belum boleh melayani'
    if not d.in_shift:
        return 'Di luar jam shift' 
    if d.can_check_in:
        return 'Belum check-in'
    if d.can_work:
        return 'Siap melayani'
    return 'Tidak tersedia / istirahat'


def duty_lines(d):
    return card_lines('INFORMASI PENUGASAN', [line(f'Lokasi: {d.counter_name}'),
            line(f'Shift: {d.shift_name}'),
            line(f'Jam kerja: {time_label(d.start_time)}–{time_label(d.end_time)} WIB'),
            line(f'Status: {duty_status(d)}', 'success' if d.can_work else 'warning'),
            *([line(d.checkout_reason, 'warning')] if d.attendance_id is not None and not d.checked_out and d.checkout_reason else [])])


def stage_lines(stage):
    names = ('Panggil', 'Hadir', 'Daftar', 'Selesai')
    return [line('  '.join(('✓ ' if i < stage else '› ' if i == stage else '· ') + name
                           for i, name in enumerate(names)), 'number')]


def queue_context(info):
    c = info.get('current') or {}
    return (info.get('can_work'), c.get('queue_id'), c.get('daily_number'),
            c.get('status'), c.get('call_cycles'), c.get('attempt'))


def monitor(info, *, tickets=False, show_last=True):
    metrics = [line(f"Reguler menunggu: {info['waiting_reguler']}", 'number'),
               line(f"Prioritas menunggu: {info['waiting_prioritas']}", 'warning')]
    metrics.append(line(f"Total tiket: {info['total_issued']}" if tickets else
                        f"Ditangguhkan: {info['suspended']}", 'number'))
    lines = metric_lines('ANTREAN LOKET SELURUH LOKASI · HARI INI', metrics)
    if tickets and show_last:
        last = info['last_number']
        lines += card_lines('NOMOR TERAKHIR · SELURUH LOKET',
                            [line(f'Nomor terakhir: {last:03d}' if last else 'Nomor terakhir: —', 'number')])
    return lines


def patient_lines(c):
    status = 'DIPANGGIL' if c['status'] == 'DIPANGGIL' else 'PENDAFTARAN AKTIF'
    result = [line(f"{c['daily_number']:03d}", 'number'), line(f"{c['category']} · {status}", 'title')]
    if c['status'] == 'DIPANGGIL':
        result.append(line(f"Kesempatan {c['call_cycles']}/3     Panggilan {c['attempt']}/3"))
        if 'voice' in c:
            color, label = call_label(c['voice'])
            result.append(('voice:'+color, label))
    return card_lines('NOMOR AKTIF DI LOKET INI', result)


def dashboard_page(info):
    d = info['duty']
    if not d.can_work:
        return Page('Dashboard Loket', [line('Penugasan berubah. Periksa kembali status kerja.', 'warning')],
                    [Choice('Kembali ke penugasan', 'recheck'), LOGOUT], 'unavailable', d)
    c = info.get('current')
    active = patient_lines(c) if c else card_lines('NOMOR AKTIF DI LOKET INI', [
        line('— — —', 'number'), line('Belum ada pasien aktif', 'muted')])
    upcoming = [line(f"{i}.  {r['daily_number']:03d}  ·  {r['category']}", 'warning' if r['category']=='PRIORITAS' else 'number')
                for i,r in enumerate(info.get('upcoming', []), 1)]
    if info.get('preview_blocked'):
        upcoming.append(line('Urutan belum dapat dipastikan', 'warning'))
    elif not upcoming:
        upcoming.append(line('Tidak ada pasien menunggu', 'muted'))
    upcoming.append(line('Perkiraan · seluruh Loket', 'muted'))
    closing = [line('SOFT CLOSING · hanya tiket shift asal', 'warning')] if d.soft_closing else ([line('Penerbitan tiket ditutup H-10', 'warning')] if not d.can_issue else [])
    return Page('Dashboard Loket', monitor(info) + closing + active + card_lines('ANTREAN SELANJUTNYA', upcoming)
                + [line('MENU PELAYANAN', 'title')],
                [Choice('01  Panggilan & Pendaftaran Pasien', 'calls'), Choice('02  Penerbitan Tiket Antrean', 'tickets'),
                 Choice('03  Shift & Penugasan Loket', 'shift'), LOGOUT], d.assignment_id, d, speaker=info.get('speaker'))


WIB = timezone(timedelta(hours=7))


def duration_label(seconds):
    minutes = max(0, int(seconds)//60)
    return f'{minutes//60} jam {minutes%60} menit'


def shift_lines(session, d, totals):
    if d is None:
        return [line('Penugasan tidak tersedia.', 'warning')]
    def stamp(value):
        return value.astimezone(WIB).strftime('%d/%m %H:%M:%S WIB') if value else 'Belum dilakukan'
    identity = card_lines('IDENTITAS PETUGAS', [line(session.full_name, 'number'),
        line(f'Username: {session.username} · Role: {session.role}')])
    duty = duty_lines(d)
    duty.insert(-1, line(f'Tanggal: {date_label(d.work_date)}' if d.work_date else 'Tanggal tidak tersedia'))
    duty.insert(-1, line('Loket: '+('Aktif' if d.counter_active else 'Nonaktif')+' · Shift: '+('Aktif' if d.shift_active else 'Nonaktif')))
    attendance = card_lines('KEHADIRAN PETUGAS', [line('Check-in: '+stamp(d.checked_in_at)),
        line('Check-out: '+stamp(d.checked_out_at)), line(f'Ketersediaan: {d.availability or "Belum check-in"}')])
    timing = []
    if d.work_date and d.observed_at:
        now = d.observed_at.astimezone(WIB)
        window = ShiftWindow(d.work_date, d.start_time, d.end_time)
        start, end = window.starts_at, window.ends_at
        span = (end-start).total_seconds()
        if span > 0:
            ratio = min(1., max(0., (now-start).total_seconds()/span))
            filled = int(ratio*20)
            timing = [line(f'{now:%H:%M:%S} WIB', 'number'),
                      line(f'{time_label(d.start_time)}  '+ '█'*filled+'░'*(20-filled)+f'  {time_label(d.end_time)}', 'warning' if ratio>=.9 else 'number'),
                      line(f'{int(ratio*100)}% waktu shift berlalu'),
                      line('Sisa shift: '+duration_label((end-max(start,now)).total_seconds())),
                      line('Waktu shift, bukan progres pekerjaan', 'muted')]
        if d.checked_in_at:
            elapsed = (d.checked_out_at or d.observed_at)-d.checked_in_at
            attendance.insert(-1, line('Durasi sejak check-in: '+duration_label(elapsed.total_seconds())))
    stats = metric_lines('PENDAFTARAN · KEHADIRAN INI', [line(f"Berhasil: {totals['success']}", 'success'),
        line(f"Sedang proses: {totals['active']}", 'number'), line(f"Tidak berhasil: {totals['failed']}", 'warning')]) if totals is not None else [line('Statistik belum tersedia (belum check-in).', 'muted')]
    if totals is not None:
        closed = totals['success']+totals['failed']
        stats += [line(f'Berhasil dari pendaftaran ditutup: {totals["success"]}/{closed} ({totals["success"]*100/closed:.0f}%)' if closed else 'Belum ada pendaftaran yang ditutup.', 'muted'),
                  line('Tidak termasuk pasien yang belum hadir.', 'muted')]
    return identity+duty+attendance+(card_lines('PROGRES WAKTU SHIFT',timing) if timing else [])+stats


def queue_page(info, notice='', failed=False):
    lines = monitor(info)
    c = info.get('current')
    choices = []
    if not info.get('can_work'):
        lines.append(line('Penugasan tidak aktif. Tindakan pelayanan tidak tersedia.', 'warning'))
    elif not c:
        lines += card_lines('NOMOR AKTIF DI LOKET INI', [line('— — —', 'number'), line('Belum ada pasien aktif', 'muted')])
        if info['waiting_reguler'] + info['waiting_prioritas']:
            choices.append(Choice('Panggil pasien berikutnya', 'next'))
        else:
            lines.append(line('Belum ada pasien menunggu. Data diperbarui otomatis.', 'muted'))
        if info['suspended']:
            choices.append(Choice('Aktifkan kembali pasien ditangguhkan', 'reactivate'))
    else:
        lines += patient_lines(c)
        if c['status'] == 'DIPANGGIL':
            lines.append(line('Apakah pasien sudah hadir?', 'title'))
            if c.get('voice', {}).get('state') in ('MENUNGGU','DIPROSES'):
                lines.append(line('Hadir boleh langsung; tunggu suara sebelum menyatakan tidak hadir.', 'muted'))
            choices += [Choice('Pasien Hadir', 'start'), Choice('Pasien Belum Hadir', 'absent')]
        elif c['status'] == 'DILAYANI':
            lines.append(line('Pendaftaran belum selesai. Lanjutkan nomor yang sama.', 'muted'))
            choices += [Choice('Lanjutkan pendaftaran', 'register'), Choice('Batalkan pendaftaran aktif', 'cancel')]
    if info.get('can_work'):
        lines += stage_lines(0 if not c else 1 if c['status'] == 'DIPANGGIL' else 2)
    return Page('01 / Panggilan & Pendaftaran', lines, choices + [BACK],
                queue_context(info), info, notice, failed)


def ticket_page(info, ticket=None, notice='', failed=False):
    lines = monitor(info, tickets=True, show_last=not ticket)
    if ticket:
        receipt = [line(ticket.display_number, 'number'), line(ticket.category, 'title'),
                   line(f'{ticket.counter_name} · {date_label(ticket.service_date)}'),
                   line('Poli tujuan: ' + ticket.clinic_name),
                   line('Simpan nomor hingga pelayanan selesai.', 'muted')]
        last = info['last_number']
        if last and last != ticket.number:
            receipt.append(line(f'Nomor terakhir seluruh loket: {last:03d}', 'muted'))
        lines += card_lines('TIKET TERBIT DI LOKET INI', receipt)
    choices = []
    if info.get('can_issue',info.get('can_work')):
        lines.append(line('Pilih kategori pasien baru.', 'title'))
        choices += [Choice('Terbitkan Tiket Reguler', 'REGULER'), Choice('Terbitkan Tiket Prioritas', 'PRIORITAS')]
    else:
        lines.append(line('Penerbitan tiket tidak tersedia (cutoff H-10, soft closing atau penugasan tidak aktif).', 'warning'))
    return Page('02 / Penerbitan Tiket', lines, choices + [BACK],
                info.get('can_work'), info, notice, failed)


class LoketController:
    def __init__(self, session, view):
        self.session = session
        self.view = view
        self.selected_id = None
        self.pending_motion = None

    async def read(self, fn, *args):
        labels = {'call_next': 'Memanggil pasien...', 'recall_current': 'Memanggil ulang...',
                  'issue_ticket': 'Menerbitkan tiket...', 'check_in': 'Mencatat check-in...',
                  'begin_registration': 'Membuka pendaftaran...', 'complete_registration': 'Menyimpan pendaftaran...',
                  'mark_missed': 'Mencatat pasien terlewat...', 'reactivate': 'Mengaktifkan nomor...',
                  'cancel_registration': 'Membatalkan pendaftaran...'}
        label = labels.get(getattr(fn, '__name__', ''))
        show = label and hasattr(self.view, 'processing_start')
        if show:
            self.view.processing_start(label)
        try:
            result = await asyncio.to_thread(fn, self.session, *args)
        finally:
            if show:
                self.view.processing_end()
        # Sinyal hanya setelah service kembali sukses; bukan bukti TTS sudah diputar.
        if fn is loket.call_next or fn is loket.recall_current:
            self.pending_motion = ('call', result)
        elif fn is loket.check_in and result is True:
            self.pending_motion = ('checkin', result)
        elif fn is loket.issue_ticket:
            self.pending_motion = ('ticket', result)
        elif fn is loket.complete_registration:
            self.pending_motion = ('registration', result)
        return result

    async def live(self, title, load, *, exit_choice=BACK, retained=None):
        # Kegagalan baca menghapus pilihan mutasi; polling dapat memulihkan menu.
        def safe_load():
            try:
                return load()
            except ERRORS as exc:
                return Page(title, (retained or []) + [line('Data belum dapat diperbarui. Tindakan sementara dibatasi.', 'warning'),
                                    line('Sistem akan mencoba membaca ulang.', 'muted')],
                            [exit_choice], ('unavailable',), None, message(exc), True)
        page = await asyncio.to_thread(safe_load)
        pending, self.pending_motion = self.pending_motion, None
        if pending and not page.failed:
            kind, result = pending
            if kind == 'call' and isinstance(result, dict) and isinstance(page.data, dict):
                current = page.data.get('current') or {}
                if (current.get('status') == 'DIPANGGIL' and current.get('daily_number') == result.get('number')
                        and ('cycle' not in result or current.get('call_cycles') == result['cycle'])
                        and current.get('attempt') == result.get('attempt', 1)):
                    page = replace(page, motion='call')
            elif ((kind == 'checkin' and page.title == 'Dashboard Loket' and getattr(page.data, 'can_work', False))
                  or (kind == 'ticket' and page.title == '02 / Penerbitan Tiket')
                  or (kind == 'registration' and page.title == 'Pendaftaran Berhasil')):
                page = replace(page, motion='success', notice='Check-in berhasil.' if kind == 'checkin' else page.notice)
        return await self.view.menu(page, safe_load)

    def current_duty(self):
        return next((d for d in loket.list_duties(self.session) if d.assignment_id == self.selected_id), None)

    async def confirm(self, title, lines, question):
        action, _ = await self.view.menu(Page(title, lines + [line(question, 'title')],
                                             [Choice('Tidak / Kembali', 'no'), Choice('Ya, konfirmasi', 'yes')]))
        return action == 'yes'

    async def verify_patient(self, duty, expected):
        """Cek ulang konteks sebelum tindakan; service tetap otoritas transaksi."""
        actual = await self.read(loket.queue_status, duty.assignment_id)
        if not actual['can_work'] or queue_context(actual) != queue_context(expected):
            raise PatientChanged('Status pasien berubah. Pilih ulang tindakan dari halaman panggilan.')

    async def tickets(self, duty):
        ticket, notice, failed = None, '', False
        while True:
            def load():
                return ticket_page(loket.queue_status(self.session, duty.assignment_id), ticket, notice, failed)
            receipt = ([line(f'Tiket terakhir dari Loket ini: {ticket.display_number} | {ticket.category}', 'number'),
                        line(date_label(ticket.service_date))] if ticket else [])
            action, info = await self.live('02 / Penerbitan Tiket', load, retained=receipt)
            if action in (None, 'back'):
                return
            try:
                destinations = await self.read(loket.list_capacity_destinations, duty.assignment_id)
                available = {r['id']: r for r in destinations
                             if r['reason'] in ('Tersedia', 'Estimasi penuh; tiket masih dapat diterbitkan')}
                details = []
                for r in destinations:
                    if r['reason'] == 'Tersedia':
                        details.append(line(f"{r['name']} — TERSEDIA", 'success'))
                        details.append(line('Menerima pendaftaran', 'muted'))
                    elif r['reason'] == 'Estimasi penuh; tiket masih dapat diterbitkan':
                        details.append(line(f"{r['name']} — ANTREAN PADAT", 'warning'))
                        details.append(line('Perkiraan beban tinggi; tetap menerima pendaftaran', 'muted'))
                    else:
                        label = ('PENERBITAN DITUTUP' if r['reason'] == 'Di luar shift atau cutoff H-10 menit'
                                 else 'TIDAK BEROPERASI' if r['reason'] in ('Petugas Poli belum aktif', 'Dokter belum siap atau belum aktif', 'Hari libur', 'Jadwal atau Poli tidak tersedia')
                                 else 'PENDAFTARAN TIDAK TERSEDIA')
                        details.append(line(f"{r['name']} — {label}", 'muted'))
                        details.append(line(r['reason'] or 'Status pelayanan belum diketahui', 'muted'))
                if not available:
                    notice, failed = 'Tidak ada Poli yang dapat menerima tiket. ' + ('; '.join(dict.fromkeys(r['reason'] for r in destinations)) or 'Poli belum tersedia.'), True
                    continue
                chosen, _ = await self.view.menu(Page('Pilih Poli Tujuan', details + [line('Kesiapan pelayanan diperiksa ulang saat konfirmasi.', 'muted')],
                    [Choice(r['name'], r['id']) for r in available.values()] + [BACK]))
                if chosen not in available:
                    continue
                target = available[chosen]
                confirmation = monitor(info, tickets=True) + [line('Poli tujuan: ' + target['name'])]
                if target['reason'] == 'Estimasi penuh; tiket masih dapat diterbitkan':
                    confirmation.append(line('PERINGATAN: antrean padat menurut estimasi. Tiket tetap dapat diterbitkan; pasien mungkin menunggu lebih lama.', 'warning'))
                if not await self.confirm('Konfirmasi Penerbitan', confirmation,
                                          f'Terbitkan satu tiket {action.title()}?'):
                    continue
                ticket = await self.read(loket.issue_ticket, duty.assignment_id, action, chosen)
                notice, failed = 'Tiket berhasil diterbitkan. Pilih kategori untuk pasien berikutnya.', False
            except ERRORS as exc:
                notice, failed = message(exc), True

    async def absent(self, duty, info):
        expected = queue_context(info)

        def build(current_info):
            c = current_info['current']
            voice = c.get('voice')
            choices = []
            if voice is None or voice.get('state') == 'DIPUTAR':
                choices.append(Choice('Panggil ulang nomor ini','recall') if c['attempt'] < 3
                               else Choice('Tandai terlewat','miss'))
            elif voice.get('call_id') is not None:
                if voice.get('state') in ('GAGAL','DILEWATI',None) or not current_info.get('speaker', {}).get('fresh'):
                    choices.append(Choice('Konfirmasi panggilan manual', 'manual'))
            choices += [Choice('Kembali ke Hadir / Belum Hadir', 'return'), Choice('Tunggu dahulu / Dashboard', 'back')]
            lines = monitor(current_info) + patient_lines(c) + stage_lines(1)
            if voice and voice.get('state') != 'DIPUTAR':
                lines.append(line('Tunggu suara selesai atau konfirmasi panggilan manual.', 'warning'))
            else:
                lines.append(line('Pasien belum hadir.' if c['attempt'] < 3 else 'Batas tiga panggilan tercapai.', 'warning'))
            return Page('Pasien Belum Hadir', lines, choices, expected, current_info)

        def load():
            fresh = loket.queue_status(self.session, duty.assignment_id)
            if not fresh['can_work'] or queue_context(fresh) != expected:
                raise PatientChanged('Status pasien berubah. Kembali ke halaman panggilan.')
            return build(fresh)

        if 'voice' in info['current']:
            action, latest = await self.live('Pasien Belum Hadir', load)
            if action in (None, 'return'): return '', ''
            if action == 'back': return 'back', ''
            if latest is None: return '', ''
            info = latest
        else:
            # Kompatibilitas mode simulasi tanpa data TTS.
            action, _ = await self.view.menu(build(info))
        c = info['current']; voice = c.get('voice'); manual = None
        if action == 'back': return 'back', ''
        if action == 'manual':
            if not await self.confirm('Konfirmasi Panggilan Manual', patient_lines(c),
                                      'Sudah memanggil nomor ini secara manual dan memberi waktu pasien hadir?'):
                return '', ''
            manual = voice['call_id']
            action = 'recall' if c['attempt'] < 3 else 'miss'
        if action == 'recall':
            await self.verify_patient(duty, info)
            await self.read(loket.recall_current, duty.assignment_id, *([manual, voice['call_id']] if voice and voice.get('call_id') is not None else []))
        elif action == 'miss' and await self.confirm('Konfirmasi Pasien Terlewat', patient_lines(c),
                                                     'Pastikan pasien belum hadir setelah tiga panggilan.'):
            await self.verify_patient(duty, info)
            return '', await self.read(loket.mark_missed, duty.assignment_id, *([manual, voice['call_id']] if voice and voice.get('call_id') is not None else []))
        return '', ''

    async def reactivate(self, duty):
        rows = await self.read(loket.list_suspended, duty.assignment_id)
        choices = [Choice(f"{r['daily_number']:03d}  |  {r['category']}", int(r['queue_id'])) for r in rows]
        action, _ = await self.view.menu(Page('Aktifkan Pasien Ditangguhkan',
            [line('Pilih pasien yang sudah datang kembali.' if rows else 'Tidak ada pasien ditangguhkan.')],
            choices + [Choice('Kembali', 'back')]))
        if action in (None, 'back'):
            return ''
        chosen = next(r for r in rows if int(r['queue_id']) == action)
        if await self.confirm('Konfirmasi Aktivasi', [line(f"Nomor {chosen['daily_number']:03d}", 'number')],
                              'Aktifkan kembali nomor ini?'):
            await self.read(loket.reactivate, duty.assignment_id, action)
            return 'Nomor kembali ke antrean. Kesempatan sebelumnya tetap tercatat.'
        return ''

    async def registration(self, duty, info):
        c = info['current']
        values, notice = ['', ''], ''
        try:
            selected, target_name = await self.read(loket.registration_destination, duty.assignment_id)
        except AccessDenied:
            raise
        except ERRORS as exc:
            return '', message(exc), True
        names = {selected: target_name}
        while True:
            result = await self.view.form('Pendaftaran Pasien', patient_lines(c) + stage_lines(2) + [line('Gunakan identitas fiktif enam digit, bukan NIK asli.', 'muted'),
                line('Poli tujuan: ' + target_name + ' (terkunci)', 'title')],
                [('ID pasien (6 digit)', values[0]), ('Nama lengkap pasien', values[1])], notice=notice)
            if result is None:
                return '', 'Pengisian ditutup. Pendaftaran masih aktif.', False
            values, _ = result
            if len(values[0]) != 6 or not values[0].isascii() or not values[0].isdigit() or not 2 <= len(values[1].strip()) <= 120:
                notice = 'Isi ID tepat 6 digit dan nama 2–120 karakter.'
                continue

            lines = patient_lines(c) + stage_lines(2) + [line('ID pasien : ' + values[0]), line('Nama      : ' + values[1]),
                      line('Poli      : ' + names[selected]), line('Kapasitas sudah direservasi saat penerbitan tiket.', 'muted')]
            if not await self.confirm('Konfirmasi Pendaftaran', lines, 'Simpan pendaftaran ini?'):
                continue
            try:
                await self.verify_patient(duty, info)
                number = await self.read(loket.complete_registration, duty.assignment_id, values[0], values[1], selected)
            except AccessDenied:
                raise
            except PatientChanged as exc:
                return '', message(exc), True
            except ERRORS as exc:
                # Jangan hilangkan draft saat validasi kapasitas/koneksi gagal.
                # Verifikasi pasien tetap wajib sebelum konfirmasi berikutnya.
                notice = message(exc)
                continue
            # Pendaftaran sukses: tampilkan hasil nyata, lanjut panggil hanya jika dipilih.
            def load():
                status = loket.queue_status(self.session, duty.assignment_id)
                choices = []
                if status['can_work'] and not status['current'] and status['waiting_reguler'] + status['waiting_prioritas']:
                    choices.append(Choice('Panggil pasien berikutnya', 'next'))
                choices += [Choice('Kembali ke halaman panggilan', 'return'), BACK]
                return Page('Pendaftaran Berhasil', card_lines('PASIEN TERDAFTAR', [line(f'{number:03d}', 'success'),
                    line(values[1].strip()), line('Poli tujuan: ' + names[selected]),
                    line('Silakan menunggu panggilan Poli.', 'muted')]) + monitor(status) + stage_lines(4), choices,
                    queue_context(status), status)
            action, _ = await self.live('Pendaftaran Berhasil', load, retained=[
                line(f'{number:03d} | TERDAFTAR', 'success'), line('Poli tujuan: ' + names[selected]),
                line('Pendaftaran berhasil disimpan.')])
            return ('back' if action in (None, 'back') else action), '', False

    async def cancel_registration(self, duty, info):
        result = await self.view.form('Batalkan Pendaftaran Aktif', patient_lines(info['current']), [('Alasan pembatalan', '')])
        if result is None or not result[0][0].strip():
            return ''
        if await self.confirm('Konfirmasi Pembatalan', patient_lines(info['current']), 'Tutup pelayanan dengan alasan yang telah diisi?'):
            await self.verify_patient(duty, info)
            await self.read(loket.cancel_registration, duty.assignment_id, result[0][0])
            return 'Pendaftaran dibatalkan. Nomor ditutup.'
        return ''

    async def calls(self, duty):
        notice, failed, next_requested = '', False, False
        while True:
            def load():
                return queue_page(loket.queue_status(self.session, duty.assignment_id), notice, failed)
            if next_requested:
                # Permintaan eksplisit dari halaman sukses: service memvalidasi lagi.
                next_requested = False
                try:
                    fresh = await self.read(loket.queue_status, duty.assignment_id)
                    if fresh['can_work'] and not fresh['current'] and fresh['waiting_reguler'] + fresh['waiting_prioritas']:
                        await self.read(loket.call_next, duty.assignment_id)
                except ERRORS as exc:
                    notice, failed = message(exc), True
            action, info = await self.live('01 / Panggilan & Pendaftaran', load)
            if action in (None, 'back'):
                return
            notice, failed = '', False
            try:
                if action == 'next':
                    await self.read(loket.call_next, duty.assignment_id)
                elif action == 'absent':
                    result, notice = await self.absent(duty, info)
                    if result == 'back':
                        return
                elif action == 'reactivate':
                    notice = await self.reactivate(duty)
                elif action == 'cancel':
                    notice = await self.cancel_registration(duty, info)
                elif action in ('start', 'register'):
                    await self.verify_patient(duty, info)
                    if action == 'start':
                        expected_id = info['current']['queue_id']
                        number = await self.read(loket.begin_registration, duty.assignment_id)
                        # Belum ada menu antara Hadir dan formulir.
                        info = await self.read(loket.queue_status, duty.assignment_id)
                        if not info['current'] or info['current']['daily_number'] != number or info['current']['queue_id'] != expected_id or info['current']['status'] != 'DILAYANI':
                            raise loket.LoketValidationError('Pendaftaran aktif berubah. Periksa nomor pasien.')
                    result, notice, failed = await self.registration(duty, info)
                    if result == 'back':
                        return
                    next_requested = result == 'next'
            except AccessDenied:
                raise
            except ERRORS as exc:
                notice, failed = message(exc), True

    async def check_out_selected(self, assignment_id):
        if not await self.confirm('Konfirmasi Check-out',
                                  card_lines('SELESAI BERTUGAS', [line('Check-out final untuk penugasan ini.'),
                                      line('Pekerjaan aktif harus diselesaikan dahulu.', 'warning')]),
                                  'Yakin selesai bertugas?'):
            return False
        await self.read(checkout.check_out, assignment_id)
        await self.view.menu(Page('Check-out Berhasil',
            card_lines('KEHADIRAN', [line('Check-out berhasil dicatat.', 'success')]), [BACK]))
        return True

    async def remind_old_open(self):
        # Satu kali saat login; tidak otomatis melakukan check-out saat refresh.
        rows = await self.read(checkout.pending)
        old = [r for r in rows if r['old_pending'] and checkout.checkout_block(
            r.get('checkout_ended'), r.get('checkout_pending')) is None]
        if not old:
            return
        choices = [Choice(f"{r['work_date']} · {r['location']} · {r['shift_name']}", r['assignment_id']) for r in old]
        action, _ = await self.view.menu(Page('Pengingat Check-out',
            card_lines('KEHADIRAN BELUM DITUTUP', [line('Ada shift sebelumnya yang belum check-out.', 'warning')]),
            choices + [Choice('Nanti / Kembali', 'back')]))
        if isinstance(action, int):
            await self.check_out_selected(action)

    async def duty_gate(self, duty, multiple):
        def load():
            latest = self.current_duty()
            choices = []
            if latest and latest.can_check_in:
                choices.append(Choice('Ya, Check-in / Mulai bertugas', 'checkin'))
            elif latest and latest.can_work:
                choices.append(Choice('Masuk Dashboard', 'recheck'))
            if latest and latest.can_checkout:
                choices.append(Choice('Selesai Bertugas / Check-out', 'checkout'))
            if multiple or latest is None:
                choices.append(Choice('Pilih penugasan lain', 'switch'))
            choices.append(LOGOUT)
            return Page('Konfirmasi Check-in' if latest and latest.can_check_in else 'Status Penugasan',
                        duty_lines(latest) if latest else [line('Penugasan tidak tersedia.')],
                        choices, (latest.assignment_id, duty_status(latest)) if latest else None, latest)
        action, latest = await self.live('Status Penugasan', load, exit_choice=LOGOUT)
        if action == 'checkout' and latest:
            await self.check_out_selected(latest.assignment_id)
            return 'recheck'
        if action == 'checkin' and latest and latest.can_check_in:
            await self.read(loket.check_in, latest.assignment_id)
            return 'recheck'
        return action

    async def dashboard(self, multiple):
        def load():
            d = self.current_duty()
            if not d or not d.can_work:
                return Page('Dashboard Loket', [line('Penugasan berubah. Periksa kembali status kerja.', 'warning')],
                            [Choice('Kembali ke penugasan', 'recheck'), LOGOUT], 'unavailable', d)
            return dashboard_page(loket.dashboard_status(self.session, d.assignment_id))
        action, duty = await self.live('Dashboard Loket', load, exit_choice=LOGOUT)
        if action == 'calls':
            await self.calls(duty)
        elif action == 'tickets':
            await self.tickets(duty)
        elif action == 'shift':
            def shift():
                d, totals = loket.duty_details(self.session, self.selected_id)
                choices = []
                if d.can_rest:choices.append(Choice('Istirahat 15 menit', 'rest'))
                if d.can_checkout:
                    choices.append(Choice('Selesai Bertugas / Check-out', 'checkout'))
                if multiple:
                    choices.append(Choice('Ganti lokasi penugasan', 'switch'))
                return Page('03 / Shift & Penugasan', shift_lines(self.session, d, totals),
                            choices + [BACK], d.assignment_id if d else None, d)
            result, _ = await self.live('03 / Shift & Penugasan', shift)
            if result == 'rest':
                if await self.confirm('Konfirmasi Istirahat', [], 'Mulai istirahat 15 menit?'):
                    await self.read(loket.rest,self.selected_id)
            if result == 'checkout':
                await self.check_out_selected(self.selected_id)
            if result == 'switch':
                self.selected_id = None
        return action

    async def run(self):
        try:
            await self.remind_old_open()
        except ERRORS as exc:
            await self.view.menu(Page('Pengingat Check-out', [line(message(exc), 'warning')], [BACK]))
        while True:
            try:
                duties = await self.read(loket.list_duties)
                duty = next((d for d in duties if d.assignment_id == self.selected_id), None)
                if duty is None:
                    self.selected_id = None
                    self.view.location, self.view.shift = 'LOKET', ''
                    if len(duties) == 1:
                        duty = duties[0]
                    else:
                        def load():
                            rows = loket.list_duties(self.session)
                            choices = [Choice(f'{d.counter_name} · {d.shift_name} ({time_label(d.start_time)}–{time_label(d.end_time)})', d.assignment_id) for d in rows]
                            return Page('Pilih Penugasan', [line('Pilih lokasi sesuai jadwal.' if rows else 'Belum ada penugasan hari ini. Hubungi Admin.', 'muted')],
                                        choices + [LOGOUT], tuple(d.assignment_id for d in rows), rows)
                        action, rows = await self.live('Pilih Penugasan', load, exit_choice=LOGOUT)
                        if action in (None, 'logout'):
                            return
                        duty = next(d for d in rows if d.assignment_id == action)
                self.selected_id = duty.assignment_id
                self.view.location, self.view.shift = duty.counter_name, duty.shift_name
                if not duty.can_work:
                    action = await self.duty_gate(duty, len(duties) > 1)
                    if action == 'switch':
                        self.selected_id = None
                    elif action in (None, 'logout'):
                        return
                    continue
                action = await self.dashboard(len(duties) > 1)
                if action in (None, 'logout'):
                    return
            except AccessDenied as exc:
                await self.view.menu(Page('Akses Ditolak', [line(message(exc), 'warning')], [LOGOUT]))
                return
            except ERRORS as exc:
                # Jangan retry mutasi otomatis. Hanya kembali ke navigasi atau logout.
                action, _ = await self.view.menu(Page('Informasi Loket', [line(message(exc), 'warning')],
                                                     [Choice('Kembali ke penugasan', 'return'), LOGOUT]))
                if action in (None, 'logout'):
                    return


def run_loket_dashboard(session: UserSession, *, show_opening=True) -> None:
    view = Workspace(session.full_name)
    view.run(LoketController(session, view).run, show_opening=show_opening)
