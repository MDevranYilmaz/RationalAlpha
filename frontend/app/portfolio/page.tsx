'use client';

import { useEffect, useState, useMemo, useCallback } from 'react';
import type { Stock } from '@/lib/types';
import { MOCK_STOCKS, SECTOR_COLORS, getInitialCapital } from '@/lib/mockData';
import { fmt } from '@/lib/api';
import { computeAI, getSignalClass } from '@/lib/aiPrediction';

// ── Local position (works without backend) ──────────────────
interface LocalPosition {
  id: string;
  ticker: string;
  name: string;
  sector: string | null;
  quantity: number;
  avg_cost: number;
}

interface TradeLog {
  id: string;
  ticker: string;
  side: 'BUY' | 'SELL';
  quantity: number;
  price: number;
  commission: number;
  total: number;
  ts: string;
}

const COMMISSION_RATE = 0.00188;
const BSMV_RATE = 0.05;
const STORAGE_KEY_POS  = 'ra_positions';
const STORAGE_KEY_CASH = 'ra_cash';
const STORAGE_KEY_LOG  = 'ra_tradelog';
const INITIAL_CAPITAL  = getInitialCapital();

function calcCosts(value: number) {
  const commission = value * COMMISSION_RATE;
  const bsmv = commission * BSMV_RATE;
  return { commission, bsmv, total: commission + bsmv };
}

function uid(): string {
  return Math.random().toString(36).slice(2, 10);
}

// ── Add Trade Modal ──────────────────────────────────────────
function AddTradeModal({
  stocks,
  cash,
  positions,
  onClose,
  onExecute,
}: {
  stocks: Stock[];
  cash: number;
  positions: LocalPosition[];
  onClose: () => void;
  onExecute: (side: 'BUY' | 'SELL', ticker: string, qty: number, price: number) => void;
}) {
  const [side, setSide] = useState<'BUY' | 'SELL'>('BUY');
  const [ticker, setTicker] = useState(stocks[0]?.ticker ?? '');
  const [mode, setMode] = useState<'qty' | 'amount'>('qty');
  const [qty, setQty] = useState('');
  const [amount, setAmount] = useState('');
  const [err, setErr] = useState('');

  const stock = stocks.find(s => s.ticker === ticker);
  const price = stock?.price ?? 0;
  const position = positions.find(p => p.ticker === ticker);

  const parsedQty = useMemo(() => {
    if (mode === 'qty') return parseInt(qty) || 0;
    return price > 0 ? Math.floor(parseFloat(amount) / price) : 0;
  }, [mode, qty, amount, price]);

  const tradeValue = parsedQty * price;
  const { commission, bsmv, total } = calcCosts(tradeValue);
  const totalCost = side === 'BUY' ? tradeValue + total : tradeValue - total;

  function submit() {
    setErr('');
    if (parsedQty <= 0) { setErr('Enter a valid quantity or amount.'); return; }
    if (side === 'BUY' && tradeValue + total > cash) {
      setErr(`Insufficient cash. Need ${fmt.price(tradeValue + total)}, available ${fmt.price(cash)}`);
      return;
    }
    if (side === 'SELL') {
      const held = position?.quantity ?? 0;
      if (parsedQty > held) { setErr(`You only hold ${held} shares of ${ticker.replace('.IS', '')}.`); return; }
    }
    onExecute(side, ticker, parsedQty, price);
    onClose();
  }

  return (
    <div className="modal-overlay" onClick={e => e.target === e.currentTarget && onClose()}>
      <div className="modal">
        <div className="modal-header">
          <span className="modal-title">New Trade</span>
          <button className="modal-close" onClick={onClose}>✕</button>
        </div>

        {/* Buy / Sell toggle */}
        <div style={{ display: 'flex', gap: 8, marginBottom: 18 }}>
          {(['BUY', 'SELL'] as const).map(s => (
            <button
              key={s}
              className={`btn ${side === s ? (s === 'BUY' ? 'btn-success' : 'btn-danger') : 'btn-ghost'}`}
              style={{ flex: 1 }}
              onClick={() => setSide(s)}
            >
              {s === 'BUY' ? '▲ BUY' : '▼ SELL'}
            </button>
          ))}
        </div>

        {/* Stock select */}
        <div className="form-group">
          <label className="form-label">Stock</label>
          <select className="form-select" value={ticker} onChange={e => setTicker(e.target.value)}>
            {(side === 'SELL' ? stocks.filter(s => positions.some(p => p.ticker === s.ticker && p.quantity > 0)) : stocks)
              .map(s => (
                <option key={s.ticker} value={s.ticker}>
                  {s.ticker.replace('.IS', '')} — {s.name} — {fmt.price(s.price)}
                </option>
              ))}
          </select>
          {stock && (
            <div style={{ marginTop: 4, fontSize: '0.78rem', color: 'var(--text-secondary)', display: 'flex', gap: 12 }}>
              <span>Price: <strong className="mono">{fmt.price(price)}</strong></span>
              {position && <span>Held: <strong className="mono">{position.quantity} shares</strong></span>}
            </div>
          )}
        </div>

        {/* Mode toggle */}
        <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
          {(['qty', 'amount'] as const).map(m => (
            <button
              key={m}
              className={`btn btn-sm ${mode === m ? 'btn-primary' : 'btn-ghost'}`}
              onClick={() => setMode(m)}
            >
              {m === 'qty' ? '# Shares' : '₺ Amount'}
            </button>
          ))}
        </div>

        {mode === 'qty' ? (
          <div className="form-group">
            <label className="form-label">Number of Shares</label>
            <input
              type="number"
              className="form-input"
              placeholder="e.g. 100"
              min="1"
              value={qty}
              onChange={e => setQty(e.target.value)}
            />
          </div>
        ) : (
          <div className="form-group">
            <label className="form-label">Amount in TRY (₺)</label>
            <input
              type="number"
              className="form-input"
              placeholder="e.g. 50000"
              min="1"
              value={amount}
              onChange={e => setAmount(e.target.value)}
            />
            {parsedQty > 0 && <div style={{ marginTop: 4, fontSize: '0.78rem', color: 'var(--text-secondary)' }}>≈ {parsedQty} shares at {fmt.price(price)}</div>}
          </div>
        )}

        {/* Cost preview */}
        {parsedQty > 0 && (
          <div className="card" style={{ marginBottom: 14, padding: '12px 14px', background: 'var(--bg-elevated)' }}>
            <div className="cost-row"><span>Trade value</span><span className="mono">{fmt.price(tradeValue)}</span></div>
            <div className="cost-row"><span>Commission (0.188%)</span><span className="mono">{fmt.price(commission)}</span></div>
            <div className="cost-row"><span>BSMV (5% of commission)</span><span className="mono">{fmt.price(bsmv)}</span></div>
            <div className="cost-row">
              <span>{side === 'BUY' ? 'Total cost' : 'Net proceeds'}</span>
              <span className={`mono ${side === 'BUY' ? 'text-red' : 'text-green'}`}>{fmt.price(Math.abs(totalCost))}</span>
            </div>
          </div>
        )}

        {err && <div style={{ color: 'var(--red)', fontSize: '0.83rem', marginBottom: 12 }}>⚠ {err}</div>}

        <button className={`btn ${side === 'BUY' ? 'btn-success' : 'btn-danger'}`} style={{ width: '100%' }} onClick={submit}>
          {side === 'BUY' ? `▲ Buy ${parsedQty > 0 ? parsedQty + ' shares' : ''}` : `▼ Sell ${parsedQty > 0 ? parsedQty + ' shares' : ''}`}
        </button>
      </div>
    </div>
  );
}

// ── Main Portfolio Page ─────────────────────────────────────
export default function PortfolioPage() {
  const [stocks, setStocks] = useState<Stock[]>([]);
  const [positions, setPositions] = useState<LocalPosition[]>([]);
  const [cash, setCash] = useState(INITIAL_CAPITAL);
  const [log, setLog] = useState<TradeLog[]>([]);
  const [showModal, setShowModal] = useState(false);
  const [selectedPos, setSelectedPos] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<'positions' | 'log'>('positions');

  // Load stocks
  useEffect(() => {
    const load = async () => {
      try {
        const res = await fetch('/api/v1/stocks?bist30_only=true');
        if (res.ok) { const d = await res.json(); if (d.length) { setStocks(d); return; } }
      } catch { /* fallback */ }
      setStocks(MOCK_STOCKS);
    };
    load();
  }, []);

  // Persist state to localStorage
  useEffect(() => {
    const savedPos  = localStorage.getItem(STORAGE_KEY_POS);
    const savedCash = localStorage.getItem(STORAGE_KEY_CASH);
    const savedLog  = localStorage.getItem(STORAGE_KEY_LOG);
    if (savedPos)  setPositions(JSON.parse(savedPos));
    if (savedCash) setCash(parseFloat(savedCash));
    if (savedLog)  setLog(JSON.parse(savedLog));
  }, []);

  const saveState = useCallback((pos: LocalPosition[], c: number, l: TradeLog[]) => {
    localStorage.setItem(STORAGE_KEY_POS, JSON.stringify(pos));
    localStorage.setItem(STORAGE_KEY_CASH, c.toString());
    localStorage.setItem(STORAGE_KEY_LOG, JSON.stringify(l));
  }, []);

  // Execute trade
  const executeTrade = useCallback((side: 'BUY' | 'SELL', ticker: string, qty: number, price: number) => {
    const stock = stocks.find(s => s.ticker === ticker);
    if (!stock) return;
    const tradeValue = qty * price;
    const { commission, bsmv, total } = calcCosts(tradeValue);

    setPositions(prev => {
      let next = [...prev];
      const idx = next.findIndex(p => p.ticker === ticker);

      if (side === 'BUY') {
        if (idx >= 0) {
          const old = next[idx];
          const newQty = old.quantity + qty;
          const newAvg = (old.quantity * old.avg_cost + qty * price) / newQty;
          next[idx] = { ...old, quantity: newQty, avg_cost: newAvg };
        } else {
          next.push({ id: uid(), ticker, name: stock.name, sector: stock.sector, quantity: qty, avg_cost: price });
        }
      } else {
        if (idx >= 0) {
          const newQty = next[idx].quantity - qty;
          if (newQty <= 0) next.splice(idx, 1);
          else next[idx] = { ...next[idx], quantity: newQty };
        }
      }
      return next;
    });

    setCash(prev => {
      const newCash = side === 'BUY'
        ? prev - tradeValue - commission - bsmv
        : prev + tradeValue - commission - bsmv;
      return newCash;
    });

    const entry: TradeLog = {
      id: uid(), ticker, side, quantity: qty, price, commission: commission + bsmv,
      total: side === 'BUY' ? tradeValue + commission + bsmv : tradeValue - commission - bsmv,
      ts: new Date().toISOString(),
    };
    setLog(prev => [entry, ...prev].slice(0, 200));
  }, [stocks]);

  // Persist after state changes
  useEffect(() => { saveState(positions, cash, log); }, [positions, cash, log, saveState]);

  // Compute enriched positions
  const enriched = useMemo(() => positions.map(pos => {
    const live = stocks.find(s => s.ticker === pos.ticker);
    const currentPrice = live?.price ?? pos.avg_cost;
    const market_value = pos.quantity * currentPrice;
    const cost_basis   = pos.quantity * pos.avg_cost;
    const unPnL        = market_value - cost_basis;
    const unPnLPct     = cost_basis > 0 ? (unPnL / cost_basis) * 100 : 0;
    const dailyPnL     = pos.quantity * (live?.change ?? 0);
    return { ...pos, currentPrice, market_value, cost_basis, unPnL, unPnLPct, dailyPnL, live };
  }), [positions, stocks]);

  // Summary
  const totalMV = enriched.reduce((a, p) => a + p.market_value, 0);
  const totalPV = cash + totalMV;
  const totalPnL = totalPV - INITIAL_CAPITAL;
  const totalRetPct = (totalPnL / INITIAL_CAPITAL) * 100;

  const resetPortfolio = () => {
    if (!confirm('Reset your demo portfolio? This will restore ₺1,000,000 and clear all positions.')) return;
    setPositions([]);
    setCash(INITIAL_CAPITAL);
    setLog([]);
  };

  const selectedPosData = enriched.find(p => p.ticker === selectedPos);
  const selectedStock   = stocks.find(s => s.ticker === selectedPos);
  const selectedAI      = selectedStock ? computeAI(selectedStock) : null;

  return (
    <div className="page-wrapper">
      {/* ── Header ── */}
      <div className="page-header">
        <div>
          <h1 className="page-title">Demo Portfolio</h1>
          <p className="page-sub">Virtual trading · Commission 0.188% + BSMV · ₺1,000,000 starting capital</p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn btn-success" onClick={() => setShowModal(true)}>+ New Trade</button>
          <button className="btn btn-ghost btn-sm" onClick={resetPortfolio}>↺ Reset</button>
        </div>
      </div>

      {/* ── Portfolio Summary ── */}
      <div className="portfolio-grid">
        <div className="stat-card">
          <div className="stat-label">Portfolio Value</div>
          <div className="stat-value mono">{fmt.price(totalPV)}</div>
          <div className="stat-sub">Cash + Positions</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Cash Balance</div>
          <div className="stat-value mono">{fmt.price(cash)}</div>
          <div className="stat-sub">Available to trade</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Invested Value</div>
          <div className="stat-value mono">{fmt.price(totalMV)}</div>
          <div className="stat-sub">{enriched.length} position{enriched.length !== 1 ? 's' : ''}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Total P&amp;L</div>
          <div className={`stat-value mono ${totalPnL >= 0 ? 'pnl-positive' : 'pnl-negative'}`}>
            {totalPnL >= 0 ? '+' : ''}{fmt.price(totalPnL)}
          </div>
          <div className={`stat-sub ${totalRetPct >= 0 ? 'pnl-positive' : 'pnl-negative'}`}>
            {totalRetPct >= 0 ? '+' : ''}{totalRetPct.toFixed(2)}% total return
          </div>
        </div>
      </div>

      {/* ── AI Detail for selected position ── */}
      {selectedPosData && selectedAI && (
        <div className="ai-detail-card" style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
            <div>
              <span className="ticker-sym">{selectedPosData.ticker.replace('.IS', '')}</span>
              <span style={{ margin: '0 10px', color: 'var(--text-secondary)', fontSize: '0.875rem' }}>{selectedPosData.name}</span>
              <span className={`change-pill ${selectedPosData.unPnL >= 0 ? 'pos' : 'neg'}`}>
                {selectedPosData.unPnL >= 0 ? '▲' : '▼'} {Math.abs(selectedPosData.unPnLPct).toFixed(2)}% unrealized
              </span>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => setSelectedPos(null)}>✕</button>
          </div>
          <div className="ai-horizons">
            {selectedAI.horizons.map(h => (
              <div key={h.label} className="ai-horizon">
                <div className="ai-horizon-label">{h.label} · {h.timeframe}</div>
                <div className="ai-horizon-signal" style={{ color: h.signal === 'BULLISH' ? 'var(--green)' : h.signal === 'BEARISH' ? 'var(--red)' : 'var(--text-secondary)' }}>
                  {h.signal === 'BULLISH' ? '▲' : h.signal === 'BEARISH' ? '▼' : '─'} {h.signal}
                </div>
                <div className="ai-horizon-conf">{h.confidence}% confidence</div>
                <div className="ai-reason">{h.reason}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Tabs ── */}
      <div style={{ display: 'flex', gap: 4, marginBottom: 14, borderBottom: '1px solid var(--bg-border)', paddingBottom: 8 }}>
        {(['positions', 'log'] as const).map(tab => (
          <button
            key={tab}
            className={`btn btn-sm ${activeTab === tab ? 'btn-primary' : 'btn-ghost'}`}
            onClick={() => setActiveTab(tab)}
          >
            {tab === 'positions' ? `📊 Positions (${enriched.length})` : `📋 Trade Log (${log.length})`}
          </button>
        ))}
      </div>

      {/* ── Positions Table ── */}
      {activeTab === 'positions' && (
        <>
          {enriched.length === 0 ? (
            <div className="card" style={{ textAlign: 'center', padding: '48px 24px', color: 'var(--text-muted)' }}>
              <div style={{ fontSize: '2rem', marginBottom: 12 }}>📭</div>
              <div style={{ fontWeight: 600, marginBottom: 6 }}>No open positions</div>
              <div style={{ fontSize: '0.875rem' }}>Click <strong>+ New Trade</strong> to buy your first stock</div>
            </div>
          ) : (
            <div className="table-wrap" style={{ marginBottom: 24 }}>
              <table>
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th style={{ textAlign: 'right' }}>Shares</th>
                    <th style={{ textAlign: 'right' }}>Avg Cost</th>
                    <th style={{ textAlign: 'right' }}>Current Price</th>
                    <th style={{ textAlign: 'right' }}>Market Value</th>
                    <th style={{ textAlign: 'right' }}>Unreal. P&amp;L</th>
                    <th style={{ textAlign: 'right' }}>Daily P&amp;L</th>
                    <th>AI Signal (1W/1M/3M)</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {enriched.map(pos => {
                    const sectorColor = SECTOR_COLORS[pos.sector ?? ''] ?? 'var(--text-muted)';
                    const liveStock = pos.live;
                    const isSelected = selectedPos === pos.ticker;
                    return (
                      <tr
                        key={pos.ticker}
                        onClick={() => setSelectedPos(isSelected ? null : pos.ticker)}
                        style={{ background: isSelected ? 'var(--bg-elevated)' : undefined }}
                      >
                        <td>
                          <div className="ticker-tag">
                            <div className="ticker-dot" style={{ background: sectorColor }} />
                            <div>
                              <div className="ticker-sym">{pos.ticker.replace('.IS', '')}</div>
                              <div className="ticker-name">{pos.name}</div>
                            </div>
                          </div>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <span className="mono" style={{ fontWeight: 600 }}>{pos.quantity.toLocaleString()}</span>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <span className="mono">{fmt.price(pos.avg_cost)}</span>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <div className="mono" style={{ fontWeight: 600 }}>{fmt.price(pos.currentPrice)}</div>
                          {liveStock && (
                            <div className={`change-pill ${(liveStock.change_pct ?? 0) >= 0 ? 'pos' : 'neg'}`} style={{ fontSize: '0.7rem', marginTop: 2 }}>
                              {fmt.pct(liveStock.change_pct)}
                            </div>
                          )}
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <span className="mono">{fmt.price(pos.market_value)}</span>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <div className={`mono ${pos.unPnL >= 0 ? 'pnl-positive' : 'pnl-negative'}`} style={{ fontWeight: 600 }}>
                            {pos.unPnL >= 0 ? '+' : ''}{fmt.price(pos.unPnL)}
                          </div>
                          <div className={`${pos.unPnLPct >= 0 ? 'pnl-positive' : 'pnl-negative'}`} style={{ fontSize: '0.75rem' }}>
                            {pos.unPnLPct >= 0 ? '+' : ''}{pos.unPnLPct.toFixed(2)}%
                          </div>
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <div className={`mono ${pos.dailyPnL >= 0 ? 'pnl-positive' : 'pnl-negative'}`}>
                            {pos.dailyPnL >= 0 ? '+' : ''}{fmt.price(pos.dailyPnL)}
                          </div>
                        </td>
                        <td>
                          {liveStock && (
                            <div className="pred-group">
                              {computeAI(liveStock).horizons.map(h => (
                                <div key={h.label} className={`pred-badge ${getSignalClass(h.signal)}`}>
                                  <span>{h.signal === 'BULLISH' ? '▲' : h.signal === 'BEARISH' ? '▼' : '─'}</span>
                                  <span className="timeframe">{h.timeframe}</span>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                        <td>
                          <button
                            className="btn btn-danger btn-sm"
                            onClick={e => { e.stopPropagation(); setShowModal(true); setSelectedPos(pos.ticker); }}
                          >
                            ▼ Sell
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* ── Trade Log ── */}
      {activeTab === 'log' && (
        <>
          {log.length === 0 ? (
            <div className="card" style={{ textAlign: 'center', padding: '48px 24px', color: 'var(--text-muted)' }}>
              <div style={{ fontSize: '2rem', marginBottom: 12 }}>📋</div>
              <div>No trades yet. Execute your first trade to see it here.</div>
            </div>
          ) : (
            <div className="table-wrap" style={{ marginBottom: 24 }}>
              <table>
                <thead>
                  <tr>
                    <th>Time</th>
                    <th>Ticker</th>
                    <th>Side</th>
                    <th style={{ textAlign: 'right' }}>Shares</th>
                    <th style={{ textAlign: 'right' }}>Price</th>
                    <th style={{ textAlign: 'right' }}>Commission+BSMV</th>
                    <th style={{ textAlign: 'right' }}>Total</th>
                  </tr>
                </thead>
                <tbody>
                  {log.map(entry => (
                    <tr key={entry.id}>
                      <td className="mono" style={{ fontSize: '0.8rem', color: 'var(--text-secondary)' }}>
                        {new Date(entry.ts).toLocaleString('tr-TR', { dateStyle: 'short', timeStyle: 'medium' })}
                      </td>
                      <td><span className="ticker-sym">{entry.ticker.replace('.IS', '')}</span></td>
                      <td>
                        <span className={`change-pill ${entry.side === 'BUY' ? 'pos' : 'neg'}`} style={{ fontSize: '0.75rem' }}>
                          {entry.side === 'BUY' ? '▲ BUY' : '▼ SELL'}
                        </span>
                      </td>
                      <td style={{ textAlign: 'right' }} className="mono">{entry.quantity.toLocaleString()}</td>
                      <td style={{ textAlign: 'right' }} className="mono">{fmt.price(entry.price)}</td>
                      <td style={{ textAlign: 'right', color: 'var(--red)' }} className="mono">{fmt.price(entry.commission)}</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }} className="mono">{fmt.price(entry.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* ── Modal ── */}
      {showModal && (
        <AddTradeModal
          stocks={stocks}
          cash={cash}
          positions={positions}
          onClose={() => setShowModal(false)}
          onExecute={executeTrade}
        />
      )}
    </div>
  );
}
