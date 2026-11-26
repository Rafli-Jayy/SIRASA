"""HSC uses Admin workspace. Password field is masked, never included in preview/audit."""
import asyncio
from datetime import date
from .admin_workspace import Page,Field
from ..services import hsc_service as hsc
from ..db import PsycopgError,DatabaseConnectionError,DatabaseDependencyError
from ..config import ConfigurationError
from ..utils.permissions import AccessDenied

BACK=('back','Kembali')
CHOICES=[('FORCE_SHIFT','Force Scheduling · edit jam harian'),('FORCE_HOLIDAY','Force Holiday · tetapkan libur'),
 ('FORCE_CANCEL','Force Holiday · batalkan / replan'),('SOFT_RESET','Soft Reset'),('FULL_RESET','Full Operational Reset'),('history','Riwayat HSC'),BACK]


async def show(controller):
    view=controller.view;session=controller.session
    while True:
        action=await view.menu(Page('HSC · KENDALI KHUSUS',cards=[('PENGAMAN',['Hanya cutoff sebelum pembukaan yang dapat dilewati.','Reset ditolak jika masih ada kewajiban pasien.','Semua tindakan wajib password, alasan dan audit.'])],choices=CHOICES))
        if action in (None,'back'):return
        try:
            if action=='history':
                rows=await asyncio.to_thread(hsc.history,session)
                await view.menu(Page('RIWAYAT HSC',cards=[(f'{x[1]} · {x[2]}',[f'Admin #{x[3]} · target #{x[4]}',x[5],str(x[6])]) for x in rows] or [('RIWAYAT',['Belum ada tindakan.'])],choices=[BACK]));continue
            fields=[Field('day','Tanggal (YYYY-MM-DD)'),Field('reason','Alasan tindakan')]
            if action=='FORCE_SHIFT':fields += [Field('start','Jam mulai HH:MM'),Field('end','Jam akhir HH:MM / 24:00')]
            v=await view.form('RANCANGAN HSC',fields)
            if v is None:continue
            day=date.fromisoformat(v['day']);target=0
            if action in ('FORCE_SHIFT','FORCE_CANCEL'):
                rows=await asyncio.to_thread(hsc.targets,session,day,action)
                if not rows:raise ValueError('Target tidak tersedia.')
                target=await view.menu(Page('PILIH TARGET HSC',choices=rows+[BACK]))
                if target in (None,'back'):continue
            plan=await asyncio.to_thread(hsc.preview,session,action,day,target,v['reason'],v.get('start',''),v.get('end',''))
            selected=await view.menu(Page('KONFIRMASI HSC',cards=[('DAMPAK',plan.lines())],choices=[('confirm','Lanjut reautentikasi'),BACK]))
            if selected!='confirm':continue
            credentials=await view.form('REAUTENTIKASI ADMIN',[Field('password','Password Admin',secret=True)])
            if credentials is None:continue
            try:ident=await asyncio.to_thread(hsc.execute,session,plan,credentials['password'],confirmed=True)
            finally:credentials.clear()
            await view.menu(Page('HSC BERHASIL',notice=f'Audit transaksi {ident} tersimpan.',success=True,choices=[BACK]))
        except (ValueError,AccessDenied,ConfigurationError,DatabaseConnectionError,DatabaseDependencyError,PsycopgError) as exc:
            msg='Database menolak HSC. Periksa jadwal, kewajiban dan koneksi.' if isinstance(exc,PsycopgError) else str(exc)
            await view.menu(Page('HSC DITOLAK',notice=msg,error=True,choices=[BACK]))
