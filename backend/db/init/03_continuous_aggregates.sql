-- ============================================================
-- Rational Alpha — Continuous Aggregate Cascade
-- 03_continuous_aggregates.sql
--
-- Creates a 4-level TimescaleDB Continuous Aggregate cascade:
--
--   stock_prices (raw ticks / minute bars)
--       └─▶ candles_1m   (1-minute OHLCV + bar count)
--               └─▶ features_5m  (5-min aggregates + micro-volatility)
--                       └─▶ features_1h  (hourly + Garman-Klass vol)
--                               └─▶ features_daily (daily summary + return)
--
-- Each level is a real-time materialized view backed by a TimescaleDB
-- background worker. The refresh policies ensure data is always within
-- one refresh_lag of live ingest.
--
-- Idempotent: DROP IF EXISTS before CREATE.
-- ============================================================

-- ── LEVEL 1: 1-Minute Candles ────────────────────────────────────────────────
-- Aggregates raw tick data into 1-minute OHLCV candles.
-- If the source data is already 1-minute bars (yfinance default),
-- this acts as a passthrough with bar-count metadata.

DROP MATERIALIZED VIEW IF EXISTS candles_1m CASCADE;

CREATE MATERIALIZED VIEW candles_1m
WITH (timescaledb.continuous) AS
SELECT
    ticker,
    time_bucket('1 minute', timestamp)             AS bucket,
    first(open,  timestamp)                        AS open,
    max(high)                                      AS high,
    min(low)                                       AS low,
    last(close,  timestamp)                        AS close,
    sum(volume)                                    AS volume,
    -- VWAP: sum(price * vol) / sum(vol), falls back to last close if VWAP absent
    CASE
        WHEN sum(COALESCE(vwap, close) * volume) > 0
        THEN sum(COALESCE(vwap, close) * volume) / NULLIF(sum(volume), 0)
        ELSE last(close, timestamp)
    END                                            AS vwap,
    count(*)                                       AS bar_count
FROM stock_prices
GROUP BY ticker, time_bucket('1 minute', timestamp)
WITH NO DATA;

-- Refresh policy: refresh candles from 2h ago to 1min ago, every 1 minute.
-- The 1-minute end_offset prevents race conditions with the ingest worker.
SELECT add_continuous_aggregate_policy(
    'candles_1m',
    start_offset      => INTERVAL '2 hours',
    end_offset        => INTERVAL '1 minute',
    schedule_interval => INTERVAL '1 minute',
    if_not_exists     => TRUE
);

-- ── LEVEL 2: 5-Minute Feature Vectors ────────────────────────────────────────
-- Primary granularity for intraday XGBoost inference.
-- Computes micro-volatility and relative volume metrics.

DROP MATERIALIZED VIEW IF EXISTS features_5m CASCADE;

CREATE MATERIALIZED VIEW features_5m
WITH (timescaledb.continuous) AS
SELECT
    ticker,
    time_bucket('5 minutes', bucket)               AS bucket,

    -- Standard OHLCV
    first(open,  bucket)                            AS open,
    max(high)                                       AS high,
    min(low)                                        AS low,
    last(close,  bucket)                            AS close,
    sum(volume)                                     AS volume,

    -- Volume-weighted average price for the 5m bar
    sum(vwap * volume) / NULLIF(sum(volume), 0)     AS vwap_5m,

    -- Intrabar volatility: standard deviation of 1-min closes
    stddev(close)                                   AS close_std_1m,

    -- Price range within the 5-min window
    max(high) - min(low)                            AS range_5m,

    -- Bar count (how many 1m bars contributed — useful for gap detection)
    sum(bar_count)                                  AS tick_count_5m,

    -- Average 1-min volume (for vol_ratio computations upstream)
    avg(volume)                                     AS avg_bar_vol_1m

FROM candles_1m
GROUP BY ticker, time_bucket('5 minutes', bucket)
WITH NO DATA;

SELECT add_continuous_aggregate_policy(
    'features_5m',
    start_offset      => INTERVAL '4 hours',
    end_offset        => INTERVAL '5 minutes',
    schedule_interval => INTERVAL '1 minute',
    if_not_exists     => TRUE
);

-- ── LEVEL 3: 1-Hour Rolling Feature Context ──────────────────────────────────
-- Historical context window for the XGBoost lag features.
-- Garman-Klass volatility provides a robust, unbiased realized-vol estimate
-- that outperforms classic close-to-close returns² for thin markets like BIST.

DROP MATERIALIZED VIEW IF EXISTS features_1h CASCADE;

CREATE MATERIALIZED VIEW features_1h
WITH (timescaledb.continuous) AS
SELECT
    ticker,
    time_bucket('1 hour', bucket)                  AS bucket,
    first(open,  bucket)                            AS open,
    max(high)                                       AS high,
    min(low)                                        AS low,
    last(close,  bucket)                            AS close,
    sum(volume)                                     AS volume,

    -- Garman-Klass volatility estimator (dimensionless, per-hour)
    -- GK = 0.5 * ln(H/L)^2 - (2*ln2 - 1) * ln(C/O)^2
    -- Requires H, L, C, O from the same bar aggregation.
    CASE
        WHEN first(open, bucket) > 0 AND min(low) > 0
        THEN (
            0.5  * (ln(max(high)::float / NULLIF(min(low)::float,  0)))^2
            - (2.0 * ln(2.0) - 1.0)
              * (ln(last(close, bucket)::float / NULLIF(first(open, bucket)::float, 0)))^2
        )
        ELSE NULL
    END                                            AS gk_volatility_1h,

    -- Average 5m intrabar volatility (measures fragmentation of the hour)
    avg(close_std_1m)                              AS avg_intra_vol_5m,

    -- Total ticks for gap/liquidity detection
    sum(tick_count_5m)                             AS tick_count_1h,

    -- Sum of 5m volumes for the hour
    sum(volume)                                    AS total_vol_1h,

    -- Bar count (how many 5m buckets — out of 12 — have data)
    count(*)                                       AS bar_count_1h

FROM features_5m
GROUP BY ticker, time_bucket('1 hour', bucket)
WITH NO DATA;

SELECT add_continuous_aggregate_policy(
    'features_1h',
    start_offset      => INTERVAL '3 days',
    end_offset        => INTERVAL '1 hour',
    schedule_interval => INTERVAL '5 minutes',
    if_not_exists     => TRUE
);

-- ── LEVEL 4: Daily Summary ────────────────────────────────────────────────────
-- Aligns with fundamental data (P/E, DCF) which is daily-granularity.
-- The `daily_return` column is the XGBoost label generator hook
-- for supervised training (T+1 return = target).

DROP MATERIALIZED VIEW IF EXISTS features_daily CASCADE;

CREATE MATERIALIZED VIEW features_daily
WITH (timescaledb.continuous) AS
SELECT
    ticker,
    time_bucket('1 day', bucket)                   AS bucket,
    first(open,  bucket)                            AS open,
    max(high)                                       AS high,
    min(low)                                        AS low,
    last(close,  bucket)                            AS close,
    sum(volume)                                     AS volume,

    -- Daily return (O→C, not lag-adjusted — label generation uses LAG() in Python)
    CASE
        WHEN first(open, bucket) > 0
        THEN (last(close, bucket) - first(open, bucket))
              / first(open, bucket)::float
        ELSE NULL
    END                                            AS daily_oc_return,

    -- Realized volatility (sum of hourly GK vols → daily RV)
    sum(gk_volatility_1h)                          AS daily_realized_vol,

    -- Average intraday volatility
    avg(avg_intra_vol_5m)                          AS avg_intra_vol_daily,

    -- Maximum hourly GK volatility (regime spike detector)
    max(gk_volatility_1h)                          AS max_hourly_gk_vol,

    -- Total daily volume and tick count
    sum(total_vol_1h)                              AS total_vol_daily,
    sum(tick_count_1h)                             AS tick_count_daily,

    -- Number of trading hours with data (out of ~8.5h for BIST)
    count(*)                                       AS trading_hours

FROM features_1h
GROUP BY ticker, time_bucket('1 day', bucket)
WITH NO DATA;

SELECT add_continuous_aggregate_policy(
    'features_daily',
    start_offset      => INTERVAL '30 days',
    end_offset        => INTERVAL '1 day',
    schedule_interval => INTERVAL '1 hour',
    if_not_exists     => TRUE
);

-- ── Indexes on Continuous Aggregates ─────────────────────────────────────────
-- TimescaleDB auto-creates primary indexes on (ticker, bucket).
-- These covering indexes serve the inference JOIN and the regime detector.

CREATE INDEX IF NOT EXISTS idx_f1h_ticker_bucket
    ON features_1h (ticker, bucket DESC)
    INCLUDE (close, volume, gk_volatility_1h, avg_intra_vol_5m);

CREATE INDEX IF NOT EXISTS idx_fd_ticker_bucket
    ON features_daily (ticker, bucket DESC)
    INCLUDE (close, daily_realized_vol, daily_oc_return);
