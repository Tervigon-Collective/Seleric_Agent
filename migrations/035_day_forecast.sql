-- Shared day forecast (forecast_metrics Chronos P50 + order-date return basis).
-- Dashboard, campaign meter, Campaign Execution and other agents all read this;
-- refresh-on-read with a 1h TTL (services/bots/day_forecast.py), not tied to a CE brief.
CREATE TABLE IF NOT EXISTS bots.day_forecast (
    brand_id              text NOT NULL,
    day                   date NOT NULL,
    p50                   double precision NOT NULL,
    p10                   double precision,
    p90                   double precision,
    return_rate           double precision,
    estimated_returns     double precision,
    sales_before_returns  double precision,
    margin                double precision,
    engine                text,
    model_id              text,
    source                text NOT NULL DEFAULT 'forecast_metrics',
    computed_at           timestamptz NOT NULL DEFAULT now(),
    payload               jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (brand_id, day)
);

CREATE INDEX IF NOT EXISTS day_forecast_computed_at_idx ON bots.day_forecast (computed_at DESC);
