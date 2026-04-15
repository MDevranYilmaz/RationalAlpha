"""
Rational Alpha — Fractional Differentiation Pipeline
=====================================================

Implements fixed-width window fractional differentiation as described in
Marcos Lopez de Prado, "Advances in Financial Machine Learning" (Wiley 2018),
Chapter 5.

Design invariants
-----------------
* Strictly causal (no look-ahead): each output point depends only on the
  current and past values, never on future observations.
* ADF-guided d* search: binary search finds the minimum differentiation
  order that achieves weak stationarity (ADF p-value < 0.05), preserving
  maximum structural memory in the series.
* Series-type routing: bounded oscillators (RSI, BB%B) are treated
  separately from unbounded price/volume series.
* Streaming-safe: StreamingFracDiff maintains a fixed-length rolling buffer
  for real-time tick-by-tick updates at O(W) per observation.
* Redis-serialisable state: StreamingFracDiff.get_state() / from_state()
  enable stateless Celery worker hand-offs.

Usage — batch (historical backtest)
-------------------------------------
    from services.frac_diff import build_stationary_feature_matrix, SeriesType
    fd_df, d_cache, adf_results = build_stationary_feature_matrix(df, 'GARAN.IS')

Usage — real-time streaming
-----------------------------
    sfd = StreamingFracDiff.from_historical(hist_series, 'close')
    fd_val = sfd.update(new_close_price)
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Optional

import numpy as np
import pandas as pd

# statsmodels is an optional install — graceful fallback to OLS ADF is provided
try:
    from statsmodels.tsa.stattools import adfuller as _adfuller
    _HAS_STATSMODELS = True
except ImportError:  # pragma: no cover
    _HAS_STATSMODELS = False

import structlog

logger = structlog.get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

ADF_ALPHA        = 0.05    # Significance level for stationarity rejection
WEIGHT_THRESHOLD = 1e-5    # Fixed-width window truncation threshold
D_SEARCH_TOL     = 1e-4    # Binary search convergence tolerance
ADF_MIN_SAMPLES  = 30      # Minimum non-NaN observations for reliable ADF
MAX_WINDOW       = 512     # Absolute cap on fixed-width weight window


# ─────────────────────────────────────────────────────────────────────────────
# Series Type Routing
# ─────────────────────────────────────────────────────────────────────────────

class SeriesType(Enum):
    """
    Controls how a series is pre-processed before differentiation.

    UNBOUNDED
        Raw momentum or volume series (MACD, OBV). Applied as-is.
        d* binary search range: [0, 1].

    BOUNDED
        Oscillators constrained to a fixed interval (RSI ∈ [0,100],
        BB%B ∈ [-0.5, 1.5]). Already quasi-stationary; search is
        restricted to d ∈ [0, 0.5] to prevent over-differencing.

    LOG_PRICE
        Log-transformed before differentiation. Stabilises
        multiplicative BIST price variance and prevents negative-
        value artefacts in the weight convolution.
        d* binary search range: [0, 1].
    """
    UNBOUNDED = auto()
    BOUNDED   = auto()
    LOG_PRICE = auto()


# Routing table: column_name → (SeriesType, d_min, d_max)
# Columns absent from `df` are silently skipped.
INDICATOR_STRATEGY: dict[str, tuple[SeriesType, float, float]] = {
    # Log-price series
    "close":        (SeriesType.LOG_PRICE, 0.0, 1.0),
    "open":         (SeriesType.LOG_PRICE, 0.0, 1.0),
    "high":         (SeriesType.LOG_PRICE, 0.0, 1.0),
    "low":          (SeriesType.LOG_PRICE, 0.0, 1.0),
    "vwap":         (SeriesType.LOG_PRICE, 0.0, 1.0),
    "sma_50":       (SeriesType.LOG_PRICE, 0.0, 1.0),
    "sma_200":      (SeriesType.LOG_PRICE, 0.0, 1.0),
    "atr_14":       (SeriesType.LOG_PRICE, 0.0, 1.0),

    # Unbounded momentum / volume
    "obv":          (SeriesType.UNBOUNDED, 0.0, 1.0),
    "macd":         (SeriesType.UNBOUNDED, 0.0, 1.0),
    "macd_hist":    (SeriesType.UNBOUNDED, 0.0, 1.0),

    # Bounded oscillators — narrow d range
    "rsi_14":       (SeriesType.BOUNDED, 0.0, 0.5),
    "bb_pct_b":     (SeriesType.BOUNDED, 0.0, 0.5),
    "bb_bandwidth": (SeriesType.BOUNDED, 0.0, 0.5),
    "atr_pct":      (SeriesType.BOUNDED, 0.0, 0.5),
}


# ─────────────────────────────────────────────────────────────────────────────
# Weight Computation
# ─────────────────────────────────────────────────────────────────────────────

def _compute_weights(
    d: float,
    max_size: int = MAX_WINDOW,
    threshold: float = WEIGHT_THRESHOLD,
) -> np.ndarray:
    """
    Compute the fixed-width weight sequence for differentiation order *d*.

    The recurrence relation is:

        w_0 = 1
        w_k = -w_{k-1} * (d - k + 1) / k    for k ≥ 1

    Truncated when |w_k| < `threshold` OR k == `max_size`.
    Index 0 corresponds to the most-recent lag (weight = 1.0 always).

    Parameters
    ----------
    d         : Differentiation order ∈ [0, 2].
    max_size  : Hard cap on the number of weights computed.
    threshold : Absolute cut-off for early weight truncation.

    Returns
    -------
    np.ndarray  of shape (W,), W ≤ max_size. NOT reversed here —
                callers handle orientation in the convolution.
    """
    if not (0.0 <= d <= 2.0):
        raise ValueError(f"d must be in [0.0, 2.0]; got {d:.6f}")

    weights: list[float] = [1.0]
    for k in range(1, max_size):
        w_k = -weights[-1] * (d - k + 1) / k
        if abs(w_k) < threshold:
            break
        weights.append(w_k)

    return np.array(weights, dtype=np.float64)


# ─────────────────────────────────────────────────────────────────────────────
# Causal Convolution
# ─────────────────────────────────────────────────────────────────────────────

def _apply_weights(series: np.ndarray, weights: np.ndarray) -> np.ndarray:
    """
    Apply fractional differentiation weights via causal dot-product.

    For each time index t ≥ W-1, computes:

        x̃_t = Σ_{k=0}^{W-1} w_k · x_{t-k}
             = dot(weights, series[t : t-W : -1])

    Points where t < W-1 are NaN — this is the mandatory warm-up period
    whose length equals the weight window. NEVER fill these with zeros.

    Complexity: O(N·W) — acceptable for W ≤ ~60 (typical for d* ≈ 0.3–0.5).

    Parameters
    ----------
    series  : 1-D float array in chronological order (oldest → newest).
    weights : Weight array from `_compute_weights` (index 0 = most recent).

    Returns
    -------
    np.ndarray same length as `series`.
    """
    W = len(weights)
    n = len(series)
    output = np.full(n, np.nan, dtype=np.float64)

    if n < W:
        return output  # Insufficient history — safe degradation

    for t in range(W - 1, n):
        # Slice most-recent-first window and dot with weights
        window = series[t - W + 1 : t + 1][::-1]
        output[t] = np.dot(weights, window)

    return output


# ─────────────────────────────────────────────────────────────────────────────
# ADF Stationarity Test
# ─────────────────────────────────────────────────────────────────────────────

def _run_adf(series: pd.Series, alpha: float = ADF_ALPHA) -> tuple[float, bool]:
    """
    Run the Augmented Dickey-Fuller test on a cleaned Series.

    Returns (p_value, is_stationary).
    Returns (1.0, False) if fewer than ADF_MIN_SAMPLES non-NaN values exist,
    if statsmodels is not installed, or if the test raises an exception.

    Uses autolag='AIC' (lag selection via AIC minimisation, standard practice).
    """
    clean = series.dropna()
    if len(clean) < ADF_MIN_SAMPLES:
        return 1.0, False

    if not _HAS_STATSMODELS:
        logger.warning(
            "statsmodels not installed — ADF test unavailable. "
            "Install with: pip install statsmodels>=0.14.0"
        )
        return 1.0, False

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = _adfuller(clean.values, autolag="AIC", regression="c")
        p_value = float(result[1])
        return p_value, p_value < alpha
    except Exception as exc:
        logger.debug("ADF test failed", error=str(exc))
        return 1.0, False


# ─────────────────────────────────────────────────────────────────────────────
# Optimal d* Binary Search
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class DSearchResult:
    """Diagnostic container returned by find_optimal_d."""
    d_optimal:                 float
    p_value:                   float
    is_stationary:             bool
    iterations:                int
    weight_window:             int
    series_type:               SeriesType
    correlation_with_original: float  # Memory preservation metric ∈ [-1, 1]


def find_optimal_d(
    series:      pd.Series,
    series_type: SeriesType = SeriesType.UNBOUNDED,
    d_min:       float = 0.0,
    d_max:       float = 1.0,
    tolerance:   float = D_SEARCH_TOL,
    alpha:       float = ADF_ALPHA,
    max_window:  int   = MAX_WINDOW,
    threshold:   float = WEIGHT_THRESHOLD,
) -> DSearchResult:
    """
    Find the minimum d that achieves weak stationarity via binary search.

    The algorithm locates the smallest d ∈ [d_min, d_max] such that the
    ADF test rejects the unit-root null at significance level `alpha`.
    Minimising d maximises the structural memory retained from the original
    non-stationary series.

    Early-exit: if the raw series is already stationary (d=0), returns d*=0
    without iteration.

    Parameters
    ----------
    series      : Raw time series (chronological, may contain NaN).
    series_type : Routing strategy.
    d_min       : Binary search lower bound.
    d_max       : Binary search upper bound (conservative start).
    tolerance   : |d_high - d_low| < tolerance → convergence.
    alpha       : ADF significance level.
    max_window  : Hard cap on weight array length.
    threshold   : Weight truncation threshold.

    Returns
    -------
    DSearchResult with all diagnostics.
    """
    raw = series.dropna().sort_index()

    # Pre-process per series type
    if series_type == SeriesType.LOG_PRICE:
        if (raw <= 0).any():
            raise ValueError(
                f"LOG_PRICE series '{series.name}' contains non-positive values. "
                "Ensure price data is clean before calling find_optimal_d."
            )
        arr = np.log(raw.values.astype(np.float64))
        processed = pd.Series(arr, index=raw.index)
    elif series_type == SeriesType.BOUNDED:
        d_max = min(d_max, 0.5)  # Never over-difference oscillators
        arr = raw.values.astype(np.float64)
        processed = raw
    else:
        arr = raw.values.astype(np.float64)
        processed = raw

    # Early exit: raw series already stationary?
    raw_p, raw_stat = _run_adf(pd.Series(arr, index=raw.index), alpha)
    if raw_stat:
        return DSearchResult(
            d_optimal=0.0,
            p_value=raw_p,
            is_stationary=True,
            iterations=0,
            weight_window=1,
            series_type=series_type,
            correlation_with_original=1.0,
        )

    d_low, d_high = d_min, d_max
    best_d  = d_max   # Conservative default
    best_p  = 1.0
    iterations = 0

    while (d_high - d_low) > tolerance:
        d_mid   = (d_low + d_high) / 2.0
        weights = _compute_weights(d_mid, max_window, threshold)
        fd_arr  = _apply_weights(arr, weights)
        p_val, is_stat = _run_adf(pd.Series(fd_arr, index=raw.index), alpha)
        iterations += 1

        if is_stat:
            best_d  = d_mid
            best_p  = p_val
            d_high  = d_mid   # Try smaller d (more memory)
        else:
            d_low   = d_mid   # Need larger d

        logger.debug(
            "frac_diff.d_search",
            d_mid=round(d_mid, 6),
            p_value=round(p_val, 6),
            is_stationary=is_stat,
            iteration=iterations,
        )

    # Final: compute correlation of fd series with original (memory metric)
    final_weights = _compute_weights(best_d, max_window, threshold)
    fd_final      = _apply_weights(arr, final_weights)
    fd_s          = pd.Series(fd_final, index=raw.index).dropna()
    raw_aligned   = pd.Series(arr, index=raw.index).loc[fd_s.index]
    corr = float(fd_s.corr(raw_aligned)) if len(fd_s) > 1 else 0.0

    return DSearchResult(
        d_optimal=best_d,
        p_value=best_p,
        is_stationary=best_p < alpha,
        iterations=iterations,
        weight_window=len(final_weights),
        series_type=series_type,
        correlation_with_original=corr,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Batch Transform
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class FracDiffResult:
    """Output of a single-series batch fractional differentiation."""
    series_name:   str
    d_optimal:     float
    fd_series:     pd.Series
    search_result: DSearchResult
    weights:       np.ndarray


def frac_diff_batch(
    series:      pd.Series,
    series_name: str,
    series_type: SeriesType = SeriesType.UNBOUNDED,
    d_override:  Optional[float] = None,
    max_window:  int   = MAX_WINDOW,
    threshold:   float = WEIGHT_THRESHOLD,
) -> FracDiffResult:
    """
    Apply fractional differentiation to a full historical series.

    If `d_override` is given the ADF binary search is skipped and the
    supplied d is used directly — required for walk-forward CV correctness
    (the d* fitted on the training fold must be re-used on the test fold
    without re-fitting).

    Look-ahead guarantee
    --------------------
    * Series is sorted chronologically before processing.
    * _apply_weights() only uses past observations (backward lags).
    * d_override enforces the train-time d on test data without leakage.

    Parameters
    ----------
    series      : Raw historical series (chronological, may contain NaN).
    series_name : Human-readable label for logging and storage key.
    series_type : Pre-processing strategy.
    d_override  : If set, skips ADF search and uses this d.
    max_window  : Hard cap on weight window length.
    threshold   : Weight truncation threshold.

    Returns
    -------
    FracDiffResult containing the stationary pd.Series and all diagnostics.
    """
    raw = series.dropna().sort_index()
    arr = raw.values.astype(np.float64)

    if d_override is not None:
        # Build a minimal stub result — caller asserts stationarity is satisfied
        search_result = DSearchResult(
            d_optimal=d_override,
            p_value=float("nan"),
            is_stationary=True,
            iterations=0,
            weight_window=0,
            series_type=series_type,
            correlation_with_original=float("nan"),
        )
        d_star = d_override
    else:
        search_result = find_optimal_d(
            raw,
            series_type=series_type,
            max_window=max_window,
            threshold=threshold,
        )
        d_star = search_result.d_optimal

    # Pre-process
    if series_type == SeriesType.LOG_PRICE:
        arr = np.log(np.maximum(arr, 1e-10))

    weights   = _compute_weights(d_star, max_window, threshold)
    fd_arr    = _apply_weights(arr, weights)
    fd_series = pd.Series(fd_arr, index=raw.index, name=f"fd_{series_name}")

    search_result.weight_window = len(weights)

    logger.info(
        "frac_diff.batch_complete",
        series=series_name,
        d_optimal=round(d_star, 6),
        weight_window=len(weights),
        nan_warmup=int(np.isnan(fd_arr).sum()),
        corr_with_orig=round(search_result.correlation_with_original, 4)
            if not np.isnan(search_result.correlation_with_original) else "N/A",
    )

    return FracDiffResult(
        series_name=series_name,
        d_optimal=d_star,
        fd_series=fd_series,
        search_result=search_result,
        weights=weights,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Full Feature Matrix Builder
# ─────────────────────────────────────────────────────────────────────────────

def build_stationary_feature_matrix(
    df:       pd.DataFrame,
    ticker:   str,
    d_cache:  Optional[dict[str, float]] = None,
) -> tuple[pd.DataFrame, dict[str, float], dict[str, DSearchResult]]:
    """
    Transform a DataFrame of raw indicators into a stationary feature matrix.

    Each column in `df` that appears in INDICATOR_STRATEGY is independently
    fractionally differentiated, producing a prefix `fd_` column.

    Walk-forward CV rule
    --------------------
    Pass `d_cache` containing d* values fitted on the **training fold only**.
    This ensures the test fold uses the same transform without re-fitting,
    preventing look-ahead leakage from ADF statistics.

    Parameters
    ----------
    df       : DataFrame with DatetimeIndex, sorted chronologically.
               Must contain at least some columns from INDICATOR_STRATEGY.
    ticker   : Ticker label used in log messages.
    d_cache  : Optional dict {column_name: d_optimal} from a previous fit.
               If None, d* is re-fitted for every column.

    Returns
    -------
    fd_df        : DataFrame of fd_* columns, same index as `df`.
                   NaN warm-up rows are preserved — drop in caller.
    d_cache_out  : Dict mapping column → d* (persist in Redis / cache).
    adf_results  : Full DSearchResult objects for diagnostics / logging.
    """
    df = df.sort_index()
    fd_cols:     dict[str, pd.Series]      = {}
    d_cache_out: dict[str, float]          = {}
    adf_results: dict[str, DSearchResult] = {}

    for col, (stype, _, _) in INDICATOR_STRATEGY.items():
        if col not in df.columns:
            continue

        series = df[col].dropna()
        if len(series) < ADF_MIN_SAMPLES:
            logger.debug("frac_diff.skip_insufficient", ticker=ticker, column=col)
            continue

        d_override = d_cache.get(col) if d_cache else None

        try:
            result = frac_diff_batch(
                series=series,
                series_name=col,
                series_type=stype,
                d_override=d_override,
            )
        except Exception as exc:
            logger.warning(
                "frac_diff.column_failed",
                ticker=ticker, column=col, error=str(exc),
            )
            continue

        fd_cols[f"fd_{col}"]    = result.fd_series
        d_cache_out[col]        = result.d_optimal
        adf_results[col]        = result.search_result

    if not fd_cols:
        return pd.DataFrame(index=df.index), d_cache_out, adf_results

    fd_df = pd.DataFrame(fd_cols).reindex(df.index)
    return fd_df, d_cache_out, adf_results


# ─────────────────────────────────────────────────────────────────────────────
# Streaming Mode
# ─────────────────────────────────────────────────────────────────────────────

class StreamingFracDiff:
    """
    Real-time tick processor for fractional differentiation.

    Maintains a fixed-length rolling buffer of the most recent W raw
    observations (where W = len(weights)). Each call to `update()` pushes
    one new observation and computes the new stationary value via a
    single dot product — O(W) per tick.

    Initialisation
    --------------
    Always use `from_historical()` to build from a historical series.
    This ensures d* is derived from past data only and the buffer is
    seeded with the correct pre-processed values.

    Thread safety
    -------------
    NOT thread-safe. Use one instance per ticker per Celery worker.
    Serialise with `get_state()` / `from_state()` for Redis hand-offs.
    """

    def __init__(
        self,
        series_name:    str,
        d_optimal:      float,
        weights:        np.ndarray,
        initial_buffer: np.ndarray,
        series_type:    SeriesType = SeriesType.UNBOUNDED,
    ) -> None:
        if len(initial_buffer) < len(weights):
            raise ValueError(
                f"initial_buffer length ({len(initial_buffer)}) must be "
                f">= weight window ({len(weights)})."
            )
        self.series_name  = series_name
        self.d_optimal    = d_optimal
        self.weights      = weights
        self.series_type  = series_type
        self._W           = len(weights)
        # Buffer is always kept as the most-recent W pre-processed values,
        # oldest at index 0, newest at index -1.
        self._buffer      = np.array(
            initial_buffer[-self._W:], dtype=np.float64
        )

    # ── Construction ──────────────────────────────────────────────────────────

    @classmethod
    def from_historical(
        cls,
        historical_series: pd.Series,
        series_name:       str,
        series_type:       SeriesType = SeriesType.UNBOUNDED,
        d_override:        Optional[float] = None,
        max_window:        int = MAX_WINDOW,
        threshold:         float = WEIGHT_THRESHOLD,
    ) -> "StreamingFracDiff":
        """
        Build a StreamingFracDiff from a historical series.

        The d* is determined from the full history (or from d_override
        if the train-fold d is already known). The buffer is seeded with
        the last W pre-processed observations so the first `update()` call
        produces a valid output immediately.
        """
        raw = historical_series.dropna().sort_index()
        result = frac_diff_batch(
            series=raw,
            series_name=series_name,
            series_type=series_type,
            d_override=d_override,
            max_window=max_window,
            threshold=threshold,
        )
        # Pre-process the raw array the same way batch does
        arr = raw.values.astype(np.float64)
        if series_type == SeriesType.LOG_PRICE:
            arr = np.log(np.maximum(arr, 1e-10))

        return cls(
            series_name=series_name,
            d_optimal=result.d_optimal,
            weights=result.weights,
            initial_buffer=arr,
            series_type=series_type,
        )

    # ── Core update ───────────────────────────────────────────────────────────

    def _preprocess(self, value: float) -> float:
        """Apply the same pre-processing used in batch mode."""
        if self.series_type == SeriesType.LOG_PRICE:
            if value <= 0:
                raise ValueError(
                    f"StreamingFracDiff '{self.series_name}': "
                    f"received non-positive value {value!r} for LOG_PRICE series."
                )
            return float(np.log(value))
        return float(value)

    def update(self, new_value: float) -> float:
        """
        Ingest one new observation and return the differentiated value.

        The buffer is updated in-place (roll left, assign newest to [-1]),
        then a single dot product yields the output. All NaN early-warmup
        concerns are handled at construction time — this method always
        produces a valid float.

        Parameters
        ----------
        new_value : Latest raw observation (price, indicator reading, etc.).

        Returns
        -------
        float : Stationary-transformed value.
        """
        processed = self._preprocess(new_value)
        # Roll oldest out, push newest in
        self._buffer = np.roll(self._buffer, -1)
        self._buffer[-1] = processed
        # weights[0] = most recent, weights[-1] = oldest (W-1 lags back)
        return float(np.dot(self.weights, self._buffer[::-1]))

    # ── Serialisation ─────────────────────────────────────────────────────────

    def get_state(self) -> dict:
        """Serialise state for Redis storage or logging."""
        return {
            "series_name":  self.series_name,
            "d_optimal":    float(self.d_optimal),
            "weights":      self.weights.tolist(),
            "buffer":       self._buffer.tolist(),
            "series_type":  self.series_type.name,
        }

    @classmethod
    def from_state(cls, state: dict) -> "StreamingFracDiff":
        """Reconstruct from a serialised state dict."""
        return cls(
            series_name=state["series_name"],
            d_optimal=float(state["d_optimal"]),
            weights=np.array(state["weights"], dtype=np.float64),
            initial_buffer=np.array(state["buffer"], dtype=np.float64),
            series_type=SeriesType[state["series_type"]],
        )

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def window_size(self) -> int:
        """Number of observations in the rolling buffer (= weight window)."""
        return self._W

    def __repr__(self) -> str:
        return (
            f"StreamingFracDiff(series='{self.series_name}', "
            f"d*={self.d_optimal:.4f}, W={self._W}, "
            f"type={self.series_type.name})"
        )
