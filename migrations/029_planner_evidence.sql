-- Phase 2 of the shadow planner: what was known at decision time is kept and never rewritten. Additive only.

ALTER TABLE monitor.plan_inputs ADD COLUMN IF NOT EXISTS scope TEXT;
ALTER TABLE monitor.plan_inputs ADD COLUMN IF NOT EXISTS unit TEXT;
ALTER TABLE monitor.plan_inputs ADD COLUMN IF NOT EXISTS source TEXT;
ALTER TABLE monitor.plan_inputs ADD COLUMN IF NOT EXISTS for_date DATE;  -- dated figures (a bank balance on a date) have one value per date

-- plan_id is derived from the snapshot, so running twice on the same facts stores one plan.
ALTER TABLE monitor.plans ADD COLUMN IF NOT EXISTS snapshot JSONB;
ALTER TABLE monitor.plans ADD COLUMN IF NOT EXISTS evidence JSONB;
-- Proposed, applied and measured are separate facts. A shadow plan is only ever proposed.
ALTER TABLE monitor.plans ADD COLUMN IF NOT EXISTS applied BOOLEAN NOT NULL DEFAULT FALSE CHECK (NOT applied);
ALTER TABLE monitor.plans ADD COLUMN IF NOT EXISTS realised_incremental_profit DOUBLE PRECISION CHECK (realised_incremental_profit IS NULL);

CREATE OR REPLACE FUNCTION monitor.refuse_rewrite() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;
DROP TRIGGER IF EXISTS plans_append_only ON monitor.plans;
CREATE TRIGGER plans_append_only BEFORE UPDATE OR DELETE ON monitor.plans FOR EACH ROW EXECUTE FUNCTION monitor.refuse_rewrite();
DROP TRIGGER IF EXISTS plan_inputs_append_only ON monitor.plan_inputs;
CREATE TRIGGER plan_inputs_append_only BEFORE UPDATE OR DELETE ON monitor.plan_inputs FOR EACH ROW EXECUTE FUNCTION monitor.refuse_rewrite();
