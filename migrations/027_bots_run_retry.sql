-- Requeue transient LLM failures on the same bots.runs row (attempt + backoff).
ALTER TABLE bots.runs ADD COLUMN IF NOT EXISTS attempt INT NOT NULL DEFAULT 0;
ALTER TABLE bots.runs ADD COLUMN IF NOT EXISTS next_retry_at TIMESTAMPTZ;
CREATE INDEX IF NOT EXISTS runs_queued_retry_idx
  ON bots.runs (created_at)
  WHERE status = 'queued';
