"""Preview visual DASHBOARD-015. Tidak mengimpor service, repository atau database.

Jalankan: python -m app.ui.motion_preview
Angka dan nama di sini adalah ilustrasi, bukan data operasional.
"""
from .loket_workspace import Workspace, Page, Choice, card_lines, metric_lines


def preview_page(kind):
    metrics = metric_lines('ANTREAN SIMULASI', [('class:number', 'Reguler: 5'),
                                               ('class:warning', 'Prioritas: 2'),
                                               ('class:number', 'Ditangguhkan: 1')])
    if kind == 'ready':
        return Page('Preview / Siap memanggil', metrics + card_lines('NOMOR AKTIF DI LOKET INI', [
            ('class:number','— — —'), ('class:muted','Belum ada pasien aktif')]))
    if kind == 'call':
        return Page('Preview / Pemanggilan', metrics + card_lines('NOMOR AKTIF DI LOKET INI', [
            ('class:number', '002'), ('class:title', 'PRIORITAS · DIPANGGIL'),
            ('', 'Kesempatan 1/3 · Panggilan 1/3')]), motion='call')
    if kind == 'ticket':
        return Page('Preview / Tiket terbit', metrics + card_lines('TIKET TERBIT DI LOKET INI', [
            ('class:number', '012'), ('class:title', 'REGULER'), ('', 'Loket 1')]), motion='success')
    if kind == 'success':
        return Page('Preview / Pendaftaran berhasil', card_lines('PASIEN TERDAFTAR', [
            ('class:success', '002'), ('', 'Pasien Fiktif'), ('', 'Poli Umum')]), motion='success')
    return Page('Preview / Antrean kosong', metric_lines('ANTREAN SIMULASI', [('class:number','Reguler: 0'),
        ('class:warning','Prioritas: 0'), ('class:number','Ditangguhkan: 0')]) + card_lines('NOMOR AKTIF DI LOKET INI', [
        ('class:number','— — —'), ('class:muted','Belum ada pasien aktif')]))


def main():
    view = Workspace('PREVIEW · DATA FIKTIF')
    async def flow():
        while True:
            choice, _ = await view.menu(Page('Preview animasi DASHBOARD-015', [
                ('class:muted', 'Simulasi visual saja · tidak ada koneksi database')], [
                Choice('Opening (masuk ulang)', 'intro'), Choice('Panggilan pasien', 'call'),
                Choice('Penerbitan tiket', 'ticket'), Choice('Pendaftaran berhasil', 'success'),
                Choice('Antrean kosong', 'empty'), Choice('Ada antrean / belum memanggil', 'ready'),
                Choice('Dashboard berubah', 'dashboard'), Choice('Monitoring berubah', 'monitor'), Choice('Keluar', 'exit')]))
            if choice in (None, 'exit'):
                return
            if choice == 'intro':
                await view.opening()
                continue
            if choice == 'dashboard':
                index = -1
                def load_dashboard():
                    nonlocal index
                    index = (index+1)%3
                    number = ('009','011','010')[index]
                    following = (('011 · PRIORITAS','010 · REGULER','013 · PRIORITAS'),
                                 ('010 · REGULER','013 · PRIORITAS','012 · REGULER'),
                                 ('013 · PRIORITAS','012 · REGULER','014 · REGULER'))[index]
                    return Page('Preview / Dashboard', metric_lines('ANTREAN SIMULASI', [
                        ('class:number', f'Reguler: {5-index}'), ('class:warning','Prioritas: 2'), ('class:number','Ditangguhkan: 1')]) +
                        card_lines('NOMOR AKTIF DI LOKET INI', [('class:number',number), ('class:title','REGULER · DIPANGGIL')]) +
                        card_lines('ANTREAN SELANJUTNYA', [('class:number',f'{i}.  {n}') for i,n in enumerate(following,1)] +
                                   [('class:muted','Perkiraan · seluruh Loket')]), [Choice('Kembali','back')])
                await view.menu(load_dashboard(), load_dashboard)
                continue
            if choice == 'monitor':
                count = 4
                def load():
                    nonlocal count
                    count = 5 if count == 4 else 4
                    return Page('Preview / Monitoring berubah', metric_lines('ANTREAN SIMULASI', [
                        ('class:number', f'Reguler: {count}'), ('class:warning', 'Prioritas: 2'),
                        ('class:number', 'Ditangguhkan: 0')]), [Choice('Kembali', 'back')])
                await view.menu(load(), load)
                continue
            while True:
                page = preview_page(choice)
                page.choices = [Choice('Putar ulang', 'repeat'), Choice('Kembali', 'back')]
                result, _ = await view.menu(page)
                if result != 'repeat':
                    break
    view.run(flow)


if __name__ == '__main__':
    main()
