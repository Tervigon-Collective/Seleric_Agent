-- D-280: ads switching off/on ("Stopped delivering" / "Delivering again", seen by the ads watch) are not decisions.
-- New events carry "delivery": true; this marks the ones recorded before that, by the line the watch wrote.
UPDATE bots.decisions d
SET events = (SELECT jsonb_agg(CASE WHEN e->>'text' LIKE '**Stopped delivering**%' OR e->>'text' LIKE '**Delivering again**%'
                                    THEN e || '{"delivery": true}'::jsonb ELSE e END ORDER BY i)
              FROM jsonb_array_elements(d.events) WITH ORDINALITY AS t(e, i))
WHERE d.state = 'taken'
  AND EXISTS (SELECT 1 FROM jsonb_array_elements(d.events) e
              WHERE e->>'text' LIKE '**Stopped delivering**%' OR e->>'text' LIKE '**Delivering again**%');
