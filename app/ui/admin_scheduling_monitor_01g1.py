"""01G1: read-only pages inside the Admin scheduling workspace."""
from ..services.scheduling_rules import format_shift_clock
from datetime import date
from .admin_workspace import Page, Field
from ..services import scheduling_monitor_service as service

BACK = ('back', 'Kembali')
BREAD = 'Admin / Jadwal & Penugasan / Monitoring Jadwal'


def _slot_lines(report, day):
    rows = []
    for p in report.slots_on(day):
        s = p.slot
        hours = f'{s.window.start_time:%H:%M}–{format_shift_clock(s.window.end_time, end=True)}' if s.window else 'Jam tidak valid'
        state = 'BELUM TERISI (ADA USULAN)' if p.state == 'USULAN' else p.state
        rows.append(f'{hours} · {s.shift_name} · {s.duty_type} · {s.location_name}')
        rows.append(f'  {len(p.existing_ids)}/{s.needed} terjadwal · {state} · {s.source}')
        rows.extend(f'  {reason}' for reason in p.reasons)
    for e in report.outside:
        if e.window.work_date == day:
            rows.append(f'#{e.assignment_id} · {e.duty_type} · Shift #{e.shift_id} · Lokasi #{e.location_id} · Di luar kebutuhan')
    return rows or ['Tidak ada kebutuhan atau penugasan aktif pada tanggal ini.',
                    'Bukan bukti hari libur global.']


def _period_lines(report):
    needed, assigned, closed, outside = report.counts
    return [f'{report.plan.begin} s.d. {report.plan.end}',
            f'{assigned}/{needed} penugasan pada slot berkebutuhan positif',
            f'{closed} slot tutup · {outside} penugasan di luar kebutuhan',
            report.coverage]


class DailyScheduleController:
    def __init__(self, scheduling):
        self.scheduling = scheduling
        self.view = scheduling.view

    async def choose(self):
        while True:
            action = await self.view.menu(Page('MONITORING JADWAL',
                cards=[('01G1 · RENCANA OPERASIONAL', ['Hanya baca; bukan kesiapan pelayanan atau periode terbit resmi.'])],
                choices=[('day','01  Jadwal harian'),('period','02  Cakupan periode & pengingat H-3'),BACK],breadcrumb=BREAD))
            if action in (None,'back'): return
            if action == 'day': await self.daily()
            elif action == 'period': await self.periods()

    async def daily(self):
        v = await self.view.form('PILIH TANGGAL JADWAL', [Field('day','Tanggal YYYY-MM-DD (kosong = hari ini)','')])
        if v is None: return
        day = date.fromisoformat(v['day'].strip()) if v['day'].strip() else None
        report = await self.scheduling.call(service.read_week, day)
        day = day or report.observed_at.date()
        await self.scheduling.list_pages(f'JADWAL HARIAN · {day}', _slot_lines(report, day))

    async def periods(self):
        while True:
            p = await self.scheduling.call(service.read_periods)
            reminder = ('H-3: tinjau cakupan minggu berikutnya sebelum periode berjalan berakhir.'
                        if p.reminder_due else 'Tidak ada pengingat H-3 berdasarkan cakupan saat ini.')
            action = await self.view.menu(Page('CAKUPAN PERIODE', cards=[
                ('MINGGU BERJALAN', _period_lines(p.current)),
                ('MINGGU BERIKUTNYA', _period_lines(p.following)),
                ('PENGINGAT', [reminder, 'Cakupan terhitung, bukan status periode terbit.'])],
                choices=[('refresh','01  Periksa ulang'),BACK],breadcrumb=BREAD))
            if action != 'refresh': return
