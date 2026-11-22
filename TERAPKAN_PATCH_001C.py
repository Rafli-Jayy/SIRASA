"""Installer aman UI-LATENCY-001C-A: hanya lima file source yang dimodifikasi.

Jalankan dari root proyek SIRASA setelah mengekstrak ZIP. Seluruh file sumber
harus cocok dengan baseline GitHub main yang telah diperiksa; jika berbeda,
installer membatalkan seluruh perubahan tanpa menghapus perubahan lokal.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
from datetime import datetime
import shutil
import sys

ROOT = Path(__file__).resolve().parent
EXPECTED = {
    "app/ui/admin_workspace.py": "aa1cf47aea601987dc4517acbd65f3f39ad7d802",
    "app/ui/loket_workspace.py": "a7f134e0a575a34c9d6bd13ecd2980dcc606b7a1",
    "app/repositories/loket_repo.py": "9a71772e7aacd236a8c7f9dc88097e6cf5c724be",
    "app/repositories/poli_repo.py": "5fd80d9225d198e20eadd4ceca9d11ee43e08420",
    "app/repositories/admin_repo.py": "fbb61d6e6fdf5a0fe9fa79384d81de8048f1f3b4",
}


def blob_sha(content: bytes) -> str:
    return hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()


def once(text: str, old: str, new: str, filename: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"{filename}: anchor berubah/tidak unik ({count}), patch dibatalkan")
    return text.replace(old, new, 1)


def update_ui_admin(s: str) -> str:
    n = "app/ui/admin_workspace.py"
    s = once(s, "from .auth_workspace import safe_text\n",
             "from .auth_workspace import safe_text\nfrom ..realtime import ChangeSignal, listen_changes\n", n)
    s = once(s, "        self.interval = interval\n",
             "        self.interval = interval\n        self._realtime = ChangeSignal()\n", n)
    s = once(s, "        async def poll():\n            while True:\n                # Khusus monitoring Loket",
             "        async def poll():\n            seen = self._realtime.version\n            while True:\n                # Khusus monitoring Loket", n)
    s = once(s, "                await asyncio.sleep(delay)\n                updated=await asyncio.to_thread(load)",
             "                seen = await self._realtime.wait(seen, delay)\n                updated=await asyncio.to_thread(load)", n)
    s = once(s, "            self.app.create_background_task(flow())\n            if self.motion.enabled:",
             "            self.app.create_background_task(flow())\n            self.app.create_background_task(listen_changes(self._realtime))\n            if self.motion.enabled:", n)
    return s


def update_ui_loket(s: str) -> str:
    n = "app/ui/loket_workspace.py"
    s = once(s, "from ..services.voice_call_service import speaker_label\n",
             "from ..services.voice_call_service import speaker_label\nfrom ..realtime import ChangeSignal, listen_changes\n", n)
    s = once(s, "        self.interval = interval\n",
             "        self.interval = interval\n        self._realtime = ChangeSignal()\n", n)
    s = once(s, "        async def poll():\n            while True:\n                delay = voice_refresh_delay",
             "        async def poll():\n            seen = self._realtime.version\n            while True:\n                delay = voice_refresh_delay", n)
    s = once(s, "                await asyncio.sleep(delay)\n                updated = await asyncio.to_thread(load)",
             "                seen = await self._realtime.wait(seen, delay)\n                updated = await asyncio.to_thread(load)", n)
    s = once(s, "            self.app.create_background_task(flow())\n\n        return self.app.run(pre_run=start)",
             "            self.app.create_background_task(flow())\n            self.app.create_background_task(listen_changes(self._realtime))\n\n        return self.app.run(pre_run=start)", n)
    return s


def update_repo(s: str, *, scope: str, filename: str) -> str:
    s = once(s, "from typing import Any\n",
             "from typing import Any\nfrom ..realtime import publish_change\n", filename)
    if scope == "LOKET":
        anchor = "                    (user_id, action, entity, entity_id, reason))\n\n\ndef queue_summary"
        replacement = "                    (user_id, action, entity, entity_id, reason))\n    publish_change(connection, 'LOKET')\n\n\ndef queue_summary"
    elif scope == "POLI":
        anchor = "                    \"VALUES (%s,%s,%s,%s,%s)\", (user_id,action,entity,entity_id,reason))\n"
        replacement = anchor + "    publish_change(connection, 'POLI')\n"
    else:
        anchor = "            (user_id, action, entity_name, entity_id, reason))\n"
        replacement = anchor + "    publish_change(connection, 'ADMIN')\n"
    s = once(s, anchor, replacement, filename)
    return s


TRANSFORMS = {
    "app/ui/admin_workspace.py": update_ui_admin,
    "app/ui/loket_workspace.py": update_ui_loket,
    "app/repositories/loket_repo.py": lambda s: update_repo(s, scope="LOKET", filename="loket_repo.py"),
    "app/repositories/poli_repo.py": lambda s: update_repo(s, scope="POLI", filename="poli_repo.py"),
    "app/repositories/admin_repo.py": lambda s: update_repo(s, scope="ADMIN", filename="admin_repo.py"),
}


def prepare(root: Path) -> dict[str, bytes]:
    if not (root / "app/realtime.py").is_file():
        raise ValueError("Ekstrak seluruh isi ZIP ke root SIRASA terlebih dahulu (app/realtime.py tidak ada).")
    result = {}
    for name, expected in EXPECTED.items():
        path = root / name
        if not path.is_file():
            raise ValueError(f"File source tidak ditemukan: {name}")
        raw = path.read_bytes()
        if blob_sha(raw) != expected:
            raise ValueError(f"{name}: berbeda dari baseline GitHub. Tidak ada file diubah. Review/rebase dulu.")
        altered = TRANSFORMS[name](raw.decode("utf-8"))
        compile(altered, str(path), "exec")
        result[name] = altered.encode("utf-8")
    compile((root / "app/realtime.py").read_bytes(), "app/realtime.py", "exec")
    return result


def install(root: Path) -> Path:
    prepared = prepare(root)  # Semua syarat harus lolos SEBELUM menulis file apapun.
    backup = root / ".sirasa_patch_backups" / ("UI_LATENCY_001C_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    for name in prepared:
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / name, target)
    try:
        for name, content in prepared.items():
            (root / name).write_bytes(content)
    except OSError:
        for name in prepared:
            shutil.copy2(backup / name, root / name)
        raise
    return backup


if __name__ == "__main__":
    try:
        backup_dir = install(ROOT)
    except (OSError, UnicodeError, ValueError, SyntaxError) as exc:
        print(f"TIDAK DIPASANG: {exc}")
        sys.exit(1)
    print("PATCH 001C-A TERPASANG DI SOURCE LOKAL (belum diuji terhadap DB/terminal asli).")
    print("Backup file lama:", backup_dir)
    print("5 file source dimodifikasi; app/realtime.py baru. Tidak ada migrasi DB.")
