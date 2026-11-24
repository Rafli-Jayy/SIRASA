"""Preview kebutuhan demo di terminal; tidak membuka koneksi PostgreSQL."""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from app.services.operational_demand_service import (
    OperationalDemandError, WeeklyDemand, build_demand_preview, inspect_coverage,
)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Preview kebutuhan operasional SIRASA (offline)")
    parser.add_argument("--input", required=True, type=Path, help="JSON contoh pola kebutuhan")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        patterns = [
            WeeklyDemand(
                weekday=p["weekday"], role=p["role"], shift_id=p["shift_id"],
                location_id=p["location_id"], needed=p["needed"],
                valid_from=date.fromisoformat(p["valid_from"]),
                valid_until=date.fromisoformat(p["valid_until"]) if p.get("valid_until") else None,
                enabled=p.get("enabled", True),
            )
            for p in payload["patterns"]
        ]
        preview = build_demand_preview(
            patterns, date.fromisoformat(payload["begin"]), date.fromisoformat(payload["end"])
        )
        coverage = inspect_coverage(preview, ())
    except (OSError, ValueError, KeyError, TypeError, OperationalDemandError) as exc:
        parser.error(f"Data pola tidak dapat diproses: {exc}")
    print("SIRASA — PREVIEW KEBUTUHAN OPERASIONAL (DEMO, BUKAN JADWAL TERSIMPAN)")
    print(f"Periode: {preview.begin} s.d. {preview.end}")
    print("Tanggal     Role     Shift   Lokasi   Kebutuhan")
    for slot in preview.slots:
        print(f"{slot.day}  {slot.role:<8} {slot.shift_id:<7} {slot.location_id:<8} {slot.needed}")
    print(f"Total posisi dibutuhkan: {preview.total_positions}; jumlah slot: {len(coverage)}")
    print("Belum ada integrasi DB, penugasan petugas, Check-in, atau pergantian shift.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
