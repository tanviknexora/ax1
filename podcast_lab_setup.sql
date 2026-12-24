-- The Postgres Podcast: practice lab
-- Creates schema "lab" with sample data only (no real client data).
-- Run inside the podcast_lab database:  \i podcast_lab_setup.sql

DROP SCHEMA IF EXISTS lab CASCADE;
CREATE SCHEMA lab;

CREATE TABLE lab.accounts (
    account_id  integer PRIMARY KEY,
    full_name   text    NOT NULL,
    team        text    NOT NULL,
    opened_on   date    NOT NULL
);

CREATE TABLE lab.ledger (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    log_time    timestamp      NOT NULL,
    account_id  integer        NOT NULL REFERENCES lab.accounts,
    action      text           NOT NULL,
    script      text           NOT NULL,
    lots        numeric(10,2)  NOT NULL,
    pnl         numeric(12,2),
    note        text
);

-- Same seed = same "random" data on every PC
SELECT setseed(0.42);

INSERT INTO lab.accounts (account_id, full_name, team, opened_on)
SELECT 1000 + n,
       'Client ' || (1000 + n),
       CASE WHEN n % 3 = 0 THEN 'Retention' ELSE 'Sales' END,
       date '2025-01-01' + (n % 365)
FROM generate_series(1, 5000) AS n;

INSERT INTO lab.ledger (log_time, account_id, action, script, lots, pnl, note)
SELECT timestamp '2026-01-01' + n * interval '30 seconds',
       1001 + floor(random() * 5000)::int,
       (ARRAY['New','New','New','Close','Close','Delete'])[1 + floor(random() * 6)::int],
       (ARRAY['XAUUSD','XAGUSD','BTCUSD','ETHUSD','NG'])[1 + floor(random() * 5)::int],
       round((0.01 + random() * 5)::numeric, 2),
       CASE WHEN n % 2 = 0 THEN round((random() * 400 - 200)::numeric, 2) END,
       CASE WHEN n % 50000 = 0 THEN 'manual check' END
FROM generate_series(1, 1000000) AS n;

CREATE INDEX ledger_account_idx ON lab.ledger (account_id);

CREATE VIEW lab.closed_trades AS
SELECT id, log_time, account_id, script, lots, pnl
FROM lab.ledger
WHERE action = 'Close';

COMMENT ON TABLE lab.ledger IS 'Practice ledger: 10 lakh sample rows';

ANALYZE lab.accounts;
ANALYZE lab.ledger;

SELECT count(*) AS ledger_rows, min(log_time) AS first_row, max(log_time) AS last_row
FROM lab.ledger;
