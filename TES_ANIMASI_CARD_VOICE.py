"""SIRASA • LAB CARD VOICE V2 (STANDALONE)

Demo UI saja, TIDAK mengakses database, modul SIRASA, atau speaker.
Jalankan: python TES_ANIMASI_CARD_VOICE.py
Library: rich

Inventarisasi: app/ui/animations.py (GitHub main a2b3d26) dan
SIRASA_PREVIEW_ANIMASI_VOICE/TES_ANIMASI_VOICE.py (galeri 10 animasi).
Animasi 15–28 adalah prototipe baru, bukan fitur terpasang di SIRASA.
"""
from __future__ import annotations

import argparse
import math
import os
import time
from dataclasses import dataclass

try:
    from rich.align import Align
    from rich.columns import Columns
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.rule import Rule
    from rich.table import Table
    from rich.text import Text
except ImportError:
    print("Library 'rich' belum ada. Jalankan: python -m pip install rich")
    raise SystemExit(1)

# Warna resmi dari app/ui/ui_theme.py (SIRASA main, 22 Nov 2026).
CYAN = "#67d4e8"
AMBER = "#fbbf24"
GREEN = "#4ade80"
MUTED = "#94a3b8"
BORDER = "#475569"
TITLE = "#e2e8f0"
PALETTE = {"cyan": CYAN, "amber": AMBER, "hijau": GREEN, "netral": MUTED}
CARD_STYLES = ("minimal", "informatif", "studio")
FPS = 10
LEVEL = "▁▂▃▄▅▆▇█"
SIRASA_WAVES = ("▂▄▆█▆▄▂", "▄▆█▆▄▂▄", "▆█▆▄▂▄▆", "█▆▄▂▄▆█")
SIRASA_SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"


@dataclass(frozen=True)
class Variant:
    number: int
    name: str
    origin: str
    sample: str
    hint: str
    recommended: bool = False


VARIANTS = (
    Variant(1, "Wave SIRASA", "Sumber SIRASA", "▂▄▆█▆▄▂", "Wave asli dari Motion.wave()", True),
    Variant(2, "Equalizer Halus", "Preview V1", "▂▄▆▃▁▅▃", "Gelombang lembut", True),
    Variant(3, "Equalizer Tengah", "Preview V1", "▁▃▆█▆▃▁", "Simetris dan tenang", True),
    Variant(4, "Dot Wave", "Preview V1", "· · ● · · · ·", "Titik melintas"),
    Variant(5, "Speaker Pulse", "Preview V1", "◉   )))", "Lingkar + gelombang keluar"),
    Variant(6, "Scanner", "Preview V1", "───━━─────", "Sorotan melintas"),
    Variant(7, "Stereo Wave", "Preview V1", "▂▄█▄▂ ▂▄█▄▂", "Sepasang gelombang"),
    Variant(8, "Pulse Blocks", "Preview V1", "▪ ▪ ▰ ▪ ▪", "Lima indikator kecil"),
    Variant(9, "Dot Bolak-Balik", "Preview V1", "· ● · · · · ·", "Pola idle bumerang"),
    Variant(10, "Minimal Line", "Preview V1", "━━─ ━━━─ ━─", "Tiga batang horizontal"),
    Variant(11, "Spinner SIRASA", "Sumber SIRASA", "⠋", "Spinner bawaan diadaptasi"),
    Variant(12, "Marquee SIRASA", "Sumber SIRASA", "···━━━····", "Sapuan progress semu", True),
    Variant(13, "Idle Bounce", "Sumber SIRASA", "· · ● · · · ·", "Idle bawaan diadaptasi"),
    Variant(14, "Ready Pointer", "Sumber SIRASA", "› · · · ·", "Pointer kesiapan diadaptasi"),
    Variant(15, "Soft Spectrum", "Baru V2", "▂▅▇▆▃▅▂", "Spektrum lebar", True),
    Variant(16, "Widescreen Bars", "Baru V2", "▁▄▆█▄▃▇▂▅", "Equalizer 11 bar"),
    Variant(17, "Double Peak", "Baru V2", "▁▄█▅▁▁▅█▄▁", "Dua puncak berdenyut", True),
    Variant(18, "LED Audio Meter", "Baru V2", "● ● ● ○ ○ ○", "Lampu audio menyala"),
    Variant(19, "Sonar Ping", "Baru V2", "◉ )))", "Gelombang sonar"),
    Variant(20, "Ripple Signal", "Baru V2", "◌ ◉ ◎ ◌", "Riak bergantian"),
    Variant(21, "Comet Trail", "Baru V2", "···━▓█▓━···", "Ekor cahaya menyapu"),
    Variant(22, "Morse Pulse", "Baru V2", "─ · ━ · ─", "Ritme pendek panjang"),
    Variant(23, "Braille Orbit", "Baru V2", "⠋ ⠙", "Dua spinner terhubung"),
    Variant(24, "Mini Soundboard", "Baru V2", "▂▇▃▆▁▅▂▇", "Papan level minimal"),
    Variant(25, "Heartbeat Soft", "Baru V2", "▁▁▄█▂▁▁", "Ketukan lembut"),
    Variant(26, "Signal Strength", "Baru V2", "▂ ▄ ▆ █", "Sinyal bertingkat"),
    Variant(27, "Stagger Beats", "Baru V2", "▃▁▆▁█▁▅", "Beat acak deterministik"),
    Variant(28, "Traveling Wave", "Baru V2", "▁▂▄▆█▆▄▂▁", "Puncak berjalan", True),
)
BY_NUMBER = {v.number: v for v in VARIANTS}


def wave_frame(number: int, tick: int) -> str:
    """Buat satu frame teks. Tanpa timing, I/O, atau ketergantungan aplikasi."""
    if number not in BY_NUMBER:
        raise ValueError(f"Pilihan animasi tidak ada: {number}")
    n = max(0, int(tick))
    t = n / FPS
    if number == 1:
        return SIRASA_WAVES[n % len(SIRASA_WAVES)]
    if number == 2:
        return "".join(LEVEL[min(7, max(0, round(3.5 + 3.3 * math.sin(4*t + x))))] for x in range(7))
    if number == 3:
        return "".join(LEVEL[min(7, max(0, round((0.52+0.48*math.sin(4*t))*max(0, 7-1.4*abs(x-4)))))] for x in range(9))
    if number == 4:
        p = (n//2) % 7
        return " ".join("●" if x == p else "·" for x in range(7))
    if number == 5:
        p = 1 + (n//3) % 4
        return "◉  " + ")"*p + " "*(4-p)
    if number == 6:
        p = (n//2) % 13
        return "".join("━" if (x-p) % 13 < 3 else "─" for x in range(13))
    if number == 7:
        p = n//2 % 4
        return SIRASA_WAVES[p][:5] + "  " + SIRASA_WAVES[(p+2) % 4][:5]
    if number == 8:
        p = (n//3) % 5
        return " ".join("▰" if x == p else "▪" for x in range(5))
    if number in (9, 13):
        p = (n//2) % 12 if number == 9 else (n//3) % 12
        p = min(p, 12-p)
        return " ".join("●" if x == p else "·" for x in range(7))
    if number == 10:
        lengths = [1 + round(4 * (.5+.5*math.sin(t*3+i*1.9))) for i in range(3)]
        return " ".join("━"*l + "─"*(5-l) for l in lengths)
    if number == 11:
        return SIRASA_SPINNER[n % len(SIRASA_SPINNER)]
    if number == 12:
        p = n % 24
        p = min(p, 24-p)
        return "·"*p + "━━━" + "·"*(15-p-3)
    if number == 14:
        p = (n//2) % 5
        return " ".join("›" if x == p else "·" for x in range(5))
    if number == 15:
        return "".join(LEVEL[min(7, max(0, round(3.5+3.1*math.sin(3.8*t+x*.85)+.4*math.sin(6.5*t-x))))] for x in range(9))
    if number == 16:
        return "".join(LEVEL[min(7, max(0, round(3.3+3.6*math.sin(t*3.8+x*1.15))))] for x in range(11))
    if number == 17:
        return "".join(LEVEL[min(7, max(0, round((.6+.4*math.sin(t*4+x*.5))*max(0,7-3*min(abs(x-2),abs(x-8))))))] for x in range(11))
    if number == 18:
        p = 1 + round(5*(.5+.5*math.sin(t*4)))
        return " ".join("●" if x < p else "○" for x in range(6))
    if number == 19:
        p = 1 + (n//3)%4
        return "◉ " + " ".join("◌" if x >= p else ")" for x in range(1,5))
    if number == 20:
        p = (n//3)%4
        return " ".join("◉" if x == p else "◎" if x == (p+1)%4 else "◌" for x in range(4))
    if number == 21:
        p = (n//2)%15
        scale = "░▒▓█▓▒░"
        return "".join(scale[3-abs(x-p)] if abs(x-p)<4 else "·" for x in range(15))
    if number == 22:
        return " ".join(("━" if (n//3+x*2)%7 < 3 else "·") for x in range(7))
    if number == 23:
        return SIRASA_SPINNER[n%10]+"  "+SIRASA_SPINNER[(n+5)%10]
    if number == 24:
        return "".join(LEVEL[min(7, max(0, round(3.4+3.5*math.sin(t*5 + x*2.25))))] for x in range(9))
    if number == 25:
        amplitude = (n//2)%9
        return ("▁▁▁▄█▄▁▁▁" if amplitude in (3,4,5) else "▁▁▂▄▆▄▂▁▁" if amplitude in (2,6) else "▁▁▁▂▃▂▁▁▁")
    if number == 26:
        p = 1+(n//3)%4
        return " ".join(LEVEL[x*2+1] if x<p else "·" for x in range(4))
    if number == 27:
        return "".join(LEVEL[(n//2 * (x+2)+x*5)%8] for x in range(9))
    if number == 28:
        p = (n//2)%18
        return "".join(LEVEL[max(0,7-min(abs(x-p),abs(x-p+18),abs(x-p-18)))] for x in range(11))
    raise AssertionError("Tidak terjangkau")


def accent_text(text: str, *, accent: str, motion: bool) -> Text:
    """Selalu satu baris; lebar card konstan saat frame berganti."""
    if not motion:
        return Text("───────", style=MUTED)
    result = Text()
    for ch in text:
        style = MUTED if ch in "·○◌░─ " else f"bold {accent}"
        result.append(ch, style=style)
    return result


def voice_card(number: int, tick: int, *, style: str = "minimal", color: str = "cyan", motion: bool = True,
               width: int = 46) -> Panel:
    """Card simulasi; efek suara selalu satu BARIS DI BAWAH label voice."""
    if style not in CARD_STYLES:
        raise ValueError("Gaya card tidak dikenal")
    if color not in PALETTE:
        raise ValueError("Warna tidak dikenal")
    width = max(31, width)
    accent = PALETTE[color]
    parts = [
        Align.center(Text("002", style=f"bold {CYAN}")),
        Align.center(Text("REGULER", style=CYAN)),
        Align.center(Text("DIPANGGIL", style=f"bold {AMBER}")),
        Text(""),
        Align.center(Text("◉  SUARA SEDANG DIPUTAR", style=f"bold {accent}")),
        Align.center(accent_text(wave_frame(number, tick), accent=accent, motion=motion)),
    ]
    if style == "informatif":
        parts += [Text(""), Align.center(Text("Panggilan antrean · Loket 2", style=MUTED))]
    elif style == "studio":
        progress = (tick//3)%15
        bar = "━"*progress + "─"*(14-progress)
        parts += [
            Text(""),
            Align.center(Text("TIMELINE DEMO", style=MUTED)),
            Align.center(Text(bar, style=accent)),
            Align.center(Text("SIMULASI · BUKAN OUTPUT SPEAKER", style=MUTED)),
        ]
    parts += [Text(""), Rule(style=BORDER), Align.center(Text("Fasilitas aktif  ·  Demo visual", style=GREEN))]
    return Panel(Group(*parts), title=Text("LOKET 2", style=f"bold {TITLE}"), title_align="center",
                 subtitle=Text(f"{number:02d} · {BY_NUMBER[number].name}", style=MUTED),
                 subtitle_align="center", border_style=BORDER, padding=(1,1), width=width)


def print_gallery(console: Console, category: str = "semua") -> None:
    origins = {"sumber": "Sumber SIRASA", "lama": "Preview V1", "baru": "Baru V2"}
    target = origins.get(category)
    table = Table(title="KATALOG ANIMASI · SIRASA VOICE CARD LAB V2", show_header=True,
                  header_style=f"bold {CYAN}", border_style=BORDER, show_lines=False)
    table.add_column("No", width=3, justify="right", style=AMBER)
    table.add_column("Nama", min_width=18, style=TITLE)
    table.add_column("Asal", min_width=12, style=MUTED)
    table.add_column("Frame contoh", style=CYAN)
    table.add_column("Karakter", style=MUTED)
    for item in VARIANTS:
        if target is not None and item.origin != target:
            continue
        table.add_row(f"{item.number:02d}", item.name+(" ★" if item.recommended else ""),
                      item.origin, item.sample, item.hint)
    console.print(table)
    console.print("[dim]★ Cocok untuk card Admin yang sederhana; asal 'Baru V2' = prototipe, belum ada di SIRASA.[/dim]")


def animate_one(console: Console, number: int, seconds: float, style: str, color: str,
                motion: bool = True, *, transient: bool = False) -> None:
    seconds = min(120.0, max(0.2, seconds))
    width = min(48, max(31, console.width-2))
    start = time.monotonic()
    try:
        with Live(Align.center(voice_card(number, 0, style=style, color=color, motion=motion, width=width)),
                  console=console, refresh_per_second=FPS, transient=transient) as live:
            while time.monotonic()-start < seconds:
                tick = int((time.monotonic()-start)*FPS)
                live.update(Align.center(voice_card(number, tick, style=style, color=color, motion=motion, width=width)))
                time.sleep(1/FPS)
    except KeyboardInterrupt:
        pass


def compare(console: Console, numbers: list[int], seconds: float, color: str, motion: bool = True) -> None:
    """Mode perbandingan 4 card, dua kolom kalau terminal cukup lebar."""
    if not numbers:
        return
    wide = console.width >= 98
    width = 43 if wide else min(47, max(31, console.width-2))
    start = time.monotonic()
    try:
        with Live(console=console, refresh_per_second=FPS, transient=False) as live:
            while time.monotonic()-start < seconds:
                tick = int((time.monotonic()-start)*FPS)
                panels = [voice_card(i,tick,style="minimal",color=color,motion=motion,width=width) for i in numbers]
                layout = Columns(panels, expand=False, equal=True) if wide else Group(*[Align.center(p) for p in panels])
                live.update(Align.center(layout) if wide else layout)
                time.sleep(1/FPS)
    except KeyboardInterrupt:
        pass


def menu(console: Console, seconds: float, motion: bool) -> None:
    style, color = "minimal", "cyan"
    while True:
        console.clear()
        console.print("\n[bold]SIRASA  /  LAB ANIMASI VOICE CARD V2[/bold]", style=CYAN)
        console.print("[dim]28 animasi · simulasi visual · posisi animasi selalu di bawah tulisan suara[/dim]")
        console.print(f"[dim]Gaya card: {style} · Warna: {color} · Motion: {'ON' if motion else 'OFF'}[/dim]\n")
        console.print("[bold]1[/bold] Galeri semua 28 animasi")
        console.print("[bold]2[/bold] Pilih animasi & lihat card bergerak")
        console.print("[bold]3[/bold] Bandingkan 4 rekomendasi sekaligus")
        console.print("[bold]4[/bold] Ganti gaya card (minimal / informatif / studio)")
        console.print("[bold]5[/bold] Ganti warna animasi (cyan / amber / hijau / netral)")
        console.print("[bold]6[/bold] Tur otomatis semua animasi")
        console.print("[bold]7[/bold] Daftar berdasarkan sumber (asli / V1 / baru)")
        console.print("[bold]8[/bold] Motion ON/OFF")
        console.print("[bold]0[/bold] Keluar")
        try:
            choice = console.input("\n[bold]Pilih menu:[/bold] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            return
        if choice in ("0", "q", "exit", ""):
            return
        if choice == "1":
            print_gallery(console)
        elif choice == "2":
            print_gallery(console)
            chosen = console.input("[bold]Nomor animasi (01–28):[/bold] ").strip()
            if chosen.isdecimal() and int(chosen) in BY_NUMBER:
                animate_one(console,int(chosen),seconds,style,color,motion)
            else:
                console.print("[red]Nomor tidak tersedia.[/red]")
        elif choice == "3":
            console.print("[dim]Membandingkan 01 Wave, 03 Equalizer, 12 Marquee, 17 Double Peak[/dim]")
            compare(console,[1,3,12,17],seconds,color,motion)
        elif choice == "4":
            for i,s in enumerate(CARD_STYLES,1):
                console.print(f"{i}. {s}")
            chosen = console.input("[bold]Pilih gaya:[/bold] ").strip()
            if chosen in ("1","2","3"):
                style = CARD_STYLES[int(chosen)-1]
                animate_one(console, 1, min(seconds,4),style,color,motion)
        elif choice == "5":
            for i,k in enumerate(PALETTE,1):
                console.print(f"{i}. {k}")
            chosen = console.input("[bold]Pilih warna:[/bold] ").strip()
            if chosen.isdecimal() and 1<=int(chosen)<=len(PALETTE):
                color = list(PALETTE)[int(chosen)-1]
                animate_one(console,1,min(seconds,4),style,color,motion)
        elif choice == "6":
            for v in VARIANTS:
                console.print(f"[dim]{v.number:02d} — {v.name}[/dim]")
                animate_one(console,v.number,min(seconds,2.5),style,color,motion,transient=True)
        elif choice == "7":
            console.print("1. Sumber SIRASA    2. Preview V1    3. Baru V2")
            chosen = console.input("[bold]Kategori:[/bold] ").strip()
            print_gallery(console,{"1":"sumber","2":"lama","3":"baru"}.get(chosen,"semua"))
        elif choice == "8":
            motion = not motion
            console.print(f"Motion kini {'ON' if motion else 'OFF'}")
        else:
            console.print("[red]Menu tidak tersedia.[/red]")
        try:
            console.input("\n[dim]Enter untuk kembali ke menu...[/dim]")
        except (EOFError, KeyboardInterrupt):
            return


def main() -> None:
    parser = argparse.ArgumentParser(description="Lab 28 animasi card voice SIRASA (standalone)")
    parser.add_argument("--seconds", type=float, default=6, help="lama demo per pilihan (detik)")
    parser.add_argument("--demo", type=int, choices=tuple(BY_NUMBER), help="langsung tes animasi 1–28")
    parser.add_argument("--compare", action="store_true", help="bandingkan 4 rekomendasi")
    parser.add_argument("--gallery", action="store_true", help="lihat daftar tanpa animasi")
    parser.add_argument("--style", choices=CARD_STYLES, default="minimal")
    parser.add_argument("--color", choices=tuple(PALETTE), default="cyan")
    parser.add_argument("--no-motion", action="store_true", help="visual statis")
    parser.add_argument("--self-check", action="store_true", help="uji frame semua animasi tanpa UI")
    args = parser.parse_args()
    if not .2 <= args.seconds <= 120:
        parser.error("--seconds harus antara 0.2 dan 120")
    if args.self_check:
        assert len(BY_NUMBER) == 28
        for v in VARIANTS:
            frames = [wave_frame(v.number,i) for i in range(48)]
            assert all(isinstance(frame,str) and frame.strip() and "\n" not in frame for frame in frames)
            assert len(set(map(len,frames)))==1, f"Lebar berubah pada {v.name}"
            assert len(set(frames))>1, f"Tidak bergerak: {v.name}"
        print("PASS: 28 animasi × 48 frame · lebar tetap · tanpa DB/audio")
        return
    console = Console()
    motion = not args.no_motion and os.getenv("SIRASA_NO_MOTION","").strip().lower() not in ("1","yes","true")
    if args.gallery:
        print_gallery(console)
    elif args.demo is not None:
        animate_one(console,args.demo,args.seconds,args.style,args.color,motion)
    elif args.compare:
        compare(console,[1,3,12,17],args.seconds,args.color,motion)
    else:
        menu(console,args.seconds,motion)


if __name__ == "__main__":
    main()
