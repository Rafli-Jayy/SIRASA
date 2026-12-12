"""SIRASA installer: Core, auto Piper (id_ID-news_tts-medium), Sherpa, and DB setup."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

PIPER_RELEASE_URL = (
    "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip"
)
PIPER_VOICE_BASE = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/main/id/id_ID/news_tts/medium"
)
PIPER_MODEL_NAME = "id_ID-news_tts-medium.onnx"
PIPER_MODEL_JSON = "id_ID-news_tts-medium.onnx.json"
PIPER_MODEL_SHA256 = "ed8f02aa593f7af6b19acbdb8142e0da0dd72f46194eb33d38e0eb10a52597e8"

PIPER_FILES = (
    "bin/piper.exe",
    f"models/{PIPER_MODEL_NAME}",
    f"models/{PIPER_MODEL_JSON}",
)
SHERPA_NAME = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"
SHERPA_FILES = (
    "duration_predictor.int8.onnx",
    "text_encoder.int8.onnx",
    "vector_estimator.int8.onnx",
    "vocoder.int8.onnx",
    "tts.json",
    "unicode_indexer.bin",
    "voice.bin",
)
DB_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")


class InstallError(RuntimeError):
    """Instalasi atau validasi prasyarat gagal."""


def _say(msg: str) -> None:
    print(msg, flush=True)


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _tts_root(root: Path) -> Path:
    env = _parse_env(root / ".env")
    raw = env.get("TTS_ASSETS_DIR", "").strip() or "assets/tts"
    candidate = Path(raw).expanduser()
    return candidate if candidate.is_absolute() else (root / candidate)


def _venv_python(root: Path) -> Path:
    win = root / ".venv" / "Scripts" / "python.exe"
    if win.is_file():
        return win
    posix = root / ".venv" / "bin" / "python"
    if posix.is_file():
        return posix
    return win if os.name == "nt" else posix


def _copy_if_missing(src: Path, dst: Path, *, dry_run: bool, log: list[str]) -> None:
    if dst.exists():
        log.append(f"Lewati: {dst} (sudah ada)")
        return
    if dry_run:
        log.append(f"[dry-run] Salin {src} -> {dst}")
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    log.append(f"Salin: {dst}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_to(url: str, dst: Path, *, expected_sha256: str | None = None, label: str = "") -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".sirasa_dl_", dir=str(dst.parent))
    tmp_path = Path(tmp_name)
    shown = label or dst.name
    try:
        os.close(fd)
        req = urllib.request.Request(url, headers={"User-Agent": "SIRASA-Setup/1.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, tmp_path.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            last_pct = -10
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = int(done * 100 / total)
                    if pct >= last_pct + 20 or pct == 100:
                        last_pct = pct
                        _say(f"  Mengunduh {shown}: {done / 1_048_576:.1f}/{total / 1_048_576:.1f} MB ({pct}%)")
        if expected_sha256 is not None:
            actual = _sha256(tmp_path)
            if actual.lower() != expected_sha256.lower():
                raise InstallError(
                    f"File {shown} korup (SHA-256 tidak cocok). Ulangi unduhan atau pakai --mode piper --source <folder>."
                )
        os.replace(tmp_path, dst)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        tmp_path.unlink(missing_ok=True)
        raise InstallError(
            f"Gagal mengunduh {shown}: {exc}. Cek koneksi internet, atau pasang offline lewat --mode piper --source <folder>."
        ) from exc
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _extract_piper_zip(zip_path: Path, bin_dir: Path, log: list[str]) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    resolved_bin = bin_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        strip_prefix = "piper/" if names and all(n.startswith("piper/") for n in names) else ""
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = info.filename[len(strip_prefix) :] if strip_prefix else info.filename
            if not rel:
                continue
            target = (bin_dir / rel).resolve()
            if resolved_bin not in target.parents:
                raise InstallError(f"Path zip tidak aman: {info.filename}")
            if target.exists():
                log.append(f"Lewati: {target} (sudah ada)")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            log.append(f"Ekstrak: {target}")


def install_core(root: Path, *, dry_run: bool = False) -> list[str]:
    root = Path(root)
    if sys.version_info < (3, 11):
        raise InstallError(
            f"Butuh Python 3.11+, terdeteksi {sys.version_info.major}.{sys.version_info.minor}."
        )
    required = ("app/launcher.py", "requirements.txt", ".env.example")
    missing = [rel for rel in required if not (root / rel).is_file()]
    if missing:
        raise InstallError(
            f"File inti belum lengkap ({', '.join(missing)}). Pastikan dijalankan dari folder proyek SIRASA."
        )

    log: list[str] = []
    venv_dir = root / ".venv"
    py = _venv_python(root)
    if dry_run:
        log.append(f"[dry-run] Siapkan virtual environment di {venv_dir}")
        log.append(f"[dry-run] Jalankan {py} -m pip install -r requirements.txt")
        if (root / ".env").exists():
            log.append(f"Lewati: {root / '.env'} (sudah ada)")
        else:
            log.append(f"[dry-run] Salin .env.example -> {root / '.env'}")
        return log

    _say("[1/3] Menyiapkan virtual environment (.venv)...")
    if not venv_dir.exists():
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
        log.append(f"Buat: {venv_dir}")
    else:
        log.append(f"Lewati: {venv_dir} (sudah ada)")

    _say("[2/3] Memasang paket Python dari requirements.txt...")
    py = _venv_python(root)
    try:
        subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-r", str(root / "requirements.txt")], check=True)
    except subprocess.CalledProcessError as exc:
        raise InstallError(
            "Gagal memasang paket pip. Cek koneksi internet lalu jalankan ulang installer."
        ) from exc
    log.append("Pasang dependency requirements.txt")

    _say("[3/3] Menyiapkan konfigurasi .env...")
    _copy_if_missing(root / ".env.example", root / ".env", dry_run=False, log=log)
    return log


def install_piper(root: Path, src: Path | None = None, *, dry_run: bool = False) -> list[str]:
    root = Path(root)
    tts_root = _tts_root(root)
    bin_dir = tts_root / "bin"
    model_dir = tts_root / "models"
    log: list[str] = []

    if src is not None:
        src = Path(src)
        for rel in PIPER_FILES:
            if not (src / rel).is_file():
                raise InstallError(f"Bundel Piper tidak lengkap: hilang {rel}")
        dlls = sorted((src / "bin").glob("*.dll"))
        if not dlls:
            raise InstallError("Bundel Piper tidak lengkap: butuh minimal satu file .dll di bin/.")
        for item in sorted((src / "bin").rglob("*")):
            if item.is_file():
                _copy_if_missing(
                    item, bin_dir / item.relative_to(src / "bin"), dry_run=dry_run, log=log
                )
        for name in (PIPER_MODEL_NAME, PIPER_MODEL_JSON):
            _copy_if_missing(src / "models" / name, model_dir / name, dry_run=dry_run, log=log)
        return log

    model_dst = model_dir / PIPER_MODEL_NAME
    json_dst = model_dir / PIPER_MODEL_JSON
    exe_dst = bin_dir / "piper.exe"

    if dry_run:
        if not exe_dst.exists():
            log.append(f"[dry-run] Unduh {PIPER_RELEASE_URL} -> {bin_dir}")
        else:
            log.append(f"Lewati: {exe_dst} (sudah ada)")
        for name in (PIPER_MODEL_NAME, PIPER_MODEL_JSON):
            dst = model_dir / name
            if dst.exists():
                log.append(f"Lewati: {dst} (sudah ada)")
            else:
                log.append(f"[dry-run] Unduh {PIPER_VOICE_BASE}/{name} -> {dst}")
        return log

    if not exe_dst.exists():
        _say("[Piper 1/3] Mengunduh runtime Piper Windows...")
        with tempfile.TemporaryDirectory(prefix="sirasa_piper_") as tmp:
            zip_path = Path(tmp) / "piper_windows_amd64.zip"
            _download_to(PIPER_RELEASE_URL, zip_path, label="piper_windows_amd64.zip")
            _extract_piper_zip(zip_path, bin_dir, log)
    else:
        log.append(f"Lewati: {exe_dst} (sudah ada)")

    if not model_dst.exists():
        _say(f"[Piper 2/3] Mengunduh suara {PIPER_MODEL_NAME}...")
        _download_to(
            f"{PIPER_VOICE_BASE}/{PIPER_MODEL_NAME}",
            model_dst,
            expected_sha256=PIPER_MODEL_SHA256,
            label=PIPER_MODEL_NAME,
        )
        log.append(f"Unduh: {model_dst}")
    else:
        log.append(f"Lewati: {model_dst} (sudah ada)")

    if not json_dst.exists():
        _say(f"[Piper 3/3] Mengunduh konfigurasi {PIPER_MODEL_JSON}...")
        _download_to(f"{PIPER_VOICE_BASE}/{PIPER_MODEL_JSON}", json_dst, label=PIPER_MODEL_JSON)
        log.append(f"Unduh: {json_dst}")
    else:
        log.append(f"Lewati: {json_dst} (sudah ada)")

    return log


def install_sherpa(root: Path, src: Path, *, dry_run: bool = False) -> list[str]:
    root = Path(root)
    src = Path(src)
    missing = [name for name in SHERPA_FILES if not (src / name).is_file()]
    if missing:
        raise InstallError(f"Bundel Sherpa tidak lengkap: {', '.join(missing)}")
    dst_dir = _tts_root(root) / "sherpa" / SHERPA_NAME
    log: list[str] = []
    for name in SHERPA_FILES:
        _copy_if_missing(src / name, dst_dir / name, dry_run=dry_run, log=log)
    return log


def _find_psql() -> str | None:
    found = shutil.which("psql")
    if found:
        return found
    if os.name == "nt":
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
        if base.is_dir():
            for candidate in sorted(base.glob("*/bin/psql.exe"), reverse=True):
                return str(candidate)
    return None


def _run_psql(args: list[str], *, env: dict[str, str], step: str) -> str:
    res = subprocess.run(args, env=env, capture_output=True, text=True)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip().splitlines()
        detail = err[-1] if err else "periksa koneksi PostgreSQL."
        raise InstallError(
            f"Gagal saat {step}: {detail}\n"
            "Cek: (1) service PostgreSQL 18 aktif, (2) DB_HOST/DB_PORT/DB_USER/DB_PASSWORD di .env benar."
        )
    return res.stdout.strip()


def install_db(root: Path, *, with_seed: bool = False, dry_run: bool = False) -> list[str]:
    root = Path(root)
    env = _parse_env(root / ".env")
    if not env:
        raise InstallError(
            "File .env belum ada. Jalankan instalasi aplikasi dulu, lalu isi DB_PASSWORD."
        )
    db_host = env.get("DB_HOST", "localhost") or "localhost"
    db_port = env.get("DB_PORT", "5432") or "5432"
    db_name = env.get("DB_NAME", "sirasa_db") or "sirasa_db"
    db_user = env.get("DB_USER", "postgres") or "postgres"
    if not DB_IDENT_RE.fullmatch(db_name):
        raise InstallError("DB_NAME di .env hanya boleh huruf, angka, dan underscore.")
    schema_file = root / "sql" / "SIRASA_SCHEMA_FINAL.sql"
    if not schema_file.is_file():
        raise InstallError("sql/SIRASA_SCHEMA_FINAL.sql tidak ditemukan di proyek.")

    log: list[str] = []
    if dry_run:
        log.append(f"[dry-run] Pastikan database {db_name} ada di {db_host}:{db_port}")
        log.append(f"[dry-run] Impor {schema_file} jika schema sirasa belum ada")
        log.append("[dry-run] Jalankan python -m app.bootstrap_admin jika belum ada ADMIN")
        return log

    psql = _find_psql()
    if psql is None:
        raise InstallError(
            "psql tidak ditemukan. Instal PostgreSQL 18 dulu, isi DB_PASSWORD di .env, lalu ulangi."
        )
    if not env.get("DB_PASSWORD"):
        _say("Catatan: DB_PASSWORD di .env masih kosong (hanya berhasil jika PostgreSQL pakai mode trust).")

    proc_env = dict(os.environ)
    if env.get("DB_PASSWORD"):
        proc_env["PGPASSWORD"] = env["DB_PASSWORD"]

    base_args = [psql, "-U", db_user, "-h", db_host, "-p", str(db_port)]
    _say(f"[DB 1/3] Mengecek database {db_name} di {db_host}:{db_port}...")
    exists = _run_psql(
        base_args + ["-tAc", f"SELECT 1 FROM pg_database WHERE datname='{db_name}'"],
        env=proc_env,
        step="cek database",
    )
    if exists != "1":
        _run_psql(
            base_args + ["-v", "ON_ERROR_STOP=1", "-c", f'CREATE DATABASE "{db_name}";'],
            env=proc_env,
            step=f"membuat database {db_name}",
        )
        log.append(f"Buat database: {db_name}")
    else:
        log.append(f"Lewati: database {db_name} sudah ada")

    _say("[DB 2/3] Mengecek schema sirasa (40 tabel)...")
    schema_ok = _run_psql(
        base_args
        + ["-d", db_name, "-tAc", "SELECT 1 FROM information_schema.schemata WHERE schema_name='sirasa'"],
        env=proc_env,
        step="cek schema sirasa",
    )
    if schema_ok != "1":
        _run_psql(
            base_args + ["-d", db_name, "-v", "ON_ERROR_STOP=1", "-f", str(schema_file)],
            env=proc_env,
            step="impor sql/SIRASA_SCHEMA_FINAL.sql",
        )
        log.append("Impor schema: sql/SIRASA_SCHEMA_FINAL.sql")
    else:
        log.append("Lewati: schema sirasa sudah ada")

    if with_seed:
        log.extend(install_seed(root, dry_run=False))

    _say("[DB 3/3] Mengecek akun Admin pertama...")
    admin_count = _run_psql(
        base_args + ["-d", db_name, "-tAc", "SELECT count(*) FROM sirasa.users WHERE role='ADMIN'"],
        env=proc_env,
        step="cek akun ADMIN",
    )
    if admin_count == "0":
        py = _venv_python(root)
        if not py.is_file():
            raise InstallError(".venv belum ada. Jalankan instalasi aplikasi dulu sebelum bikin Admin.")
        subprocess.run([str(py), "-m", "app.bootstrap_admin"], cwd=str(root), check=True)
        log.append("Bootstrap Admin pertama selesai")
    else:
        log.append("Lewati: akun ADMIN sudah ada")
    return log


def install_seed(root: Path, *, dry_run: bool = False) -> list[str]:
    root = Path(root)
    env = _parse_env(root / ".env")
    if not env:
        raise InstallError(
            "File .env belum ada. Jalankan instalasi aplikasi dulu, lalu isi DB_PASSWORD."
        )
    db_host = env.get("DB_HOST", "localhost") or "localhost"
    db_port = env.get("DB_PORT", "5432") or "5432"
    db_name = env.get("DB_NAME", "sirasa_db") or "sirasa_db"
    db_user = env.get("DB_USER", "postgres") or "postgres"
    if not DB_IDENT_RE.fullmatch(db_name):
        raise InstallError("DB_NAME di .env hanya boleh huruf, angka, dan underscore.")
    seed_file = root / "sql" / "SIRASA_SEED_V4.sql"
    if not seed_file.is_file():
        raise InstallError("sql/SIRASA_SEED_V4.sql tidak ditemukan di proyek.")

    if dry_run:
        return [f"[dry-run] Jalankan {seed_file} pada {db_name} (dilewati jika users sudah terisi)"]

    psql = _find_psql()
    if psql is None:
        raise InstallError(
            "psql tidak ditemukan. Instal PostgreSQL 18 dulu, isi DB_PASSWORD di .env, lalu ulangi."
        )
    proc_env = dict(os.environ)
    if env.get("DB_PASSWORD"):
        proc_env["PGPASSWORD"] = env["DB_PASSWORD"]
    base_args = [psql, "-U", db_user, "-h", db_host, "-p", str(db_port), "-d", db_name]
    user_count = _run_psql(base_args + ["-tAc", "SELECT count(*) FROM sirasa.users"], env=proc_env, step="cek users")
    if user_count != "0":
        return ["Lewati: sirasa.users sudah berisi data (seed V4 tidak menimpa data)."]
    _say("[Seed] Memasang data contoh V4 (akun, poli, ruang, loket, kualifikasi dokter, shift, pasien)...")
    _run_psql(base_args + ["-v", "ON_ERROR_STOP=1", "-f", str(seed_file)], env=proc_env, step="impor sql/SIRASA_SEED_V4.sql")
    return ["Pasang seed V4: sql/SIRASA_SEED_V4.sql (admin1 / admin1_2026)"]


def check_status(root: Path) -> list[str]:
    root = Path(root)
    tts_root = _tts_root(root)
    env = _parse_env(root / ".env")
    has_env = (root / ".env").is_file()
    has_pw = bool(env.get("DB_PASSWORD", ""))
    has_venv = (root / ".venv").exists()
    piper_ok = all((tts_root / rel).is_file() for rel in PIPER_FILES)
    psql = _find_psql()

    lines = [
        f"Python               : {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        f"Virtualenv (.venv)   : {'ADA' if has_venv else 'BELUM'}",
        f"Konfigurasi (.env)   : {'ADA' if has_env else 'BELUM'} (DB_PASSWORD: {'terisi' if has_pw else 'kosong'})",
        f"PostgreSQL CLI (psql): {'ADA' if psql else 'BELUM'}",
        f"Piper ({PIPER_MODEL_NAME}): {'ADA' if piper_ok else 'BELUM'}",
        "Koneksi DB & audio   : BELUM diuji (jalankan app.voice_worker --test-voice / login aplikasi).",
    ]
    todo: list[str] = []
    if not has_venv or not has_env:
        todo.append("Pilih menu 2 untuk pasang aplikasi + Piper.")
    elif not has_pw:
        todo.append("Buka file .env lalu isi DB_PASSWORD PostgreSQL kamu.")
    if not psql:
        todo.append("Instal PostgreSQL 18 di komputer ini.")
    elif has_env and has_pw:
        todo.append("Pilih menu 4 untuk menyiapkan database & Admin pertama.")
    if not piper_ok:
        todo.append("Pilih menu 3 untuk mengunduh Piper otomatis.")
    if todo:
        lines.append("Langkah berikutnya:")
        lines.extend(f"  - {item}" for item in todo)
    return lines


def _confirm() -> bool:
    return input("Ketik YA untuk lanjut: ").strip() == "YA"


def _menu(root: Path) -> int:
    print("=== SIRASA Installer ===")
    print("1. Pasang aplikasi saja (komputer tanpa suara)")
    print("2. Pasang aplikasi + unduh Piper otomatis (id_ID-news_tts-medium)")
    print("3. Unduh / pasang Piper saja (id_ID-news_tts-medium)")
    print("4. Siapkan database & Admin pertama")
    print("5. Cek kondisi proyek & langkah berikutnya")
    choice = input("Pilih [1-5]: ").strip()
    if choice == "5":
        print("\n".join(check_status(root)))
        return 0
    if not _confirm():
        print("Dibatalkan. Tidak ada file yang diubah.")
        return 1
    if choice == "1":
        print("\n".join(install_core(root)))
        print("\nYang perlu kamu lakukan sekarang:")
        print("- Buka file .env lalu isi DB_PASSWORD PostgreSQL kamu.")
        print("- Jalankan installer lagi -> pilih 4 untuk menyiapkan database & Admin.")
    elif choice == "2":
        print("\n".join(install_core(root)))
        print("\n".join(install_piper(root)))
        print("\nYang perlu kamu lakukan sekarang:")
        print("- Pastikan PostgreSQL 18 sudah terpasang.")
        print("- Buka file .env lalu isi DB_PASSWORD PostgreSQL kamu.")
        print("- Jalankan installer lagi -> pilih 4 untuk menyiapkan database & Admin.")
    elif choice == "3":
        print("\n".join(install_piper(root)))
        print("\nUji suara dengan: .\\.venv\\Scripts\\python.exe -m app.voice_worker --test-voice")
    elif choice == "4":
        use_seed = input("Pasang data contoh V4 (13 akun, poli, ruang, loket, pasien)? [y/N]: ").strip().lower() == "y"
        print("\n".join(install_db(root, with_seed=use_seed)))
        print("\nSelesai. Jalankan SIRASA dengan: .\\.venv\\Scripts\\python.exe -m app.launcher")
    else:
        print("Pilihan tidak valid.")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Installer SIRASA")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--mode",
        choices=("client", "speaker", "piper", "sherpa", "db", "seed"),
    )
    parser.add_argument("--source", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]

    try:
        if args.check:
            print("\n".join(check_status(root)))
            return 0
        if args.mode is None:
            return _menu(root)
        if args.mode == "client":
            print("\n".join(install_core(root, dry_run=args.dry_run)))
        elif args.mode == "speaker":
            print("\n".join(install_core(root, dry_run=args.dry_run)))
            print("\n".join(install_piper(root, src=args.source, dry_run=args.dry_run)))
        elif args.mode == "piper":
            print("\n".join(install_piper(root, src=args.source, dry_run=args.dry_run)))
        elif args.mode == "sherpa":
            if args.source is None:
                raise InstallError("--source wajib untuk --mode sherpa.")
            print("\n".join(install_sherpa(root, args.source, dry_run=args.dry_run)))
        elif args.mode == "db":
            print("\n".join(install_db(root, dry_run=args.dry_run)))
        elif args.mode == "seed":
            print("\n".join(install_seed(root, dry_run=args.dry_run)))
        return 0
    except InstallError as exc:
        print(f"Gagal: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
