"""Installer patch SIRASA Refactor Flow 001.

Jalankan dari proyek yang sudah memiliki DEV-VOICE-001:
  python <folder-patch>/installer.py --check --target .
  python <folder-patch>/installer.py --apply --target .
  python <folder-patch>/installer.py --rollback --target .

Tidak menyentuh database atau .env. Menolak file lokal yang berubah.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import uuid
from datetime import datetime
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
MANIFEST = json.loads((PACKAGE / "manifest.json").read_text(encoding="utf-8"))
PATCH_ID = MANIFEST["patch_id"]


def file_hash(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_path(root: Path, relpath: str) -> Path:
    """Jangan pernah keluar dari folder proyek target."""
    child = Path(relpath)
    if child.is_absolute() or ".." in child.parts:
        raise ValueError("Path manifest tidak aman: " + relpath)
    path = (root / child).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Path manifest keluar root: " + relpath)
    return path


def inspect(target: Path):
    """Bandingkan setiap file dengan SHA baseline dan versi refactor."""
    conflicts, ready, already = [], [], []
    for item in MANIFEST["files"]:
        path = file_path(target, item["path"])
        current = file_hash(path)
        if current == item["new_sha256"]:
            already.append(item["path"])
        elif current == item["old_sha256"]:
            ready.append(item["path"])
        else:
            conflicts.append(item["path"])
    for item in MANIFEST["remove"]:
        path = file_path(target, item["path"])
        current = file_hash(path)
        if current is None:
            already.append(item["path"])
        elif current == item["old_sha256"]:
            ready.append(item["path"])
        else:
            conflicts.append(item["path"])
    return conflicts, ready, already


def check(target: Path) -> bool:
    if not (target / "app" / "main.py").is_file():
        print("ERROR: --target harus menunjuk folder proyek SIRASA yang memiliki app/main.py")
        return False
    conflicts, ready, already = inspect(target)
    print(f"Pemeriksaan {PATCH_ID} pada {target}")
    print(f"Siap diubah: {len(ready)}, sudah terpasang: {len(already)}, konflik: {len(conflicts)}")
    if conflicts:
        print("\nSTOP: Ada file yang berbeda dari baseline atau versi patch. Tidak diubah:")
        for path in conflicts:
            print(" -", path)
        print("Periksa perubahan lokal dan buat patch gabungan secara manual; jangan paksa overwrite.")
    else:
        print("Aman untuk --apply. Database, .env dan assets/tts tidak disentuh.")
    return not conflicts


def atomic_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp_" + uuid.uuid4().hex[:8])
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def restore_backup(target: Path, backup: Path, state: dict, *, safe: bool) -> None:
    for record in reversed(state["records"]):
        destination = file_path(target, record["path"])
        current = file_hash(destination)
        expected_new = record["after"]
        if safe and current != expected_new:
            raise RuntimeError(
                "Rollback ditolak: file berubah setelah patch dipasang: " + record["path"]
            )
    for record in reversed(state["records"]):
        destination = file_path(target, record["path"])
        original = backup / "originals" / record["path"]
        if record["before"] is None:
            destination.unlink(missing_ok=True)
        else:
            atomic_copy(original, destination)
    state["rolled_back"] = True
    (backup / "backup.json").write_text(json.dumps(state, indent=2), encoding="utf-8")


def apply(target: Path) -> bool:
    if not check(target):
        return False
    conflicts, ready, already = inspect(target)
    if not ready:
        print("Semua perubahan patch sudah terpasang. Tidak melakukan apa-apa.")
        return True

    # Backup di folder proyek, bukan menimpa proyek SIBIMA atau file database.
    suffix = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    backup = target / ".sirasa_patch_backups" / PATCH_ID / suffix
    backup.mkdir(parents=True, exist_ok=False)
    state = {"patch_id": PATCH_ID, "rolled_back": False, "records": []}
    # Ambil seluruh backup terlebih dahulu sehingga tidak terjadi partial backup.
    actions = [(x["path"], x["new_sha256"], False) for x in MANIFEST["files"]]
    actions += [(x["path"], None, True) for x in MANIFEST["remove"]]
    for relpath, new_hash, remove in actions:
        destination = file_path(target, relpath)
        before = file_hash(destination)
        if relpath not in ready:
            continue
        if before is not None:
            atomic_copy(destination, backup / "originals" / relpath)
        state["records"].append({
            "path": relpath,
            "before": before,
            "after": new_hash,
            "remove": remove,
        })
    (backup / "backup.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    try:
        for record in state["records"]:
            destination = file_path(target, record["path"])
            if record["remove"]:
                destination.unlink()
            else:
                source = file_path(PACKAGE, record["path"])
                atomic_copy(source, destination)
                if file_hash(destination) != record["after"]:
                    raise RuntimeError("Verifikasi SHA gagal untuk " + record["path"])
    except Exception:
        # Jika pemasangan gagal, kembalikan file awal yang sudah dicadangkan.
        restore_backup(target, backup, state, safe=False)
        raise

    print("PATCH TERPASANG. Backup:", backup)
    print("Jalankan: python -m pytest -q, lalu python -m app.main")
    return True


def rollback(target: Path) -> bool:
    base = target / ".sirasa_patch_backups" / PATCH_ID
    backups = sorted(base.glob("*/backup.json"), reverse=True) if base.exists() else []
    for item in backups:
        state = json.loads(item.read_text(encoding="utf-8"))
        if state.get("rolled_back"):
            continue
        backup = item.parent
        try:
            restore_backup(target, backup, state, safe=True)
        except RuntimeError as exc:
            print(str(exc))
            return False
        print("ROLLBACK BERHASIL. File awal dipulihkan dari", backup)
        return True
    print("Tidak ada backup yang masih aktif untuk rollback patch ini.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Pemasang refactor SIRASA yang aman")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="Periksa file tanpa perubahan")
    action.add_argument("--apply", action="store_true", help="Backup lalu pasang patch")
    action.add_argument("--rollback", action="store_true", help="Pulihkan backup terakhir")
    parser.add_argument("--target", default=".", help="Folder proyek SIRASA saat ini")
    args = parser.parse_args()
    target = Path(args.target).resolve()
    try:
        if args.check:
            return 0 if check(target) else 2
        if args.apply:
            return 0 if apply(target) else 2
        return 0 if rollback(target) else 2
    except (OSError, ValueError, RuntimeError) as exc:
        print("ERROR:", exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
