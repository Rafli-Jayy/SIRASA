"""Apply UI integration once to a clean SIRASA source tree. Never touches DB."""
from pathlib import Path
import shutil
import sys
import re


def main():
    package = Path(__file__).resolve().parent
    root = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.cwd()
    controller = root/'app/ui/admin_controller.py'
    if not controller.is_file() or not (root/'app/services/admin_service.py').is_file():
        raise SystemExit('BATAL: folder SIRASA tidak ditemukan. Jalankan dari root proyek atau tulis path proyek.')
    old=controller.read_text(encoding='utf-8')
    if 'AutoScheduleController(self).run()' in old:
        raise SystemExit('BATAL: menu AUTO-SCHEDULE-001 sudah terpasang; tidak mengulang patch.')
    swaps=[
        ('from .admin_schedule import ScheduleController\n',
         'from .admin_schedule import ScheduleController\nfrom .admin_auto_schedule import AutoScheduleController\n'),
        ("if key=='schedules':choices += [('generate','Generate Penugasan'),('sessions','Sesi Pelayanan Poli')]",
         "if key=='schedules':choices = [('auto_schedule','01  Buat Jadwal Otomatis')] + choices + [('generate','Generate dari Jadwal Mingguan (lama)'),('sessions','Sesi Pelayanan Poli')]"),
    ]
    changed=old
    for source,target in swaps:
        if changed.count(source)!=1:
            raise SystemExit('BATAL: source admin_controller.py berbeda dari basis patch pada anchor: '+source[:75])
        changed=changed.replace(source,target,1)
    pattern=re.compile(r"(?m)^([ \t]*)if kind=='generate': await ScheduleController\(self\)\.generate\(\)$")
    if len(pattern.findall(changed)) != 1:
        raise SystemExit('BATAL: titik integrasi Generate pada admin_controller.py berubah.')
    changed=pattern.sub(lambda m: (m.group(1)+"if kind=='auto_schedule': await AutoScheduleController(self).run()\n"
                                    +m.group(1)+"elif kind=='generate': await ScheduleController(self).generate()"),
                        changed, count=1)
    compile(changed,str(controller),'exec')
    files=[('app/services/auto_schedule_service.py','app/services/auto_schedule_service.py'),
           ('app/repositories/auto_schedule_repo.py','app/repositories/auto_schedule_repo.py'),
           ('app/ui/admin_auto_schedule.py','app/ui/admin_auto_schedule.py')]
    for src,dst in files:
        if (root/dst).exists():
            raise SystemExit(f'BATAL: {dst} sudah ada. Tidak akan menimpa file lokal.')
        if not (package/src).is_file():
            raise SystemExit(f'BATAL: sumber patch {src} tidak ditemukan.')
    backup=controller.with_name('admin_controller.py.before_AUTO-SCHEDULE-001')
    if backup.exists():
        raise SystemExit('BATAL: backup sebelumnya ada. Jangan memasang ulang.')
    backup.write_text(old,encoding='utf-8')
    try:
        for src,dst in files:
            target=root/dst
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(package/src,target)
        controller.write_text(changed,encoding='utf-8')
    except Exception:
        controller.write_text(old,encoding='utf-8')
        for _,dst in files:
            (root/dst).unlink(missing_ok=True)
        raise
    print('Patch terpasang pada source lokal. Database tidak diubah oleh installer.')
    print('Menu: ADMIN → Jadwal & Penugasan → Buat Jadwal Otomatis')
    print('Backup:',backup)


if __name__=='__main__':
    main()
