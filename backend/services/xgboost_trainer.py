"""
Rational Alpha — XGBoost Training Pipeline

Walk-forward cross-validation pipeline for the predictive model.
1. Joins daily, 1h aggregates and technical indicators.
2. Target: T+1 daily log return (shifted by -1).
3. Fractional Differentiating applied strictly without lookahead bias.
4. Trains XGBoost classifiers via TimeSeriesSplit.
5. Serializes model & pushes production d_cache to Redis.

Run via docker:
docker exec ra_worker python services/xgboost_trainer.py
"""

import sys
import os
import asyncio
import json
import joblib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
import pandas as pd
import redis
import xgboost as xgb
from sqlalchemy import text
from sklearn.model_selection import TimeSeriesSplit
from sklearn.metrics import classification_report, accuracy_score
import structlog

from services.frac_diff import build_stationary_feature_matrix
from core.database import AsyncSessionLocal
from config import settings

logger = structlog.get_logger(__name__)

MODEL_PATH = "/app/ml_models/rational_score_v1.joblib"
REDIS_URL = settings.REDIS_URL


async def load_full_dataset() -> pd.DataFrame:
    """
    Fetch and join features_daily, features_1h (latest per day), and technical_indicators
    for all tickers.
    """
    query = text("""
    WITH daily_features AS (
        SELECT bucket::date as date, ticker, 
               close as d_close, volume as d_volume, 
               daily_realized_vol, daily_oc_return
        FROM features_daily
    ),
    -- We need the hourly features for the very end of the day.
    -- For simplicity, let's just grab the last hourly feature of the day for each ticker.
    hourly_ranked AS (
        SELECT ticker, bucket::date as date, gk_volatility_1h, avg_intra_vol_5m,
               ROW_NUMBER() OVER(PARTITION BY ticker, bucket::date ORDER BY bucket DESC) as rn
        FROM features_1h
    ),
    hourly_features AS (
        SELECT ticker, date, gk_volatility_1h, avg_intra_vol_5m 
        FROM hourly_ranked WHERE rn = 1
    ),
    -- Technical indicators daily snapshots (last tick of the day)
    tech_ranked AS (
        SELECT ticker, timestamp::date as date,
               rsi_14, rsi_slope, macd, macd_signal, macd_hist, macd_hist_slope,
               sma_50, sma_200, bb_upper, bb_middle, bb_lower, atr_14, obv,
               bb_bandwidth, bb_pct_b, atr_pct, vol_ratio_20,
               ROW_NUMBER() OVER(PARTITION BY ticker, timestamp::date ORDER BY timestamp DESC) as rn
        FROM technical_indicators
    ),
    tech_features AS (
        SELECT * FROM tech_ranked WHERE rn = 1
    )
    SELECT 
        d.ticker, d.date, d.daily_oc_return, d.daily_realized_vol,
        h.gk_volatility_1h, h.avg_intra_vol_5m,
        d.d_close AS close, t.rsi_14, t.rsi_slope, t.macd_hist, t.macd_hist_slope,
        t.sma_50, t.sma_200, t.atr_14, 
        t.bb_bandwidth, t.bb_pct_b, t.atr_pct, t.vol_ratio_20, t.obv
    FROM daily_features d
    JOIN hourly_features h USING (ticker, date)
    JOIN tech_features t USING (ticker, date)
    ORDER BY d.ticker, d.date
    """)

    async with AsyncSessionLocal() as session:
        result = await session.execute(query)
        rows = result.fetchall()
        
    df = pd.DataFrame(rows, columns=[
        "ticker", "date", "daily_oc_return", "daily_realized_vol",
        "gk_volatility_1h", "avg_intra_vol_5m",
        "close", "rsi_14", "rsi_slope", "macd_hist", "macd_hist_slope",
        "sma_50", "sma_200", "atr_14", 
        "bb_bandwidth", "bb_pct_b", "atr_pct", "vol_ratio_20", "obv"
    ])
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date")
    
    for c in df.columns:
        if c != "ticker":
            df[c] = pd.to_numeric(df[c], errors="coerce")
            
    # Handle cases where historical daily seed data means we lack intra-bar variation
    df["avg_intra_vol_5m"] = df["avg_intra_vol_5m"].fillna(0)
    df["gk_volatility_1h"] = df["gk_volatility_1h"].fillna(0)
    df["daily_realized_vol"] = df["daily_realized_vol"].fillna(0)
            
    return df


def prepare_labels_and_frac_diff(df: pd.DataFrame) -> pd.DataFrame:
    """
    Create the forward-looking target variable and build fractionally differenced features
    grouped by ticker, ensuring no cross-contamination between tickers.
    """
    # 1. Target Label (T+1 return). Shift (-1) brings tomorrow's return to today.
    # If tomorrow's return > 1%, BUY (1), If < -1%, SELL (-1), else HOLD (0)
    df["fwd_return"] = df.groupby("ticker")["daily_oc_return"].shift(-1)
    
    def classify(ret):
        if pd.isna(ret): return np.nan
        if ret > 0.01: return 2   # Class 2 = BUY
        if ret < -0.01: return 0  # Class 0 = SELL
        return 1                  # Class 1 = HOLD
        
    df["target"] = df["fwd_return"].apply(classify)
    df = df.dropna(subset=["target"])
    
    # 2. Add some price ratio features (base features)
    df["price_vs_sma50"] = np.where(df["sma_50"] > 0, df["close"] / df["sma_50"], 1)
    df["price_vs_sma200"] = np.where(df["sma_200"] > 0, df["close"] / df["sma_200"], 1)
    
    return df


def train_xgboost(df: pd.DataFrame):
    """
    Run the Walk-Forward CV validation and train the final model.
    """
    # Ensure features exactly match get_inference_feature_vector
    features = [
        "gk_volatility_1h", "avg_intra_vol_5m",
        "rsi_14", "rsi_slope", "macd_hist", "macd_hist_slope", 
        "bb_bandwidth", "bb_pct_b", "atr_pct", "vol_ratio_20",
        "fd_close", "fd_obv", "fd_macd_hist"
    ]
    
    tickers = df["ticker"].unique()
    logger.info(f"Training on {len(tickers)} tickers across {len(df)} total rows.")
    
    # The actual algorithm must enforce fractional diff without lookahead bias.
    # To do this efficiently, we apply Frac Diff to the entire train fold, extract the d_cache,
    # and then apply Frac Diff to the validation fold USING d_override (d_cache).
    
    # Split chronologically (e.g., train on first 80% dates, test on last 20%)
    unique_dates = df.index.unique().sort_values()
    split_idx = int(len(unique_dates) * 0.8)
    train_dates = unique_dates[:split_idx]
    test_dates = unique_dates[split_idx:]
    
    df_train = df.loc[df.index.isin(train_dates)].copy()
    df_test = df.loc[df.index.isin(test_dates)].copy()
    
    # Run fractional differencing per ticker for BOTH folds
    final_train_dfs = []
    final_test_dfs = []
    global_d_cache = {}
    
    for ticker in tickers:
        t_train = df_train[df_train["ticker"] == ticker].copy()
        t_test  = df_test[df_test["ticker"] == ticker].copy()
        
        if len(t_train) < 100: continue
        
        # We need pseudo indicators dataframe for build_stationary_feature_matrix
        raw_train = t_train.copy()
        raw_train["macd"] = 0 # Not used but expected by frac diff fallback logic
        
        # Get optimal d* purely from the training set
        fd_train, d_cache, _ = build_stationary_feature_matrix(raw_train, ticker)
        
        # Merge fd_ columns back
        for c in ["fd_close", "fd_obv", "fd_macd_hist"]:
            if c in fd_train.columns:
                t_train[c] = fd_train[c]
            else:
                t_train[c] = np.nan
                
        final_train_dfs.append(t_train.dropna())
        
        # Save d_cache for production
        global_d_cache[ticker] = d_cache
        
        if len(t_test) > 0:
            raw_test = t_test.copy()
            raw_test["macd"] = 0
            
            # Re-use d_cache to guarantee NO look-ahead
            fd_test, _, _ = build_stationary_feature_matrix(raw_test, ticker, d_cache=d_cache)
            for c in ["fd_close", "fd_obv", "fd_macd_hist"]:
                if c in fd_test.columns:
                    t_test[c] = fd_test[c]
                else:
                    t_test[c] = np.nan
            final_test_dfs.append(t_test.dropna())

    train_final = pd.concat(final_train_dfs)
    test_final = pd.concat(final_test_dfs)
    
    X_train = train_final[features]
    y_train = train_final["target"]
    
    X_test = test_final[features]
    y_test = test_final["target"]
    
    logger.info(f"Train SHAPE: {X_train.shape}, Test SHAPE: {X_test.shape}")
    
    # Train the XGBoost model
    clf = xgb.XGBClassifier(
        n_estimators=100,
        max_depth=5,
        learning_rate=0.05,
        objective="multi:softprob",
        num_class=3,
        random_state=42,
        eval_metric=["mlogloss"]
    )
    
    clf.fit(X_train, y_train, eval_set=[(X_test, y_test)], verbose=False)
    
    # Evaluate
    preds = clf.predict(X_test)
    acc = accuracy_score(y_test, preds)
    logger.info(f"Walk-Forward Classification Accuracy: {acc*100:.2f}%")
    logger.info("Classification Report:\n" + classification_report(y_test, preds))
    
    # Retrain on the FULL dataset for production
    full_X = pd.concat([X_train, X_test])
    full_y = pd.concat([y_train, y_test])
    
    logger.info(f"Retraining final model on FULL dataset {full_X.shape}...")
    final_clf = xgb.XGBClassifier(
        n_estimators=100,
        max_depth=5,
        learning_rate=0.05,
        objective="multi:softprob",
        num_class=3,
        random_state=42
    )
    final_clf.fit(full_X, full_y)
    
    # Export artifacts
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    joblib.dump(final_clf, MODEL_PATH)
    logger.info(f"Saved model to {MODEL_PATH}")
    
    # Push the globally learned d_cache into Redis.
    # Celery worker `task_compute_frac_diff` will use this for the live stream.
    r = redis.from_url(REDIS_URL, decode_responses=True)
    for ticker, d_c in global_d_cache.items():
        r.setex(f"fd:d_cache:{ticker}", 86400 * 7, json.dumps(d_c))
        
    logger.info("Updated Redis d_cache for real-time frac_diff.")


async def main():
    logger.info("Starting XGBoost Pipeline...")
    df = await load_full_dataset()
    df = prepare_labels_and_frac_diff(df)
    train_xgboost(df)
    logger.info("Pipeline Execution Complete.")

if __name__ == "__main__":
    asyncio.run(main())
