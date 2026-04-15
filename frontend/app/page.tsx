'use client';

import { useEffect, useState, useMemo } from 'react';
import type { Stock } from '@/lib/types';
import { MOCK_STOCKS, SECTOR_COLORS } from '@/lib/mockData';
import { fmt } from '@/lib/api';
import { computeAI, getSignalClass } from '@/lib/aiPrediction';

type SortKey = keyof Stock | 'rational_score';
type SortDir = 'asc' | 'desc';

function getRSIColor(rsi: number | null | undefined) {
  if (!rsi) return 'var(--text-secondary)';
  if (rsi >= 70) return 'var(--red)';
  if (rsi <= 30) return 'var(--green)';
  return 'var(--text-primary)';
}

function ScoreBar({ score }: { score: number | null | undefined }) {
  const s = score ?? 0;
  const pct = ((s + 1) / 2) * 100; // map [-1,+1] → [0%,100%]
  const color =
    s >= 0.20 ? 'var(--green)' :
    s <= -0.20 ? 'var(--red)' :
    'var(--text-secondary)';
  const label =
    s >= 0.60 ? 'Strong Buy' :
    s >= 0.20 ? 'Buy' :
    s >= -0.20 ? 'Hold' :
    s >= -0.60 ? 'Sell' : 'Strong Sell';

  return (
    <div className="score-wrap">
      <div className="score-bar-bg">
        <div className="score-bar-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
      <span className="score-label" style={{ color }}>{label}</span>
    </div>
  );
}

function AIPill({ stock }: { stock: Stock }) {
  const ai = useMemo(() => computeAI(stock), [stock.ticker]);
  return (
    <div className="pred-group">
      {ai.horizons.map(h => (
        <div key={h.label} className={`pred-badge ${getSignalClass(h.signal)}`}>
          <span>{h.signal === 'BULLISH' ? '▲' : h.signal === 'BEARISH' ? '▼' : '─'}</span>
          <span className="timeframe">{h.timeframe}</span>
        </div>
      ))}
    </div>
  );
}

export default function MarketPage() {
  const [stocks, setStocks] = useState<Stock[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [sector, setSector] = useState('All');
  const [sortKey, setSortKey] = useState<SortKey>('ticker');
  const [sortDir, setSortDir] = useState<SortDir>('asc');
  const [selected, setSelected] = useState<Stock | null>(null);

  // Load data
  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const res = await fetch('/api/v1/stocks?bist30_only=true');
        if (res.ok) {
          const data = await res.json();
          if (data.length > 0) { setStocks(data); setLoading(false); return; }
        }
      } catch { /* fall through */ }
      // Simulate brief load delay with mock data
      await new Promise(r => setTimeout(r, 600));
      setStocks(MOCK_STOCKS);
      setLoading(false);
    };
    load();
  }, []);

  // Sectors
  const sectors = useMemo(() => {
    const s = new Set(stocks.map(x => x.sector ?? 'Other'));
    return ['All', ...Array.from(s).sort()];
  }, [stocks]);

  // Filter + sort
  const filtered = useMemo(() => {
    let s = stocks;
    if (search) s = s.filter(x =>
      x.ticker.toLowerCase().includes(search.toLowerCase()) ||
      x.name.toLowerCase().includes(search.toLowerCase())
    );
    if (sector !== 'All') s = s.filter(x => x.sector === sector);

    return [...s].sort((a, b) => {
      const av: any = a[sortKey as keyof Stock] ?? 0;
      const bv: any = b[sortKey as keyof Stock] ?? 0;
      return sortDir === 'asc'
        ? (typeof av === 'string' ? av.localeCompare(String(bv)) : (av as number) - (bv as number))
        : (typeof bv === 'string' ? bv.localeCompare(String(av)) : (bv as number) - (av as number));
    });
  }, [stocks, search, sector, sortKey, sortDir]);

  // Stats
  const gainers = stocks.filter(s => (s.change_pct ?? 0) > 0).length;
  const losers  = stocks.filter(s => (s.change_pct ?? 0) < 0).length;
  const avgChg  = stocks.reduce((a, s) => a + (s.change_pct ?? 0), 0) / (stocks.length || 1);
  const topGainer = [...stocks].sort((a, b) => (b.change_pct ?? 0) - (a.change_pct ?? 0))[0];

  function toggleSort(key: SortKey) {
    if (sortKey === key) setSortDir(d => d === 'asc' ? 'desc' : 'asc');
    else { setSortKey(key); setSortDir('desc'); }
  }

  function SortIcon({ col }: { col: SortKey }) {
    if (sortKey !== col) return <span style={{ opacity: 0.3 }}> ⇅</span>;
    return <span style={{ color: 'var(--blue)' }}> {sortDir === 'asc' ? '↑' : '↓'}</span>;
  }

  const colors = SECTOR_COLORS;

  // AI detail for selected stock
  const selectedAI = selected ? computeAI(selected) : null;

  return (
    <div className="page-wrapper">
      {/* ── Header ── */}
      <div className="page-header">
        <div>
          <h1 className="page-title">BIST-30 Market Overview</h1>
          <p className="page-sub">
            {loading ? 'Loading...' : `${stocks.length} stocks · Last updated ${new Date().toLocaleTimeString('tr-TR')}`}
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            className="form-input"
            placeholder="Search ticker or name…"
            value={search}
            onChange={e => setSearch(e.target.value)}
            style={{ width: 220 }}
          />
          <select
            className="form-select"
            value={sector}
            onChange={e => setSector(e.target.value)}
            style={{ width: 160 }}
          >
            {sectors.map(s => <option key={s}>{s}</option>)}
          </select>
        </div>
      </div>

      {/* ── Stats ── */}
      <div className="stats-row">
        <div className="stat-card">
          <div className="stat-label">BIST-30 Stocks</div>
          <div className="stat-value">{stocks.length}</div>
          <div className="stat-sub">Total tracked</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Gainers / Losers</div>
          <div className="stat-value">
            <span className="text-green">{gainers}</span>
            <span style={{ color: 'var(--text-muted)', margin: '0 4px' }}>/</span>
            <span className="text-red">{losers}</span>
          </div>
          <div className="stat-sub">Today's session</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Avg Change</div>
          <div className={`stat-value ${avgChg >= 0 ? 'text-green' : 'text-red'}`}>
            {avgChg >= 0 ? '+' : ''}{avgChg.toFixed(2)}%
          </div>
          <div className="stat-sub">BIST-30 average</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Top Gainer</div>
          <div className="stat-value text-green">
            {topGainer ? topGainer.ticker.replace('.IS', '') : '—'}
          </div>
          <div className="stat-sub text-green">
            {topGainer ? fmt.pct(topGainer.change_pct) : ''}
          </div>
        </div>
      </div>

      {/* ── Selected Stock AI Detail ── */}
      {selected && selectedAI && (
        <div className="ai-detail-card" style={{ marginBottom: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <div>
              <span className="ticker-sym">{selected.ticker.replace('.IS', '')}</span>
              <span style={{ marginLeft: 10, color: 'var(--text-secondary)', fontSize: '0.875rem' }}>{selected.name}</span>
              <span style={{ marginLeft: 8, background: 'var(--bg-elevated)', padding: '2px 8px', borderRadius: 4, fontSize: '0.72rem', color: 'var(--text-muted)' }}>{selected.sector}</span>
            </div>
            <button className="btn btn-ghost btn-sm" onClick={() => setSelected(null)}>✕ Close</button>
          </div>

          <div className="ai-horizons">
            {selectedAI.horizons.map(h => (
              <div key={h.label} className="ai-horizon">
                <div className="ai-horizon-label">{h.label} · {h.timeframe}</div>
                <div
                  className="ai-horizon-signal"
                  style={{ color: h.signal === 'BULLISH' ? 'var(--green)' : h.signal === 'BEARISH' ? 'var(--red)' : 'var(--text-secondary)' }}
                >
                  {h.signal === 'BULLISH' ? '▲' : h.signal === 'BEARISH' ? '▼' : '─'} {h.signal}
                </div>
                <div className="ai-horizon-conf">{h.confidence}% confidence</div>
                <div className="ai-reason">{h.reason}</div>
              </div>
            ))}
          </div>

          {/* Quick indicators */}
          <div style={{ display: 'flex', gap: 20, marginTop: 12, flexWrap: 'wrap' }}>
            {[
              { label: 'Price', value: fmt.price(selected.price) },
              { label: 'Change', value: fmt.pct(selected.change_pct), color: (selected.change_pct ?? 0) >= 0 ? 'var(--green)' : 'var(--red)' },
              { label: 'RSI (14)', value: selected.rsi_14?.toFixed(1) ?? '—', color: getRSIColor(selected.rsi_14) },
              { label: 'Volume', value: fmt.vol(selected.volume) },
              { label: 'Rational Score', value: (selected.rational_score ?? 0).toFixed(3), color: (selected.rational_score ?? 0) >= 0 ? 'var(--green)' : 'var(--red)' },
            ].map(item => (
              <div key={item.label}>
                <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>{item.label}</div>
                <div className="mono" style={{ fontWeight: 600, color: item.color ?? 'var(--text-primary)', marginTop: 2 }}>{item.value}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ── Stock Table ── */}
      <div className="table-wrap" style={{ marginBottom: 32 }}>
        <table>
          <thead>
            <tr>
              <th className={sortKey === 'ticker' ? 'sorted' : ''} onClick={() => toggleSort('ticker')}>Ticker<SortIcon col="ticker" /></th>
              <th>Name</th>
              <th>Sector</th>
              <th className={sortKey === 'price' ? 'sorted' : ''} onClick={() => toggleSort('price')} style={{ textAlign: 'right' }}>Price<SortIcon col="price" /></th>
              <th className={sortKey === 'change_pct' ? 'sorted' : ''} onClick={() => toggleSort('change_pct')} style={{ textAlign: 'right' }}>Change<SortIcon col="change_pct" /></th>
              <th className={sortKey === 'volume' ? 'sorted' : ''} onClick={() => toggleSort('volume')} style={{ textAlign: 'right' }}>Volume<SortIcon col="volume" /></th>
              <th style={{ textAlign: 'center' }}>RSI</th>
              <th>Rational Score</th>
              <th>AI Prediction</th>
            </tr>
          </thead>
          <tbody>
            {loading
              ? Array.from({ length: 10 }).map((_, i) => (
                  <tr key={i}>
                    {Array.from({ length: 9 }).map((_, j) => (
                      <td key={j}><div className="skeleton" style={{ height: 18, width: '80%', margin: '2px 0' }} /></td>
                    ))}
                  </tr>
                ))
              : filtered.map(stock => {
                  const isSelected = selected?.ticker === stock.ticker;
                  const sectorColor = colors[stock.sector ?? ''] ?? 'var(--text-muted)';
                  return (
                    <tr
                      key={stock.ticker}
                      onClick={() => setSelected(isSelected ? null : stock)}
                      style={{ background: isSelected ? 'var(--bg-elevated)' : undefined }}
                    >
                      <td>
                        <div className="ticker-tag">
                          <div className="ticker-dot" style={{ background: sectorColor }} />
                          <span className="ticker-sym">{stock.ticker.replace('.IS', '')}</span>
                        </div>
                      </td>
                      <td style={{ color: 'var(--text-secondary)', maxWidth: 160 }}>{stock.name}</td>
                      <td>
                        <span style={{ fontSize: '0.75rem', color: sectorColor }}>
                          {stock.sector}
                        </span>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <span className="price-cell">{fmt.price(stock.price)}</span>
                      </td>
                      <td style={{ textAlign: 'right' }}>
                        <span className={`change-pill ${(stock.change_pct ?? 0) > 0 ? 'pos' : (stock.change_pct ?? 0) < 0 ? 'neg' : 'neu'}`}>
                          {(stock.change_pct ?? 0) > 0 ? '▲' : (stock.change_pct ?? 0) < 0 ? '▼' : '—'}
                          {' '}{Math.abs(stock.change_pct ?? 0).toFixed(2)}%
                        </span>
                      </td>
                      <td style={{ textAlign: 'right', color: 'var(--text-secondary)', fontFamily: 'var(--font-mono)', fontSize: '0.8rem' }}>
                        {fmt.vol(stock.volume)}
                      </td>
                      <td style={{ textAlign: 'center' }}>
                        <span
                          className="mono"
                          style={{ color: getRSIColor(stock.rsi_14), fontWeight: 600, fontSize: '0.85rem' }}
                        >
                          {stock.rsi_14?.toFixed(1) ?? '—'}
                        </span>
                      </td>
                      <td><ScoreBar score={stock.rational_score} /></td>
                      <td><AIPill stock={stock} /></td>
                    </tr>
                  );
                })
            }
          </tbody>
        </table>
      </div>

      {/* ── Legend ── */}
      <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap', marginBottom: 32, color: 'var(--text-muted)', fontSize: '0.75rem' }}>
        <span>RSI: <span style={{ color: 'var(--red)' }}>Red ≥70 Overbought</span> · <span style={{ color: 'var(--green)' }}>Green ≤30 Oversold</span></span>
        <span>AI: <span style={{ color: 'var(--green)' }}>▲ BULLISH</span> · <span style={{ color: 'var(--text-secondary)' }}>─ NEUTRAL</span> · <span style={{ color: 'var(--red)' }}>▼ BEARISH</span> (1W / 1M / 3M)</span>
        <span>Click any row to see full AI analysis</span>
      </div>
    </div>
  );
}
