"""Panggilan hanya menyebut nomor + lokasi, tanpa identitas pasien."""
import pytest

from app.services.voice_service import (
    VoiceValidationError, announce_number, announcement_for, load_voice_settings,
)


def test_zero_padded_ticket_is_read_digit_by_digit():
    assert announce_number(1) == "nol nol satu"
    assert announce_number(25) == "nol dua lima"
    assert announce_number(312) == "tiga satu dua"


@pytest.mark.parametrize("invalid", [0, -1, True, "001", None])
def test_invalid_ticket_number(invalid):
    with pytest.raises(VoiceValidationError):
        announce_number(invalid)


def test_loket_announcement_no_patient_identity():
    msg = announcement_for({"stage": "LOKET", "daily_number": 1, "counter_name": "Loket 2",
                            "full_name": "Nama Rahasia", "room_name": "Ruang Keliru"})
    assert msg == "Nomor antrean, nol nol satu. Silakan menuju Loket dua."
    assert "Rahasia" not in msg and "Keliru" not in msg


def test_poli_announcement_to_room():
    msg = announcement_for({"stage": "POLI", "daily_number": 12,
                            "room_name": "Ruang Umum 1", "counter_name": "Loket 3"})
    assert msg == "Nomor antrean, nol satu dua. Silakan menuju Ruang Umum satu."


@pytest.mark.parametrize("stage,name", [("POLI", ""), ("LOKET", None), ("X", "Ruang A")])
def test_unknown_location_or_stage_fails(stage, name):
    with pytest.raises(VoiceValidationError):
        announcement_for({"stage": stage, "daily_number": 1,
                          "counter_name": name, "room_name": name})


def test_voice_settings_support_custom_asset_location(tmp_path):
    cfg = load_voice_settings({"TTS_ASSETS_DIR": str(tmp_path), "TTS_POLL_SECONDS": "2.0"})
    assert cfg.piper.executable == tmp_path / "bin" / "piper.exe"
    assert cfg.poll_seconds == 2
    assert cfg.piper.length_scale == 1.1


@pytest.mark.parametrize("env", [
    {"TTS_POLL_SECONDS": "0"}, {"TTS_POLL_SECONDS": "xyz"},
    {"TTS_POLL_SECONDS": "31"}, {"TTS_LENGTH_SCALE": "not-a-number"},
])
def test_bad_voice_settings(env):
    with pytest.raises(VoiceValidationError):
        load_voice_settings(env)
