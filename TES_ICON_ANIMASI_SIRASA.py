"""Katalog ikon dan tes animasi CLI SIRASA (mandiri, tanpa database/dependensi).

Jalankan:
    python TES_ICON_ANIMASI_SIRASA.py
    python TES_ICON_ANIMASI_SIRASA.py --static
    python TES_ICON_ANIMASI_SIRASA.py --seconds 1

Demo murni visual; tidak memutar atau membaca status audio sungguhan.
"""
from __future__ import annotations

import argparse
import os
import sys
import time


ICONS = {
    "SUARA / AUDIO": [
        ("🔊", "Speaker aktif"), ("🔉", "Speaker sedang"),
        ("🔈", "Speaker pelan"), ("🔇", "Tanpa suara"),
        ("📢", "Pengeras suara"), ("📣", "Megafon"),
        ("🎙", "Mikrofon"), ("🎤", "Mikrofon"),
        ("🎧", "Headset"), ("♪", "Nada"), ("♫", "Dua nada"),
        ("♬", "Not musik"), ("◖", "Simbol speaker"),
        ("◉", "Titik aktif"), ("▶", "Play"),
        ("⏸", "Pause"), ("⏹", "Stop"),
    ],
    "STATUS": [
        ("✓", "Berhasil"), ("✔", "Selesai"),
        ("✕", "Batal"), ("⚠", "Peringatan"),
        ("⏳", "Proses"), ("◌", "Menunggu"),
        ("●", "Aktif"), ("○", "Tidak aktif"),
        ("◆", "Penanda"), ("◇", "Penanda kosong"),
        ("ℹ", "Informasi"), ("⟳", "Muat ulang"),
    ],
    "MENU / NAVIGASI": [
        ("⌂", "Beranda"), ("⚙", "Pengaturan"),
        ("☰", "Menu"), ("❯", "Pilih"),
        ("›", "Lanjut"), ("◀", "Kembali"),
        ("↑", "Naik"), ("↓", "Turun"),
        ("↩", "Kembali"), ("⌕", "Cari"),
        ("⊕", "Tambah"), ("✎", "Edit"),
    ],
    "LAYANAN": [
        ("🏥", "Rumah sakit"), ("🩺", "Dokter"),
        ("💊", "Obat"), ("🚑", "Ambulans"),
        ("🎫", "Tiket antrean"), ("📋", "Pendaftaran"),
        ("🖨", "Cetak"), ("📅", "Jadwal"),
    ],
}


# Setiap item berisi beberapa frame yang berganti, bukan sekadar tulisan statis.
ANIMATIONS = [
    ("Audio Wave", ["▂▄▆█▆▄▂", "▄▆█▆▄▂▄", "▆█▆▄▂▄▆", "█▆▄▂▄▆█"]),
    ("Equalizer", ["▁▃▇▄▂▆▃", "▃▆▂▇▄▁▅", "▅▂█▃▆▄▁", "▂▇▄▅▁█▃"]),
    ("Center Wave", ["▁▃▆█▆▃▁", "▂▄▇█▇▄▂", "▁▂▄▆▄▂▁", "▂▅▆█▆▅▂"]),
    ("Double Peak", ["▁▄█▅▁▅█▄▁", "▂▆▇▃▁▃▇▆▂", "▁▃▆█▂█▆▃▁", "▁▅█▄▂▄█▅▁"]),
    ("Stereo Wave", ["▂▄█▄▂ ▂▄█▄▂", "▄█▄▂▄ ▄▂▄█▄", "█▄▂▄█ █▄▂▄█", "▄▂▄█▄ ▄█▄▂▄"]),
    ("Moving Wave", ["▁▂▄▆█▆▄▂▁", "▂▄▆█▆▄▂▁▁", "▄▆█▆▄▂▁▁▂", "▆█▆▄▂▁▁▂▄"]),
    ("Dot Wave", ["● · · · · · ·", "· ● · · · · ·", "· · ● · · · ·", "· · · ● · · ·", "· · · · ● · ·", "· · · · · ● ·", "· · · · · · ●"]),
    ("Dot Pulse", ["· · ○ · ·", "· ○ ◉ ○ ·", "○ ◉ ● ◉ ○", "· ○ ◉ ○ ·"]),
    ("Spinner", ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]),
    ("Rotating Circle", ["◐", "◓", "◑", "◒"]),
    ("Speaker Pulse", ["◖      ", "◖)     ", "◖))    ", "◖)))   "]),
    ("Scanner", ["━━────────", "─━━───────", "──━━──────", "───━━─────", "────━━────", "─────━━───", "──────━━──", "───────━━─", "────────━━"]),
    ("Pulse Blocks", ["▪ ▪ ▪ ▪ ▪", "▪ ▰ ▪ ▪ ▪", "▪ ▪ ▰ ▪ ▪", "▪ ▪ ▪ ▰ ▪", "▪ ▪ ▪ ▪ ▰"]),
    ("Moving Arrow", ["❯ › › › ›", "› ❯ › › ›", "› › ❯ › ›", "› › › ❯ ›", "› › › › ❯"]),
    ("Minimal Line", ["━━  ━━━  ━", "━  ━━━━ ━━", "━━━ ━  ━━━", "━  ━━━  ━━"]),
    ("Bouncing Dot", ["● · · · · · ·", "· ● · · · · ·", "· · ● · · · ·", "· · · ● · · ·", "· · · · ● · ·", "· · · · · ● ·", "· · · · · · ●", "· · · · · ● ·", "· · · · ● · ·", "· · · ● · · ·", "· · ● · · · ·", "· ● · · · · ·"]),
    ("Growing Bars", ["▁ ▂ ▄ ▆ █", "▂ ▄ ▆ █ ▁", "▄ ▆ █ ▁ ▂", "▆ █ ▁ ▂ ▄", "█ ▁ ▂ ▄ ▆"]),
    ("Signal Pulse", ["▁▁▃▅█▅▃▁▁", "▁▃▅█▅▃▁▁▁", "▃▅█▅▃▁▁▁▁", "▅█▅▃▁▁▁▁▃"]),
]


def setup_windows_console() -> None:
    """Aktifkan encoding UTF-8 bila stdout mendukungnya."""
    if os.name == "nt" and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def print_icons() -> None:
    print("\n=== KATALOG ICON CLI SIRASA ===")
    for title, options in ICONS.items():
        print(f"\n[{title}]")
        for symbol, label in options:
            print(f"  {symbol}  {label}")


def show_animation_catalog() -> None:
    print("\n=== 18 CONTOH ANIMASI ===")
    for index, (name, frames) in enumerate(ANIMATIONS, 1):
        print(f" {index:02d}. {name:<19} {frames[0]}")


def play_animations(seconds: float, frame_interval: float) -> None:
    print("\n=== TES ANIMASI BERGERAK ===")
    print("Tekan Ctrl+C untuk berhenti.\n")
    for index, (name, frames) in enumerate(ANIMATIONS, 1):
        started = time.monotonic()
        tick = 0
        while time.monotonic() - started < seconds:
            frame = frames[tick % len(frames)]
            # Perbarui baris yang sama, tanpa mencetak card/teks gimmick.
            sys.stdout.write(f"\r {index:02d}. {name:<19} {frame:<32}   ")
            sys.stdout.flush()
            time.sleep(frame_interval)
            tick += 1
        sys.stdout.write("\n")
    print("\nSelesai. Pilih icon dan nomor animasi yang paling cocok.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Tes ikon & animasi CLI SIRASA, bukan modul operasional")
    parser.add_argument("--static", action="store_true", help="Tampilkan daftar saja tanpa gerakan")
    parser.add_argument("--seconds", type=float, default=1.8, help="Lama preview tiap animasi (default: 1.8 detik)")
    parser.add_argument("--interval", type=float, default=0.12, help="Jeda antarframe (default: 0.12 detik)")
    args = parser.parse_args()
    if args.seconds <= 0 or args.interval <= 0:
        parser.error("--seconds dan --interval harus lebih besar dari 0")
    setup_windows_console()
    print("SIRASA | TES ICON & ANIMASI")
    print_icons()
    show_animation_catalog()
    if not args.static:
        play_animations(args.seconds, args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nDihentikan.")
