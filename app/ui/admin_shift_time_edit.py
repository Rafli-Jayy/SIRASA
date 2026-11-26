"""Dedicated form; return to existing shift menu after one confirmation."""
from datetime import datetime
from .admin_workspace import Field
from .admin_schedule_layout import schedule_page as Page
from ..services import shift_time_edit_service as service

BACK=('back','Kembali')


async def edit(controller, shift, breadcrumb):
    result=await controller.view.form('UBAH JAM SHIFT',[
        Field('start','Jam mulai (HH:MM)',f'{shift.start:%H:%M}'),
        Field('end','Jam selesai (HH:MM)',f'{shift.end:%H:%M}')])
    if result is None:return
    try:
        times=[]
        for key in ('start','end'):
            value=result[key].strip()
            parsed=datetime.strptime(value,'%H:%M').time()
            if parsed.strftime('%H:%M')!=value:raise ValueError('Gunakan format HH:MM.')
            times.append(parsed)
        plan=await controller.parent.call(service.preview,shift.day,shift.daily_id,*times)
        i=plan.impact
        # Protect against a stale form opened before another admin's edit.
        if (i.old.start_time,i.old.end_time)!=(shift.start,shift.end):
            raise ValueError('Jam lama berubah. Buka ulang shift.')
    except ValueError as exc:
        await controller.view.menu(Page('JAM BELUM DIUBAH',notice=str(exc),choices=[BACK],breadcrumb=breadcrumb));return
    lines=[f'{shift.day:%d/%m/%Y} · {shift.label}',
        f'Lama: {i.old.start_time:%H:%M}–{i.old.end_time:%H:%M}',
        f'Baru: {i.new.start_time:%H:%M}–{i.new.end_time:%H:%M}',
        f'{len(i.assignment_ids)} penugasan tetap menggunakan identitas yang sama.',
        'Master, rutin, fasilitas dan tanggal lain tidak berubah.']
    choices=[('confirm','Simpan perubahan'),BACK] if plan.valid else [BACK]
    action=await controller.view.menu(Page('PERIKSA PERUBAHAN JAM',cards=[('RINGKASAN',lines)],
        notice='; '.join(plan.blockers) if not plan.valid else '',choices=choices,breadcrumb=breadcrumb))
    if action!='confirm' or not plan.valid:return
    try:
        await controller.parent.call(service.save,plan,confirmed=True)
    except ValueError as exc:
        await controller.view.menu(Page('JAM BELUM DIUBAH',notice=str(exc),choices=[BACK],breadcrumb=breadcrumb))
