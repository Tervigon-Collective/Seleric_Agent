-- D-281: small versioned settings the marketing pages read, one row per key (the campaign meter's window, cut points
-- and minimum spend). Additive only.
CREATE TABLE IF NOT EXISTS bots.settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL,
    version INT NOT NULL DEFAULT 1,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
