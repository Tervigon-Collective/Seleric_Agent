-- D-274 Decision ledger: every change recommended for, or made to, a Meta campaign is one row with its own
-- conversation thread, so what was advised, what was done, by whom, and what followed can be read in one place.
-- Additive only.
CREATE TABLE IF NOT EXISTS bots.decisions (
    decision_id TEXT PRIMARY KEY,
    brand_id INTEGER NOT NULL,
    campaign_key TEXT NOT NULL,              -- the Meta row key, 'id=<campaign id>'
    campaign_name TEXT NOT NULL DEFAULT '',
    change TEXT NOT NULL CHECK (change IN ('cut', 'raise', 'pause', 'resume', 'launch')),
    state TEXT NOT NULL CHECK (state IN ('recommended', 'taken', 'dropped')),
    before_value NUMERIC,                    -- budget in rupees around the change, when it is a budget change
    after_value NUMERIC,
    recommended_by JSONB NOT NULL DEFAULT '[]'::jsonb,   -- [{run_id, bot, at, current, proposed, reason}]
    taken_by TEXT,
    taken_at TIMESTAMPTZ,
    thread_id TEXT,
    events JSONB NOT NULL DEFAULT '[]'::jsonb,           -- [{at, text, posted}] notes for the thread, posted by the worker
    checkpoints JSONB NOT NULL DEFAULT '[]'::jsonb,      -- follow-up hours already measured
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
-- One open recommendation per campaign and kind of change: an hourly brief repeating it adds to the same row.
CREATE UNIQUE INDEX IF NOT EXISTS uq_bot_decisions_open
    ON bots.decisions(brand_id, campaign_key, change) WHERE state = 'recommended';
CREATE INDEX IF NOT EXISTS idx_bot_decisions_due ON bots.decisions(state, taken_at);
