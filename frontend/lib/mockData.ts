// ─────────────────────────────────────────────────────────────
// Rational Alpha — Mock Data (BIST-30 with realistic prices)
// Used when backend is not available
// ─────────────────────────────────────────────────────────────

import type { Stock } from './types';

// Prices approximate April 2026 realistic BIST values in TRY
export const MOCK_STOCKS: Stock[] = [
  { ticker:'AKBNK.IS', name:'Akbank',           sector:'Banking',          is_bist30:true, price:52.40,  change: 1.20,  change_pct: 2.34,  volume:42_800_000, rsi_14:58.2,  macd_hist:0.42,  sma_50:49.8,  sma_200:44.2,  rational_score:0.42, score_label:'Buy' },
  { ticker:'ARCLK.IS', name:'Arçelik',          sector:'Consumer Durables',is_bist30:true, price:112.80, change:-2.10, change_pct:-1.83,  volume:8_200_000,  rsi_14:41.5,  macd_hist:-0.80, sma_50:115.2, sma_200:108.6, rational_score:-0.18,score_label:'Hold' },
  { ticker:'ASELS.IS', name:'Aselsan',          sector:'Defense',          is_bist30:true, price:88.55,  change: 3.45,  change_pct: 4.05,  volume:15_600_000, rsi_14:64.8,  macd_hist:1.20,  sma_50:82.4,  sma_200:75.0,  rational_score:0.61, score_label:'Strong Buy' },
  { ticker:'BIMAS.IS', name:'BİM',              sector:'Retail',           is_bist30:true, price:465.00, change: 5.50,  change_pct: 1.20,  volume:3_100_000,  rsi_14:55.0,  macd_hist:2.10,  sma_50:452.0, sma_200:420.0, rational_score:0.31, score_label:'Buy' },
  { ticker:'DOHOL.IS', name:'Doğan Holding',    sector:'Conglomerate',     is_bist30:true, price:22.45,  change:-0.35, change_pct:-1.53,  volume:28_400_000, rsi_14:47.2,  macd_hist:-0.15, sma_50:23.1,  sma_200:21.8,  rational_score:-0.08,score_label:'Hold' },
  { ticker:'EKGYO.IS', name:'Emlak Konut',      sector:'Real Estate',      is_bist30:true, price:14.82,  change:-0.18, change_pct:-1.20,  volume:62_300_000, rsi_14:38.4,  macd_hist:-0.22, sma_50:15.4,  sma_200:14.1,  rational_score:-0.25,score_label:'Sell' },
  { ticker:'EREGL.IS', name:'Ereğli Demir',     sector:'Steel',            is_bist30:true, price:73.15,  change: 2.85,  change_pct: 4.05,  volume:18_900_000, rsi_14:67.1,  macd_hist:1.55,  sma_50:68.2,  sma_200:62.5,  rational_score:0.55, score_label:'Buy' },
  { ticker:'FROTO.IS', name:'Ford Otomotiv',    sector:'Automotive',       is_bist30:true, price:1240.50,change:18.50,  change_pct: 1.51,  volume:1_280_000,  rsi_14:53.8,  macd_hist:5.20,  sma_50:1198.0,sma_200:1085.0,rational_score:0.28, score_label:'Buy' },
  { ticker:'GARAN.IS', name:'Garanti BBVA',     sector:'Banking',          is_bist30:true, price:89.25,  change:-1.75, change_pct:-1.92,  volume:68_500_000, rsi_14:43.6,  macd_hist:-0.68, sma_50:92.4,  sma_200:82.1,  rational_score:-0.12,score_label:'Hold' },
  { ticker:'GUBRF.IS', name:'Gübre Fabrikaları',sector:'Chemicals',        is_bist30:true, price:192.40, change: 8.40,  change_pct: 4.57,  volume:4_200_000,  rsi_14:72.3,  macd_hist:3.80,  sma_50:178.0, sma_200:155.0, rational_score:0.48, score_label:'Buy' },
  { ticker:'HEKTS.IS', name:'Hektaş',           sector:'Chemicals',        is_bist30:true, price:38.74,  change: 0.74,  change_pct: 1.95,  volume:9_400_000,  rsi_14:51.2,  macd_hist:0.18,  sma_50:37.5,  sma_200:34.2,  rational_score:0.12, score_label:'Hold' },
  { ticker:'ISCTR.IS', name:'İş Bankası',       sector:'Banking',          is_bist30:true, price:18.42,  change: 0.42,  change_pct: 2.33,  volume:124_000_000,rsi_14:56.9,  macd_hist:0.28,  sma_50:17.6,  sma_200:15.8,  rational_score:0.38, score_label:'Buy' },
  { ticker:'KCHOL.IS', name:'Koç Holding',      sector:'Conglomerate',     is_bist30:true, price:248.60, change: 3.60,  change_pct: 1.47,  volume:7_800_000,  rsi_14:59.4,  macd_hist:1.85,  sma_50:238.0, sma_200:218.5, rational_score:0.45, score_label:'Buy' },
  { ticker:'KOZAA.IS', name:'Koza Anadolu',     sector:'Mining',           is_bist30:true, price:28.18,  change:-0.82, change_pct:-2.83,  volume:6_100_000,  rsi_14:36.2,  macd_hist:-0.55, sma_50:30.2,  sma_200:27.5,  rational_score:-0.32,score_label:'Sell' },
  { ticker:'KOZAL.IS', name:'Koza Altın',       sector:'Mining',           is_bist30:true, price:424.75, change:12.75,  change_pct: 3.09,  volume:2_500_000,  rsi_14:68.4,  macd_hist:5.40,  sma_50:398.0, sma_200:352.0, rational_score:0.52, score_label:'Buy' },
  { ticker:'KRDMD.IS', name:'Kardemir',         sector:'Steel',            is_bist30:true, price:22.85,  change: 0.85,  change_pct: 3.87,  volume:38_200_000, rsi_14:61.5,  macd_hist:0.42,  sma_50:21.4,  sma_200:19.8,  rational_score:0.36, score_label:'Buy' },
  { ticker:'MGROS.IS', name:'Migros',           sector:'Retail',           is_bist30:true, price:642.00, change:-8.00, change_pct:-1.23,  volume:1_900_000,  rsi_14:44.8,  macd_hist:-2.15, sma_50:658.0, sma_200:596.0, rational_score:-0.15,score_label:'Hold' },
  { ticker:'ODAS.IS',  name:'Odaş Elektrik',    sector:'Energy',           is_bist30:true, price:52.80,  change: 2.80,  change_pct: 5.60,  volume:14_100_000, rsi_14:74.2,  macd_hist:1.95,  sma_50:47.5,  sma_200:42.0,  rational_score:0.58, score_label:'Buy' },
  { ticker:'OYAKC.IS', name:'Oyak Çimento',     sector:'Construction',     is_bist30:true, price:88.40,  change:-1.60, change_pct:-1.78,  volume:3_800_000,  rsi_14:42.1,  macd_hist:-0.72, sma_50:91.2,  sma_200:84.5,  rational_score:-0.22,score_label:'Hold' },
  { ticker:'PETKM.IS', name:'Petkim',           sector:'Chemicals',        is_bist30:true, price:24.56,  change: 0.46,  change_pct: 1.91,  volume:22_400_000, rsi_14:53.4,  macd_hist:0.22,  sma_50:23.8,  sma_200:22.1,  rational_score:0.18, score_label:'Hold' },
  { ticker:'PGSUS.IS', name:'Pegasus',          sector:'Aviation',         is_bist30:true, price:842.00, change:22.00,  change_pct: 2.68,  volume:1_600_000,  rsi_14:62.8,  macd_hist:8.20,  sma_50:808.0, sma_200:742.0, rational_score:0.48, score_label:'Buy' },
  { ticker:'SAHOL.IS', name:'Sabancı Holding',  sector:'Conglomerate',     is_bist30:true, price:132.80, change: 2.80,  change_pct: 2.15,  volume:9_200_000,  rsi_14:57.6,  macd_hist:1.12,  sma_50:127.4, sma_200:118.0, rational_score:0.38, score_label:'Buy' },
  { ticker:'SASA.IS',  name:'SASA Polyester',   sector:'Chemicals',        is_bist30:true, price:48.22,  change:-1.78, change_pct:-3.56,  volume:28_600_000, rsi_14:32.4,  macd_hist:-1.05, sma_50:52.4,  sma_200:55.8,  rational_score:-0.45,score_label:'Sell' },
  { ticker:'SISE.IS',  name:'Şişecam',          sector:'Glass',            is_bist30:true, price:62.75,  change: 1.75,  change_pct: 2.87,  volume:11_800_000, rsi_14:59.2,  macd_hist:0.88,  sma_50:59.8,  sma_200:54.2,  rational_score:0.42, score_label:'Buy' },
  { ticker:'SOKM.IS',  name:'Şok Marketler',    sector:'Retail',           is_bist30:true, price:89.65,  change:-0.35, change_pct:-0.39,  volume:4_400_000,  rsi_14:49.8,  macd_hist:-0.08, sma_50:90.2,  sma_200:84.6,  rational_score:0.05, score_label:'Hold' },
  { ticker:'TAVHL.IS', name:'TAV Havalimanları', sector:'Aviation',        is_bist30:true, price:242.50, change: 5.50,  change_pct: 2.32,  volume:2_800_000,  rsi_14:61.4,  macd_hist:2.40,  sma_50:232.0, sma_200:215.0, rational_score:0.44, score_label:'Buy' },
  { ticker:'TCELL.IS', name:'Turkcell',         sector:'Telecom',          is_bist30:true, price:104.20, change: 1.20,  change_pct: 1.16,  volume:14_200_000, rsi_14:54.2,  macd_hist:0.55,  sma_50:101.4, sma_200:94.8,  rational_score:0.28, score_label:'Buy' },
  { ticker:'THYAO.IS', name:'Türk Hava Yolları',sector:'Aviation',         is_bist30:true, price:284.75, change: 7.75,  change_pct: 2.80,  volume:22_400_000, rsi_14:63.5,  macd_hist:3.20,  sma_50:268.0, sma_200:245.0, rational_score:0.50, score_label:'Buy' },
  { ticker:'TOASO.IS', name:'Tofaş',            sector:'Automotive',       is_bist30:true, price:315.25, change:-4.75, change_pct:-1.48,  volume:2_600_000,  rsi_14:45.6,  macd_hist:-1.25, sma_50:322.0, sma_200:298.0, rational_score:-0.18,score_label:'Hold' },
  { ticker:'TUPRS.IS', name:'Tüpraş',           sector:'Energy',           is_bist30:true, price:648.50, change:10.50,  change_pct: 1.65,  volume:3_200_000,  rsi_14:58.8,  macd_hist:4.20,  sma_50:625.0, sma_200:575.0, rational_score:0.38, score_label:'Buy' },
];

// Sector colours for visual differentiation
export const SECTOR_COLORS: Record<string, string> = {
  'Banking':          'hsl(215, 80%, 60%)',
  'Retail':           'hsl(40, 85%, 55%)',
  'Automotive':       'hsl(280, 65%, 60%)',
  'Aviation':         'hsl(190, 70%, 55%)',
  'Energy':           'hsl(30, 80%, 55%)',
  'Chemicals':        'hsl(160, 55%, 45%)',
  'Steel':            'hsl(220, 30%, 55%)',
  'Conglomerate':     'hsl(260, 60%, 60%)',
  'Telecom':          'hsl(120, 50%, 45%)',
  'Mining':           'hsl(45, 70%, 50%)',
  'Real Estate':      'hsl(0, 60%, 55%)',
  'Consumer Durables':'hsl(330, 65%, 58%)',
  'Defense':          'hsl(0, 70%, 45%)',
  'Glass':            'hsl(175, 60%, 48%)',
  'Construction':     'hsl(25, 65%, 48%)',
};

export const getInitialCapital = () => 1_000_000;
