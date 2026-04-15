-- ============================================================
-- Rational Alpha — Database Initialization Script
-- Runs automatically on first `docker compose up` via
-- /docker-entrypoint-initdb.d/ in the TimescaleDB container.
-- ============================================================

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

-- ── Tables ────────────────────────────────────────────────────────────────────

-- Users
CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email           VARCHAR(255) UNIQUE NOT NULL,
    display_name    VARCHAR(100) NOT NULL,
    password_hash   VARCHAR(255) NOT NULL,
    initial_capital NUMERIC(15, 2) NOT NULL DEFAULT 1000000.00,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Stocks (BIST Registry)
CREATE TABLE IF NOT EXISTS stocks (
    ticker      VARCHAR(20) PRIMARY KEY,
    name        VARCHAR(255) NOT NULL,
    sector      VARCHAR(100),
    is_bist30   BOOLEAN NOT NULL DEFAULT FALSE,
    is_active   BOOLEAN NOT NULL DEFAULT TRUE
);

-- Price time-series (will become a hypertable)
CREATE TABLE IF NOT EXISTS stock_prices (
    ticker      VARCHAR(20) NOT NULL,
    timestamp   TIMESTAMPTZ NOT NULL,
    open        NUMERIC(12, 4),
    high        NUMERIC(12, 4),
    low         NUMERIC(12, 4),
    close       NUMERIC(12, 4),
    volume      BIGINT,
    PRIMARY KEY (ticker, timestamp)
);

-- Technical indicators (will become a hypertable)
CREATE TABLE IF NOT EXISTS technical_indicators (
    ticker      VARCHAR(20) NOT NULL,
    timestamp   TIMESTAMPTZ NOT NULL,
    rsi_14      NUMERIC(6, 2),
    macd        NUMERIC(12, 4),
    macd_signal NUMERIC(12, 4),
    macd_hist   NUMERIC(12, 4),
    sma_50      NUMERIC(12, 4),
    sma_200     NUMERIC(12, 4),
    bb_upper    NUMERIC(12, 4),
    bb_middle   NUMERIC(12, 4),
    bb_lower    NUMERIC(12, 4),
    atr_14      NUMERIC(12, 4),
    obv         BIGINT,
    PRIMARY KEY (ticker, timestamp)
);

-- Convert to TimescaleDB hypertables (partitioned by month)
SELECT create_hypertable(
    'stock_prices',
    'timestamp',
    chunk_time_interval => INTERVAL '1 month',
    if_not_exists => TRUE
);

SELECT create_hypertable(
    'technical_indicators',
    'timestamp',
    chunk_time_interval => INTERVAL '1 month',
    if_not_exists => TRUE
);

-- News & Disclosures
CREATE TABLE IF NOT EXISTS disclosures (
    id              BIGSERIAL PRIMARY KEY,
    source          VARCHAR(50) NOT NULL,
    title           TEXT NOT NULL,
    body            TEXT,
    url             TEXT,
    published_at    TIMESTAMPTZ NOT NULL,
    scraped_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sentiment_score NUMERIC(4, 3),
    sentiment_label VARCHAR(10),
    UNIQUE (source, url)
);

-- Disclosure ↔ Stock many-to-many
CREATE TABLE IF NOT EXISTS disclosure_stocks (
    disclosure_id   BIGINT REFERENCES disclosures(id) ON DELETE CASCADE,
    ticker          VARCHAR(20) REFERENCES stocks(ticker) ON DELETE CASCADE,
    confidence      NUMERIC(3, 2),
    PRIMARY KEY (disclosure_id, ticker)
);

-- Orders
CREATE TABLE IF NOT EXISTS orders (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ticker          VARCHAR(20) NOT NULL REFERENCES stocks(ticker) ON DELETE RESTRICT,
    side            VARCHAR(4) NOT NULL CHECK (side IN ('BUY', 'SELL')),
    order_type      VARCHAR(10) NOT NULL CHECK (order_type IN ('MARKET', 'LIMIT')),
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    limit_price     NUMERIC(12, 4),
    filled_price    NUMERIC(12, 4),
    filled_quantity INTEGER NOT NULL DEFAULT 0,
    commission      NUMERIC(12, 4) NOT NULL DEFAULT 0,
    bsmv            NUMERIC(12, 4) NOT NULL DEFAULT 0,
    status          VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                        CHECK (status IN ('PENDING','VALIDATING','OPEN','FILLED',
                                          'PARTIALLY_FILLED','CANCELLED','REJECTED')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    filled_at       TIMESTAMPTZ
);

-- Positions
CREATE TABLE IF NOT EXISTS positions (
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ticker          VARCHAR(20) NOT NULL REFERENCES stocks(ticker) ON DELETE RESTRICT,
    quantity        INTEGER NOT NULL DEFAULT 0,
    avg_cost        NUMERIC(12, 4) NOT NULL DEFAULT 0,
    realized_pnl    NUMERIC(15, 4) NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, ticker)
);

-- Cash Ledger
CREATE TABLE IF NOT EXISTS cash_ledger (
    id              BIGSERIAL PRIMARY KEY,
    user_id         UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    amount          NUMERIC(15, 4) NOT NULL,
    reason          VARCHAR(50) NOT NULL,
    reference_id    UUID,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ── Indexes ───────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_orders_user_status   ON orders(user_id, status);
CREATE INDEX IF NOT EXISTS idx_orders_created       ON orders(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_disclosures_pub      ON disclosures(published_at DESC);
CREATE INDEX IF NOT EXISTS idx_ds_ticker            ON disclosure_stocks(ticker);
CREATE INDEX IF NOT EXISTS idx_cash_ledger_user     ON cash_ledger(user_id, created_at DESC);

-- ── Seed BIST-30 stocks ───────────────────────────────────────────────────────
INSERT INTO stocks (ticker, name, sector, is_bist30) VALUES
    ('AEFES.IS', 'Anadolu Efes',                      'Beverages',        TRUE),
    ('AKBNK.IS', 'Akbank T.A.Ş.',                    'Banking',          TRUE),
    ('ASELS.IS', 'Aselsan Elektronik Sanayi',          'Defense',          TRUE),
    ('ASTOR.IS', 'Astor Enerji',                      'Energy',           TRUE),
    ('BIMAS.IS', 'BİM Birleşik Mağazalar',             'Retail',           TRUE),
    ('DOAS.IS',  'Doğuş Otomotiv',                    'Automotive',       TRUE),
    ('EKGYO.IS', 'Emlak Konut GYO A.Ş.',              'Real Estate',      TRUE),
    ('ENKAI.IS', 'Enka İnşaat',                        'Construction',     TRUE),
    ('EREGL.IS', 'Ereğli Demir ve Çelik',             'Steel',            TRUE),
    ('FROTO.IS', 'Ford Otomotiv Sanayi',               'Automotive',       TRUE),
    ('GARAN.IS', 'Garanti BBVA',                       'Banking',          TRUE),
    ('GUBRF.IS', 'Gübre Fabrikaları',                 'Chemicals',        TRUE),
    ('ISCTR.IS', 'Türkiye İş Bankası A.Ş.',           'Banking',          TRUE),
    ('KCHOL.IS', 'Koç Holding',                       'Conglomerate',     TRUE),
    ('KRDMD.IS', 'Kardemir Karabük Demir Çelik',      'Steel',            TRUE),
    ('MGROS.IS', 'Migros Ticaret A.Ş.',               'Retail',           TRUE),
    ('PETKM.IS', 'Petkim Petrokimya Holding',          'Chemicals',        TRUE),
    ('PGSUS.IS', 'Pegasus Hava Taşımacılığı',         'Aviation',         TRUE),
    ('SAHOL.IS', 'Sabancı Holding',                   'Conglomerate',     TRUE),
    ('SASA.IS',  'SASA Polyester Sanayi',              'Chemicals',        TRUE),
    ('SISE.IS',  'Türkiye Şişe ve Cam Fabrikaları',   'Glass',            TRUE),
    ('TAVHL.IS', 'TAV Havalimanları Holding',          'Aviation',         TRUE),
    ('TCELL.IS', 'Turkcell İletişim Hizmetleri',       'Telecom',          TRUE),
    ('THYAO.IS', 'Türk Hava Yolları A.O.',            'Aviation',         TRUE),
    ('TOASO.IS', 'Tofaş Türk Otomobil Fabrikası',     'Automotive',       TRUE),
    ('TTKOM.IS', 'Türk Telekom',                      'Telecom',          TRUE),
    ('TTRAK.IS', 'Türk Traktör',                      'Automotive',       TRUE),
    ('TUPRS.IS', 'Türkiye Petrol Rafinerileri',        'Energy',           TRUE),
    ('VAKBN.IS', 'Vakıfbank',                         'Banking',          TRUE),
    ('YKBNK.IS', 'Yapı Kredi Bankası',                'Banking',          TRUE),
    ('XU100.IS', 'BIST 100 Index',                    'Index',            FALSE)
ON CONFLICT (ticker) DO NOTHING;
