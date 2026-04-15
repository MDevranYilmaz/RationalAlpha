// ─────────────────────────────────────────────────────────────
// Rational Alpha — API Client
// Tries the real backend first, falls back to mock data.
// ─────────────────────────────────────────────────────────────

import { MOCK_STOCKS } from './mockData';
import type { Stock, Portfolio } from './types';

const BASE = (typeof window === 'undefined' ? process.env.API_URL : process.env.NEXT_PUBLIC_API_URL) ?? 'http://localhost:8000/api/v1';

async function apiFetch<T>(path: string): Promise<T | null> {
  try {
    const res = await fetch(`${BASE}${path}`, { next: { revalidate: 30 } });
    if (!res.ok) return null;
    return res.json() as Promise<T>;
  } catch {
    return null;
  }
}

export async function fetchStocks(): Promise<Stock[]> {
  const data = await apiFetch<Stock[]>('/stocks?bist30_only=true');
  if (data && data.length > 0) return data;
  // Fallback to realistic mock data
  return MOCK_STOCKS;
}

export async function fetchPortfolio(token: string): Promise<Portfolio | null> {
  try {
    const res = await fetch(`${BASE}/portfolio`, {
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!res.ok) return null;
    return res.json();
  } catch {
    return null;
  }
}

interface OrderPayload {
  ticker: string;
  side: 'BUY' | 'SELL';
  order_type: 'MARKET' | 'LIMIT';
  quantity: number;
  limit_price?: number;
}

export async function submitOrder(token: string, body: OrderPayload) {
  const res = await fetch(`${BASE}/orders`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
  });
  return res.json();
}

export async function loginUser(email: string, password: string): Promise<string | null> {
  try {
    const res = await fetch(`${BASE}/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data.access_token ?? null;
  } catch {
    return null;
  }
}

export async function registerUser(
  email: string,
  display_name: string,
  password: string
): Promise<boolean> {
  try {
    const res = await fetch(`${BASE}/auth/register`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, display_name, password }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

// ─── Formatting helpers ────────────────────────────────────
export const fmt = {
  price: (n: number | null) => n == null ? '—' : `₺${n.toLocaleString('tr-TR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
  pct:   (n: number | null) => n == null ? '—' : `${n > 0 ? '+' : ''}${n.toFixed(2)}%`,
  vol:   (n: number | null) => {
    if (n == null) return '—';
    if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
    if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`;
    return n.toString();
  },
  num:   (n: number, dp = 2) => n.toFixed(dp),
};
