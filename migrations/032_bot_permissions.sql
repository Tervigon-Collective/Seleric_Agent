-- D-274 when a bot's Meta change runs without a person: {"mode", "allow", "ask", "deny"} (services/bots/permissions.py).
-- Replaces limits.auto_apply (1 = every change ran at once, i.e. mode auto_all). Empty = ask, today's behaviour.
ALTER TABLE bots.bots ADD COLUMN IF NOT EXISTS permissions JSONB NOT NULL DEFAULT '{}'::jsonb;
UPDATE bots.bots SET permissions = '{"mode": "auto_all"}'::jsonb WHERE limits->>'auto_apply' = '1' AND permissions = '{}'::jsonb;
UPDATE bots.bots SET limits = limits - 'auto_apply' WHERE limits ? 'auto_apply';
