"""Pure, responsive terminal row builders. No database or audio access."""
from dataclasses import dataclass, field
from prompt_toolkit.utils import get_cwidth
from .loket_workspace import Page, _card_rows, _metric_rows
from .animations import number_art
from .poli_motion_complete import glyph, ONCE


@dataclass
class PoliPage(Page):
    kind: str = ''
    payload: dict = field(default_factory=dict)
    notice_error: bool = False
    event: str = ''
    event_key: object = None


def clean(value):
    return ''.join(' ' if ord(c) < 32 or 127 <= ord(c) < 160 else c for c in str(value))


def line(value, style=''):
    return ('class:'+style if style else '', clean(value))


def width(row):
    return sum(get_cwidth(text) for _, text in row)


def wrap(text, limit):
    limit = max(2, limit)
    out, chunk = [], ''
    for word in clean(text).split(' '):
        if chunk and get_cwidth(chunk+' '+word) <= limit:
            chunk += ' '+word
            continue
        if chunk:
            out.append(chunk); chunk = ''
        for c in word:
            if chunk and get_cwidth(chunk+c) > limit:
                out.append(chunk); chunk = ''
            chunk += c
    if chunk or not out:
        out.append(chunk)
    return out


def rows_for(text, style, limit):
    return [[(style, p)] for p in wrap(text, limit)]


def pad(row, target, center=False):
    remaining = max(0,target-width(row)); left = remaining//2 if center else 0
    return [('', ' '*left), *row, ('', ' '*(remaining-left))]


def card(title, lines, w, emphasis=False):
    if w < 16:
        return [r for style,t in [line(title,'muted'),*lines] for r in rows_for(t,style,w)]
    border = 'class:number' if emphasis else 'class:rule'
    # Pakai renderer card Loket, termasuk perataan daftar antrean berikutnya.
    return _card_rows(clean(title), [(style,clean(text)) for style,text in lines], w,border)


def pair(blocks, w):
    if not blocks:
        return []
    maxheight = max(map(len,blocks)); cell = (w-len(blocks)+1)//len(blocks)
    # Sejajarkan border bawah, seperti pasangan card Loket.
    blocks=[list(block) for block in blocks]
    for block in blocks:
        if block and block[0] and block[0][0][1].startswith('┌'):
            cw=width(block[0]); border=block[0][0][0]
            while len(block)<maxheight:
                block.insert(-1,[(border,'│'+' '*(cw-2)+'│')])
    result=[]
    for i in range(maxheight):
        row=[]
        for j, block in enumerate(blocks):
            if j: row.append(('', ' '))
            row.extend(pad(block[i] if i<len(block) else [],cell))
        result.append(row)
    return result


def group_cards(cards,w,columns):
    columns=max(1,columns); result=[]
    for start in range(0,len(cards),columns):
        group=cards[start:start+columns]; n=len(group); cell=(w-n+1)//n
        if n==1:
            title,lines,em=group[0]
            result.extend(card(title,lines,min(w,54),em))
        else:
            result.extend(pair([card(title,lines,cell,em) for title,lines,em in group],w))
    return result


def mode(columns,height):
    return 'wide' if columns>=100 and height>=30 else 'standard' if columns>=72 and height>=25 else 'compact'


def metric_rows(items,w,compact=False,title=''):
    if compact:
        result=rows_for(title,'class:muted',w) if title else []
        result.extend(rows_for(' · '.join(f'{name}: {value}' for name,value,_ in items),'class:muted',w))
        return result
    return _metric_rows(title,[line(f'{name}: {value}',style) for name,value,style in items],w)


def number_lines(number,w,height):
    number=str(number)
    art=number_art(number) if number.isascii() and number.isdigit() else ()
    if height>=30 and art and max(map(get_cwidth,art))<=w-4:
        return [line(r,'art') for r in art]+[line(number,'number')]
    return [line(number,'number')]


def row_text(r):
    return '  '.join(str(v) for v in r)


def table(headers, records, w, styles=None):
    """Aligned columns where possible, labeled wrap fallback without loss."""
    records=list(records); styles=styles or ['']*len(headers)
    if not records:
        return [[line('Tidak ada data pada filter ini.','muted')]]
    sizes=[max(get_cwidth(str(h)),*(get_cwidth(clean(r[i])) for r in records)) for i,h in enumerate(headers)]
    if sum(sizes)+2*(len(sizes)-1)<=w:
        def build(values, st):
            result=[]
            for i,v in enumerate(values):
                if i:result.append(('', '  '))
                result.extend(pad([line(v,st[i])],sizes[i]))
            return result
        return [build(headers,['muted']*len(headers)),[line('─'*min(w,sum(sizes)+2*(len(sizes)-1)),'rule')],*[build(r,styles) for r in records]]
    result=[]
    for r in records:
        for h,v,style in zip(headers,r,styles):
            if v not in ('—',''):
                result.extend(pad(row,w) for row in rows_for(f'{h}: {v}','class:'+style if style else '',w))
        result.append([])
    return result


def doctor_motion(status):
    return {'Siap':'active','Dialokasikan':'allocated','Memeriksa':'examining','Istirahat':'rest','Belum siap':'notready'}.get(status,'offline')


def render(page,w,height,elapsed,enabled,one_shot='',one_elapsed=0.,focus=None,*,allow_art=True,compact_metrics=False):
    p=page.payload; kind=page.kind; compact=mode(w+2,height)=='compact'; rows=[]
    def add(t,style=''):
        rows.extend(rows_for(t,'class:'+style if style else '',w))
    def mark(key, label, style='number'):
        return line(glyph(key,one_elapsed if key==one_shot else elapsed,enabled and (key==one_shot or key not in ONCE))+'  '+label,style)
    if p.get('status'):add(p['status'][1],p['status'][0].removeprefix('class:'))
    if p.get('metrics'):rows.extend(metric_rows(p['metrics'],w,compact or compact_metrics or len(p['metrics'])>4,p.get('metric_title','RINGKASAN STATUS · SHIFT PENUGASAN')))
    if kind in ('dashboard','calling'):
        active=p['active']; upcoming=p['upcoming']; split=w>=72
        cell=(w-1)//2 if split else w
        if kind=='dashboard':
            title='PANGGILAN AKTIF'; row=active[0] if active else None
        else:
            title='PERKIRAAN PANGGILAN BERIKUTNYA'; row=upcoming[0] if upcoming else None
        main=number_lines(row['number'] if row else '— — —',cell,height if split and allow_art else 0)
        if row: main += [line(row['category']+(' · DIPANGGIL' if kind=='dashboard' else ''),'warning' if row['category']=='PRIORITAS' else 'title')]
        if kind=='dashboard' and row:
            main += [line(row['room']),line(f"Siklus {row['cycle']}/3 · Panggilan {row['attempt'] or '—'}/3",'muted'),mark('waiting','Menunggu hadir')]
            if row.get('called_at') not in (None,'—'):main.append(line('Dipanggil: '+row['called_at'],'muted'))
            if row.get('voice_label'):main.append(mark('voice',row['voice_label'][1],row['voice_label'][0]) if row['playing'] else line(row['voice_label'][1],row['voice_label'][0]))
        else:
            if kind=='calling' and p.get('doctor'):main.append(line('Perkiraan ruang: '+p['doctor'],'muted'))
            main.append(mark(p['reason'][2] or 'offline',p['reason'][0],p['reason'][1]))
        if kind=='dashboard':
            other=[line(f"{i}.  {r['number']}  ·  {r['category']}",'warning' if r['category']=='PRIORITAS' else 'number') for i,r in enumerate(upcoming,1)] or [line(p['reason'][0],p['reason'][1])]
            other.append(line('Perkiraan · dapat berubah','muted')); other_title='ANTREAN SELANJUTNYA'
        else:
            other=[]
            for r in active:
                other.append(line(f"{r['number']} · {r['room']} · {r['status']}",'number'))
                if r['status']=='Dipanggil':
                    other.append(line(f"Siklus {r['cycle']}/3 · Panggilan {r['attempt'] or '—'}/3",'muted'))
                    if r.get('voice_label'):other.append(line(r['voice_label'][1],r['voice_label'][0]))
            other=other or [line('Belum ada panggilan aktif','muted')]; other_title='PASIEN AKTIF'
        rows.extend(group_cards([(title,main,True),(other_title,other,False)],w,2 if split else 1))
        if kind=='dashboard' and len(active)>1:
            add(f'Panggilan aktif lainnya: {len(active)-1}','muted')
            for r in active[1:4]:add(f"{r['number']} · {r['room']} · Siklus {r['cycle']}/3 · Panggilan {r['attempt'] or '—'}/3",'number')
            if len(active)>4:add('Lihat semua di menu pemanggilan.','muted')
        if p.get('doctor_metrics'):
            rows.extend(metric_rows(p['doctor_metrics'],w,True,'KESIAPAN DOKTER · SHIFT PENUGASAN'))
        if kind=='dashboard' and active:
            add(p['reason'][0],p['reason'][1])
        if kind=='dashboard':add('MENU PELAYANAN','title')
        if p.get('page_label'):add(p['page_label'],'muted')
        if one_shot=='checkin':add(glyph('checkin',one_elapsed,enabled)+' Check-in berhasil','success')
    elif kind in ('attendance','patient_status','verify','receipt','absence_confirm'):
        r=p['patient']; number=number_lines(r['number'],min(w,54),height if allow_art and kind in ('attendance','receipt') else 0)
        number += [line(r['category'],'warning' if r['category']=='PRIORITAS' else 'title'),line(r['room']),line(f"Siklus {r['cycle']}/3 · Panggilan {r['attempt'] or '—'}/3",'muted')]
        if kind=='attendance':
            if one_shot=='call':number.append(mark('call','Panggilan tercatat'))
            number.append(mark('waiting','Menunggu kehadiran'))
            if r.get('voice_label'):number.append(mark('voice',r['voice_label'][1],r['voice_label'][0]) if r['playing'] else line(r['voice_label'][1],r['voice_label'][0]))
            rows.extend(card('NOMOR PASIEN DIPANGGIL',number,min(w,54),True));add('✓ Panggil › Kehadiran · Verifikasi · Serahkan','number')
        elif kind=='verify':
            number.append(line('Hadir dipilih · belum diserahkan','muted'))
            details=[line('Nama lengkap','muted'),line(r['name'],'title'),line('ID simulasi','muted'),line(r['nik'],'title'),line('Data Loket · read-only','muted'),mark('verify','Periksa identitas pasien')]
            rows.extend(group_cards([('NOMOR PASIEN',number,False),('IDENTITAS PASIEN',details,True)],w,2 if w>=72 else 1));add('✓ Panggil › Hadir dipilih › Verifikasi · Serahkan','number')
        elif kind=='receipt':
            key=p['outcome']; label={'success':'SERAH TERIMA BERHASIL','requeue':'ANTREAN DIPINDAHKAN','defer':'PASIEN DITANGGUHKAN','absent':'TIDAK HADIR FINAL'}[key]
            rows.extend(card(label,[mark('defer' if key=='requeue' else key,label,'success' if key=='success' else 'warning'),*number,*[line(x,'muted') for x in p['details']]],min(w,54),True))
        elif kind=='absence_confirm':
            rows.extend(card('PASIEN BELUM HADIR',number+[line(p['message'],'warning')],min(w,54)))
        else:rows.extend(card('STATUS PASIEN',number+[line(r['status'],'number'),line('Monitoring saja · tidak ada tindakan Poli','muted')],min(w,54)))
    elif kind=='queue':
        add('Filter: '+p['filter']+' · '+p['page_label'],'muted')
        rows.extend(table(['No','Kategori','Status','Ruang','Tindak lanjut'],p['records'],w,['number','','','','warning']))
        if p['activation']:add('AKTIVASI · '+p['activation'],'warning')
        add('Urutan daftar bukan jaminan urutan panggilan.','muted')
        if one_shot=='sync':add(glyph('sync',one_elapsed,enabled)+' Data berubah','number')
    elif kind=='suspended':
        add(p['page_label'],'muted')
        rows.extend(table(['No','Kategori','Siklus'],p['records'],w,['number','','warning']))
        add('Aktifkan kembali hanya jika pasien telah hadir. Nomor tetap sama.','warning')
        if not p['allowed']:add('Penugasan belum aktif untuk pelayanan.','muted')
    elif kind=='doctor_detail':
        r=p['doctor']; motion=doctor_motion(r['status'])
        rows.extend(card(r['room'],[line(r['name'],'title'),mark(motion,r['status'],r['color']),line('Nomor pasien: '+r['number'],'number'),line('Monitoring saja · read-only','muted')],min(w,54),True))
    elif kind=='doctor':
        add('Filter: '+p['filter']+' · '+p['page_label'],'muted')
        if compact:
            rows.extend(table(['Ruang','Dokter','Status','Pasien'],[(r['room'],r['name'],r['status'],r['number']) for r in p['doctors']],w,['number','','','number']))
        else:
            cards=[(r['room'],[line(r['name']),mark(doctor_motion(r['status']),r['status'],r['color']) if focus==('room',r['key']) else line('● '+r['status'],r['color']),line('Pasien: '+r['number'],'number')],focus==('room',r['key'])) for r in p['doctors']]
            rows.extend(group_cards(cards,w,3 if w>=84 and height>=35 else 2))
            if not cards:add('Tidak ada dokter pada filter ini.','muted')
        if one_shot=='sync':add(glyph('sync',one_elapsed,enabled)+' Data berubah','number')
    elif kind=='shift':
        rows.extend(card(p['countdown_title'],[line(p['countdown'],'number'),mark(p['motion'],p['label'],p['color'])],min(w,54)))
        rows.extend(group_cards([('INFORMASI PENUGASAN',p['assignment'],False),('KEHADIRAN PETUGAS',p['attendance'],False)],w,2 if w>=72 else 1))
        add('Istirahat 15 menit · '+p['rest'],'muted')
        if p.get('pending') is not None:add(f"Kewajiban shift (snapshot): {p['pending']}",'warning')
        if p.get('rest_block'):add(p['rest_block'],'warning')
        if p.get('checkout_block'):add(p['checkout_block'],'warning')
        if one_shot in ('checkin','checkout'):add(glyph(one_shot,one_elapsed,enabled)+' '+('Check-in berhasil' if one_shot=='checkin' else 'Check-out berhasil'),'success')
    elif kind=='public':
        calls=p['calls'];split=w>=72;cell=(w-1)//2 if split else w
        if calls:
            main=number_lines(calls[0]['number'],cell,height if allow_art else 0)+[line('RUANG TUJUAN','muted'),line(calls[0]['room'],'title')]
            if one_shot=='public':main.append(mark('public','Panggilan baru'))
            older=[line(f"{r['number']} · {r['room']}",'number') for r in calls[1:4]] or [line('Tidak ada panggilan aktif lainnya','muted')]
        else:main=[line('— — —','number'),mark('empty','Belum ada panggilan','muted')];older=[line('—','muted')]
        if split:
            large=(w-1)*2//3;small=w-1-large
            # Primary number is always complete, irrespective of animation.
            if calls:main=number_lines(calls[0]['number'],large,height if allow_art else 0)+main[len(number_lines(calls[0]['number'],cell,height if allow_art else 0)):]
            blocks=[card('TERAKHIR DIPANGGIL (AKTIF)',main,large,True),card('PANGGILAN AKTIF LAINNYA',older,small)]
            maxheight=max(map(len,blocks))
            for block in blocks:
                if block and block[0][0][1].startswith('┌'):
                    cw=width(block[0]); border=block[0][0][0]
                    while len(block)<maxheight:block.insert(-1,[(border,'│'+' '*(cw-2)+'│')])
            for i in range(maxheight):
                rows.append(pad(blocks[0][i] if i<len(blocks[0]) else [],large)+[('', ' ')]+pad(blocks[1][i] if i<len(blocks[1]) else [],small))
        else:rows.extend(group_cards([('TERAKHIR DIPANGGIL (AKTIF)',main,True),('PANGGILAN AKTIF LAINNYA',older,False)],w,1))
        add('Mohon perhatikan nomor antrean dan pengumuman suara.','muted')
    return rows
