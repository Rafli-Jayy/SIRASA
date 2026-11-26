"""Komposisi dashboard 021A. Tidak mengakses DB atau menjalankan generator."""
from collections import Counter
from datetime import date, time, timedelta
from .admin_workspace import Page
from ..utils.formatters import date_label
from ..services.scheduling_rules import parse_shift_clock, shift_clock_key, format_shift_clock

ROLES=('LOKET','POLI','DOKTER')
BLUE='class:number'; GREEN='class:success'; YELLOW='class:warning'; RED='class:error'; GRAY='class:muted'


def date_value(v):
    return date.fromisoformat(str(v)) if v else None


def metrics(*items):
    return [(name,n,style) for name,n,style in items]


def active_metrics(rows):
    n=sum(bool(r['is_active']) for r in rows)
    return metrics(('Total',len(rows),BLUE),('Aktif',n,GREEN),('Nonaktif',len(rows)-n,GRAY))


def bars(values):
    """Skala konsisten dalam satu kartu; angka aktual tetap tercantum."""
    peak=max((v for _,v in values),default=0)
    return [f'{k}: {"━"*round(16*v/peak) if peak else ""}{"░"*(16-round(16*v/peak) if peak else 16)}  {v}' for k,v in values]


def progress(n,d,width=12):
    if not d:return 'Tidak ada shift'
    filled=min(width,max(0,round(n*width/d)))
    return '━'*filled+'░'*(width-filled)+f'  {n}/{d}'


def total(groups):return sum(r['count'] for r in groups)


def count(groups,key,value):return sum(r['count'] for r in groups if r.get(key)==value)


def group_counts(rows,*fields):
    """Digunakan oleh preview; DB asli mengagregasi seluruh record di SQL."""
    c=Counter(tuple(r.get(f) for f in fields) for r in rows)
    return [dict({f'group{i}':v for i,v in enumerate(key)},count=n) for key,n in c.items()]


def history_metrics(kind,groups):
    t=total(groups)
    if kind=='tts':return metrics(('Total',t,BLUE), *((x.title(),count(groups,'group0',x),s) for x,s in [('MENUNGGU',GRAY),('DIPROSES',BLUE),('DIPUTAR',GREEN),('DILEWATI',YELLOW),('GAGAL',RED)]))
    if kind=='calls':return metrics(('Total',t,BLUE),('Awal',count(groups,'group0','AWAL'),BLUE),('Ulang',count(groups,'group0','ULANG'),YELLOW))
    if kind=='service':
        ok=count(groups,'group0','BERHASIL');pending=count(groups,'group0','SEDANG_PROSES')
        return metrics(('Percobaan',t,BLUE),('Berhasil',ok,GREEN),('Sedang proses',pending,YELLOW),('Hasil lain',t-ok-pending,GRAY))
    if kind=='attendance':
        g=[r for r in groups if r['group0']=='TERJADWAL']
        return metrics(('Terjadwal',total(g),BLUE),('Check-in terbuka',count(g,'group1','CHECK-IN'),GREEN),('Belum check-in',count(g,'group1','BELUM CHECK-IN'),YELLOW),('Check-out',count(g,'group1','CHECK-OUT'),GRAY))
    return metrics(('Total aktivitas',t,BLUE))


def history_lines(kind,groups):
    if kind=='calls':return [f'{r}: {count(groups,"group1",r)}' for r in ('LOKET','POLI')]
    if kind=='activity':return bars([(str(r['group0'] or 'Lainnya'),r['count']) for r in sorted(groups,key=lambda r:(-r['count'],str(r['group0'])))[:5]]) or ['Belum ada aktivitas.']
    if kind=='attendance':return ['Hanya penugasan TERJADWAL pada ringkasan kehadiran.']
    if kind=='tts':return ['Status kejadian TTS bukan indikator kesiapan worker.']
    return []


def build(kind,data,title,choices):
    day=data['day'];rows=data.get('rows',[])
    cards=[];cm={};ck={};values={}
    def add(title,lines=(),m=None,style='info'):
        i=len(cards);cards.append((title,list(lines)));ck[i]=style
        if m:
            cm[i]=m
            values.update({k:n for k,n,_ in m if isinstance(n,int)})
    if kind in ('users','counters','clinics','rooms','shifts'):
        add('RINGKASAN DATA',m=active_metrics(rows))
        if kind=='users':
            add('DISTRIBUSI AKUN',bars([(r,sum(x['role']==r for x in rows)) for r in ('ADMIN',*ROLES)]))
            add('STATUS PER ROLE',[f'{r}: {sum(x["role"]==r and x["is_active"] for x in rows)} aktif / {sum(x["role"]==r and not x["is_active"] for x in rows)} nonaktif' for r in ('ADMIN',*ROLES)])
        elif kind=='rooms':
            c=Counter(r['clinic'] for r in rows);add('RUANG PER POLI',bars(sorted(c.items())[:6]) or ['Belum ada ruang.'])
        elif kind=='shifts':
            now=data['now'].time();running=[];lines=[]
            for r in rows:
                a=parse_shift_clock(str(r['start_time']))
                b=parse_shift_clock(str(r['end_time']), end=True)
                first,last=shift_clock_key(a),shift_clock_key(b,end=True)
                if r['is_active'] and first<=shift_clock_key(now)<last:running.append(r)
                # Jam 24h, skala tetap. Tidak menyiratkan kehadiran.
                hour=3_600_000_000
                start=first//hour;end=(last+hour-1)//hour
                lines.append(f'{r["name"]}: {a:%H:%M}–{format_shift_clock(b,end=True)}  '+('░'*start+'━'*max(0,end-start)+'░'*max(0,24-end)))
            add('SHIFT BERLANGSUNG',m=metrics(('Dalam jam shift',len(running),GREEN)))
            add('RENTANG WAKTU SHIFT',[f'Waktu snapshot: {now:%H:%M} WIB']+lines[:6]+([f'+ {len(lines)-6} shift lain'] if len(lines)>6 else []) or ['Belum ada shift.'])
        else:add('KETERANGAN',['Aktif berarti master data aktif, bukan sedang beroperasi.'],style='center')
    elif kind=='facilities':
        groups=data['groups']; names={'counters':'Loket','clinics':'Poli','rooms':'Ruang'}
        add('FASILITAS TERDAFTAR',m=metrics(*((names[k],len(groups[k]),BLUE) for k in names)))
        add('STATUS FASILITAS',[f'{names[k]}: {sum(r["is_active"] for r in groups[k])} aktif / {sum(not r["is_active"] for r in groups[k])} nonaktif' for k in names])
        c=Counter(r['clinic'] for r in groups['rooms']);add('RUANG PER POLI',bars(sorted(c.items())[:6]) or ['Belum ada ruang.'])
    elif kind=='weekly':
        valid=[r for r in rows if r['is_active'] and date_value(r['valid_from'])<=day and (not r['valid_until'] or day<=date_value(r['valid_until']))]
        add('POLA JADWAL',m=metrics(('Total pola',len(rows),BLUE),('Berlaku hari ini',sum(int(r['weekday'])==day.isoweekday() for r in valid),GREEN),('Nonaktif',sum(not r['is_active'] for r in rows),GRAY)))
        add('POLA DALAM MASA BERLAKU',[f'{"Hari":<9} '+ '  '.join(f'{r:>6}' for r in ROLES)]+[f'{name:<9} '+ '  '.join(f'{sum(int(r["weekday"])==i and r["duty_type"]==role for r in valid):>6}' for role in ROLES) for i,name in enumerate(('Senin','Selasa','Rabu','Kamis','Jumat','Sabtu','Minggu'),1)],style='literal')
    elif kind in ('daily','schedules'):
        assigned=[r for r in rows if r['status']=='TERJADWAL']
        add('PENUGASAN · '+date_label(day),m=metrics(*((r,sum(x['duty_type']==r for x in assigned),BLUE) for r in ROLES)))
        if kind=='daily':add('STATUS PENUGASAN',m=metrics(('Terjadwal',len(assigned),BLUE),('Dibatalkan',sum(r['status']=='DIBATALKAN' for r in rows),GRAY),('Digantikan',sum(r['status']=='DIGANTIKAN' for r in rows),GRAY)))
        else:
            p=data['plan'];lines=[]
            for i in range(7):
                d=day+timedelta(days=i); e=[x for x in p.entries if x.row['work_date']==d];missing=any(k[0]==d for k in p.sessions)
                state='! Konflik' if any(x.status=='KONFLIK' for x in e) else '! Perlu dibuat' if missing or any(x.status=='BARU' for x in e) else '— Dilewati' if any(x.status=='DILEWATI' for x in e) else '✓ Sudah ada' if e else '— Tidak ada pola'
                lines.append(f'{d:%d/%m}: {state}')
            add('KESIAPAN RENCANA 7 HARI',lines,style='calendar')
            add('PREVIEW GENERATOR',['Sesi baru: '+str(len(p.sessions))+' · Preview read-only'],metrics(('Baru',p.new,BLUE),('Sudah ada',p.existing,GREEN),('Dilewati',p.skipped,GRAY),('Konflik',p.conflicts,YELLOW)))
    elif kind=='monitor':
        t=data['totals'];add('PELAYANAN HARI INI',m=metrics(('Tiket',t['issued'],BLUE),('Terdaftar',t['registered'],BLUE),('Selesai',t['completed'],GREEN)))
        for stage in ('LOKET','POLI'):
            g=[r for r in data['queue'] if r['stage']==stage]
            add('ANTREAN '+stage,m=metrics(*((label,count(g,'status',status),BLUE) for label,status in [('Menunggu '+stage,'MENUNGGU'),('Dipanggil '+stage,'DIPANGGIL'),('Dilayani '+stage,'DILAYANI'),('Tangguh '+stage,'DITANGGUHKAN')])))
        a=data['attendance'];add('OPERASIONAL',[f'Loket dengan petugas aktif: {len({r["counter_id"] for r in a if r["role"]=="LOKET" and r["on_duty"] and r["counter_id"] is not None})}/{t["counters"]}',f'Dokter siap: {sum(r["role"]=="DOKTER" and r["state"]=="SIAP" for r in a)}',f'Klaim tanggal lama: {data["old_claims"]}'])
    elif kind=='history':
        g=data['counts'];add('AKTIVITAS · '+date_label(day),m=metrics(*((label,total(g[k]),BLUE) for k,label in [('service','Pendaftaran'),('calls','Panggilan'),('tts','Kejadian TTS'),('activity','Log aktivitas'),('attendance','Catatan penugasan')])))
        add('HASIL TTS',m=history_metrics('tts',g['tts'])[1:])
        recent=[]
        for k,rs in data.get('recent',{}).items():
            for r in rs:
                detail={'service': 'Pendaftaran '+str(r.get('result','—')), 'calls':'Panggilan '+str(r.get('call_type','—')), 'tts':'TTS '+str(r.get('state','—')), 'activity':'Aktivitas '+str(r.get('action','—'))}[k]
                recent.append((r['at'],detail))
        latest=max(recent,default=None)
        latest_text=f'Terakhir: {latest[0]:%H:%M:%S} · {latest[1]}' if latest else 'Belum ada aktivitas.'
    return Page(title,cards=cards,choices=choices,card_metrics=cm,card_kinds=ck,metrics=values,breadcrumb='Admin / '+title.title(),card_bands=([(0,),(1,2),(3,)] if kind=='monitor' else [(0,1)] if kind=='history' else [(0,2),(1,)] if kind=='schedules' else []),
                compact=kind in ('history','schedules','daily','weekly','shifts'), pinned=kind in ('history','schedules','daily','weekly','shifts'),
                summary=latest_text if kind=='history' else '')
