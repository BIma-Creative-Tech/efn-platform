-- Migrasi G66 amandemen A2 (docs/04 §30.18, ADR-051 §9 Proposed): persetujuan satu orang KHUSUS ESB staging.
--   * prodplan.plan: CHECK pemisahan tugas (penyetuju <> pembuat <> pengaju) kini hanya berlaku untuk baris
--     esb_env = 'production'. Baris staging boleh disetujui pembuatnya sendiri, tetapi hanya bila proses prodplan
--     berjalan dengan PRODPLAN_STAGING_SELF_APPROVE=true (ditolak saat start bila base URL production) dan setiap
--     persetujuan semacam itu dicatat `self_approved: true` di audit_event.
--   * Baris production tetap dijaga DB persis seperti 23-prodplan-g66.sql.
--
-- IDEMPOTEN. Tanpa data baru, tanpa kolom baru.
--   * Volume baru: docker-entrypoint-initdb.d (setelah 24-prodplan-esb-login.sql).
--   * Volume lama: loop migrasi scripts/deploy.sh. Dev manual:
--       docker compose ... exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres \
--         -f /docker-entrypoint-initdb.d/25-prodplan-staging-self-approve.sql

\set ON_ERROR_STOP on

\connect efn_prodplan
\set ON_ERROR_STOP on

BEGIN;

SET LOCAL ROLE efn_prodplan_owner;

-- Nama constraint inline lama dibuat otomatis oleh PostgreSQL (plan_check); dicari lewat definisinya agar tidak
-- bergantung pada nama (pola 24-prodplan-esb-login.sql), lalu diganti plan_sod_check_v2.
DO $$
DECLARE c record;
BEGIN
  FOR c IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'prodplan.plan'::regclass AND contype = 'c'
              AND conname <> 'plan_sod_check_v2'
              AND pg_get_constraintdef(oid) LIKE '%approved_by_sub <> created_by_sub%' LOOP
    EXECUTE format('ALTER TABLE prodplan.plan DROP CONSTRAINT %I', c.conname);
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                  WHERE conrelid = 'prodplan.plan'::regclass AND conname = 'plan_sod_check_v2') THEN
    ALTER TABLE prodplan.plan ADD CONSTRAINT plan_sod_check_v2 CHECK (
      approved_by_sub IS NULL
      OR esb_env = 'staging'
      OR (approved_by_sub <> created_by_sub AND approved_by_sub <> submitted_by_sub));
  END IF;
END $$;

RESET ROLE;

COMMIT;
