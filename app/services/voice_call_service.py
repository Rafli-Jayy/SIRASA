"""Status speaker pusat dan pengaman tindakan terhadap panggilan terakhir.

Pemanggil guard telah mengunci antrean & memvalidasi penugasan.
Tidak mengubah jumlah kesempatan/percobaan; konfirmasi manual diaudit.
"""
from ..repositories import tts_repo, voice_config_repo
from .voice_config_service import freshness


class VoiceActionError(ValueError):
    pass


def speaker_snapshot(conn):
    terminal = voice_config_repo.controller(conn) if voice_config_repo.available(conn) else None
    runtime = (terminal or {}).get('voice_runtime') or {}
    return {'fresh': freshness(terminal), 'phase': runtime.get('phase'),
            'event_id': runtime.get('event_id'), 'registered': bool(terminal),
            'muted': bool(runtime.get('active') and runtime['active'][2] == 0)}


def speaker_label(speaker):
    if not speaker:
        return 'muted', 'Status suara belum diketahui'
    if speaker.get('phase') == 'OFFLINE' or (speaker.get('fresh') and speaker.get('phase') == 'FAILED'):
        return 'error', 'Suara tidak tersedia'
    if not speaker.get('fresh'):
        return 'muted', 'Status suara belum diketahui'
    phase = speaker.get('phase')
    if speaker.get('muted') and phase in ('READY','READY_FALLBACK','EVENT_FAILED'):
        return 'warning', 'Suara dibisukan'
    if phase == 'PLAYING':
        return 'number', 'Suara sedang diputar'
    if phase in ('STARTING', 'WARMING', 'SYNTHESIZING'):
        return 'warning', 'Suara sedang dipersiapkan'
    if phase in ('READY', 'READY_FALLBACK', 'EVENT_FAILED'):
        return 'success', 'Suara terhubung'
    return 'muted', 'Status suara belum diketahui'


def call_snapshot(conn, row, speaker):
    event = tts_repo.latest_call_voice(conn, row['queue_id'], row['call_cycles'])
    if not event:
        return {'state': 'UNKNOWN', 'call_id': None}
    result = dict(event)
    if (event['state'] == 'DIPROSES' and speaker.get('fresh')
            and event['tts_id'] == speaker.get('event_id')):
        result['phase'] = speaker.get('phase')
    return result


def call_label(voice):
    state = voice.get('state')
    if state == 'MENUNGGU': return 'warning', 'Menunggu giliran suara'
    if state == 'DIPROSES':
        if voice.get('phase') == 'PLAYING': return 'number', 'Pengumuman sedang diputar'
        if voice.get('phase') == 'SYNTHESIZING': return 'number', 'Menyiapkan audio'
        return 'warning', 'Status audio belum pasti'
    if state == 'DIPUTAR': return 'success', 'Panggilan suara selesai'
    if state == 'GAGAL': return 'error', 'Panggilan suara gagal'
    if state == 'DILEWATI': return 'warning', 'Panggilan suara dilewati'
    return 'muted', 'Status panggilan belum diketahui'


def check_before_absence(conn, row, manual_call_id, actor, audit, expected_call_id=None):
    event = tts_repo.latest_call_voice(conn, row['queue_id'], row['call_cycles'])
    if not event:
        raise VoiceActionError('Panggilan terakhir belum dapat diverifikasi. Segarkan data.')
    if expected_call_id is not None and expected_call_id != event['call_id']:
        raise VoiceActionError('Panggilan berubah. Segarkan data.')
    if manual_call_id is not None and manual_call_id != event['call_id']:
        raise VoiceActionError('Panggilan berubah. Konfirmasi ulang dari nomor aktif.')
    if event['state'] == 'DIPUTAR':
        return
    if manual_call_id is None:
        raise VoiceActionError('Tunggu suara selesai atau konfirmasi panggilan manual jika audio bermasalah.')
    if event['state'] in ('MENUNGGU', 'DIPROSES'):
        # Tidak boleh melewati event sambil worker masih mungkin memutarnya.
        # Lock xact yang sama mencegah worker baru masuk hingga transaksi selesai.
        if not tts_repo.try_manual_speaker_lock(conn):
            raise VoiceActionError('Worker masih aktif. Tunggu giliran suara; panggilan manual belum dapat diterapkan.')
        event = tts_repo.latest_call_voice(conn, row['queue_id'], row['call_cycles'])
        if not event or event['call_id'] != manual_call_id:
            raise VoiceActionError('Panggilan berubah. Segarkan data.')
        if event['state'] == 'DIPUTAR': return
        if event['state'] in ('MENUNGGU', 'DIPROSES'):
            tts_repo.mark_finished(conn, event['tts_id'],
                                   'DILEWATI' if event['state'] == 'MENUNGGU' else 'GAGAL',
                                   'Petugas mengonfirmasi panggilan manual; worker tidak memegang lock')
    if event['state'] not in ('MENUNGGU', 'DIPROSES', 'GAGAL', 'DILEWATI', None):
        raise VoiceActionError('Status suara tidak dikenali. Segarkan data.')
    audit(conn, actor, 'VOICE_MANUAL_CALL', 'call_events', event['call_id'],
          'Petugas mengonfirmasi telah memanggil nomor secara manual')
