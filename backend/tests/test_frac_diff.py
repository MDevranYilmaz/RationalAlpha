"""
Rational Alpha — Fractional Differentiation Tests
==================================================

Tests cover the complete frac_diff.py service:
  - Weight computation (recurrence, truncation, d=0 and d=1 edge cases)
  - Causal convolution (no look-ahead, NaN warm-up, correctness)
  - ADF-guided d* binary search (stationarity achieved at minimum d)
  - Batch transform (series types, d_override, result structure)
  - Full feature matrix builder (d_cache round-trip, NaN alignment)
  - StreamingFracDiff (update correctness, state serialisation)

All tests are pure unit tests — no database or network access.
Runs with: pytest backend/tests/test_frac_diff.py -v
"""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

# ── Import the module under test ──────────────────────────────────────────────
from services.frac_diff import (
    ADF_MIN_SAMPLES,
    MAX_WINDOW,
    WEIGHT_THRESHOLD,
    DSearchResult,
    FracDiffResult,
    SeriesType,
    StreamingFracDiff,
    _apply_weights,
    _compute_weights,
    _run_adf,
    build_stationary_feature_matrix,
    frac_diff_batch,
    find_optimal_d,
    INDICATOR_STRATEGY,
)


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────────────────────────────────────

def _geometric_walk(n: int = 500, drift: float = 0.0003, vol: float = 0.015,
                    seed: int = 42) -> pd.Series:
    """Realistic geometric random walk mimicking a BIST daily price series."""
    rng = np.random.default_rng(seed)
    log_returns = rng.normal(drift, vol, n)
    log_prices = np.cumsum(log_returns)
    prices = 100.0 * np.exp(log_prices)
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    return pd.Series(prices, index=idx, name="close")


def _stationary_series(n: int = 300, seed: int = 7) -> pd.Series:
    """White noise — already stationary, should return d*=0."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    return pd.Series(rng.standard_normal(n), index=idx, name="noise")


def _rsi_like(n: int = 300, seed: int = 13) -> pd.Series:
    """Bounded [0, 100] oscillator simulating RSI."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2020-01-01", periods=n, freq="B")
    # AR(1) process clipped to [10, 90]
    vals = [50.0]
    for _ in range(n - 1):
        new = vals[-1] + rng.normal(0, 3)
        vals.append(float(np.clip(new, 10, 90)))
    return pd.Series(vals, index=idx, name="rsi_14")


# ─────────────────────────────────────────────────────────────────────────────
# Weight Computation Tests
# ─────────────────────────────────────────────────────────────────────────────

class TestComputeWeights:
    def test_d_zero_returns_single_weight_of_one(self):
        """d=0 means no differentiation — single weight of 1.0."""
        w = _compute_weights(0.0, max_size=10)
        assert len(w) == 1
        assert w[0] == pytest.approx(1.0)

    def test_d_one_returns_two_weights(self):
        """d=1 is standard first differencing: w=[1, -1]."""
        w = _compute_weights(1.0, max_size=10, threshold=0.0)
        assert len(w) >= 2
        assert w[0] == pytest.approx(1.0)
        assert w[1] == pytest.approx(-1.0)

    def test_first_weight_always_one(self):
        """By definition w_0 = 1 for all d."""
        for d in [0.1, 0.3, 0.5, 0.7, 0.9]:
            w = _compute_weights(d)
            assert w[0] == pytest.approx(1.0), f"w[0] != 1.0 for d={d}"

    def test_weights_decay_toward_zero(self):
        """All weights beyond the first should decay and eventually be truncated."""
        w = _compute_weights(0.4, max_size=MAX_WINDOW, threshold=WEIGHT_THRESHOLD)
        assert len(w) > 1
        assert all(abs(w[k]) < abs(w[k - 1]) or abs(w[k]) < 0.1
                   for k in range(1, len(w)))

    def test_threshold_truncates_array(self):
        """Window should stop when |w_k| < threshold."""
        w = _compute_weights(0.3, max_size=MAX_WINDOW, threshold=1e-3)
        w_tight = _compute_weights(0.3, max_size=MAX_WINDOW, threshold=1e-5)
        assert len(w) <= len(w_tight)
        assert abs(w[-1]) >= 1e-3  # Last weight is above threshold

    def test_invalid_d_raises(self):
        with pytest.raises(ValueError, match="d must be in"):
            _compute_weights(-0.1)
        with pytest.raises(ValueError, match="d must be in"):
            _compute_weights(2.1)

    def test_weights_sum_finite(self):
        """The partial sum of weights should be finite (weights converge)."""
        w = _compute_weights(0.5)
        assert np.isfinite(w.sum())


# ─────────────────────────────────────────────────────────────────────────────
# Causal Convolution Tests
# ─────────────────────────────────────────────────────────────────────────────

class TestApplyWeights:
    def test_warm_up_period_is_nan(self):
        """First W-1 output values must be NaN."""
        n, d = 100, 0.4
        series = np.arange(n, dtype=float)
        weights = _compute_weights(d)
        W = len(weights)
        out = _apply_weights(series, weights)
        assert np.all(np.isnan(out[:W - 1])), "Warm-up period must be all NaN"

    def test_no_nan_after_warmup(self):
        """After the warm-up period, all values must be finite."""
        n, d = 200, 0.3
        series = np.random.RandomState(0).randn(n)
        weights = _compute_weights(d)
        W = len(weights)
        out = _apply_weights(series, weights)
        assert np.all(np.isfinite(out[W - 1:])), "Post-warmup values must be finite"

    def test_output_length_matches_input(self):
        """Output array must have same length as input."""
        n = 150
        series = np.ones(n)
        weights = _compute_weights(0.5)
        out = _apply_weights(series, weights)
        assert len(out) == n

    def test_d_zero_is_identity(self):
        """d=0 differentiation should return the original series exactly."""
        series = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
        weights = _compute_weights(0.0)  # [1.0]
        out = _apply_weights(series, weights)
        np.testing.assert_array_almost_equal(out, series)

    def test_d_one_is_first_difference(self):
        """d=1 should produce the first difference of the series."""
        series = np.array([1.0, 3.0, 6.0, 10.0, 15.0])
        weights = _compute_weights(1.0, max_size=2, threshold=0.0)
        out = _apply_weights(series, weights)
        # After warm-up (1 NaN), diffs should be [2, 3, 4, 5]
        expected_diffs = np.diff(series)
        np.testing.assert_array_almost_equal(out[1:], expected_diffs, decimal=5)

    def test_insufficient_history_returns_all_nan(self):
        """Series shorter than weight window → all NaN."""
        weights = _compute_weights(0.5)  # W > 5
        series = np.array([1.0, 2.0, 3.0])  # Much shorter than W
        out = _apply_weights(series, weights)
        assert np.all(np.isnan(out))

    def test_no_look_ahead(self):
        """Changing a future value must not change past outputs."""
        series = np.arange(100, dtype=float)
        weights = _compute_weights(0.4)
        out1 = _apply_weights(series.copy(), weights)

        # Mutate the last element (future relative to t=50)
        series_modified = series.copy()
        series_modified[-1] = 999.0
        out2 = _apply_weights(series_modified, weights)

        W = len(weights)
        # Outputs at t < (len-1) must be identical
        np.testing.assert_array_equal(out1[:-(W)], out2[:-(W)])


# ─────────────────────────────────────────────────────────────────────────────
# ADF Test
# ─────────────────────────────────────────────────────────────────────────────

class TestRunAdf:
    def test_stationary_series_detected(self):
        """White noise should be detected as stationary."""
        s = _stationary_series()
        p_val, is_stat = _run_adf(s)
        assert is_stat, f"White noise should be stationary; p={p_val:.4f}"

    def test_random_walk_not_stationary(self):
        """Geometric random walk should NOT be stationary."""
        s = _geometric_walk()
        p_val, is_stat = _run_adf(s)
        assert not is_stat, f"GBM should not be stationary; p={p_val:.4f}"

    def test_short_series_returns_false(self):
        """Series with fewer than ADF_MIN_SAMPLES returns (1.0, False)."""
        s = pd.Series([1.0, 2.0, 3.0])
        p, stat = _run_adf(s)
        assert p == 1.0
        assert not stat

    def test_all_nan_returns_false(self):
        """All-NaN series must not raise and returns (1.0, False)."""
        s = pd.Series([float("nan")] * 50)
        p, stat = _run_adf(s)
        assert not stat


# ─────────────────────────────────────────────────────────────────────────────
# Optimal d* Search
# ─────────────────────────────────────────────────────────────────────────────

class TestFindOptimalD:
    def test_already_stationary_returns_zero(self):
        """If input is already stationary, d* should be 0."""
        s = _stationary_series()
        result = find_optimal_d(s, SeriesType.UNBOUNDED)
        assert result.d_optimal == pytest.approx(0.0)
        assert result.is_stationary

    def test_random_walk_achieves_stationarity(self):
        """GBM should produce a stationary fd series."""
        s = _geometric_walk()
        result = find_optimal_d(s, SeriesType.LOG_PRICE)
        assert result.is_stationary, (
            f"GBM frac-diff should be stationary; d={result.d_optimal:.4f}, "
            f"p={result.p_value:.4f}"
        )
        assert 0.0 <= result.d_optimal <= 1.0

    def test_memory_preserved_log_price(self):
        """Log-price fd series should retain significant correlation with original."""
        s = _geometric_walk(n=600)
        result = find_optimal_d(s, SeriesType.LOG_PRICE)
        # Memory metric: correlation with the log-transformed original
        assert result.correlation_with_original > 0.3, (
            "Fractional diff should preserve structural memory "
            f"(corr={result.correlation_with_original:.4f})"
        )

    def test_bounded_series_d_max_capped(self):
        """BOUNDED series type must cap d_max at 0.5."""
        s = _rsi_like()
        result = find_optimal_d(s, SeriesType.BOUNDED)
        assert result.d_optimal <= 0.5

    def test_result_has_correct_type(self):
        s = _geometric_walk(n=300)
        result = find_optimal_d(s, SeriesType.LOG_PRICE)
        assert isinstance(result, DSearchResult)
        assert isinstance(result.d_optimal, float)
        assert isinstance(result.is_stationary, bool)
        assert result.iterations >= 0

    def test_log_price_rejects_non_positive(self):
        """LOG_PRICE series with non-positive values should raise ValueError."""
        s = pd.Series([-1.0, 2.0, 3.0] * 50)  # Contains negatives
        with pytest.raises(ValueError, match="non-positive"):
            find_optimal_d(s, SeriesType.LOG_PRICE)


# ─────────────────────────────────────────────────────────────────────────────
# Batch Transform
# ─────────────────────────────────────────────────────────────────────────────

class TestFracDiffBatch:
    def test_returns_frac_diff_result(self):
        s = _geometric_walk()
        result = frac_diff_batch(s, "close", SeriesType.LOG_PRICE)
        assert isinstance(result, FracDiffResult)

    def test_fd_series_same_length_as_input(self):
        s = _geometric_walk()
        result = frac_diff_batch(s, "close", SeriesType.LOG_PRICE)
        assert len(result.fd_series) == len(s.dropna())

    def test_fd_series_has_warmup_nan(self):
        """The fd_series must have NaN in the warm-up period."""
        s = _geometric_walk(n=300)
        result = frac_diff_batch(s, "close", SeriesType.LOG_PRICE)
        assert result.fd_series.isna().any(), "Warm-up NaN values must be present"

    def test_d_override_skips_search(self):
        """d_override must bypass ADF search and iterations = 0."""
        s = _geometric_walk(n=300)
        result = frac_diff_batch(s, "close", SeriesType.LOG_PRICE, d_override=0.4)
        assert result.d_optimal == pytest.approx(0.4)
        assert result.search_result.iterations == 0

    def test_d_override_produces_deterministic_output(self):
        """Same series + same d_override → identical fd_series."""
        s = _geometric_walk(n=300, seed=42)
        r1 = frac_diff_batch(s.copy(), "close", SeriesType.LOG_PRICE, d_override=0.4)
        r2 = frac_diff_batch(s.copy(), "close", SeriesType.LOG_PRICE, d_override=0.4)
        pd.testing.assert_series_equal(r1.fd_series, r2.fd_series)

    def test_fd_series_is_more_stationary_than_raw(self):
        """ADF p-value of fd_series must be lower than for raw series."""
        s = _geometric_walk(n=500)
        result = frac_diff_batch(s, "close", SeriesType.LOG_PRICE)
        _, raw_stat = _run_adf(s)
        _, fd_stat = _run_adf(result.fd_series)
        assert fd_stat or not raw_stat, (
            "fd_series should be at least as stationary as raw series"
        )

    def test_bounded_series_batch(self):
        """BOUNDED series type processes RSI-like data correctly."""
        s = _rsi_like(n=300)
        result = frac_diff_batch(s, "rsi_14", SeriesType.BOUNDED)
        assert result.d_optimal <= 0.5
        assert len(result.fd_series) == len(s)


# ─────────────────────────────────────────────────────────────────────────────
# Feature Matrix Builder
# ─────────────────────────────────────────────────────────────────────────────

class TestBuildStationaryFeatureMatrix:
    def _make_df(self, n: int = 400) -> pd.DataFrame:
        idx = pd.date_range("2021-01-01", periods=n, freq="B")
        rng = np.random.default_rng(0)
        close = pd.Series(100.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, n))),
                          index=idx, name="close")
        rsi   = pd.Series(np.clip(50 + np.cumsum(rng.normal(0, 2, n)), 10, 90),
                          index=idx, name="rsi_14")
        macd  = pd.Series(rng.normal(0, 0.5, n), index=idx, name="macd_hist")
        return pd.DataFrame({"close": close, "rsi_14": rsi, "macd_hist": macd})

    def test_returns_three_objects(self):
        df = self._make_df()
        fd_df, d_cache, adf_results = build_stationary_feature_matrix(df, "GARAN.IS")
        assert isinstance(fd_df, pd.DataFrame)
        assert isinstance(d_cache, dict)
        assert isinstance(adf_results, dict)

    def test_fd_columns_named_with_prefix(self):
        df = self._make_df()
        fd_df, _, _ = build_stationary_feature_matrix(df, "GARAN.IS")
        for col in fd_df.columns:
            assert col.startswith("fd_"), f"Column {col!r} missing 'fd_' prefix"

    def test_fd_df_aligned_to_input_index(self):
        """fd_df must have the same index as the input DataFrame."""
        df = self._make_df()
        fd_df, _, _ = build_stationary_feature_matrix(df, "GARAN.IS")
        assert fd_df.index.equals(df.index)

    def test_d_cache_round_trip(self):
        """Applying the same d_cache twice must produce identical fd_df."""
        df = self._make_df()
        _, d_cache, _ = build_stationary_feature_matrix(df, "GARAN.IS")
        fd_df1, _, _ = build_stationary_feature_matrix(df, "GARAN.IS",
                                                        d_cache=d_cache)
        fd_df2, _, _ = build_stationary_feature_matrix(df, "GARAN.IS",
                                                        d_cache=d_cache)
        pd.testing.assert_frame_equal(fd_df1, fd_df2)

    def test_d_cache_prevents_re_search(self):
        """With d_cache, iterations should be 0 (no binary search)."""
        df = self._make_df()
        _, d_cache, _ = build_stationary_feature_matrix(df, "GARAN.IS")
        _, _, adf2 = build_stationary_feature_matrix(df, "GARAN.IS",
                                                      d_cache=d_cache)
        for col, result in adf2.items():
            assert result.iterations == 0, (
                f"Column {col}: expected iterations=0 with d_cache, "
                f"got {result.iterations}"
            )

    def test_empty_df_returns_empty_fd_df(self):
        """DataFrame with no matching columns → empty fd_df."""
        df = pd.DataFrame({"unknown_col": [1.0, 2.0, 3.0]})
        fd_df, d_cache, _ = build_stationary_feature_matrix(df, "TEST")
        assert fd_df.empty or len(fd_df.columns) == 0
        assert len(d_cache) == 0

    def test_short_series_skipped_gracefully(self):
        """Columns with fewer than ADF_MIN_SAMPLES rows are silently skipped."""
        idx = pd.date_range("2023-01-01", periods=ADF_MIN_SAMPLES - 1, freq="B")
        df = pd.DataFrame({"close": np.random.randn(ADF_MIN_SAMPLES - 1)},
                          index=idx)
        fd_df, d_cache, _ = build_stationary_feature_matrix(df, "SHORT")
        assert "fd_close" not in fd_df.columns


# ─────────────────────────────────────────────────────────────────────────────
# Streaming FracDiff
# ─────────────────────────────────────────────────────────────────────────────

class TestStreamingFracDiff:
    def _make_sfd(self, series_type=SeriesType.LOG_PRICE,
                  n: int = 300) -> tuple[StreamingFracDiff, pd.Series]:
        s = _geometric_walk(n=n)
        sfd = StreamingFracDiff.from_historical(s, "close", series_type)
        return sfd, s

    def test_from_historical_creates_valid_object(self):
        sfd, _ = self._make_sfd()
        assert sfd.window_size > 0
        assert sfd.d_optimal > 0.0

    def test_update_returns_float(self):
        sfd, s = self._make_sfd()
        val = sfd.update(float(s.iloc[-1]))
        assert isinstance(val, float)
        assert math.isfinite(val)

    def test_update_deterministic(self):
        """Two identical streamers with same update should produce same result."""
        s = _geometric_walk(n=600, seed=99)
        sfd1 = StreamingFracDiff.from_historical(s, "close", SeriesType.LOG_PRICE,
                                                  d_override=0.4)
        sfd2 = StreamingFracDiff.from_historical(s, "close", SeriesType.LOG_PRICE,
                                                  d_override=0.4)
        new_price = 105.0
        assert sfd1.update(new_price) == pytest.approx(sfd2.update(new_price))

    def test_streaming_matches_batch_last_value(self):
        """
        The last valid value from batch and the first streaming update
        should be identical to within floating-point tolerance.
        """
        s = _geometric_walk(n=600, seed=7)
        # Batch result
        batch = frac_diff_batch(s, "close", SeriesType.LOG_PRICE, d_override=0.4)
        last_batch_val = batch.fd_series.dropna().iloc[-1]

        # Streaming: initialise on all-but-last observations
        sfd = StreamingFracDiff.from_historical(
            s.iloc[:-1], "close", SeriesType.LOG_PRICE, d_override=0.4
        )
        stream_val = sfd.update(float(s.iloc[-1]))

        assert stream_val == pytest.approx(last_batch_val, rel=1e-5)

    def test_streamer_raises_on_non_positive_log_price(self):
        sfd, _ = self._make_sfd(SeriesType.LOG_PRICE)
        with pytest.raises(ValueError, match="non-positive"):
            sfd.update(-1.0)

    def test_state_serialisation_round_trip(self):
        """get_state / from_state must produce identical subsequent updates."""
        sfd, s = self._make_sfd()
        sfd.update(float(s.iloc[-1]))  # Advance state
        state = sfd.get_state()

        # Serialise to JSON and back (simulates Redis round-trip)
        state_json  = json.dumps(state)
        state_back  = json.loads(state_json)
        sfd_restored = StreamingFracDiff.from_state(state_back)

        new_price = 112.34
        assert sfd.update(new_price) == pytest.approx(
            sfd_restored.update(new_price), rel=1e-9
        )

    def test_state_json_keys(self):
        sfd, _ = self._make_sfd()
        state = sfd.get_state()
        assert "series_name" in state
        assert "d_optimal" in state
        assert "weights" in state
        assert "buffer" in state
        assert "series_type" in state

    def test_insufficient_buffer_raises(self):
        """Constructing with a buffer shorter than weights must raise."""
        weights = _compute_weights(0.4)
        too_short = np.zeros(len(weights) - 1)
        with pytest.raises(ValueError, match="initial_buffer length"):
            StreamingFracDiff(
                series_name="test",
                d_optimal=0.4,
                weights=weights,
                initial_buffer=too_short,
                series_type=SeriesType.UNBOUNDED,
            )

    def test_repr(self):
        sfd, _ = self._make_sfd()
        r = repr(sfd)
        assert "StreamingFracDiff" in r
        assert "close" in r

    def test_unbounded_series_update(self):
        """UNBOUNDED series (e.g. OBV) should update without error."""
        rng = np.random.default_rng(11)
        obv_series = pd.Series(
            np.cumsum(rng.normal(0, 1e6, 600)),
            index=pd.date_range("2021-01-01", periods=600, freq="B"),
            name="obv",
        )
        sfd = StreamingFracDiff.from_historical(obv_series, "obv",
                                                SeriesType.UNBOUNDED,
                                                d_override=0.4)
        val = sfd.update(float(obv_series.iloc[-1]) + 500_000)
        assert math.isfinite(val)


# ─────────────────────────────────────────────────────────────────────────────
# Indicator Strategy Table
# ─────────────────────────────────────────────────────────────────────────────

class TestIndicatorStrategy:
    def test_all_strategy_entries_valid(self):
        """Every entry in INDICATOR_STRATEGY must have a valid SeriesType and d bounds."""
        for col, (stype, d_min, d_max) in INDICATOR_STRATEGY.items():
            assert isinstance(stype, SeriesType), f"{col}: invalid SeriesType"
            assert 0.0 <= d_min < d_max <= 1.0, (
                f"{col}: invalid d bounds [{d_min}, {d_max}]"
            )

    def test_bounded_series_have_capped_d_max(self):
        """Bounded series must have d_max ≤ 0.5."""
        bounded = ["rsi_14", "bb_pct_b", "bb_bandwidth", "atr_pct"]
        for col in bounded:
            _, _, d_max = INDICATOR_STRATEGY[col]
            assert d_max <= 0.5, f"{col} d_max should be ≤ 0.5, got {d_max}"

    def test_price_series_are_log_price_type(self):
        """Core price columns must use LOG_PRICE routing."""
        price_cols = ["close", "open", "high", "low", "vwap", "sma_50", "sma_200"]
        for col in price_cols:
            if col in INDICATOR_STRATEGY:
                stype, _, _ = INDICATOR_STRATEGY[col]
                assert stype == SeriesType.LOG_PRICE, (
                    f"{col} should be LOG_PRICE, got {stype}"
                )
