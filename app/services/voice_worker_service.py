"""Orkestrasi pemutaran event TTS; hanya berjalan di terminal worker suara."""
from __future__ import annotations

from ..utils.tts_engine import VoiceEngineError, PersistentPiperVoiceEngine
from ..utils.child_voice_engine import PersistentChildVoiceEngine
from ..repositories import tts_repo as repo
from .voice_service import VoiceValidationError, announcement_for


def process_one(connection, engine, *, on_event=None) -> str:
    """Proses satu event; status GAGAL tidak diulang otomatis."""
    event = repo.oldest_pending(connection)
    if event is None:
        connection.commit()
        return "idle"

    event_id = int(event["tts_event_id"])
    if not event["relevant"]:
        repo.mark_finished(connection, event_id, "DILEWATI", "Panggilan tidak aktif/terbaru")
        connection.commit()
        return "skipped"

    try:
        announcement = announcement_for(event)
    except VoiceValidationError:
        repo.mark_finished(connection, event_id, "GAGAL", "Data lokasi/nomor tidak valid")
        connection.commit()
        return "failed"
    # Volume nol berarti pengumuman sengaja tidak terdengar, bukan sukses suara.
    if isinstance(engine, (PersistentPiperVoiceEngine, PersistentChildVoiceEngine)) and getattr(getattr(engine, 'config', None), 'volume', None) == 0:
        repo.mark_finished(connection, event_id, "DILEWATI", "Volume pengumuman 0%; gunakan panggilan manual")
        connection.commit()
        return "skipped"
    repo.mark_processing(connection, event_id)
    connection.commit()  # Jangan tahan transaksi sepanjang sintesis/pemutaran audio.

    try:
        if not repo.is_current_call(connection, event_id):
            repo.mark_finished(connection, event_id, "DILEWATI", "Panggilan sudah tidak aktif")
            connection.commit()
            return "skipped"
        connection.commit()
        if on_event is not None: on_event(event_id)
        if isinstance(engine, (PersistentPiperVoiceEngine, PersistentChildVoiceEngine)):
            def before_play():
                current = repo.is_current_call(connection, event_id)
                connection.commit()
                return current
            preview = engine.preview_patient if isinstance(engine,PersistentChildVoiceEngine) else engine.preview
            if not preview(announcement, before_play):
                repo.mark_finished(connection, event_id, "DILEWATI", "Panggilan berubah sebelum playback")
                connection.commit()
                return "skipped"
        else:
            engine.speak(announcement)
    except VoiceEngineError as exc:
        repo.mark_finished(connection, event_id, "GAGAL", str(exc)[:240])
        connection.commit()
        return "failed"
    finally:
        if on_event is not None: on_event(None)
    repo.mark_finished(connection, event_id, "DIPUTAR")
    connection.commit()
    return "played"
