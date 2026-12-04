-- D-262 (renumbered 027 → 030 for D-267: 027-029 were taken by bots retry + planner) Bots propose Meta ad changes; a named person approves. Proposals live in the same table the Monitoring
-- one-click actions use (one approve path), so a bot proposal has no finding. Additive only.
ALTER TABLE monitor.live_action_requests ALTER COLUMN finding_id DROP NOT NULL;
ALTER TABLE monitor.live_action_requests ADD COLUMN IF NOT EXISTS bot_id TEXT;
ALTER TABLE monitor.live_action_requests ADD COLUMN IF NOT EXISTS bot_run_id TEXT;
ALTER TABLE monitor.live_action_requests ADD COLUMN IF NOT EXISTS dedupe_key TEXT;
ALTER TABLE monitor.live_action_requests DROP CONSTRAINT IF EXISTS live_action_requests_status_check;
ALTER TABLE monitor.live_action_requests ADD CONSTRAINT live_action_requests_status_check
    CHECK (status IN ('previewed', 'executing', 'executed', 'failed', 'expired', 'rejected', 'unconfirmed'));
CREATE INDEX IF NOT EXISTS idx_live_action_requests_bot ON monitor.live_action_requests(bot_id, status, created_at DESC);
-- One pending proposal per bot and change target (acceptance 3: two runs proposing the same pause give one request).
CREATE UNIQUE INDEX IF NOT EXISTS uq_live_action_requests_bot_pending ON monitor.live_action_requests(bot_id, dedupe_key)
    WHERE status = 'previewed' AND bot_id IS NOT NULL;
