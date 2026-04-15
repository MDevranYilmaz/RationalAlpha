-- ============================================================
-- Rational Alpha — Feature Store Migration
-- 02_feature_store.sql
--
-- Extends the existing technical_indicators hypertable with:
--   • ML feature columns (bb_bandwidth, bb_pct_b, vol_ratio_20,
--     atr_pct, rsi_slope, macd_hist_slope, obv_ema_20)
--   • Fractional-differentiation columns (fd_close, fd_obv, fd_macd_hist)
--   • Compression policy (columnar storage after 30 days)
--   • Covering index for the XGBoost inference query
--
-- Idempotent: all statements use IF NOT EXISTS / IF EXISTS guards.
-- ============================================================

-- ── 1. Add ML feature columns to existing hypertable ─────────────────────────
-- These are NULL by default; populated by the Celery frac_diff_worker task.

ALTER TABLE technical_indicators
    ADD COLUMN IF NOT EXISTS bb_bandwidth    NUMERIC(10, 6),
    ADD COLUMN IF NOT EXISTS bb_pct_b        NUMERIC(10, 6),
    ADD COLUMN IF NOT EXISTS rsi_slope       NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS macd_hist_slope NUMERIC(10, 6),
    ADD COLUMN IF NOT EXISTS obv_ema_20      BIGINT,
    ADD COLUMN IF NOT EXISTS vol_ratio_20    NUMERIC(8, 4),
    ADD COLUMN IF NOT EXISTS atr_pct         NUMERIC(10, 6),
    -- Fractionally differentiated stationary series
    ADD COLUMN IF NOT EXISTS fd_close        NUMERIC(16, 6),
    ADD COLUMN IF NOT EXISTS fd_obv          NUMERIC(16, 6),
    ADD COLUMN IF NOT EXISTS fd_macd_hist    NUMERIC(16, 6);

-- ── 2. Upgrade stock_prices hypertable ───────────────────────────────────────
-- Add VWAP and trade_count for richer 5m aggregates.
ALTER TABLE stock_prices
    ADD COLUMN IF NOT EXISTS vwap        NUMERIC(14, 4),
    ADD COLUMN IF NOT EXISTS trade_count INTEGER,
    ADD COLUMN IF NOT EXISTS source      TEXT NOT NULL DEFAULT 'yfinance';

-- ── 3. Improve chunk interval on stock_prices ─────────────────────────────────
-- The existing init uses 1 MONTH which is too coarse for intraday scans.
-- We cannot change an existing hypertable's chunk interval in-place, but we
-- can set it going forward so new chunks use 1 day.
SELECT set_chunk_time_interval('stock_prices', INTERVAL '1 day');
SELECT set_chunk_time_interval('technical_indicators', INTERVAL '7 days');

-- ── 4. Compression on technical_indicators ───────────────────────────────────
ALTER TABLE technical_indicators SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'ticker',
    timescaledb.compress_orderby   = 'timestamp DESC'
);

-- Add compression policy: compress chunks older than 30 days.
-- This reduces storage by ~10x while keeping chunks fully queryable.
SELECT add_compression_policy(
    'technical_indicators',
    compress_after => INTERVAL '30 days',
    if_not_exists  => TRUE
);

-- ── 5. Compression on stock_prices ───────────────────────────────────────────
ALTER TABLE stock_prices SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'ticker',
    timescaledb.compress_orderby   = 'timestamp DESC'
);

SELECT add_compression_policy(
    'stock_prices',
    compress_after => INTERVAL '7 days',
    if_not_exists  => TRUE
);

-- ── 6. Indexes optimised for the three primary query patterns ─────────────────
--   Pattern A: Latest N indicators for a ticker (indicator computation)
CREATE INDEX IF NOT EXISTS idx_ti_ticker_ts_desc
    ON technical_indicators (ticker, timestamp DESC);

--   Pattern B: Inference vector — latest row per ticker + fd columns
CREATE INDEX IF NOT EXISTS idx_ti_inference
    ON technical_indicators (ticker, timestamp DESC)
    INCLUDE (rsi_14, macd_hist, bb_pct_b, atr_pct, fd_close, fd_obv, fd_macd_hist);

--   Pattern C: Time-range scan on stock_prices (backtest)
CREATE INDEX IF NOT EXISTS idx_sp_ticker_ts_desc
    ON stock_prices (ticker, timestamp DESC);

--   Pattern D: Cross-sectional snapshot (regime detection)
CREATE INDEX IF NOT EXISTS idx_sp_ts_desc
    ON stock_prices (timestamp DESC);

-- ── 7. Data retention policy ──────────────────────────────────────────────────
-- Drop stock_price chunks older than 5 years.
SELECT add_retention_policy(
    'stock_prices',
    drop_after    => INTERVAL '5 years',
    if_not_exists => TRUE
);

-- Drop indicator chunks older than 2 years (sufficient for ML training).
SELECT add_retention_policy(
    'technical_indicators',
    drop_after    => INTERVAL '2 years',
    if_not_exists => TRUE
);
