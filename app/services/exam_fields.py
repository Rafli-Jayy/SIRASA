"""Pure field definitions and validation for fictional examination records."""

from decimal import Decimal, InvalidOperation
import re

# key, label, input kind. No clinical thresholds or automated diagnoses.
STEPS = (
    (
        "Anamnesis",
        (
            ("chief_complaint", "Keluhan utama *", "long"),
            ("complaint_duration", "Lama keluhan", "text"),
            ("additional_complaint", "Keluhan tambahan", "long"),
            ("medical_history", "Riwayat penyakit", "long"),
            ("allergy_status", "Status alergi", "allergy"),
            ("allergy_note", "Catatan alergi", "long"),
            ("medication_history", "Riwayat penggunaan obat", "long"),
        ),
    ),
    (
        "Pengukuran & tanda vital",
        (
            ("weight_kg", "Berat badan (kg)", "decimal"),
            ("height_cm", "Tinggi badan (cm)", "decimal"),
            ("systolic", "Sistolik (mmHg)", "integer"),
            ("diastolic", "Diastolik (mmHg)", "integer"),
            ("temperature_c", "Suhu tubuh (°C)", "decimal"),
            ("pulse", "Denyut nadi (kali/menit)", "integer"),
            ("respiratory_rate", "Frekuensi napas (kali/menit)", "integer"),
            ("spo2", "SpO₂ (%)", "decimal"),
        ),
    ),
    (
        "Pemeriksaan fisik",
        (
            ("general_condition", "Kondisi umum", "text"),
            ("physical_findings", "Temuan pemeriksaan fisik", "long"),
            ("additional_findings", "Pemeriksaan tambahan", "long"),
        ),
    ),
    (
        "Kesimpulan & diagnosis",
        (
            ("conclusion", "Kesimpulan pemeriksaan *", "long"),
            ("diagnosis_note", "Diagnosis simulasi (manual)", "long"),
            ("additional_note", "Catatan tambahan", "long"),
        ),
    ),
    (
        "Tindakan & tindak lanjut",
        (
            ("action_note", "Catatan tindakan", "long"),
            ("follow_up_kind", "Hasil pelayanan *", "outcome"),
            ("follow_up_note", "Catatan tindak lanjut", "long"),
        ),
    ),
)
ALLERGY = {
    "UNKNOWN": "Belum diketahui",
    "NONE_KNOWN": "Tidak ada alergi yang diketahui",
    "KNOWN": "Ada riwayat alergi",
}
OUTCOME = {
    "COMPLETE": "Selesai pelayanan",
    "CONTROL": "Kontrol kembali",
    "REFERRAL": "Rujukan lanjutan",
}
REQUIRED = {"chief_complaint", "conclusion", "follow_up_kind"}
ALL_FIELDS = tuple(f for _, fields in STEPS for f in fields)


class RecordError(ValueError):
    pass


def validate_step(step, values, *, complete=True):
    if type(step) is not int or not 1 <= step <= 5:
        raise RecordError("Tahap pemeriksaan tidak valid.")
    fields = STEPS[step - 1][1]
    if not isinstance(values, dict) or set(values) != {f[0] for f in fields}:
        raise RecordError("Field tidak sesuai tahap.")
    result = {}
    for key, label, kind in fields:
        raw = values[key]
        if (
            raw is not None
            and not isinstance(raw, (str, int, Decimal))
            or isinstance(raw, bool)
        ):
            raise RecordError(label + ": format tidak valid.")
        val = "" if raw is None else str(raw).strip()
        if not val:
            if complete and key in REQUIRED:
                raise RecordError(label + ": wajib diisi.")
            result[key] = None
            continue
        if kind in ("decimal", "integer"):
            if not re.fullmatch(
                (
                    r"[0-9]{1,7}(?:[.,][0-9]{1,2})?"
                    if kind == "decimal"
                    else r"[0-9]{1,7}"
                ),
                val,
            ):
                raise RecordError(label + ": masukkan angka sesuai format.")
            try:
                n = Decimal(val.replace(",", "."))
            except InvalidOperation:
                raise RecordError(label + ": angka tidak valid.") from None
            if n <= 0 or n > 9999999 or (key == "spo2" and n > 100):
                raise RecordError(label + ": nilai di luar format yang diterima.")
            result[key] = int(n) if kind == "integer" else n
        elif kind in ("allergy", "outcome"):
            options = ALLERGY if kind == "allergy" else OUTCOME
            if val not in options:
                raise RecordError(label + ": pilihan tidak valid.")
            result[key] = val
        else:
            if (
                len(val) > 2000
                or any(ord(c) < 32 and c not in "\n\t" for c in val)
                or any(127 <= ord(c) < 160 for c in val)
            ):
                raise RecordError(
                    label + ": teks terlalu panjang atau karakter tidak valid."
                )
            result[key] = val
    if (
        complete
        and step == 1
        and result["allergy_status"] == "KNOWN"
        and not result["allergy_note"]
    ):
        raise RecordError("Isi catatan alergi bila ada riwayat alergi.")
    if (
        complete
        and step == 2
        and ((result["systolic"] is None) != (result["diastolic"] is None))
    ):
        raise RecordError(
            "Isi sistolik dan diastolik bersama-sama, atau kosongkan keduanya."
        )
    return result


def validate_final(record):
    if record is None or record.get("saved_mask") != 31:
        raise RecordError("Selesaikan dan simpan kelima tahap terlebih dahulu.")
    for i, (_, fields) in enumerate(STEPS, 1):
        validate_step(i, {k: record.get(k) for k, _, _ in fields})


def display(key, value):
    if value is None:
        return "— (belum diisi)"
    return (
        ALLERGY
        if key == "allergy_status"
        else OUTCOME if key == "follow_up_kind" else {}
    ).get(value, str(value))
