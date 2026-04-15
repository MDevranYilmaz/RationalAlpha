// ─────────────────────────────────────────────────────────────
// Rational Alpha — TypeScript Interfaces
// ─────────────────────────────────────────────────────────────

export interface Stock {
  ticker: string;
  name: string;
  sector: string | null;
  is_bist30: boolean;
  price: number | null;
  change: number | null;
  change_pct: number | null;
  volume: number | null;
  // indicators (from stock detail)
  rsi_14?: number | null;
  macd_hist?: number | null;
  sma_50?: number | null;
  sma_200?: number | null;
  // Rational Score (from analysis endpoint)
  rational_score?: number | null;
  score_label?: string | null;
}

export interface PriceBar {
  timestamp: string;
  open: number | null;
  high: number | null;
  low: number | null;
  close: number | null;
  volume: number | null;
}

export interface AIHorizon {
  timeframe: '1W' | '1M' | '3M';
  label: 'SHORT' | 'MID' | 'LONG';
  signal: 'BULLISH' | 'NEUTRAL' | 'BEARISH';
  confidence: number;  // 0–100
  reason: string;
}

export interface AIPrediction {
  ticker: string;
  horizons: AIHorizon[];
  updated_at: string;
}

export interface Position {
  id: string;           // local uuid
  ticker: string;
  name: string;
  sector: string | null;
  quantity: number;
  avg_cost: number;
  current_price: number;
  market_value: number;
  cost_basis: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  realized_pnl: number;
  daily_pnl: number;
  daily_change_pct: number;
}

export interface Portfolio {
  cash_balance: number;
  total_market_value: number;
  total_portfolio_value: number;
  initial_capital: number;
  total_pnl: number;
  total_return_pct: number;
  positions: Position[];
}

export interface Order {
  id: string;
  ticker: string;
  side: 'BUY' | 'SELL';
  order_type: 'MARKET' | 'LIMIT';
  quantity: number;
  filled_price: number | null;
  commission: number;
  bsmv: number;
  status: string;
  created_at: string;
}
