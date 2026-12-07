-- Migrasi G72 amandemen A3 (docs/04 §30.18.4, ADR-051 §9 Proposed): mode pratinjau berlogin Insight + MOQ & atribut bahan.
--   * prodplan.order_moq      : MOQ per produk pesanan (master data, plan_id NULL di audit). Retensi = selama aktif.
--   * prodplan.pack_rule      : + atribut bahan (umur simpan tertutup, suhu, pemakaian harian/toko, keputusan repack,
--                               sumber atribut). Baris lama -> attr_source 'manual' (dientri planner).
--   * prodplan.plan_demand    : + source 'forecast' + forecast_lines (rincian toko × tanggal; wajib iff forecast).
--   * prodplan.actor          : + kind ('esb' | 'odoo') + odoo_uid; username_norm boleh NULL untuk aktor Odoo.
-- Tidak ada data pribadi baru selain uid Odoo + nama tampilan (sama §30.10); tidak ada password/token.
-- Nomor 30 (bukan 25) agar tidak bentrok dengan branch amandemen A2.
--
-- IDEMPOTEN (semua IF NOT EXISTS / dicek di pg_constraint), dalam BEGIN ... COMMIT, tanpa penghapusan data, tanpa
-- prasyarat rencana kosong. Prasyarat: 23-prodplan-g66.sql + 24-prodplan-esb-login.sql sudah diterapkan.
--   * Volume baru: docker-entrypoint-initdb.d (setelah 24-prodplan-esb-login.sql).
--   * Volume lama: loop migrasi scripts/deploy.sh. Dev manual:
--       docker compose ... exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d postgres \
--         -f /docker-entrypoint-initdb.d/30-prodplan-g72.sql

\set ON_ERROR_STOP on

\connect efn_prodplan
\set ON_ERROR_STOP on

BEGIN;

SET LOCAL ROLE efn_prodplan_owner;

-- ── order_moq ────────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS prodplan.order_moq (
  company_code text NOT NULL CHECK (company_code IN ('PB','WTZ','BCF','BCR','IMD','CUP')),
  esb_brand text NOT NULL CHECK (esb_brand IN ('pb','wtz','bacha','imd','cup')),
  product_code varchar(40) NOT NULL, moq integer NOT NULL CHECK (moq BETWEEN 1 AND 1000),
  source text NOT NULL CHECK (source IN ('manual','suggested','import')),
  updated_by_sub integer NOT NULL, updated_by_name varchar(64) NOT NULL, updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (esb_brand, product_code));

-- ── pack_rule: atribut bahan ───────────────────────────────────────────────────────────────────────────────────────
ALTER TABLE prodplan.pack_rule
  ADD COLUMN IF NOT EXISTS closed_shelf_life_days integer CHECK (closed_shelf_life_days BETWEEN 1 AND 3650),
  ADD COLUMN IF NOT EXISTS temperature text CHECK (temperature IN ('chiller','frozen','dry')),
  ADD COLUMN IF NOT EXISTS daily_use_per_store numeric(18,4) CHECK (daily_use_per_store >= 0),
  ADD COLUMN IF NOT EXISTS repack_override text CHECK (repack_override IN ('repack','whole')),
  ADD COLUMN IF NOT EXISTS attr_source text NOT NULL DEFAULT 'manual'
    CHECK (attr_source IN ('manual','esb','inferred','assumption','import'));
-- Nama tampilan bahan (dari ESB lewat CSV impor; deskriptif, bukan data pribadi). Ditambahkan setelah deploy G72:
-- jalankan ulang berkas ini (idempoten) pada volume lama.
ALTER TABLE prodplan.pack_rule ADD COLUMN IF NOT EXISTS product_name varchar(200);

-- ── plan_demand: source 'forecast' ─────────────────────────────────────────────────────────────────────────────────
-- CHECK inline lama (source IN ('pr','manual','suggestion')) dibuat otomatis oleh PostgreSQL dengan nama yang tidak
-- dijamin; dicari lewat definisinya (pola 24-*), lalu diganti plan_demand_source_check_v2.
DO $$
DECLARE c record;
BEGIN
  FOR c IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'prodplan.plan_demand'::regclass AND contype = 'c'
              AND conname <> 'plan_demand_source_check_v2'
              AND pg_get_constraintdef(oid) LIKE '%suggestion%' LOOP
    EXECUTE format('ALTER TABLE prodplan.plan_demand DROP CONSTRAINT %I', c.conname);
  END LOOP;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                  WHERE conrelid = 'prodplan.plan_demand'::regclass AND conname = 'plan_demand_source_check_v2') THEN
    ALTER TABLE prodplan.plan_demand ADD CONSTRAINT plan_demand_source_check_v2
      CHECK (source IN ('pr','manual','suggestion','forecast'));
  END IF;
END $$;

ALTER TABLE prodplan.plan_demand ADD COLUMN IF NOT EXISTS forecast_lines jsonb;  -- [{requester_branch_id, forecast_date, qty_in, qty}]

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                  WHERE conrelid = 'prodplan.plan_demand'::regclass AND conname = 'plan_demand_forecast_lines_v1') THEN
    ALTER TABLE prodplan.plan_demand ADD CONSTRAINT plan_demand_forecast_lines_v1
      CHECK ((source = 'forecast') = (forecast_lines IS NOT NULL));
  END IF;
END $$;

-- ── actor: aktor Odoo (mode insight) ───────────────────────────────────────────────────────────────────────────────
ALTER TABLE prodplan.actor
  ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'esb' CHECK (kind IN ('esb','odoo')),
  ADD COLUMN IF NOT EXISTS odoo_uid integer CHECK (odoo_uid > 0),
  ALTER COLUMN username_norm DROP NOT NULL;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint
                  WHERE conrelid = 'prodplan.actor'::regclass AND conname = 'actor_kind_identity_v1') THEN
    ALTER TABLE prodplan.actor ADD CONSTRAINT actor_kind_identity_v1 CHECK (
      (kind = 'esb' AND username_norm IS NOT NULL AND odoo_uid IS NULL)
      OR (kind = 'odoo' AND username_norm IS NULL AND odoo_uid IS NOT NULL));
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS ux_actor_odoo ON prodplan.actor (esb_env, esb_brand, odoo_uid) WHERE kind = 'odoo';

-- ── GRANT (§30.6 pola sama): DML untuk aplikasi; tanpa hak potong-tabel, REFERENCES, TRIGGER. ───────────────────────────────
GRANT SELECT, INSERT, UPDATE, DELETE ON prodplan.order_moq TO efn_prodplan;

RESET ROLE;

COMMIT;
