"""Navigasi Admin SIRASA. UI-JADWAL-007: kartu seluruh penugasan harian.

Berasal dari controller main 80dfc98 + alur UI-JADWAL-006 + AUTO-SCHEDULE-002.
Hanya UI; tidak membuat SQL atau mengubah transaksi bisnis.
"""
from __future__ import annotations

import asyncio
from datetime import date
from dataclasses import replace
from ..services import admin_service as admin
from ..config import ConfigurationError
from ..db import DatabaseConnectionError, DatabaseDependencyError, PsycopgError
from ..utils.permissions import AccessDenied
from ..utils.security import CryptoDependencyError, PasswordPolicyError
from ..utils.formatters import ROLES, DUTIES, WEEKDAYS, format_value, date_label
from .tabel import DETAIL_COLUMNS
from .admin_workspace import Page, Field, clip
from prompt_toolkit.utils import get_cwidth
from .menu_admin import LABELS, _record_label, _db_error_message
from . import admin_monitor, admin_dashboards
from .admin_schedule import ScheduleController
from .admin_auto_schedule import AutoScheduleController
from ..services.staff_availability_rules_02a import AvailabilityRuleError

ERRORS=(admin.AdminValidationError, AvailabilityRuleError, PasswordPolicyError, CryptoDependencyError,
        ConfigurationError, DatabaseDependencyError, DatabaseConnectionError, PsycopgError)
GROUPS={'facilities':('Manajemen Fasilitas',('counters','clinics','rooms')),
        'schedules':('Jadwal & Penugasan',('shifts','weekly','daily'))}
MAIN_CHOICES=[('users','01  Manajemen Petugas'),('facilities','02  Manajemen Fasilitas'),
              ('schedules','03  Jadwal & Penugasan'),('logout','Logout')]
BACK=('back','Kembali')


def error_message(exc):
    return _db_error_message(exc) if isinstance(exc,PsycopgError) else str(exc)


def dashboard_page(report):
    """Kompatibilitas ringkasan 019; dashboard runtime memakai admin_monitor."""
    roles=report['assignment_by_role']
    counts={r:int(roles.get(r,0)) for r in ('LOKET','POLI','DOKTER')}
    attention=[]
    for key,name in [('active_counters','Loket'),('active_clinics','Poli'),('active_shifts','shift')]:
        if not report[key]: attention.append('Belum ada '+name+' aktif.')
    for role,n in counts.items():
        if not n: attention.append('Belum ada catatan penugasan '+role+' hari ini.')
    return Page('PUSAT KENDALI ADMIN', cards=[
        ('PENUGASAN HARI INI · '+date_label(report['today_date']),
         [f"LOKET  {counts['LOKET']}   │   POLI  {counts['POLI']}   │   DOKTER  {counts['DOKTER']}",
          'Jumlah catatan penugasan, bukan kehadiran.']),
        ('FASILITAS & AKUN AKTIF', [f"{report['active_counters']} Loket   ·   {report['active_clinics']} Poli   ·   {report['active_rooms']} Ruang",
                                   f"{report['active_shifts']} Shift   ·   {report['active_staff']}/{report['total_staff']} akun aktif"]),
        ('PERLU PERHATIAN',attention[:3]+([f'+ {len(attention)-3} catatan lain'] if len(attention)>3 else []) if attention else
         ['Catatan tugas semua role tersedia.','Kehadiran dan kesiapan belum diverifikasi.'])],
        choices=MAIN_CHOICES,metrics=counts)


class AdminController:
    def __init__(self,session,view,service=admin):
        self.session,self.view,self.service=session,view,service

    async def call(self,method,*args):
        return await asyncio.to_thread(getattr(self.service,method),self.session,*args)

    def dashboard(self):
        try: return admin_monitor.dashboard_page(self.service.monitoring_snapshot(self.session,"dashboard"))
        except ERRORS as exc:
            return Page('PUSAT KENDALI ADMIN', choices=admin_monitor.MAIN_CHOICES,notice=error_message(exc),error=True)
        except AccessDenied as exc:
            return Page('AKSES DITOLAK', choices=[('logout','Logout')],notice=str(exc),error=True)

    async def message(self,title,notice,*,success=False,error=False):
        await self.view.menu(Page(title,choices=[BACK],notice=notice,success=success,error=error))

    async def run(self):
        try:
            if self.session.role!='ADMIN': raise AccessDenied('Akses khusus Admin.')
            # Login ADMIN hanya membuka dashboard. Penjadwalan membutuhkan
            # tindakan eksplisit melalui menu, preview, dan konfirmasi.
            while True:
                action=await self.view.menu(await asyncio.to_thread(self.dashboard),load=self.dashboard)
                if action in (None,'logout'): return
                try:
                    if action=='monitor': await admin_monitor.MonitoringController(self).choose()
                    elif action=='attendance': await admin_monitor.MonitoringController(self).live('attendance')
                    elif action=='history': await admin_monitor.MonitoringController(self).histories()
                    elif action=='voice':
                        from .admin_voice import VoiceController
                        await VoiceController(self).choose()
                    elif action=='rollover':
                        from .admin_rollover import RolloverController
                        await RolloverController(self).choose()
                    elif action=='users': await self.manage('users')
                    elif action in GROUPS: await self.group(action)
                except ERRORS as exc: await self.message('OPERASI TIDAK BERHASIL',error_message(exc),error=True)
        except AccessDenied as exc:
            await self.message('AKSES DITOLAK',str(exc),error=True)

    def context_page(self,kind,title,choices):
        try:
            data=self.service.contextual_dashboard(self.session,kind)
            return admin_dashboards.build(kind,data,title,choices)
        except ERRORS as exc:
            return Page(title,choices=choices,notice='Dashboard tidak tersedia: '+error_message(exc),error=True)

    async def group(self, key):
        # UI-JADWAL-005: hanya memperbarui tampilan dan navigasi jadwal.
        # Manajemen fasilitas tetap memakai alur lama.
        if key != 'schedules':
            title, kinds = GROUPS[key]
            while True:
                choices = [(kind, 'Kelola ' + LABELS[kind]) for kind in kinds]
                selected = await self.view.menu(await asyncio.to_thread(
                    self.context_page, key, title.upper(), choices + [BACK]))
                if selected in (None, 'back'):
                    return
                await self.manage(selected)

        from datetime import timedelta
        from .admin_schedule import today_wib

        HARI = ('Sen', 'Sel', 'Rab', 'Kam', 'Jum', 'Sab', 'Min')
        KOLOM = [
            ('role', 'Role', 9, 7, True),
            ('staff', 'Petugas', 23, 12, False),
            ('shift', 'Shift', 20, 10, True),
            ('location', 'Lokasi', 22, 10, True),
            ('status', 'Status', 14, 10, False),
        ]

        def tanggal(record):
            value = record['work_date']
            return value if isinstance(value, date) else date.fromisoformat(str(value))

        def tugas_pada(records, hari, *, semua_status=False):
            # Urutan asli repository sudah berdasarkan jam mulai shift.
            return [r for r in records if tanggal(r) == hari
                    and (semua_status or r['status'] == 'TERJADWAL')]

        def nama_hari(hari):
            return f'{HARI[hari.weekday()]} {hari:%d/%m/%Y}'

        async def rincian_hari(hari):
            # Menampilkan semua status agar pembatalan/penggantian tetap terlihat.
            records = await self.call('list_data', 'daily')
            semua = tugas_pada(records, hari, semua_status=True)
            rows = [
                (r['duty_type'], r['staff_name'], r['shift'],
                 r['location_name'] or '—', r['status'])
                for r in semua
            ]
            await ScheduleController(self).paginated(
                'RINCIAN JADWAL · ' + nama_hari(hari), rows, KOLOM,
                notes=[
                    f'{len(tugas_pada(records, hari))} penugasan aktif; '
                    f'{len(semua)} catatan keseluruhan.',
                    'TERJADWAL berarti masuk jadwal, belum tentu sudah Check-in.',
                    'Data dibaca dari penugasan harian yang tersimpan.',
                ],
            )

        async def lihat_jadwal():
            awal = today_wib()
            while True:
                records = await self.call('list_data', 'daily')
                choices = []
                for offset in range(7):
                    hari = awal + timedelta(days=offset)
                    aktif = tugas_pada(records, hari)
                    pilihan = f'{nama_hari(hari)}  ·  {len(aktif)} penugasan aktif'
                    choices.append((('day', hari), pilihan))
                choices.extend([
                    ('prev', '7 hari sebelumnya'),
                    ('next', '7 hari berikutnya'),
                    ('date', 'Cari tanggal tertentu'),
                    ('today', 'Kembali ke hari ini'),
                    BACK,
                ])
                selected = await self.view.menu(Page(
                    'LIHAT JADWAL PER HARI',
                    cards=[('PILIH TANGGAL', [
                        f'Periode: {awal:%d/%m/%Y} – {(awal + timedelta(days=6)):%d/%m/%Y}',
                        'Pilih tanggal untuk melihat semua nama, shift, lokasi, dan status.',
                    ])],
                    choices=choices,
                    breadcrumb='Admin / Jadwal & Penugasan',
                    compact=True,
                ))
                if selected in (None, 'back'):
                    return
                if selected == 'prev':
                    awal -= timedelta(days=7)
                elif selected == 'next':
                    awal += timedelta(days=7)
                elif selected == 'today':
                    awal = today_wib()
                elif selected == 'date':
                    answer = await self.view.form('CARI TANGGAL JADWAL', [
                        Field('day', 'Tanggal (YYYY-MM-DD)', awal.isoformat())
                    ])
                    if answer is not None:
                        try:
                            awal = date.fromisoformat(str(answer['day']).strip())
                        except ValueError:
                            await self.message('TANGGAL TIDAK VALID',
                                               'Gunakan format YYYY-MM-DD.', error=True)
                elif isinstance(selected, tuple) and selected[0] == 'day':
                    await rincian_hari(selected[1])

        async def pengaturan_jadwal():
            while True:
                selected = await self.view.menu(Page(
                    'PENGATURAN JADWAL',
                    cards=[('PENGATURAN LANJUTAN', [
                        'Pengaturan manual dan generator lama tetap tersedia.',
                    ])],
                    choices=[
                        ('shifts', 'Kelola Shift Pelayanan'),
                        ('weekly', 'Kelola Jadwal Mingguan'),
                        ('daily', 'Kelola Penugasan Harian (manual)'),
                        ('generate', 'Generate dari Jadwal Mingguan (lama)'),
                        ('sessions', 'Sesi Pelayanan Poli'),
                        BACK,
                    ],
                    breadcrumb='Admin / Jadwal & Penugasan', compact=True,
                ))
                if selected in (None, 'back'):
                    return
                if selected in ('shifts', 'weekly', 'daily'):
                    await self.manage(selected)
                elif selected == 'generate':
                    await ScheduleController(self).generate()
                elif selected == 'sessions':
                    await ScheduleController(self).sessions()

        # DASHBOARD: seluruh petugas terjadwal hari ini, tanpa batas jumlah.
        while True:
            today = today_wib()
            records = await self.call('list_data', 'daily')
            shifts = await self.call('list_data', 'shifts')

            # Jam berasal dari master shift, bukan ditebak dari nama shift.
            jam_shift = {
                r['name']: (
                    f'{str(r["start_time"])[:5]}–{str(r["end_time"])[:5]}'
                )
                for r in shifts
            }
            aktif = tugas_pada(records, today)
            per_role = {
                role: [r for r in aktif if r['duty_type'] == role]
                for role in ('LOKET', 'POLI', 'DOKTER')
            }
            peran_dikenal = tuple(per_role)
            peran_lain = [r for r in aktif if r['duty_type'] not in peran_dikenal]

            # Ringkasan satu kartu; seluruh staf muncul pada kartu masing-masing.
            cards = [(
                'HARI INI · ' + nama_hari(today),
                [
                    f'{len(aktif)} penugasan aktif · '
                    f'{len({r["username"] for r in aktif})} petugas berbeda',
                    '   '.join(
                        f'{role}: {len(per_role[role])}'
                        for role in per_role
                    ),
                    'PgUp / PgDn: telusuri SEMUA kartu petugas.',
                ],
            )]
            card_kinds = {0: 'center'}
            card_bands = [(0,)]

            def tambah_kartu_role(role, daftar):
                if not daftar:
                    return

                # Judul kategori menempati satu baris penuh.
                header = len(cards)
                cards.append((
                    f'{role} · {len(daftar)} PENUGASAN',
                    ['Semua penugasan aktif kategori ini.'],
                ))
                card_bands.append((header,))

                indeks_kartu = []
                for nomor, record in enumerate(daftar, 1):
                    indeks = len(cards)
                    nama = str(record['staff_name'])
                    shift = str(record['shift'])
                    lokasi = str(record['location_name'] or 'Belum tersedia')
                    akun = str(record['username'])
                    cards.append((
                        f'{nomor:02d} · {nama}',
                        [
                            f'Shift: {shift}',
                            f'Jam: {jam_shift.get(shift, "Tidak tersedia")}',
                            f'Lokasi: {lokasi}',
                            f'Akun: {akun}',
                            f'Status: {record["status"]}',
                        ],
                    ))
                    card_kinds[indeks] = 'info'
                    indeks_kartu.append(indeks)

                # Dua kartu sejajar pada terminal lebar;
                # workspace otomatis menyusun satu kolom bila sempit.
                for posisi in range(0, len(indeks_kartu), 2):
                    card_bands.append(tuple(indeks_kartu[posisi:posisi + 2]))

            for role, daftar in per_role.items():
                tambah_kartu_role(role, daftar)
            if peran_lain:
                # Aman bila kelak ada tipe tugas lain di daftar.
                tambah_kartu_role('LAINNYA', peran_lain)

            if not aktif:
                indeks = len(cards)
                cards.append((
                    'BELUM ADA PENUGASAN HARI INI',
                    [
                        'Tidak ada penugasan dengan status TERJADWAL.',
                        'Periksa tanggal dan hasil penyimpanan jadwal otomatis.',
                    ],
                ))
                card_bands.append((indeks,))

            selected = await self.view.menu(Page(
                'JADWAL & PENUGASAN',
                cards=cards,
                card_kinds=card_kinds,
                card_bands=card_bands,
                choices=[
                    ('recurring', 'Jadwal Mingguan Berulang'),
                    ('auto', 'Buat Jadwal Otomatis'),
                    ('list', 'Lihat Jadwal Petugas per Hari'),
                    ('manage', 'Kelola & Perbaiki Jadwal'),
                    ('availability', 'Ketersediaan Petugas'),
                    ('settings', 'Pengaturan Jadwal'),
                    BACK,
                ],
                notice=(
                    'TERJADWAL = penugasan tersimpan, bukan bukti '
                    'Check-in atau kesiapan melayani.'
                ),
                breadcrumb='Admin / Jadwal & Penugasan',
                compact=True,
                pinned=True,
            ))

            if selected in (None, 'back'):
                return
            if selected == 'recurring':
                from .admin_weekly_recurring_03 import WeeklyRecurringController
                await WeeklyRecurringController(self).run()
            elif selected == 'auto':
                await AutoScheduleController(self).run()
            elif selected == 'list':
                await lihat_jadwal()
            elif selected == 'manage':
                from .admin_schedule_manage import ScheduleManageController
                await ScheduleManageController(self).run()
            elif selected == 'availability':
                from .admin_staff_availability_02c import StaffAvailabilityController
                await StaffAvailabilityController(self).run()
            elif selected == 'settings':
                await pengaturan_jadwal()

    async def manage(self,kind):
        while True:
            choices=[('list','Lihat daftar '+LABELS[kind]),('create','Tambah '+LABELS[kind])]
            if kind=='users': choices.append(('status','Aktifkan / Nonaktifkan akun'))
            action=await self.view.menu(await asyncio.to_thread(self.context_page,kind,LABELS[kind].upper(),choices+[BACK]))
            if action in (None,'back'): return
            try:
                if action=='list': await self.records(kind)
                elif action=='create': await self.create(kind)
                elif action=='status': await self.status()
            except ERRORS as exc: await self.message('OPERASI TIDAK BERHASIL',error_message(exc),error=True)

    def record_columns(self,kind):
        # Kolom tetap sejajar, ringkas di layar sempit; rincian selalu tersedia.
        return {'users': [('full_name','Nama petugas',24),('username','Username',16),('role','Role',17),('is_active','Status',9)],
                'clinics': [('code','Kode',12),('name','Poli',30),('estimated_exam_minutes','Estimasi',12),('is_active','Status',9)],
                'rooms': [('name','Ruang',24),('clinic','Poli',24),('is_active','Status',9)],
                'counters': [('code','Kode',12),('name','Loket',30),('is_active','Status',9)],
                'shifts': [('name','Shift',24),('start_time','Mulai',8),('end_time','Selesai',8),('is_active','Status',9)],
                'weekly': [('staff_name','Petugas',24),('weekday','Hari',9),('shift','Shift',15),('location_name','Lokasi',17)],
                'daily': [('staff_name','Petugas',23),('work_date','Tanggal',13),('shift','Shift',14),('status','Status',14)]}[kind]

    def table_spec(self,kind):
        # Kolom opsional hanya disembunyikan bila ruang tidak cukup.
        optional={'users':{'username'},'clinics':{'code','estimated_exam_minutes'},
                  'rooms':set(),'counters':{'code'},'shifts':set(),
                  'weekly':{'shift'},'daily':{'shift'}}
        minimum={'full_name':13,'staff_name':13,'username':10,'role':6,'is_active':8,
                 'name':12,'clinic':10,'code':5,'estimated_exam_minutes':7,
                 'start_time':5,'end_time':7,'weekday':6,'shift':8,'location_name':10,
                 'work_date':10,'status':12}
        return [(k,label,w,max(len(label),minimum.get(k,8)),k in optional[kind])
                for k,label,w in self.record_columns(kind)]

    def row_label(self,kind,record=None,index=None):
        pieces=[' No.' if record is None else f'{index:3}.']
        for key,label,width in self.record_columns(kind):
            text=clip(label if record is None else format_value(kind,key,record),width)
            pieces.append(text+' '*(width-get_cwidth(text)))
        return '  '.join(pieces)

    async def records(self,kind):
        rows=await self.call('list_data',kind)
        page=0; query=''; role='Semua'; day='Semua'; size=6
        while True:
            filtered=[r for r in rows if (role=='Semua' or r.get('role')==role) and
                      (day=='Semua' or str(r.get('weekday'))==day) and
                      query.casefold() in ' '.join(format_value(kind,c.field,r) for c in DETAIL_COLUMNS[kind]).casefold()]
            def make_page(start,stop,cap):
                chunk=filtered[start:stop];pages=max(1,(len(filtered)+cap-1)//cap)
                choices=[(i,self.row_label(kind,r,start+i+1)) for i,r in enumerate(chunk)]
                if start:choices.append(('prev','Halaman sebelumnya'))
                if stop<len(filtered):choices.append(('next','Halaman berikutnya'))
                choices += [('filter','Cari / filter data'),('refresh','Muat ulang daftar'),BACK]
                return Page('DAFTAR '+LABELS[kind].upper(),
                    cards=[('DAFTAR DATA',[f'{len(filtered)} data · Halaman {start//cap+1}/{pages}',
                           'Pilih baris untuk melihat rincian.' if chunk else 'Belum ada data yang cocok.'])],choices=choices,
                    columns_header=self.row_label(kind) if chunk else '',empty=not chunk,
                    table_columns=self.table_spec(kind),table_rows={i:(start+i+1,{k:format_value(kind,k,r) for k,_,_ in self.record_columns(kind)}) for i,r in enumerate(chunk)},
                    breadcrumb='Admin / '+LABELS[kind],compact=kind in ('weekly','daily','shifts'))
            old_size=size
            if kind in ('weekly','daily','shifts') and hasattr(self.view,'table_capacity'):
                size=self.view.table_capacity(make_page,len(filtered))
            if size!=old_size:page=page*old_size//size
            pages=max(1,(len(filtered)+size-1)//size);page=min(page,pages-1)
            chunk=filtered[page*size:(page+1)*size]
            show=getattr(self.view,'table_menu',self.view.menu) if kind in ('weekly','daily','shifts') else self.view.menu
            selected=await show(make_page(page*size,page*size+len(chunk),size))
            if selected in (None,'back'): return
            if selected=='prev': page-=1
            elif selected=='next': page+=1
            elif selected=='refresh': rows=await self.call('list_data',kind)
            elif selected=='filter':
                fields=[Field('query','Cari nama / informasi',query)]
                if kind=='users': fields.append(Field('role','Role',role,[(x,x) for x in ('Semua',*ROLES)]))
                if kind=='weekly': fields.append(Field('day','Hari',day,[('Semua','Semua')]+[(str(i),d) for i,d in enumerate(WEEKDAYS,1)]))
                result=await self.view.form('FILTER '+LABELS[kind].upper(),fields)
                if result is not None: query=result['query'].strip();role=result.get('role','Semua');day=result.get('day','Semua');page=0
            else:
                row=chunk[selected]
                details=[f'{c.label}: {format_value(kind,c.field,row)}' for c in DETAIL_COLUMNS[kind]]
                await self.view.menu(Page('RINCIAN '+LABELS[kind].upper(),cards=[('INFORMASI',details)],choices=[BACK],breadcrumb='Admin / '+LABELS[kind]))

    async def options(self,kind,role=None,include_inactive=False):
        rows=await self.call('list_data',kind)
        choices=[(r['id'],_record_label(kind,r)) for r in rows if (include_inactive or r.get('is_active',True)) and (role is None or r.get('role')==role)]
        if not choices: raise admin.AdminValidationError('Belum ada '+LABELS[kind].lower()+' yang dapat dipilih.')
        return [(None,'Pilih ...'),*choices]

    async def save(self,title,fields,submit,*,note=''):
        notice=''
        while True:
            values=await self.view.form(title,fields,notice=notice)
            if values is None: return
            try:
                if any(values[f.key] is None for f in fields if f.options is not None):
                    raise admin.AdminValidationError('Lengkapi seluruh pilihan yang diperlukan.')
                await submit(values)
            except ERRORS as exc:
                notice=error_message(exc)
                fields=[replace(f,default='' if f.secret else values[f.key]) for f in fields]
                continue
            finally:
                for f in fields:
                    if f.secret: values[f.key]=''
            await self.message(title,'Data berhasil disimpan.'+(' '+note if note else ''),success=True)
            return

    async def create(self,kind):
        f=Field; title='TAMBAH '+LABELS[kind].upper(); note=''
        if kind=='users':
            fields=[f('name','Nama lengkap'),f('username','Username'),f('role','Jenis petugas',None,[(None,'Pilih role ...'),*ROLES.items()]),f('password','Password awal (minimal 12 karakter)',secret=True),f('confirm','Ulangi password',secret=True)]
            async def submit(v):
                if v['password']!=v['confirm']: raise admin.AdminValidationError('Konfirmasi password tidak cocok.')
                await self.call('create_staff',v['username'],v['name'],v['password'],v['role'])
        elif kind=='clinics':
            fields=[f('code','Kode Poli'),f('name','Nama Poli'),f('exam','Estimasi pemeriksaan (menit)','15'),f('buffer','Cadangan waktu (menit)','15')]
            async def submit(v): await self.call('create_clinic',v['code'],v['name'],v['exam'],v['buffer'])
        elif kind=='rooms':
            fields=[f('clinic','Poli terkait',None,await self.options('clinics')),f('code','Kode ruang'),f('name','Nama ruang')]
            async def submit(v): await self.call('create_room',v['clinic'],v['code'],v['name'])
        elif kind=='counters':
            fields=[f('code','Kode Loket'),f('name','Nama Loket')]
            async def submit(v): await self.call('create_counter',v['code'],v['name'])
        elif kind=='shifts':
            fields=[f('name','Nama shift'),f('start','Jam mulai (HH:MM)','08:00'),f('end','Jam selesai (HH:MM)','12:00')]
            async def submit(v): await self.call('create_shift',v['name'],v['start'],v['end'])
        else:
            duty=await self.view.menu(Page('PILIH JENIS TUGAS',choices=[(x,DUTIES[x]) for x in ('LOKET','POLI','DOKTER')]+[BACK]))
            if duty in (None,'back'): return
            title+=' · '+duty
            loc={'LOKET':'counters','POLI':'clinics','DOKTER':'rooms'}[duty]
            fields=[f('staff','Petugas',None,await self.options('users',role=duty)),f('shift','Shift',None,await self.options('shifts')),f('location','Lokasi tugas',None,await self.options(loc))]
            if kind=='weekly':
                fields.extend([f('day','Hari berulang',None,[(None,'Pilih hari ...')]+list(enumerate(WEEKDAYS,1))),f('start','Berlaku mulai (YYYY-MM-DD)',date.today().isoformat()),f('end','Berlaku sampai (opsional)')])
                async def submit(v): await self.call('create_weekly_schedule',v['staff'],v['day'],v['shift'],duty,v['location'],v['start'],v['end'].strip() or None)
                note='Gunakan Generate Penugasan untuk menerapkannya sekarang, atau saat Admin login berikutnya.'
            else:
                fields.append(f('date','Tanggal tugas (YYYY-MM-DD)',date.today().isoformat()))
                async def submit(v): await self.call('create_daily_assignment',v['staff'],v['date'],v['shift'],duty,v['location'])
        await self.save(title,fields,submit,note=note)

    async def status(self):
        fields=[Field('staff','Pilih akun',None,await self.options('users',include_inactive=True)),Field('active','Status baru',None,[(None,'Pilih status ...'),(True,'Aktif'),(False,'Nonaktif')])]
        result=await self.view.form('UBAH STATUS AKUN',fields)
        if result is None:return
        if result['staff'] is None or result['active'] is None:
            await self.message('UBAH STATUS AKUN','Pilih akun dan status terlebih dahulu.',error=True);return
        label=next(label for key,label in fields[0].options if key==result['staff'])
        action=await self.view.menu(Page('KONFIRMASI STATUS',cards=[('UBAH STATUS AKUN',[label,'Status baru: '+('Aktif' if result['active'] else 'Nonaktif')])],choices=[BACK,('confirm','Ya, ubah status akun')]))
        if action=='confirm':
            await self.call('set_staff_active',result['staff'],result['active'])
            await self.message('STATUS AKUN','Status akun diperbarui.',success=True)
