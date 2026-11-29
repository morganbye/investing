CREATE TABLE IF NOT EXISTS data_providers (
    provider_id SMALLINT PRIMARY KEY,
    code VARCHAR NOT NULL UNIQUE,
    name VARCHAR NOT NULL,
    website_url VARCHAR
);

CREATE SEQUENCE IF NOT EXISTS instrument_id_seq;

CREATE TABLE IF NOT EXISTS instruments (
    instrument_id INTEGER PRIMARY KEY DEFAULT nextval('instrument_id_seq'),
    ticker VARCHAR NOT NULL,
    exchange_mic VARCHAR NOT NULL,
    exchange_timezone VARCHAR NOT NULL,
    name VARCHAR,
    instrument_type VARCHAR NOT NULL,
    trading_currency VARCHAR NOT NULL,
    fund_base_currency VARCHAR,
    sector_focus VARCHAR,
    currency_hedged BOOLEAN,
    hedge_currency VARCHAR,
    UNIQUE (exchange_mic, ticker),
    CHECK (hedge_currency IS NULL OR currency_hedged IS TRUE)
);

CREATE TABLE IF NOT EXISTS provider_symbols (
    provider_id SMALLINT NOT NULL REFERENCES data_providers (provider_id),
    instrument_id INTEGER NOT NULL REFERENCES instruments (instrument_id),
    symbol VARCHAR NOT NULL,
    PRIMARY KEY (instrument_id, provider_id),
    UNIQUE (provider_id, symbol)
);

CREATE TABLE IF NOT EXISTS daily_prices (
    instrument_id INTEGER NOT NULL,
    provider_id SMALLINT NOT NULL,
    trade_date DATE NOT NULL,
    quote_currency VARCHAR NOT NULL,
    open_price DECIMAL(18, 8),
    high_price DECIMAL(18, 8),
    low_price DECIMAL(18, 8),
    close_price DECIMAL(18, 8) NOT NULL,
    adjusted_close DECIMAL(18, 8),
    volume BIGINT CHECK (volume >= 0),
    dividend_per_share DECIMAL(18, 8),
    capital_gain_per_share DECIMAL(18, 8),
    split_ratio DOUBLE CHECK (split_ratio > 0),
    fetched_at TIMESTAMPTZ NOT NULL,
    fetch_date DATE NOT NULL DEFAULT CAST(current_timestamp AT TIME ZONE 'UTC' AS DATE),
    PRIMARY KEY (instrument_id, provider_id, trade_date, fetch_date),
    FOREIGN KEY (instrument_id, provider_id)
        REFERENCES provider_symbols (instrument_id, provider_id)
);

INSERT INTO data_providers (provider_id, code, name, website_url)
VALUES (1, 'yahoo_finance', 'Yahoo Finance', 'https://finance.yahoo.com/')
ON CONFLICT (provider_id) DO NOTHING;

CREATE OR REPLACE VIEW latest_daily_prices AS
SELECT *
FROM daily_prices
QUALIFY row_number() OVER (
    PARTITION BY instrument_id, provider_id, trade_date
    ORDER BY fetch_date DESC
) = 1;
