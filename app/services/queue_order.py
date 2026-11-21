"""Perhitungan posisi antrean bersama Loket dan Poli (tanpa akses database)."""
from __future__ import annotations

from decimal import Decimal


class QueueOrderError(ValueError):
    """Kunci antrean perlu dinormalisasi sebelum bisa disisipkan lagi."""


def after_five(positions: list[Decimal]) -> Decimal:
    """Pindahkan tiket setelah 5 tiket yang sedang menunggu di kategorinya."""
    if not positions:
        return Decimal(1024)
    if len(positions) <= 5:
        return positions[-1] + Decimal(1024)
    left, right = positions[4], positions[5]
    result = (left + right) / 2
    if result.quantize(Decimal("0.0000000001")) in (left, right):
        raise QueueOrderError("Urutan antrean perlu ditata ulang oleh sistem.")
    return result
