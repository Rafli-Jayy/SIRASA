-- =============================================================================
-- SIRASA | SEED DATA AKUN PENGGUNA & KUALIFIKASI DOKTER (AMAN & IDEMPOTEN)
-- PostgreSQL 14+ | Schema: sirasa | Tabel: users, doctor_clinic_eligibility
--
-- Catatan:
-- - Tidak menghapus/truncate data yang sudah ada.
-- - Akun yang username-nya sudah terdaftar (case-insensitive) akan dilewati.
-- - Format password: <username>_Sirasa2026! (di-hash bcrypt pgcrypto cost 12).
-- =============================================================================

BEGIN;
SET LOCAL TIME ZONE 'Asia/Jakarta';
SET LOCAL search_path TO sirasa, public;

DO $validasi$
BEGIN
    IF to_regprocedure('public.crypt(text,text)') IS NULL
       OR to_regprocedure('public.gen_salt(text,integer)') IS NULL THEN
        RAISE EXCEPTION 'BATAL: ekstensi pgcrypto belum terpasang di schema public.';
    END IF;
END;
$validasi$;

-- 1. Seed 15 Akun SIRASA sesuai database aktif
WITH seed_akun (username, full_name, role, raw_password, is_active) AS (
    VALUES
        ('Fajar',  'Fajar Ramadhan',  'ADMIN',  'Fajar_Sirasa2026!',  TRUE),
        ('Maya',   'Maya Kartika',    'ADMIN',  'Maya_Sirasa2026!',   TRUE),
        ('Jaya',   'Rafli Wijaya',    'LOKET',  'Jaya_Sirasa2026!',   TRUE),
        ('Raka',   'Raka Saputra',    'LOKET',  'Raka_Sirasa2026!',   TRUE),
        ('Nisa',   'Nisa Kirana',     'LOKET',  'Nisa_Sirasa2026!',   TRUE),
        ('Rafi',   'Rafi Nugraha',    'LOKET',  'Rafi_Sirasa2026!',   TRUE),
        ('Nadya',  'Nadya Lestari',   'POLI',   'Nadya_Sirasa2026!',  TRUE),
        ('Dina',   'Dina Maharani',   'POLI',   'Dina_Sirasa2026!',   TRUE),
        ('Alya',   'Alya Putri',      'POLI',   'Alya_Sirasa2026!',   TRUE),
        ('Bima',   'Bima Saputra',    'DOKTER', 'Bima_Sirasa2026!',   TRUE),
        ('Arif',   'Arif Pratama',    'DOKTER', 'Arif_Sirasa2026!',   TRUE),
        ('Salsa',  'Salsa Permata',   'DOKTER', 'Salsa_Sirasa2026!',  TRUE),
        ('Hana',   'Hana Azzahra',    'DOKTER', 'Hana_Sirasa2026!',   TRUE),
        ('hendra', 'Hendra Laksmono', 'DOKTER', 'hendra_Sirasa2026!', TRUE),
        ('Saiful', 'Saiful Munncar',  'DOKTER', 'Saiful_Sirasa2026!', TRUE)
)
INSERT INTO sirasa.users (username, full_name, role, password_hash, is_active)
SELECT
    s.username,
    s.full_name,
    s.role,
    public.crypt(s.raw_password, public.gen_salt('bf', 12)),
    s.is_active
FROM seed_akun s
WHERE NOT EXISTS (
    SELECT 1
    FROM sirasa.users u
    WHERE lower(u.username) = lower(s.username)
);

-- 2. Seed kualifikasi Poli Dokter (otomatis terpasang jika Poli UMUM, GIGI, ANAK ada)
WITH seed_kualifikasi (doctor_username, clinic_code) AS (
    VALUES
        ('Bima',   'GIGI'),
        ('Arif',   'ANAK'),
        ('Salsa',  'UMUM'),
        ('Hana',   'UMUM'),
        ('hendra', 'ANAK'),
        ('Saiful', 'GIGI')
)
INSERT INTO sirasa.doctor_clinic_eligibility (doctor_user_id, clinic_id, is_active, created_by)
SELECT
    d.id,
    c.id,
    TRUE,
    adm.id
FROM seed_kualifikasi sk
JOIN sirasa.users d
  ON lower(d.username) = lower(sk.doctor_username)
 AND d.role = 'DOKTER'
JOIN sirasa.clinics c
  ON c.code = sk.clinic_code
CROSS JOIN LATERAL (
    SELECT id
    FROM sirasa.users
    WHERE role = 'ADMIN'
    ORDER BY id
    LIMIT 1
) adm
WHERE NOT EXISTS (
    SELECT 1
    FROM sirasa.doctor_clinic_eligibility e
    WHERE e.doctor_user_id = d.id
      AND e.clinic_id = c.id
);

COMMIT;

-- Verifikasi daftar akun & kualifikasi Poli
SELECT
    u.id,
    u.username,
    u.full_name,
    u.role,
    u.is_active,
    COALESCE(
        string_agg(c.code || ' (' || c.name || ')', ', ' ORDER BY c.code)
            FILTER (WHERE e.is_active = TRUE),
        '-'
    ) AS kualifikasi_poli
FROM sirasa.users u
LEFT JOIN sirasa.doctor_clinic_eligibility e
    ON e.doctor_user_id = u.id
LEFT JOIN sirasa.clinics c
    ON c.id = e.clinic_id
GROUP BY u.id, u.username, u.full_name, u.role, u.is_active
ORDER BY u.role, u.id;