'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';

export default function Navbar() {
  const path = usePathname();
  const [time, setTime] = useState('');
  const [marketOpen, setMarketOpen] = useState(false);

  useEffect(() => {
    const tick = () => {
      const now = new Date();
      const ist = new Intl.DateTimeFormat('tr-TR', {
        timeZone: 'Europe/Istanbul',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
      }).format(now);
      setTime(ist);
      // BIST hours: 09:30–18:10 Istanbul Mon-Fri
      const h = parseInt(ist.split(':')[0]);
      const m = parseInt(ist.split(':')[1]);
      const mins = h * 60 + m;
      const day = now.getDay(); // 0=Sun, 6=Sat
      setMarketOpen(day >= 1 && day <= 5 && mins >= 570 && mins <= 1090);
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <nav className="navbar">
      <div className="navbar-inner">
        <Link href="/" className="navbar-logo">
          Rational<span>Alpha</span>
        </Link>

        <div className="navbar-links">
          <Link href="/" className={`navbar-link${path === '/' ? ' active' : ''}`}>
            📊 Market
          </Link>
          <Link href="/portfolio" className={`navbar-link${path === '/portfolio' ? ' active' : ''}`}>
            💼 Portfolio
          </Link>
        </div>

        <div className="navbar-spacer" />

        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="live-dot" style={{ background: marketOpen ? 'var(--green)' : 'var(--text-muted)', boxShadow: marketOpen ? '0 0 8px var(--green)' : 'none' }} />
          <span className="navbar-time">
            {marketOpen ? 'BIST OPEN' : 'BIST CLOSED'}
          </span>
          <span className="navbar-time" style={{ color: 'var(--text-muted)' }}>
            {time} IST
          </span>
        </div>
      </div>
    </nav>
  );
}
