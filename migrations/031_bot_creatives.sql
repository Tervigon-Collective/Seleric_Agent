-- D-267 Images / videos uploaded in a Marketing bot chat, used as Meta ad creatives. The bytes live in the attachment
-- blob store (virus-scanned); this row says whose they are and what they are. Additive only.
CREATE TABLE IF NOT EXISTS bots.creatives (
    key TEXT PRIMARY KEY,
    bot_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    sha256 TEXT NOT NULL,
    uploaded_by TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_bot_creatives_bot ON bots.creatives(bot_id, created_at DESC);
