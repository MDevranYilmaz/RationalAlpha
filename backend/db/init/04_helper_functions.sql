-- ============================================================
-- Rational Alpha — Server-Side Helper Functions
-- 04_helper_functions.sql
--
-- Stored procedures and functions called by Celery workers:
--
--   refresh_feature_cascade()     — refresh all CA levels in order
--   get_inference_feature_vector() — pre-built XGBoost inference query
--                                    as a SQL function for prepared execution
--
-- ============================================================

-- ── 1. Refresh Feature Cascade ───────────────────────────────────────────────
-- Called by the Celery analytics worker after bulk price ingest.
-- Refreshes all four Continuous Aggregate levels in dependency order
-- (finest → coarsest) within a configurable time window.

CREATE OR REPLACE PROCEDURE refresh_feature_cascade(
    p_from_ts  TIMESTAMPTZ DEFAULT NOW() - INTERVAL '2 hours',
    p_to_ts    TIMESTAMPTZ DEFAULT NOW()
)
LANGUAGE plpgsql AS $$
BEGIN
    -- Level 1: 1-minute candles
    CALL refresh_continuous_aggregate(
        'candles_1m',
        p_from_ts - INTERVAL '5 minutes',  -- slight lookback buffer
        p_to_ts
    );

    -- Level 2: 5-minute features
    CALL refresh_continuous_aggregate(
        'features_5m',
        p_from_ts - INTERVAL '10 minutes',
        p_to_ts
    );

    -- Level 3: 1-hour features
    CALL refresh_continuous_aggregate(
        'features_1h',
        p_from_ts - INTERVAL '1 hour',
        p_to_ts
    );

    -- Level 4: Daily summary
    CALL refresh_continuous_aggregate(
        'features_daily',
        p_from_ts - INTERVAL '1 day',
        p_to_ts
    );
END;
$$;

-- ── 2. XGBoost Inference Feature Vector Function ──────────────────────────────
-- Assembles a complete single-row feature vector for real-time inference.
-- Merges the pre-computed 1h aggregate with the unmateriailzed real-time tail.
--
-- Returns one row per call with all features needed by the XGBoost model.
-- Designed to be executed as a prepared statement via asyncpg for <5ms latency.

CREATE OR REPLACE FUNCTION get_inference_feature_vector(p_ticker TEXT)
RETURNS TABLE (
    -- Metadata
    ticker              TEXT,
    inference_ts        TIMESTAMPTZ,
    rt_last_tick        TIMESTAMPTZ,
    rt_tick_count       BIGINT,

    -- Price features
    close               NUMERIC,
    close_lag_1h        NUMERIC,
    close_lag_4h        NUMERIC,
    return_1h           NUMERIC,
    return_4h           NUMERIC,

    -- Volume features
    volume              BIGINT,
    rt_volume           BIGINT,
    rt_volume_ratio     NUMERIC,

    -- Volatility features
    gk_volatility_1h    DOUBLE PRECISION,
    avg_intra_vol_5m    NUMERIC,
    rt_range            NUMERIC,

    -- Technical indicators (from technical_indicators table)
    rsi_14              NUMERIC,
    rsi_slope           NUMERIC,
    macd_hist           NUMERIC,
    macd_hist_slope     NUMERIC,
    bb_bandwidth        NUMERIC,
    bb_pct_b            NUMERIC,
    atr_pct             NUMERIC,
    vol_ratio_20        NUMERIC,

    -- Fractionally differentiated stationary series
    fd_close            NUMERIC,
    fd_obv              NUMERIC,
    fd_macd_hist        NUMERIC
)
LANGUAGE sql STABLE AS $$
WITH

-- ── Step 1: Historical context from the 1h aggregate (pre-computed) ───────────
historical_context AS (
    SELECT
        h.ticker,
        h.bucket,
        h.close                                                     AS h_close,
        h.volume                                                    AS h_volume,
        h.gk_volatility_1h,
        h.avg_intra_vol_5m,

        -- Lag features using window functions over the most recent 5 buckets
        LAG(h.close, 1) OVER (PARTITION BY h.ticker ORDER BY h.bucket) AS close_lag_1h,
        LAG(h.close, 4) OVER (PARTITION BY h.ticker ORDER BY h.bucket) AS close_lag_4h

    FROM features_1h h
    WHERE h.ticker = p_ticker
      AND h.bucket >= NOW() - INTERVAL '6 hours'
    ORDER BY h.bucket DESC
    LIMIT 5
),

-- Pick only the single most recent row after windowing
latest_hc AS (
    SELECT * FROM historical_context ORDER BY bucket DESC LIMIT 1
),

-- ── Step 2: Latest technical indicators (aligned to same hour) ────────────────
latest_ti AS (
    SELECT
        ti.rsi_14,
        ti.rsi_slope,
        ti.macd_hist,
        ti.macd_hist_slope,
        ti.bb_bandwidth,
        ti.bb_pct_b,
        ti.atr_pct,
        ti.vol_ratio_20,
        ti.fd_close,
        ti.fd_obv,
        ti.fd_macd_hist
    FROM technical_indicators ti
    WHERE ti.ticker = p_ticker
    ORDER BY ti.timestamp DESC
    LIMIT 1
),

-- ── Step 3: Real-time tail — ticks NOT yet in Continuous Aggregate ────────────
-- These are the bars that arrived after the last aggregate refresh.
realtime_tail AS (
    SELECT
        ticker,
        last(close,  timestamp)     AS rt_close,
        sum(volume)                 AS rt_volume,
        max(high) - min(low)        AS rt_range,
        count(*)                    AS rt_tick_count,
        max(timestamp)              AS rt_last_tick
    FROM stock_prices
    WHERE ticker = p_ticker
      AND timestamp > (
          SELECT COALESCE(
              MAX(bucket) + INTERVAL '5 minutes',
              NOW() - INTERVAL '2 hours'
          )
          FROM candles_1m WHERE ticker = p_ticker
      )
    GROUP BY ticker
)

-- ── Step 4: Merge and return ──────────────────────────────────────────────────
SELECT
    p_ticker                                                        AS ticker,
    NOW()                                                           AS inference_ts,
    rt.rt_last_tick,
    COALESCE(rt.rt_tick_count, 0)                                   AS rt_tick_count,

    -- Use real-time close if available, else fall back to last aggregate close
    COALESCE(rt.rt_close, lhc.h_close)                             AS close,
    lhc.close_lag_1h,
    lhc.close_lag_4h,

    -- Return series: strictly backward-looking
    CASE
        WHEN lhc.close_lag_1h > 0
        THEN (COALESCE(rt.rt_close, lhc.h_close) - lhc.close_lag_1h)
              / lhc.close_lag_1h
        ELSE NULL
    END                                                             AS return_1h,
    CASE
        WHEN lhc.close_lag_4h > 0
        THEN (lhc.h_close - lhc.close_lag_4h) / lhc.close_lag_4h
        ELSE NULL
    END                                                             AS return_4h,

    -- Volume
    lhc.h_volume                                                    AS volume,
    COALESCE(rt.rt_volume, 0)                                       AS rt_volume,
    CASE
        WHEN lhc.h_volume > 0
        THEN COALESCE(rt.rt_volume, 0)::numeric / lhc.h_volume
        ELSE NULL
    END                                                             AS rt_volume_ratio,

    -- Volatility
    lhc.gk_volatility_1h,
    lhc.avg_intra_vol_5m,
    COALESCE(rt.rt_range, 0)                                        AS rt_range,

    -- Technical indicators
    ti.rsi_14,
    ti.rsi_slope,
    ti.macd_hist,
    ti.macd_hist_slope,
    ti.bb_bandwidth,
    ti.bb_pct_b,
    ti.atr_pct,
    ti.vol_ratio_20,

    -- Fractionally differentiated features
    ti.fd_close,
    ti.fd_obv,
    ti.fd_macd_hist

FROM latest_hc lhc
CROSS JOIN latest_ti ti
LEFT  JOIN realtime_tail rt ON rt.ticker = p_ticker;
$$;

-- ── 3. Compute Extended ML Features (server-side) ────────────────────────────
-- Called from the Celery analytics worker immediately after
-- compute_and_store_indicators() persists the base indicator row.
-- Updates the ML-specific derived columns for the latest timestamp.

CREATE OR REPLACE FUNCTION compute_extended_ml_features(p_ticker TEXT)
RETURNS VOID
LANGUAGE plpgsql AS $$
DECLARE
    v_ts        TIMESTAMPTZ;
    v_rsi_prev  NUMERIC;
    v_hist_prev NUMERIC;
    v_close     NUMERIC;
    v_upper     NUMERIC;
    v_lower     NUMERIC;
    v_middle    NUMERIC;
    v_atr       NUMERIC;
    v_obv       BIGINT;
    v_vol       BIGINT;
    v_avg_vol   NUMERIC;
BEGIN
    -- Fetch the two most recent rows to compute slopes
    SELECT
        timestamp, rsi_14, macd_hist, bb_upper, bb_lower, bb_middle, atr_14, obv
    INTO v_ts, v_rsi_prev, v_hist_prev, v_upper, v_lower, v_middle, v_atr, v_obv
    FROM technical_indicators
    WHERE ticker = p_ticker
    ORDER BY timestamp DESC
    LIMIT 1;

    IF v_ts IS NULL THEN RETURN; END IF;

    -- Get current close price for atr_pct
    SELECT close INTO v_close
    FROM stock_prices
    WHERE ticker = p_ticker
    ORDER BY timestamp DESC
    LIMIT 1;

    -- Average volume over last 20 bars
    SELECT avg(volume) INTO v_avg_vol
    FROM (
        SELECT volume FROM stock_prices
        WHERE ticker = p_ticker
        ORDER BY timestamp DESC
        LIMIT 20
    ) sub;

    -- Current volume (latest bar)
    SELECT volume INTO v_vol
    FROM stock_prices
    WHERE ticker = p_ticker
    ORDER BY timestamp DESC
    LIMIT 1;

    -- Previous row's RSI and MACD hist for slope calculation
    WITH prev AS (
        SELECT rsi_14, macd_hist
        FROM technical_indicators
        WHERE ticker = p_ticker
        ORDER BY timestamp DESC
        LIMIT 1 OFFSET 1
    )
    UPDATE technical_indicators SET
        -- Bollinger bandwidth = (upper - lower) / middle
        bb_bandwidth    = CASE WHEN v_middle > 0
                               THEN (v_upper - v_lower) / v_middle ELSE NULL END,
        -- %B = (close - lower) / (upper - lower)
        bb_pct_b        = CASE WHEN (v_upper - v_lower) > 0
                               THEN (v_close - v_lower) / (v_upper - v_lower) ELSE NULL END,
        -- ATR as % of close
        atr_pct         = CASE WHEN v_close > 0
                               THEN v_atr / v_close * 100 ELSE NULL END,
        -- Volume ratio vs 20-bar average
        vol_ratio_20    = CASE WHEN v_avg_vol > 0
                               THEN v_vol::numeric / v_avg_vol ELSE NULL END,
        -- RSI slope (momentum of momentum)
        rsi_slope       = technical_indicators.rsi_14 - (SELECT rsi_14 FROM prev),
        -- MACD histogram slope (acceleration)
        macd_hist_slope = technical_indicators.macd_hist - (SELECT macd_hist FROM prev)
    WHERE ticker = p_ticker AND timestamp = v_ts;

END;
$$;
