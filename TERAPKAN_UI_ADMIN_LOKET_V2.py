"""Pemasang terjaga untuk UI Admin Monitoring Loket V2 (Tahap A).

Jalankan dari root SIRASA setelah aplikasi ditutup:
    python TERAPKAN_UI_ADMIN_LOKET_V2.py

Tidak menyentuh database/.env dan tidak mengubah flow transaksi.
"""
from __future__ import annotations

import ast
from datetime import datetime
import hashlib
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT / 'PATCH_FILES'  # Source pengganti disimpan terpisah agar ekstraksi ZIP tidak menimpa file.
SOURCE_EXPECTED = {
    'app/ui/admin_monitor.py': '1b9d5109aba75a08bf92bd34f15ca48f506dd8ec',
    'app/ui/admin_components.py': '4e091b2848ce5b8d9dbb32390af3adc8ccad3248',
    'tests/test_admin_voice_status_001.py': 'fddbfc8c87eab675d56ecf3e83892d1cb99cb662',
}
REPLACEMENTS = (
    'app/ui/admin_monitor.py',
    'app/ui/admin_components.py',
    'tests/test_admin_voice_status_001.py',
)
NEW_TEST = 'tests/test_admin_monitoring_loket_v2.py'
WORKSPACE = 'app/ui/admin_workspace.py'


class PatchConflict(RuntimeError):
    """Source berbeda dari acuan; pemasangan harus dihentikan."""


def git_blob_sha(raw: bytes) -> str:
    return hashlib.sha1(b'blob ' + str(len(raw)).encode('ascii') + b'\0' + raw).hexdigest()


def once(text: str, old: str, new: str, path: str) -> str:
    if text.count(old) != 1:
        raise PatchConflict(f'Pola pada {path} tidak cocok atau sudah berubah. Tidak menimpa file.')
    return text.replace(old, new, 1)


def patch_workspace(source: str) -> str:
    """Hanya mengubah 5 bagian terlokalisasi, bukan menimpa hook 001C-A."""
    path = WORKSPACE
    source = once(source,
                  'from .admin_components import clip, pad, wrap_cells, make_card, equal_height, table_columns, value_style, metric_card, compact_metric_card, calendar_card\n\n',
                  "from .admin_components import clip, pad, wrap_cells, make_card, equal_height, table_columns, value_style, metric_card, compact_metric_card, calendar_card\n\n"
                  "# Titik bergerak berarti proses TTS, BUKAN bukti suara sudah diputar.\n"
                  "PENDING_VOICE_FRAMES = ('●·····','·●····','··●···','···●··','····●·','·····●')\n\n", path)
    source = once(source,
                  '    voice_cards: set[int] = field(default_factory=set)\n',
                  '    voice_cards: set[int] = field(default_factory=set)\n'
                  '    pending_voice_cards: set[int] = field(default_factory=set)\n', path)
    source = once(source,
                  '''                    voice_wave=(WAVES[int(now/FRAME_SECONDS) % len(WAVES)]
                                if self.motion.enabled else WAVES[0]) if n in self.page.voice_cards else None
''',
                  '''                    voice_wave=(WAVES[int(now/FRAME_SECONDS) % len(WAVES)]
                                if self.motion.enabled else WAVES[0]) if n in self.page.voice_cards else None
                    voice_pending=(PENDING_VOICE_FRAMES[int(now/.35) % len(PENDING_VOICE_FRAMES)]
                                   if self.motion.enabled else PENDING_VOICE_FRAMES[2]) if n in self.page.pending_voice_cards else None
''', path)
    source = once(source,
                  '''make_card(title,lines,card_width,kind=kind,accent=accent,changed=changed,phase=phase,number_reveal=reveal,voice_wave=voice_wave)''',
                  '''make_card(title,lines,card_width,kind=kind,accent=accent,changed=changed,phase=phase,number_reveal=reveal,voice_wave=voice_wave,voice_pending=voice_pending)''', path)
    source = once(source,
                  '''                calling=self.mode=='menu' and bool(self.page.voice_cards)
                voice_wave=WAVES[int(monotonic()/FRAME_SECONDS) % len(WAVES)] if calling else ''
''',
                  '''                calling=self.mode=='menu' and bool(self.page.voice_cards)
                pending=self.mode=='menu' and bool(self.page.pending_voice_cards)
                voice_wave=WAVES[int(monotonic()/FRAME_SECONDS) % len(WAVES)] if calling else ''
                pending_frame=int(monotonic()/.35) % len(PENDING_VOICE_FRAMES) if pending else -1
''', path)
    source = once(source,
                  ''',voice_wave)
                if key!=prev:''',
                  ''',voice_wave,pending_frame)
                if key!=prev:''', path)
    ast.parse(source, filename=path)
    return source


def plan_install(root: Path, bundle: Path) -> dict[str, bytes]:
    planned: dict[str, bytes] = {}
    for rel in REPLACEMENTS:
        target = root / rel
        payload = bundle / rel
        if not target.is_file() or not payload.is_file():
            raise PatchConflict(f'File belum tersedia: {rel}. Periksa root ZIP dan lokasi project.')
        old_raw, new_raw = target.read_bytes(), payload.read_bytes()
        old_sha = git_blob_sha(old_raw)
        if old_raw != new_raw and old_sha != SOURCE_EXPECTED[rel]:
            raise PatchConflict(f'File lokal berbeda dari acuan: {rel} ({old_sha[:12]}). Tidak ditimpa.')
        ast.parse(new_raw.decode('utf-8-sig'), filename=rel)
        planned[rel] = new_raw

    target = root / WORKSPACE
    if not target.is_file():
        raise PatchConflict(f'File tidak ditemukan: {WORKSPACE}')
    current = target.read_bytes().decode('utf-8-sig')
    if 'pending_voice_cards: set[int] = field(default_factory=set)' in current:
        # Berulang hanya diterima jika semua hook sudah lengkap.
        required = ('PENDING_VOICE_FRAMES', 'voice_pending=voice_pending', 'pending_frame)',
                    'if n in self.page.pending_voice_cards')
        if not all(x in current for x in required):
            raise PatchConflict('Patch workspace terpasang sebagian; periksa file sebelum melanjutkan.')
        updated = current
    else:
        updated = patch_workspace(current)
    planned[WORKSPACE] = updated.encode('utf-8')
    rel = NEW_TEST
    payload = bundle / rel
    if not payload.is_file():
        raise PatchConflict(f'File tes tidak ditemukan: {rel}')
    ast.parse(payload.read_text(encoding='utf-8'), filename=rel)
    current_test = root / rel
    if current_test.is_file() and current_test.read_bytes() != payload.read_bytes():
        raise PatchConflict(f'Tes lokal telah berubah: {rel}; tidak ditimpa.')
    planned[rel] = payload.read_bytes()
    return planned


def install(root: Path = ROOT, bundle: Path = BUNDLE):
    plan = plan_install(root, bundle)  # Semua verifikasi sebelum ada perubahan.
    changes = {rel: raw for rel,raw in plan.items()
               if not (root / rel).is_file() or (root / rel).read_bytes() != raw}
    if not changes:
        print('UI Admin Monitoring Loket V2 sudah terpasang (tidak ada perubahan).')
        return
    backup = root / 'BACKUP_UI_ADMIN_LOKET_V2' / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    for rel in changes:
        original = root / rel
        if original.is_file():
            archived = backup / rel
            archived.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(original, archived)
    try:
        for rel, raw in changes.items():
            dest = root / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            staged = dest.with_name(dest.name + '.sirasa_v2_stage')
            staged.write_bytes(raw)
            staged.replace(dest)
    except OSError:
        # Restore source/tes yang semula ada; hapus file baru tanpa baseline.
        for rel in changes:
            dest, archived = root / rel, backup / rel
            if archived.is_file():
                shutil.copy2(archived, dest)
            elif dest.exists():
                dest.unlink()
        raise
    print('Patch UI Admin Monitoring Loket V2 terpasang pada source lokal.')
    print('Backup:', backup)
    print('File yang diperbarui:', ', '.join(changes))
    print('Selanjutnya: python -m pytest -q tests/test_admin_monitoring_loket_v2.py tests/test_admin_voice_status_001.py')


if __name__ == '__main__':
    try:
        install()
    except (PatchConflict, SyntaxError, OSError, UnicodeDecodeError) as exc:
        print('TIDAK DIPASANG:', exc, file=sys.stderr)
        sys.exit(1)
