-- Business planner (shadow: it records decisions and applies none) and confirmed-only action results. Additive only.

-- 'unconfirmed': sent, but the platform did not confirm it. 'rejected' is the undeployed D-262 branch's status, kept here
-- so whichever migration runs second does not drop the other's.
ALTER TABLE monitor.live_action_requests DROP CONSTRAINT IF EXISTS live_action_requests_status_check;
ALTER TABLE monitor.live_action_requests ADD CONSTRAINT live_action_requests_status_check
    CHECK (status IN ('previewed', 'executing', 'executed', 'failed', 'expired', 'rejected', 'unconfirmed'));

-- Figures no system feeds yet, entered by Finance and Warehouse. Append-only; the newest row per key counts, and only
-- until valid_until. Keys and units: config/planning.yaml.
CREATE TABLE IF NOT EXISTS monitor.plan_inputs (
    id BIGSERIAL PRIMARY KEY,
    brand_id BIGINT NOT NULL,
    key TEXT NOT NULL,
    value DOUBLE PRECISION NOT NULL CHECK (value > '-Infinity' AND value < 'Infinity'),  -- also refuses NaN, which sorts above Infinity
    as_of DATE NOT NULL,
    valid_until DATE NOT NULL,
    entered_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (valid_until >= as_of)
);
CREATE INDEX IF NOT EXISTS idx_plan_inputs_current ON monitor.plan_inputs(brand_id, key, id DESC);

-- One row per planner run: the goal, the inputs it saw, every candidate with each role's reply, and the decision.
CREATE TABLE IF NOT EXISTS monitor.plans (
    plan_id TEXT PRIMARY KEY,
    brand_id BIGINT NOT NULL,
    goal_id TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('act', 'reject', 'needs_evidence', 'nothing_to_decide')),
    body JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_plans_latest ON monitor.plans(brand_id, created_at DESC);
