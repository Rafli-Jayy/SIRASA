"""Read-only Admin operational status, reused Admin workspace."""
import asyncio
from .admin_workspace import Page
from ..services.operational_service import monitoring
from ..db import PsycopgError,DatabaseConnectionError,DatabaseDependencyError
from ..config import ConfigurationError


def status(row):
    if row['checked_out_at'] is not None:return 'CHECK-OUT'
    if not row['ended']:return str(row['availability'])
    if row['pending']:return f"SOFT CLOSING · {row['pending']} kewajiban"
    if row['worker_fresh'] and row['seconds_left'] is not None:return f"AUTO CHECK-OUT · {row['seconds_left']} detik"
    return 'Menunggu executor / validasi'


async def show(controller):
    def load():
        try:
            rows=monitoring(controller.session)
            cards=[(f"{r['role']} · {r['full_name']}",[f"{r['work_date']} · {r['shift_name']}",status(r)]) for r in rows]
            return Page('MONITORING OPERASIONAL',cards=cards or [('STATUS',['Belum ada kehadiran.'])],choices=[('back','Kembali')])
        except (PsycopgError,DatabaseConnectionError,DatabaseDependencyError,ConfigurationError):
            return Page('MONITORING OPERASIONAL',choices=[('back','Kembali')],notice='Data tidak dapat diperbarui.',error=True)
    await controller.view.menu(await asyncio.to_thread(load),load=load)
