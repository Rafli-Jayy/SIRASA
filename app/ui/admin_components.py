"""Komponen presentasi Admin: ukuran sel terminal, card dan tabel tanpa I/O."""
import re
from prompt_toolkit.utils import get_cwidth
from .auth_workspace import safe_text
from .animations import WAVES

# UI-ADMIN-LOKET-V5H: animasi fase sesuai pilihan pemilik proyek.
# Hanya representasi visual; seluruh nama fase adalah label presentasi.
# Voice Wave asli dipakai khusus ketika service telah mengonfirmasi PLAYING.
# Durasi untuk animasi hasil tetap dibatasi oleh event V5D, bukan clock renderer.
LOKET_FRAME_SECONDS = {
    'ready_rails': 0.80,
    'unready_fade': 0.90,
    'pending_braille': 0.50,
    'preparing_morph': 0.50,
    'waiting_ripple': 0.80,
    'registering_chevron': 0.45,
    'audio_failed_collapse': 0.80,
    'audio_skipped_ripple': 0.70,
    'result_success': 0.60,
    'result_cancel': 0.45,
    'result_capacity': 0.70,
    'result_return': 0.60,
    'result_suspended': 0.50,
    'result_absent': 0.70,
}

_LOKET_FRAMES = {
    # Loket menunggu pasien baru: dua sorotan berjalan bolak-balik.
    'ready_rails': (
        '━━────────────━━', '─━━──────────━━─',
        '──━━────────━━──', '────━━────━━────',
        '──━━────────━━──', '─━━──────────━━─',
    ),
    # Redup saat fasilitas/penugasan belum siap (bukan status DB baru).
    'unready_fade': ('(((◉)))', '((◎))', '(◌)', '((◎))'),
    # TTS masih antre; tidak meniru playback.
    'pending_braille': (
        '⠁⠂⠄⡀⢀⠠⠐⠈', '⠂⠄⡀⢀⠠⠐⠈⠁',
        '⠄⡀⢀⠠⠐⠈⠁⠂', '⡀⢀⠠⠐⠈⠁⠂⠄',
    ),
    # TTS sedang menyiapkan data suara.
    'preparing_morph': ('░▒▓█▓▒░', '▒▓███▓▒', '▓█████▓', '▒▓███▓▒'),
    # Audio selesai dan menunggu konfirmasi hadir/absen.
    'waiting_ripple': ('─────◎─────', '────(◎)────', '───((◎))───', '────(◎)────'),
    # Form pendaftaran terbuka/aktif.
    'registering_chevron': (
        '≫≫──────────────', '──≫≫────────────',
        '────≫≫──────────', '──────≫≫────────',
        '────────≫≫──────', '──────────≫≫────',
    ),
    'audio_failed_collapse': ('(((×)))', '((×))', '(×)', '((×))'),
    'audio_skipped_ripple': ('◉ ◎ ◌ ◌', '◌ ◉ ◎ ◌', '◌ ◌ ◉ ◎', '◎ ◌ ◌ ◉'),
    # Overlay hasil V5D, muncul hanya jika repository memberikan recent_result.
    'result_success': ('✧ ⋆ ✦ ⋆ ✧', '⋆ ✦ ⋆ ✧ ⋆', '✦ ⋆ ✧ ⋆ ✦', '⋆ ✧ ⋆ ✦ ⋆'),
    'result_cancel': (
        '──────────────≪≪', '────────────≪≪──',
        '──────────≪≪────', '────────≪≪──────',
        '──────≪≪────────', '────≪≪──────────',
    ),
    'result_capacity': ('〈       〉', '〈     〉', '〈   〉', '〈 × 〉'),
    'result_return': ('(((↶)))', '((↶))', '(↶)', '↶', '(↶)', '((↶))'),
    'result_suspended': (
        '◉ ◎ ◌        ', '  ◌ ◉ ◎      ', '    ◎ ◌ ◉    ',
        '      ◉ ◎ ◌  ', '        ◌ ◉ ◎', '      ◎ ◌ ◉  ',
        '    ◉ ◎ ◌    ',
    ),
    'result_absent': ('(((◉)))', '((◎))', '(◌)', '—'),
}

# Helper renderer umum tetap memakai dots klasik; tidak menyebarkan
# gaya Braille ke card Admin lain yang tidak termasuk Monitoring Loket.
_TTS_PENDING_DOTS = ('●·····', '·●····', '··●···', '···●··')


def _tts_pending_dot(wave):
    """Ganti frame gelombang bawaan menjadi titik proses tanpa ubah workspace."""
    try:
        index = WAVES.index(wave)
    except ValueError:
        return _TTS_PENDING_DOTS[0]
    return _TTS_PENDING_DOTS[index % len(_TTS_PENDING_DOTS)]



def clip(text, width):
    text = safe_text(text)
    if width <= 0:
        return ''
    if get_cwidth(text) <= width:
        return text
    out = ''
    for c in text:
        if get_cwidth(out+c+'…') > width:
            break
        out += c
    return out+'…'


def pad(text, width, align='left'):
    text = clip(text, width)
    space = width-get_cwidth(text)
    left = space//2 if align=='center' else space if align=='right' else 0
    return ' '*left+text+' '*(space-left)


def wrap_cells(text, width):
    """Wrap berdasarkan kolom tampilan; pertahankan kata bila memungkinkan."""
    width=max(1,width)
    text=safe_text(text)
    if get_cwidth(text)<=width:return [text]
    result=[]; line=''
    for word in text.split():
        if line and get_cwidth(line+' '+word)>width:
            result.append(line);line=''
        if line: line+=' '
        for char in word:
            if get_cwidth(char)>width:
                char='?'
            if get_cwidth(line+char)>width:
                result.append(line);line=''
            line+=char
    return result+[line] if line or not result else result


def value_style(value):
    # Hanya status eksplisit, bukan tebakan dari nama seseorang.
    v=safe_text(value).upper().strip()
    if v in ('AKTIF','SIAP','BERHASIL','DIPUTAR'):return 'class:success'
    if v in ('BELUM CHECK-IN','BELUM SIAP','ISTIRAHAT','PRIORITAS','DILEWATI'):return 'class:warning'
    if v in ('GAGAL','NONAKTIF','DIBATALKAN'):return 'class:error'
    return ''


def _loket_animation_frame(wave, animation, *, motion_time=None):
    """Frame animasi berdasarkan fase; voice hanya saat PLAYING terverifikasi.

    Fungsi ini murni renderer: tidak memutar audio atau membuat event.
    """
    if animation == 'wave':
        return wave if wave in WAVES else WAVES[0]
    frames = _LOKET_FRAMES.get(animation)
    if frames is None:
        return ''
    if motion_time is None:
        try:
            step = WAVES.index(wave)
        except (ValueError, TypeError):
            step = 0
    else:
        step = int(motion_time / LOKET_FRAME_SECONDS[animation])
    return frames[step % len(frames)]


def _loket_phase(status, detail):
    """Satu label fase + satu indikator; state bisnis tidak diubah."""
    if status == 'HASIL':
        # Event read-only dari result_events; fase bukan enum database baru.
        results = {
            'PENDAFTARAN BERHASIL': ('result_success', 'class:success'),
            'PENDAFTARAN DIBATALKAN': ('result_cancel', 'class:error'),
            'PENDAFTARAN GAGAL': ('result_capacity', 'class:error'),
            'ANTREAN DIKEMBALIKAN': ('result_return', 'class:number'),
            'PASIEN DITANGGUHKAN': ('result_suspended', 'class:warning'),
            'TIDAK HADIR': ('result_absent', 'class:warning'),
        }
        kind, tone = results.get(detail, ('unknown', 'class:muted'))
        return detail, '', kind, tone
    if detail.startswith('Klaim tanggal lama'):
        return 'PERLU PEMERIKSAAN', '! Klaim tanggal lama', '', 'class:warning'
    if status == 'DILAYANI':
        return 'PENDAFTARAN AKTIF', '', 'registering_chevron', 'class:success'
    if status != 'DIPANGGIL':
        return 'STATUS TIDAK DIKETAHUI', '—', '', 'class:muted'
    if detail.startswith('Menunggu giliran'):
        return 'MENUNGGU AUDIO', '', 'pending_braille', 'class:warning'
    if detail.startswith('Pengumuman sedang diputar'):
        return 'MEMANGGIL PASIEN', '', 'wave', 'class:number'
    if detail.startswith(('Menyiapkan audio', 'Audio sedang diproses')):
        return 'MENYIAPKAN AUDIO', '', 'preparing_morph', 'class:warning'
    if detail.startswith('✓ Audio selesai'):
        return 'MENUNGGU HADIR', '', 'waiting_ripple', 'class:warning'
    if detail == 'Pengumuman suara gagal':
        return 'AUDIO GAGAL', '', 'audio_failed_collapse', 'class:error'
    if detail == 'Pengumuman suara dilewati':
        return 'AUDIO DILEWATI', '', 'audio_skipped_ripple', 'class:warning'
    return 'PANGGILAN AKTIF', '—', '', 'class:muted'


def loket_animation_kind(lines):
    """Deteksi fase hanya di card Loket V5; tidak menyentuh card Admin lain."""
    if not lines or not any(x.startswith('Aktivitas: ') for x in lines[1:]):
        return None
    parts = lines[0].split(' · ', 3)
    active = len(parts) >= 3 and bool(re.fullmatch(r'\d{3,}', parts[0]))
    if active:
        detail = parts[3] if len(parts) > 3 else ''
        return _loket_phase(parts[2], detail)[2] or None
    return 'ready_rails' if 'Kesiapan: SIAP' in lines else 'unready_fade'


def loket_motion_signature(cards, kinds, now):
    """Redraw pada pergantian frame per fase, tanpa polling DB tambahan.

    Wave playback tetap di-refresh oleh voice_cards (workspace).
    """
    result = []
    for index, (_, lines) in enumerate(cards):
        if kinds.get(index) != 'status':
            continue
        kind = loket_animation_kind(lines)
        if kind in LOKET_FRAME_SECONDS:
            result.append((index, kind, int(now / LOKET_FRAME_SECONDS[kind])))
    return tuple(result)


def loket_monitor_card(title, lines, width, *, accent='class:rule',
                       number_reveal=None, voice_wave=None, voice_pending=None,
                       motion_time=None, scan_step=None):
    """Original UI: nomor, kategori, SATU fase, SATU indikator, footer petugas.

    Slot vertikal fase selalu sama agar perubahan status tidak menggeser menu.
    Metadata aktivitas tetap disimpan untuk halaman rincian, tidak memenuhi card.
    """
    inner = width - 2
    margin = 2 if width >= 12 else (1 if width >= 5 else 0)
    available = max(1, inner - 2 * margin)
    first, *notes = lines
    parts = first.split(' · ', 3)
    active = len(parts) >= 3 and bool(re.fullmatch(r'\d{3,}', parts[0]))
    status = parts[2] if active else ''
    detail = parts[3] if active and len(parts) > 3 else ''
    rows = [[(accent, '┌' + '─' * inner + '┐')]]

    def centered(text, tone='class:muted', *, indicator=False):
        # Indikator fase selalu satu baris agar frame panjang tidak mengubah
        # tinggi card/menu ketika terminal menyempit.
        pieces = [clip(text, available)] if indicator else wrap_cells(text, available)
        for piece in pieces:
            rows.append([(accent, '│'), (tone, ' ' * margin + pad(piece, available, 'center') + ' ' * margin), (accent, '│')])

    for part in wrap_cells(title, available):
        centered(part, 'class:muted')

    if active:
        centered(number_reveal or parts[0], 'class:art')
        centered(parts[1], 'class:warning' if parts[1] == 'PRIORITAS' else 'class:number')
        phase, static_indicator, animation, tone = _loket_phase(status, detail)
        centered(phase, tone)
        # Satu indikator animasi per fase; tanpa uraian panjang.
        centered(_loket_animation_frame(voice_wave, animation, motion_time=motion_time)
                 or static_indicator or ' ', tone, indicator=True)
    else:
        # Kesiapan diambil dari state attendance & keaktifan fasilitas,
        # bukan disimpulkan sekadar karena nomor aktif kosong.
        ready = 'Kesiapan: SIAP' in notes
        centered('—', 'class:art')
        centered(' ', 'class:muted')  # slot kategori tetap untuk simetri.
        centered('SIAP MELAYANI' if ready else 'BELUM SIAP',
                 'class:success' if ready else 'class:warning')
        centered(_loket_animation_frame(voice_wave,
                                         'ready_rails' if ready else 'unready_fade',
                                         motion_time=motion_time),
                 'class:success' if ready else 'class:muted', indicator=True)

    rows.append([(accent, '├' + '─' * inner + '┤')])
    footer = [x for x in notes if not x.startswith(('Aktivitas: ', 'Durasi: ', 'Kesiapan: '))]
    for item in footer:
        tone = ('class:success' if item == 'Fasilitas aktif' else
                'class:error' if item == 'Fasilitas nonaktif' else
                'class:warning' if item.startswith('KLAIM TANGGAL LAMA') else
                value_style(item.rsplit(' · ', 1)[-1]))
        centered(item, tone)
    rows.append([(accent, '└' + '─' * inner + '┘')])
    return rows


def make_card(title, lines, width, *, kind='center', accent='class:rule', changed=False, phase=0, number_reveal=None, voice_wave=None, voice_pending=None, scan_step=None, motion_time=None):
    """Baris berupa fragmen berwarna. Border terpisah dari teks."""
    if kind == 'status' and lines and any(x.startswith('Aktivitas: ') for x in lines[1:]):
        return loket_monitor_card(title, lines, width, accent=accent,
                                  number_reveal=number_reveal, voice_wave=voice_wave,
                                  voice_pending=voice_pending, scan_step=scan_step,
                                  motion_time=motion_time)
    inner=width-2; margin=2 if width>=12 else 1; available=max(1,inner-2*margin)
    rows=[]
    def border(top):
        a,b=('┌','┐') if top else ('└','┘')
        # Sweep terbatas pada card berubah; tanpa mengubah lebar.
        if top and changed and inner>=5:
            pos=min(inner-3,max(0,int(phase*(inner-3))))
            return [(accent,a+'─'*pos),('class:art','━━━'),(accent,'─'*(inner-pos-3)+b)]
        return [(accent,a+'─'*inner+b)]
    def line(text, style='', align='center'):
        rows.append([(accent,'│'),(style,' '*margin+pad(text,available,align)+' '*margin),(accent,'│')])
    rows.append(border(True))
    for part in wrap_cells(title,available):line(part,'class:muted')
    if kind=='status' and lines:
        # Reserve matching slots for active and idle counters.
        first,*remaining=lines
        parts=first.split(' · ',3)
        active=bool(re.match(r'^\d{3,}$',parts[0]))
        number=number_reveal or (parts[0] if active else '—')
        if active and changed:
            cut=min(len(number),max(1,int(phase*len(number)*3)))
            space=available-get_cwidth(number)
            rows.append([(accent,'│'),('', ' '*(margin+space//2)),('class:art',number[:cut]),('class:title',number[cut:]),('', ' '*(margin+space-space//2)),(accent,'│')])
        else:line(number,'class:art')
        line(parts[1] if active and len(parts)>1 else '—', 'class:warning' if active and len(parts)>1 and parts[1]=='PRIORITAS' else 'class:number')
        state=parts[2] if active and len(parts)>2 else first
        state_style='class:warning' if active and state=='DIPANGGIL' else 'class:success' if active and state=='DILAYANI' else 'class:muted'
        # Workspace lama mengirim frame WAVES untuk card yang dianimasikan.
        # Jika substatus menyatakan TTS pending/proses, UBAH frame ke titik.
        # Jangan tampilkan waveform seolah playback telah terverifikasi.
        pending_tts=(active and state=='DIPANGGIL' and len(parts)>3 and
                     parts[3].startswith(('Menunggu giliran pengumuman', 'Audio sedang diproses')))
        marker=(voice_pending or _tts_pending_dot(voice_wave) if pending_tts else voice_wave)
        if active and state=='DIPANGGIL' and marker:
            tone='class:warning' if pending_tts else 'class:number'
            contents=state+'  '+marker
            if get_cwidth(contents)<=available:
                left=(available-get_cwidth(contents))//2
                right=available-get_cwidth(contents)-left
                rows.append([(accent,'│'),('', ' '*(margin+left)),
                             (state_style,state),('', '  '),(tone,marker),
                             ('', ' '*(right+margin)),(accent,'│')])
            else:
                line(state,state_style)
                for part in wrap_cells(marker,available):line(part,tone)
        else:line(state,state_style)
        if active and len(parts)>3:
            detail=parts[3]
            tone=('class:success' if detail.startswith(('✓ ', 'Pendaftaran aktif')) else
                  'class:error' if detail=='Pengumuman suara gagal' else
                  'class:warning' if detail.startswith(('Klaim tanggal lama','Pengumuman suara dilewati',
                                                       'Audio sedang diproses','Menunggu giliran')) else 'class:muted')
            for part in wrap_cells(detail,available):line(part,tone)
        rows.append([(accent,'├'+'─'*inner+'┤')])
        for text in remaining:
            tone='class:warning' if text.startswith('KLAIM TANGGAL LAMA') else value_style(text.rsplit(' · ',1)[-1]) or ('class:success' if text=='Fasilitas aktif' else 'class:error' if text=='Fasilitas nonaktif' else '')
            for part in wrap_cells(text,available):line(part,tone)
    elif kind=='info':
        rows.append([(accent,'│'),('class:rule',' '*margin+'─'*available+' '*margin),(accent,'│')])
        pairs=[s.split(': ',1) for s in lines if ': ' in s]
        label_width=min(max([get_cwidth(p[0]) for p in pairs]+[0]),max(1,available//2-2))
        for text in lines:
            if ': ' in text and available>=16:
                key,value=text.split(': ',1)
                keys=wrap_cells(key,label_width)
                tail=wrap_cells(value,available-label_width-3)
                for j in range(max(len(keys),len(tail))):
                    part=tail[j] if j<len(tail) else ''
                    rows.append([(accent,'│'),('class:muted',' '*margin+pad(keys[j] if j<len(keys) else '',label_width)+(' : ' if j==0 else '   ')),(value_style(value),pad(part,available-label_width-3)+' '*margin),(accent,'│')])
                continue
            for part in wrap_cells(text,available):line(part,align='left')
    elif kind=='queue':
        # The numbered list is padded as one block, not centered row by row.
        entries=[s for s in lines if re.match(r'^\d+\. ',s)]
        block=min(available,max([get_cwidth(s) for s in entries]+[0]))
        for text in lines:
            if text in entries and get_cwidth(text)<=available:
                offset=max(0,(available-block)//2)
                line(' '*offset+pad(text,block),'class:warning' if 'PRIORITAS' in text else 'class:number','left')
            else:
                for part in wrap_cells(text,available):line(part,'class:muted')
    elif kind=='stats':
        # Metric label/value pair; only known presentation cards use this kind.
        pairs=[re.fullmatch(r'(.*) (\d+(?:/\d+)?)',text) for text in lines]
        for text,pair in zip(lines,pairs):
            if pair and get_cwidth(text)<=available:
                key,val=pair.groups();n=available-get_cwidth(val)
                tone='class:number'
                if '/' in val:
                    a,b=map(int,val.split('/'))
                    tone='class:muted' if b==0 else 'class:success' if a==b else 'class:warning'
                elif key=='Selesai':tone='class:success'
                rows.append([(accent,'│'),('', ' '*margin+pad(key,n)),(tone,val+' '*margin),(accent,'│')])
            else:
                for part in wrap_cells(text,available):line(part,'class:muted')
    else:
        for j,text in enumerate(lines):
            style='class:success' if kind=='feedback' else 'class:warning' if kind=='alert' else 'class:number' if kind=='metric' and j==0 else value_style(text)
            for part in wrap_cells(text,available):line(part,style,'left' if kind in ('alert','literal') else 'center')
    rows.append(border(False))
    return rows


def equal_height(rows, height, width, accent='class:rule'):
    # Extending a divided card must continue the internal vertical lines.
    bottom=''.join(t for _,t in rows[-1])
    blank=[(accent,'│'),('', ' '*(width-2)),(accent,'│')]
    if '┴' in bottom:
        blank=[(accent if c in '└┴┘' else '', '│' if c in '└┴┘' else ' ') for c in bottom]
    return rows[:-1]+[blank]*(height-len(rows))+rows[-1:]


def table_columns(columns, width, gap=2):
    """Kolom (key,label,ideal,minimum,optional). Buang hanya kolom opsional."""
    cols=list(columns)
    def needed():return sum(c[3] for c in cols)+gap*max(0,len(cols)-1)
    while needed()>width and any(c[4] for c in cols):
        idx=next(i for i in range(len(cols)-1,-1,-1) if cols[i][4]);cols.pop(idx)
    if needed()>width:return []
    sizes=[c[3] for c in cols];rest=width-needed()
    for i,c in enumerate(cols):
        extra=min(rest,max(0,c[2]-sizes[i]));sizes[i]+=extra;rest-=extra
    return [(c[0],c[1],n) for c,n in zip(cols,sizes)]


def metric_card(title, metrics, notes, width, *, accent='class:rule', deltas=None, phase=0):
    """Satu border, pembagian sel tetap, fallback ringkas tanpa kehilangan nilai."""
    deltas=deltas or {}
    inner=width-2
    def full(text,style=''):
        return [(accent,'│'),(style,pad(text,inner,'center')),(accent,'│')]
    rows=[[(accent,'┌'+'─'*inner+'┐')]]
    rows.extend(full(s,'class:muted') for s in wrap_cells(title,inner))
    count=len(metrics)
    if inner<6:
        return make_card(title,[f'{key}: {val}' for key,val,_ in metrics]+list(notes),width)
    if not count or inner-count+1 < count*max(12,max((get_cwidth(k) for k,_,_ in metrics),default=0)):
        rows.append([(accent,'├'+'─'*inner+'┤')])
        label_width=min(max([get_cwidth(k) for k,_,_ in metrics]+[1]),max(1,(inner-3)//2))
        value_width=max(1,inner-label_width-3)
        for key,val,tone in metrics:
            d=deltas.get(key); keys=wrap_cells(key,label_width); vals=wrap_cells(val,value_width)
            for i in range(max(len(keys),len(vals))):
                rows.append([(accent,'│'),('class:muted',pad(keys[i] if i<len(keys) else '',label_width)+(' : ' if i==0 else '   ')),(tone,pad(vals[i] if i<len(vals) else '',value_width,'right')),(accent,'│')])
            rows.append(full(f'{d:+d}' if d else '', 'class:success'))
        for note in notes:rows.extend(full(s,'class:muted') for s in wrap_cells(note,inner))
        rows.append([(accent,'└'+'─'*inner+'┘')]);return rows
    base,extra=divmod(inner-count+1,count)
    sizes=[base+(i<extra) for i in range(count)]
    def joint(a,b,c):return [(accent,a+b.join('─'*n for n in sizes)+c)]
    def cells(values,styles):
        result=[(accent,'│')]
        for i,(text,style,n) in enumerate(zip(values,styles,sizes)):
            result.extend([(style,pad(text,n,'center')),(accent,'│')])
        return result
    rows.append(joint('├','┬','┤'))
    rows.append(cells([k.upper() for k,_,_ in metrics],['class:muted']*count))
    rows.append(cells(['']*count,['']*count))
    rows.append(cells([str(v) for _,v,_ in metrics],[tone for _,_,tone in metrics]))
    rows.append(cells([f'{deltas[k]:+d}' if deltas.get(k) else '' for k,_,_ in metrics],['class:success']*count))
    # Sweep on a reserved line, confined to the changed metric.
    sweep=[]
    for (k,_,_),n in zip(metrics,sizes):
        pos=int(max(0,min(1,phase))*(n-3));sweep.append(' '*pos+'━━━' if deltas.get(k) else '')
    result=[(accent,'│')]
    for text,n in zip(sweep,sizes): result.extend([('class:art',pad(text,n)),(accent,'│')])
    rows.append(result)
    if notes:
        rows.append(joint('├','┴','┤'))
        for note in notes:rows.extend(full(s,'class:muted') for s in wrap_cells(note,inner))
        rows.append([(accent,'└'+'─'*inner+'┘')])
    else:rows.append(joint('└','┴','┘'))
    return rows


def compact_metric_card(title, metrics, notes, width, *, accent='class:rule', columns=2):
    """Ringkas: satu baris per kelompok metrik, tanpa slot animasi kosong."""
    inner=width-2
    def line(text,style='class:muted'):
        return [(accent,'│'),(style,pad(text,inner,'center')),(accent,'│')]
    rows=[[(accent,'┌'+'─'*inner+'┐')]]
    rows.extend(line(s) for s in wrap_cells(title,inner))
    rows.append([(accent,'├'+'─'*inner+'┤')])
    widest=max((get_cwidth(str(k))+get_cwidth(str(v))+3 for k,v,_ in metrics),default=1)
    n=max(1,min(columns,len(metrics) or 1,(inner+2)//(widest+2)))
    cell=(inner-2*(n-1))//n
    for start in range(0,len(metrics),n):
        group=metrics[start:start+n]
        blocks=[]
        for key,val,tone in group:
            val=str(val); vw=get_cwidth(val)
            if vw+3>=cell:
                blocks.append([[(tone,pad(s,cell,'right'))] for s in wrap_cells(f'{key}: {val}',cell)])
            else:
                lw=cell-vw-2
                blocks.append([[('class:muted',pad(s,lw)),('', '  '),(tone,pad(val if j==0 else '',vw,'right'))] for j,s in enumerate(wrap_cells(key,lw))])
        for j in range(max(map(len,blocks))):
            fragments=[(accent,'│')]
            for i,b in enumerate(blocks):
                if i:fragments.append(('', '  '))
                fragments.extend(b[j] if j<len(b) else [('', ' '*cell)])
            used=len(blocks)*cell+2*(len(blocks)-1)
            fragments.extend([('', ' '*(inner-used)),(accent,'│')]);rows.append(fragments)
    for note in notes: rows.extend(line(s) for s in wrap_cells(note,inner))
    rows.append([(accent,'└'+'─'*inner+'┘')]);return rows


def calendar_card(title, lines, width, *, accent='class:rule'):
    """Tanggal dan simbol di kolom tetap; dua kelompok pada terminal sempit."""
    inner=width-2
    if inner<5:return make_card(title,lines,width,kind='literal',accent=accent)
    def line(text):return [(accent,'│'),('class:muted',pad(text,inner,'center')),(accent,'│')]
    rows=[[(accent,'┌'+'─'*inner+'┐')],*[line(s) for s in wrap_cells(title,inner)]]
    symbols={'Konflik':('×','class:error'),'Perlu dibuat':('!','class:warning'),'Dilewati':('○','class:muted'),'Sudah ada':('✓','class:success'),'Tidak ada pola':('—','class:muted')}
    items=[]
    for text in lines:
        day,state=text.split(': ',1)
        sym,tone=next((v for k,v in symbols.items() if k in state),('?', 'class:warning'))
        items.append((day,sym,tone))
    columns=max(1,min(7,inner//6))
    previous=set()
    def joint(above,below):
        return [(accent,'├'+''.join('┼' if i in above and i in below else '┴' if i in above else '┬' if i in below else '─' for i in range(inner))+'┤')]
    for start in range(0,len(items),columns):
        group=items[start:start+columns];n=len(group);base,rem=divmod(inner-(n-1),n)
        widths=[base+(i<rem) for i in range(n)]
        positions={sum(widths[:i])+i-1 for i in range(1,n)}
        rows.append(joint(previous,positions));previous=positions
        for idx in (0,1):
            fragments=[(accent,'│')]
            for i,(day,sym,tone) in enumerate(group):
                if i:fragments.append((accent,'│'))
                fragments.append((tone if idx else 'class:muted',pad(sym if idx else day,widths[i],'center')))
            fragments.append((accent,'│'));rows.append(fragments)
    rows.append(joint(previous,set()))
    for note in ('✓ Sudah ada · ! Perlu dibuat · × Konflik','○ Dilewati · — Tidak ada pola'):
        rows.extend(line(s) for s in wrap_cells(note,inner))
    rows.append([(accent,'└'+'─'*inner+'┘')]);return rows
