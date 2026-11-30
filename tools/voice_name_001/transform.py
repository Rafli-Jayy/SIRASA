"""Exact checkpoint transformations; never modify unrelated flow."""
PINS = {
    'app/services/voice_service.py': '31beb56b4d854a6befcd9e8c2f364fc3e98b8ab3',
    'app/repositories/tts_repo.py': '6ebbedf0a0c246f450714909887bb0f0e62688d5',
}


def replace_one(source, old, new):
    if source.count(old) != 1:
        raise RuntimeError('Anchor transformasi tidak unik; source tidak ditimpa.')
    return source.replace(old, new, 1)


def transform(name, raw):
    source = raw.decode('utf-8')
    if name == 'app/repositories/tts_repo.py':
        source = replace_one(source, '                 c.name AS counter_name, r.name AS room_name,\n',
            '                 c.name AS counter_name, r.name AS room_name,\n'
            '                 p.full_name AS full_name,\n')
        source = replace_one(source, '          LEFT JOIN sirasa.rooms r ON r.id=ce.room_id\n',
            '          LEFT JOIN sirasa.rooms r ON r.id=ce.room_id\n'
            "          LEFT JOIN sirasa.visits v ON qe.stage='POLI' AND v.ticket_id=t.id AND v.ended_at IS NULL\n"
            '          LEFT JOIN sirasa.patients p ON p.id=v.patient_id\n')
    elif name == 'app/services/voice_service.py':
        source = replace_one(source, 'import re\n', 'import re\nimport unicodedata\n')
        source = replace_one(source, 'def announcement_for(event: Mapping[str, object]) -> str:\n', '''def _patient_name(raw: object) -> str:
    """Only a valid fictional patient name; use number-only on invalid data."""
    if not isinstance(raw, str) or len(raw) > 120:
        return ""
    name = " ".join(unicodedata.normalize("NFC", raw).split())
    if not name or not any(ch.isalpha() for ch in name):
        return ""
    if any(not (unicodedata.category(ch)[0] in ("L", "M") or ch in " .-'’") for ch in name):
        return ""
    return name


def announcement_for(event: Mapping[str, object]) -> str:
''')
        source = replace_one(source, '    number = announce_number(event["daily_number"])\n', '''    number = announce_number(event["daily_number"])
    name = _patient_name(event.get("full_name")) if stage == "POLI" else ""
    if name:
        number = f"{number}, atas nama {name}"
''')
    else:
        raise RuntimeError('File di luar cakupan.')
    result = source.encode('utf-8')
    compile(result, name, 'exec')
    return result
