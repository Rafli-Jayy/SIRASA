"""Kontrak migrasi: historis aman, 23 tabel tetap, issue harus lewat Loket."""
from pathlib import Path

SQL = Path(__file__).resolve().parents[1] / "sql" / "migrations" / "20261115_loket_tiket.sql"


def test_migrasi_menambah_loket_tanpa_hapus_riwayat():
    content=SQL.read_text(encoding="utf8").lower()
    assert "issued_at_counter_id" in content
    assert "create or replace function sirasa.issue_counter_ticket" in content
    assert "da.duty_type='loket'" in content
    assert "daily_ticket_sequences" in content
    assert "on conflict (service_date) do update" in content
    executable="\n".join(line for line in content.splitlines() if not line.lstrip().startswith("--"))
    assert "drop table" not in executable and "delete from" not in executable


def test_migrasi_memiliki_transaksi_dan_kontrak_sejarah():
    content=SQL.read_text(encoding="utf8")
    assert "BEGIN;" in content and content.rstrip().endswith("COMMIT;")
    assert "station_id DROP NOT NULL" in content
    assert "num_nonnulls(station_id, issued_at_counter_id) = 1" in content
