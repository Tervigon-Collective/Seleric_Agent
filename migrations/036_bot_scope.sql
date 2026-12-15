-- 2026-12-15: a Campaign Pilot bot's scope lives on the bot row, not in its template YAML: the campaigns it pilots
-- ({campaign id: live name}) and its approved daily-budget ceiling in rupees. Edited on the Bots page (versioned, with
-- the actor), so piloting another campaign needs no deploy. Backfills the existing TH-554 pilot from its template.
ALTER TABLE bots.bots ADD COLUMN IF NOT EXISTS scope JSONB NOT NULL DEFAULT '{}'::jsonb;

UPDATE bots.bots
   SET scope = '{"campaigns": {"120251808325050783": "TH-554-AVOCATNIPTOY-9DEC-PMF"}, "max_daily_budget": 3600}'::jsonb
 WHERE template = 'campaign_pilot' AND scope = '{}'::jsonb;
