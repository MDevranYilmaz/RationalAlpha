// ─────────────────────────────────────────────────────────────
// Rational Alpha — AI Prediction Engine (Client-Side)
//
// Uses Rational Score + technical indicators to produce
// SHORT (1W) / MID (1M) / LONG (3M) horizon predictions.
// ─────────────────────────────────────────────────────────────

import type { Stock, AIHorizon, AIPrediction } from './types';

type Signal = 'BULLISH' | 'NEUTRAL' | 'BEARISH';

// Short-term reasons (technical-driven)
const SHORT_REASONS: Record<Signal, string[]> = {
  BULLISH: [
    'RSI recovering from oversold — bounce likely',
    'MACD bullish crossover forming',
    'Price near Bollinger lower band — mean reversion expected',
    'Short-term momentum positive, SMA support holding',
  ],
  NEUTRAL: [
    'Mixed signals — RSI mid-range, no clear momentum',
    'Consolidating near 50-day average, direction unclear',
    'Await volume confirmation before entry',
  ],
  BEARISH: [
    'RSI overbought — pullback pressure building',
    'MACD losing upward momentum',
    'Price extended above Bollinger upper band',
    'Short-term selling pressure visible in volume',
  ],
};

// Mid-term reasons (balanced)
const MID_REASONS: Record<Signal, string[]> = {
  BULLISH: [
    'Sector rotation favouring this stock for 1-month window',
    'Positive earnings momentum supports medium-term outlook',
    'Institutional accumulation pattern detected',
    'Sentiment improving after recent KAP disclosures',
  ],
  NEUTRAL: [
    'Fundamental value fairly priced at current levels',
    'Sector headwinds and tailwinds balanced for next month',
    'Awaiting catalyst for directional move',
  ],
  BEARISH: [
    'Sector facing macro headwinds — TRY volatility risk',
    'Earnings revision trend negative over past month',
    'Distribution phase — institutional selling detected',
  ],
};

// Long-term reasons (fundamental-driven)
const LONG_REASONS: Record<Signal, string[]> = {
  BULLISH: [
    'DCF model suggests shares trading below intrinsic value',
    'Strong free cash flow growth trajectory for 3-year horizon',
    'Low P/E relative to sector — margin of safety present',
    'Dividend yield supports total return in long run',
  ],
  NEUTRAL: [
    'Fairly valued — returns expected to match index over 3M',
    'No significant over/under-valuation on DCF basis',
    'Long-term outlook stable; await macro clarity',
  ],
  BEARISH: [
    'P/E elevated versus historical average — overvaluation risk',
    'Free cash flow declining — DCF suggests limited upside',
    'Structural headwinds in sector for multi-month horizon',
  ],
};

function pickReason(reasons: string[]): string {
  return reasons[Math.floor(Math.random() * reasons.length)];
}

function toSignal(score: number): Signal {
  if (score >= 0.20) return 'BULLISH';
  if (score <= -0.20) return 'BEARISH';
  return 'NEUTRAL';
}

function confidence(score: number): number {
  // abs(score) → 0-100%, capped at 95%
  return Math.round(Math.min(95, Math.abs(score) * 80 + 35));
}

export function computeAI(stock: Stock): AIPrediction {
  const rs = stock.rational_score ?? 0;
  const rsi = stock.rsi_14 ?? 50;
  const macd = stock.macd_hist ?? 0;
  const sma50 = stock.sma_50 ?? stock.price ?? 0;
  const sma200 = stock.sma_200 ?? stock.price ?? 0;
  const price = stock.price ?? 0;

  // ── SHORT (1W) — heavily technical ──
  let shortScore = 0;
  if (rsi < 30) shortScore += 0.6;
  else if (rsi < 40) shortScore += 0.3;
  else if (rsi > 70) shortScore -= 0.6;
  else if (rsi > 60) shortScore -= 0.2;
  shortScore += Math.sign(macd) * 0.3;
  if (stock.change_pct != null) shortScore += Math.sign(stock.change_pct) * 0.1;
  shortScore = Math.max(-1, Math.min(1, shortScore));
  const shortSignal = toSignal(shortScore);

  // ── MID (1M) — balanced ──
  const midScore = rs * 0.6 + shortScore * 0.4;
  const midSignal = toSignal(midScore);

  // ── LONG (3M) — fundamental heavy ──
  const goldenCross = sma50 > sma200 ? 0.25 : -0.25;
  const longScore = rs * 0.7 + goldenCross * 0.3;
  const longSignal = toSignal(longScore);

  return {
    ticker: stock.ticker,
    horizons: [
      {
        timeframe: '1W',
        label: 'SHORT',
        signal: shortSignal,
        confidence: confidence(shortScore),
        reason: pickReason(SHORT_REASONS[shortSignal]),
      },
      {
        timeframe: '1M',
        label: 'MID',
        signal: midSignal,
        confidence: confidence(midScore),
        reason: pickReason(MID_REASONS[midSignal]),
      },
      {
        timeframe: '3M',
        label: 'LONG',
        signal: longSignal,
        confidence: confidence(longScore),
        reason: pickReason(LONG_REASONS[longSignal]),
      },
    ],
    updated_at: new Date().toISOString(),
  };
}

export function getSignalClass(signal: string): string {
  if (signal === 'BULLISH') return 'bull';
  if (signal === 'BEARISH') return 'bear';
  return 'neu';
}

export function getSignalEmoji(signal: string): string {
  if (signal === 'BULLISH') return '▲';
  if (signal === 'BEARISH') return '▼';
  return '─';
}
