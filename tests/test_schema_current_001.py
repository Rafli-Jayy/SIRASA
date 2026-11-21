"""DB-SETUP-001: pemeriksaan statis, bukan tes PostgreSQL nyata."""
import re
import unittest
from pathlib import Path

SQL = (Path(__file__).resolve().parents[1] / "sql" / "schema_current.sql").read_text(encoding="utf-8")

class SchemaCurrentTests(unittest.TestCase):
    def test_object_counts(self):
        self.assertEqual(25, len(re.findall(r"(?im)^CREATE TABLE\s+\w+\s*\(", SQL)))
        self.assertEqual(4, len(re.findall(r"(?im)^CREATE VIEW\s+", SQL)))
        self.assertEqual(13, len(re.findall(r"(?im)^CREATE OR REPLACE FUNCTION\s+", SQL)))
        self.assertEqual(11, len(re.findall(r"(?im)^CREATE TRIGGER\s+", SQL)))

    def test_transaction_once_and_no_upgrade_ddl(self):
        self.assertEqual(1, len(re.findall(r"(?im)^BEGIN;\s*$", SQL)))
        self.assertEqual(1, len(re.findall(r"(?im)^COMMIT;\s*$", SQL)))
        self.assertNotRegex(SQL, r"(?im)^\s*(ALTER|DROP|TRUNCATE)\s+(TABLE|SCHEMA)\b")

    def test_loket_ticket_final_fields(self):
        ticket = SQL.split("CREATE TABLE tickets (", 1)[1].split("CREATE INDEX ix_tickets_active", 1)[0]
        self.assertIn("issued_at_counter_id", ticket)
        self.assertIn("ck_tickets_issuer_location", ticket)
        self.assertNotIn("station_id BIGINT NOT NULL", ticket)
        self.assertIn("CREATE OR REPLACE FUNCTION sirasa.issue_counter_ticket(", SQL)

    def test_voice_final_fields(self):
        for table in ("voice_settings", "voice_test_requests"):
            body = SQL.split(f"CREATE TABLE {table} (", 1)[1].split("\n);", 1)[0]
            self.assertIn("engine_name", body)
            self.assertIn("engine_options", body)
            self.assertIn("'piper','pocket','sherpa'", body)
        self.assertIn("voice_runtime JSONB", SQL)
        self.assertIn("uq_voice_one_test", SQL)

    def test_no_seed_reset_or_passwords(self):
        self.assertNotRegex(SQL, r"(?im)^\s*(DELETE FROM|TRUNCATE|DROP TABLE|DROP SCHEMA|INSERT INTO users)\b")
        self.assertNotIn("admin1_2026", SQL)

if __name__ == "__main__":
    unittest.main()
