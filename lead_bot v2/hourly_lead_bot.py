"""
Hourly lead update bot: "Centric (CRM Data)" table -> Telegram.

Builds the hourly table (first trades, sales / pull back / unknown referrals, total leads),
draws it as a PNG in the same layout as the Excel snapshot, and posts it to a Telegram chat.

Where the numbers come from (DATA_SOURCE in .env):
  metabase  (default) Logs in to Metabase and reads the Centric tables with structured
            (non-SQL) queries, then applies the Leads_Analysis rules in Python. Works for
            accounts that aren't allowed to run SQL. No database password needed.
  database  Reads the centric-crm PostgreSQL database directly, with the same rules.

The rules (same as the Metabase question, on the Leads_Analysis model):
  - Total leads       : distinct leads, by the IST hour of date_of_lead
  - Total First Trade : distinct zynixx_client_id with closure_reason = 'converted',
                        by the IST hour of converted_at, tag not 'Old Portal_1YT'
  - Referrals         : the same, only lead_source_1 = 'Referral (HOT)',
                        split by pool (Sales / Pullback); Unknown = the rest
  - Total Trade row   : the sum of the rows above it
  - Total converted lead (today): leads that came in today AND converted today

Every post covers today up to the start of the current hour (IST), so a post at
11:02 shows everything before 11:00 and leaves the later rows blank.

Usage
  python hourly_lead_bot.py --once                      build and post one update now
  python hourly_lead_bot.py --loop                      keep running; post every hour and answer
                                                        /sources, /sourcedetail, /hourly, /help in Telegram
  python hourly_lead_bot.py --ask "/sources yesterday"  try a command here without Telegram
  python hourly_lead_bot.py --once --dry-run            build the PNG only, don't post
  python hourly_lead_bot.py --once --dry-run --at "2026-12-12 11:00"   rebuild a past hour
"""

import argparse
import html
import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from PIL import Image, ImageDraw, ImageFont

# IST has no daylight saving, so a fixed +05:30 offset is exact (and needs no tzdata on Windows).
IST = timezone(timedelta(hours=5, minutes=30), "IST")

BASE_DIR = Path(__file__).resolve().parent
log = logging.getLogger("lead_bot")

# --------------------------------------------------------------------------------------
# Report layout
# --------------------------------------------------------------------------------------
TITLE = "Centric (CRM Data)"
HEADERS = ["Timing in IST", "Total First Trade", "Sales Referrals",
           "Pull back Referrals", "Unknown Referral", "Total leads"]
TOTAL_LABEL = "Total Trade"
CONVERTED_LABEL = "Total converted lead (today)"

# (label, first IST hour, hour it ends before). Matches the snapshot's rows.
TIME_ROWS = [
    ("12AM-9AM", 0, 9),
    ("09AM-10AM", 9, 10),
    ("10AM-11AM", 10, 11),
    ("11AM-12PM", 11, 12),
    ("12PM-01PM", 12, 13),
    ("01PM-02PM", 13, 14),
    ("02PM-03PM", 14, 15),
    ("03PM-04PM", 15, 16),
    ("04PM-05PM", 16, 17),
    ("05PM-06PM", 17, 18),
    ("06PM-07PM", 18, 19),
]
# Only added once the clock passes 7 PM, so the rows always cover the whole day so far.
LATE_ROW = ("07PM-12AM", 19, 24)

REFERRAL_SOURCE = "Referral (HOT)"

# Colours picked from the Excel snapshot.
GOLD = "#FFC000"
PEACH = "#F4B084"
WHITE = "#FFFFFF"
BLACK = "#000000"

# Every hourly count is a list in this order:
# [first trades, sales referrals, pull back referrals, unknown referrals, leads]
ZERO = [0, 0, 0, 0, 0]


# --------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------
@dataclass
class Settings:
    data_source: str
    # Metabase
    metabase_url: str
    metabase_api_key: str
    metabase_username: str
    metabase_password: str
    card_id: int
    metabase_database_id: int
    leads_model_id: int
    # Database
    db: dict
    # Report rules
    portal_id: str
    exclude_tag: str
    # Telegram
    bot_token: str
    chat_id: str
    error_chat_id: str
    # Schedule and files
    first_post_hour: int
    last_post_hour: int
    post_delay_minutes: int
    output_dir: Path


def load_settings(env_file: Path, need_telegram: bool) -> Settings:
    load_dotenv(env_file)

    def get(name, default="", required=False):
        value = os.getenv(name, default)
        if required and not value:
            sys.exit(f"Missing {name} in {env_file}. Copy .env.example to .env and fill it in.")
        return value

    source = get("DATA_SOURCE", "metabase").strip().lower()
    if source not in ("metabase", "database"):
        sys.exit(f"DATA_SOURCE must be 'metabase' or 'database', not '{source}'.")

    db = {}
    if source == "metabase":
        url = get("METABASE_URL", required=True)
        if "yourcompany" in url or "example" in url or not url.startswith(("http://", "https://")):
            sys.exit(f"METABASE_URL is '{url}'. Put your company's real Metabase address there, "
                     "copied from the browser (e.g. https://metabase.<your company>.com).")
        if not get("METABASE_API_KEY") and not (get("METABASE_USERNAME") and get("METABASE_PASSWORD")):
            sys.exit(f"Set METABASE_USERNAME and METABASE_PASSWORD (or METABASE_API_KEY) in {env_file}.")
    else:
        db = {
            "host": get("DB_HOST", required=True),
            "port": int(get("DB_PORT", "5432")),
            "dbname": get("DB_NAME", required=True),
            "user": get("DB_USER", required=True),
            "password": get("DB_PASSWORD"),
            "connect_timeout": 15,
            "options": "-c statement_timeout=120000",  # stop any query after 2 minutes
        }
        if get("DB_SSLMODE"):
            db["sslmode"] = get("DB_SSLMODE")

    portal_id = get("PORTAL_ID", "9d49d719-12e6-489d-89db-c55d325bdfad")
    uuid.UUID(portal_id)  # stops here if it isn't a valid id

    return Settings(
        data_source=source,
        metabase_url=get("METABASE_URL").rstrip("/"),
        metabase_api_key=get("METABASE_API_KEY"),
        metabase_username=get("METABASE_USERNAME"),
        metabase_password=get("METABASE_PASSWORD"),
        card_id=int(get("METABASE_CARD_ID", "2443")),
        metabase_database_id=int(get("METABASE_DATABASE_ID", "265")),
        leads_model_id=int(get("LEADS_MODEL_ID", "1717")),
        db=db,
        portal_id=portal_id,
        exclude_tag=get("EXCLUDE_TAG", "Old Portal_1YT"),
        bot_token=get("TELEGRAM_BOT_TOKEN", required=need_telegram),
        chat_id=get("TELEGRAM_CHAT_ID", required=need_telegram),
        error_chat_id=get("TELEGRAM_ERROR_CHAT_ID"),
        first_post_hour=int(get("FIRST_POST_HOUR", "9")),
        last_post_hour=int(get("LAST_POST_HOUR", "19")),
        post_delay_minutes=int(get("POST_DELAY_MINUTES", "2")),
        output_dir=BASE_DIR / get("OUTPUT_DIR", "reports"),
    )


def sql_text(value: str) -> str:
    """A safe SQL string literal for a value from our own settings."""
    return "'" + value.replace("'", "''") + "'"


# --------------------------------------------------------------------------------------
# Data source 1: Metabase
# --------------------------------------------------------------------------------------
# Leads that came in today AND converted today, both before the cutoff.
# {{#...}} is Metabase's way of using a saved question or model inside SQL.
CONVERTED_TODAY_SQL = """
SELECT COUNT(DISTINCT a.zynixx_client_id) AS converted_today
FROM {{{{#{model_id}-leads-analysis}}}} a
WHERE a.closure_reason = 'converted'
  AND a.date_of_lead AT TIME ZONE 'Asia/Kolkata' >= TIMESTAMP '{start}'
  AND a.date_of_lead AT TIME ZONE 'Asia/Kolkata' <  TIMESTAMP '{cutoff}'
  AND a.converted_at AT TIME ZONE 'Asia/Kolkata' >= TIMESTAMP '{start}'
  AND a.converted_at AT TIME ZONE 'Asia/Kolkata' <  TIMESTAMP '{cutoff}'
  {tag_rule}
"""


class Metabase:
    def __init__(self, settings: Settings):
        self.s = settings
        self.http = requests.Session()
        # Metabase Cloud silently drops connections left idle for a few minutes. Don't keep them:
        # every request opens a fresh connection (a fraction of a second slower, but never "reset by peer").
        self.http.headers["Connection"] = "close"
        if settings.metabase_api_key:
            self.http.headers["x-api-key"] = settings.metabase_api_key
        else:
            self._login()

    def _post(self, url: str, payload: dict, timeout: int):
        """POST to Metabase. Gives up connecting after 10 s (not minutes), and retries a failed try twice."""
        for attempt in range(3):
            try:
                return self.http.post(url, json=payload, timeout=(10, timeout))   # (connect, read) limits
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == 2:
                    raise RuntimeError(f"Metabase didn't answer after 3 tries: {exc.__class__.__name__}") from None
                log.warning("Metabase connection problem (%s); retrying", exc.__class__.__name__)
                self.http.close()
                time.sleep(1 + attempt)

    def _login(self):
        settings = self.s
        if True:
            resp = self._post(f"{settings.metabase_url}/api/session",
                              {"username": settings.metabase_username,
                               "password": settings.metabase_password}, timeout=30)
            if resp.status_code not in (200, 400, 401):
                raise RuntimeError(f"Metabase server refused the login request (HTTP {resp.status_code}). "
                                   f"This is not a wrong password: check that {settings.metabase_url} opens "
                                   "in a browser; the server may be down or the address may have changed.")
            if resp.status_code != 200:
                raise RuntimeError(f"Metabase login failed (HTTP {resp.status_code}): {resp.text[:300]} | "
                                   f"user={settings.metabase_username!r}, password length={len(settings.metabase_password)}. "
                                   "Check METABASE_USERNAME and METABASE_PASSWORD; if you sign in with Google, use METABASE_API_KEY.")
            self.http.headers["X-Metabase-Session"] = resp.json()["id"]

    def _rows(self, resp) -> list:
        """Metabase answers queries as {status, data: {cols, rows}}; return a list of dicts."""
        if resp.status_code in (401, 403):
            raise RuntimeError(f"Metabase refused the request (HTTP {resp.status_code}): the account "
                               "needs permission to run this question and SQL on centric-crm.")
        resp.raise_for_status()
        body = resp.json()
        if body.get("status") != "completed":
            raise RuntimeError(f"Metabase query failed: {body.get('error', body)}")
        cols = [c["name"].lower() for c in body["data"]["cols"]]
        return [dict(zip(cols, row)) for row in body["data"]["rows"]]

    def run_card_for_day(self, day: date) -> list:
        """Run the saved question with its Date filter set to `day`."""
        base = f"{self.s.metabase_url}/api/card/{self.s.card_id}"
        card = self.http.get(base, timeout=30)
        if card.status_code in (401, 403, 404):
            raise RuntimeError(f"Can't open Metabase question {self.s.card_id} (HTTP {card.status_code}).")
        card.raise_for_status()
        param = {"type": "date/single", "target": ["variable", ["template-tag", "Date"]],
                 "value": day.isoformat()}
        for p in card.json().get("parameters") or []:
            if p.get("slug", "").lower() == "date" or p.get("name", "").lower() == "date":
                param.update(id=p["id"], type=p.get("type", "date/single"), target=p["target"])
        return self._rows(self.http.post(f"{base}/query", json={"parameters": [param]}, timeout=180))

    def run_sql(self, sql: str) -> list:
        """Run SQL on centric-crm through Metabase; {{#<model id>-...}} refers to the Leads_Analysis model."""
        tag = f"#{self.s.leads_model_id}-leads-analysis"
        payload = {
            "database": self.s.metabase_database_id,
            "type": "native",
            "native": {"query": sql,
                       "template-tags": {tag: {"id": str(uuid.uuid4()), "name": tag,
                                               "display-name": "Leads Analysis", "type": "card",
                                               "card-id": self.s.leads_model_id}}},
        }
        return self._rows(self.http.post(f"{self.s.metabase_url}/api/dataset", json=payload, timeout=180))

    PAGE_ROWS = 2000   # Metabase's /api/dataset returns at most 2,000 rows per request

    def run_query(self, table_id: int, query: dict, names: list) -> pd.DataFrame:
        """Run a structured (non-SQL) query and return ALL its rows with our own column names.

        Metabase cuts every answer at 2,000 rows, so this asks page by page (sorted by the first
        field, so pages don't overlap) until a page comes back short."""
        order = query.get("order-by") or [["asc", query["fields"][0]]]
        rows, page = [], 1
        while True:
            payload = {"database": self.s.metabase_database_id, "type": "query",
                       "query": {"source-table": table_id, **query, "order-by": order,
                                 "page": {"page": page, "items": self.PAGE_ROWS}}}
            resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=180)
            if resp.status_code == 401 and not self.s.metabase_api_key:
                self._login()                       # the saved login expired: log in again and retry once
                resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=180)
            if resp.status_code in (401, 403):
                raise RuntimeError(f"Metabase refused the query (HTTP {resp.status_code}): {resp.text[:300]}")
            resp.raise_for_status()
            body = resp.json()
            if body.get("status") != "completed":
                raise RuntimeError(f"Metabase query failed: {body.get('error', body)}")
            batch = body["data"]["rows"]
            rows += batch
            if len(batch) < self.PAGE_ROWS:
                return pd.DataFrame(rows, columns=names)
            page += 1
            if page > 500:
                raise RuntimeError("Metabase query returned over a million rows; ask for a shorter period.")

    def run_query_in(self, table_id: int, key: str, values: list, query: dict, names: list) -> pd.DataFrame:
        """run_query filtered to `key` in `values`, in batches so the request stays small."""
        parts = [pd.DataFrame(columns=names)]
        for i in range(0, len(values), 300):
            parts.append(self.run_query(table_id, {**query, "filter": ["=", fld(key), *values[i:i + 300]]}, names))
        return pd.concat(parts, ignore_index=True)


# --------------------------------------------------------------------------------------
# Data source 2: the database directly
#
# The Leads_Analysis model, trimmed to the columns this report needs. Same joins and rules as
# the Metabase model (#1717), minus the portals and follow_ups joins and the columns nothing
# here uses: those only added duplicate rows, which DISTINCT removed anyway.
# Nested subqueries, no CTEs. '%%' is a literal '%' (psycopg2 uses %(name)s for parameters).
# --------------------------------------------------------------------------------------
DAY_SQL = """
SELECT
    la.lead_id,
    la.lead_time_ist,
    la.converted_time_ist,
    la.closure_reason,
    la.zynixx_client_id,
    la.lead_source_1,
    la.pool,
    la.tag
FROM (
    SELECT DISTINCT
        l.id                                        AS lead_id,
        l.date_of_lead AT TIME ZONE 'Asia/Kolkata'  AS lead_time_ist,
        (CASE WHEN ctp.arc_client_id IS NULL THEN ctp.first_trade_date
              ELSE l.converted_at END) AT TIME ZONE 'Asia/Kolkata' AS converted_time_ist,
        l.closure_reason,
        ctp.zynixx_client_id,
        CASE WHEN s2.name IS NULL THEN 'Unknown' ELSE s2.name END AS lead_source_1,
        CASE
            WHEN ur_agg.roles LIKE '%%Sales%%'     THEN 'Sales'
            WHEN ur_agg.roles LIKE '%%SM%%'        THEN 'Sales'
            WHEN ur_agg.roles LIKE '%%Retention%%' THEN 'Pullback'
            WHEN ur_agg.roles LIKE '%%RM%%'        THEN 'Pullback'
            WHEN ur_agg.roles LIKE '%%Quality%%'   THEN 'Quality'
            ELSE 'Unknown'
        END                                         AS pool,
        lt.name                                     AS tag
    FROM leads l
    LEFT JOIN sources s1                     ON l.source_two_id = s1.id
    LEFT JOIN sources s2                     ON s1.parent_id = s2.id
    LEFT JOIN user_profiles up               ON l.follow_up_owner_id = up.user_id
    LEFT JOIN customer_trading_profiles ctp  ON l.customer_id = ctp.customer_id
    LEFT JOIN (
        SELECT ur.user_id, string_agg(r.name, ', ') AS roles
        FROM user_roles ur
        JOIN roles r ON ur.role_id = r.id
        GROUP BY ur.user_id
    ) ur_agg                                 ON up.user_id = ur_agg.user_id
    LEFT JOIN lead_tag_assignments lta       ON l.id = lta.lead_id
    LEFT JOIN lead_tags lt                   ON lta.tag_id = lt.id
    WHERE l.portal_id = %(portal_id)s
      AND l.deleted_at IS NULL
) la
WHERE la.lead_time_ist::date = %(day)s
   OR la.converted_time_ist::date = %(day)s
"""

COLUMNS = ["lead_id", "lead_time", "converted_time", "closure_reason",
           "zynixx_client_id", "lead_source_1", "pool", "tag"]


def fetch_day(settings: Settings, day: date) -> pd.DataFrame:
    """Every lead that came in on `day` or converted on `day` (IST), one row per lead and tag."""
    import psycopg2  # only needed for DATA_SOURCE=database

    conn = psycopg2.connect(**settings.db)
    try:
        conn.set_session(readonly=True)  # the bot never writes
        with conn.cursor() as cur:
            cur.execute(DAY_SQL, {"portal_id": settings.portal_id, "day": day})
            rows = cur.fetchall()
    finally:
        conn.close()

    df = pd.DataFrame(rows, columns=COLUMNS)
    df["lead_time"] = pd.to_datetime(df["lead_time"])
    df["converted_time"] = pd.to_datetime(df["converted_time"])
    return df


def split_window(df: pd.DataFrame, day: date, cutoff: datetime, exclude_tag: str):
    """Today's leads and today's conversions, both before the cutoff, with an `hour` column."""
    lead_mask = (df["lead_time"].dt.date == day) & (df["lead_time"] < cutoff)
    leads = df.loc[lead_mask].copy()
    leads["hour"] = leads["lead_time"].dt.hour

    conv_mask = ((df["converted_time"].dt.date == day)
                 & (df["converted_time"] < cutoff)
                 & (df["closure_reason"] == "converted"))
    if exclude_tag:
        # SQL "tag IS DISTINCT FROM ...": a missing tag is kept.
        conv_mask &= df["tag"].ne(exclude_tag)
    conv = df.loc[conv_mask].copy()
    conv["hour"] = conv["converted_time"].dt.hour
    return leads, conv


def count_hours(leads: pd.DataFrame, conv: pd.DataFrame, start: int, end: int) -> list:
    """[first trades, sales, pull back, unknown, leads] for IST hours start <= h < end."""
    lead_rows = leads[(leads["hour"] >= start) & (leads["hour"] < end)]
    conv_rows = conv[(conv["hour"] >= start) & (conv["hour"] < end)]
    referrals = conv_rows[conv_rows["lead_source_1"] == REFERRAL_SOURCE]

    first_trades = conv_rows["zynixx_client_id"].nunique()      # NULL ids are not counted, as in SQL
    referral_total = referrals["zynixx_client_id"].nunique()
    pullback = referrals.loc[referrals["pool"] == "Pullback", "zynixx_client_id"].nunique()
    sales = referrals.loc[referrals["pool"] == "Sales", "zynixx_client_id"].nunique()
    unknown = referral_total - (pullback + sales)
    total_leads = lead_rows["lead_id"].nunique()
    return [first_trades, sales, pullback, unknown, total_leads]


def hourly_from_database(settings: Settings, day: date, cutoff: datetime):
    df = fetch_day(settings, day)
    leads, conv = split_window(df, day, cutoff, settings.exclude_tag)
    hourly = {h: count_hours(leads, conv, h, h + 1) for h in range(24)}
    from_today = conv[(conv["lead_time"].dt.date == day) & (conv["lead_time"] < cutoff)]
    return hourly, from_today["zynixx_client_id"].nunique()


# Centric tables (database centric-crm) and the Metabase field ids used below.
# Structured queries only: they work for accounts that aren't allowed to run SQL.
T_LEADS, T_CTP, T_SOURCES, T_USER_ROLES, T_ROLES, T_TAG_ASSIGN, T_TAGS = 2246, 813, 2256, 823, 830, 2776, 2244
F = {
    # leads
    "lead_id": 26329, "date_of_lead": 26373, "converted_at": 26364, "closure_reason": 26362,
    "source_two_id": 26332, "follow_up_owner_id": 26337, "customer_id": 26342,
    "portal_id": 26335, "deleted_at": 26339,
    # customer_trading_profiles (ctp)
    "ctp_customer_id": 10210, "zynixx_client_id": 10216, "ctp_arc_client_id": 25757, "first_trade_date": 19013,
    # sources
    "src_id": 26444, "src_name": 26446, "src_parent_id": 26448,
    # user_roles / roles
    "ur_user_id": 10474, "ur_role_id": 10476, "role_id": 10383, "role_name": 10385,
    # lead_tag_assignments / lead_tags
    "lta_lead_id": 30093, "lta_tag_id": 30095, "tag_id": 26277, "tag_name": 26280,
}


def fld(name, alias=None):
    return ["field", F[name], {"join-alias": alias} if alias else None]


def pool_from_roles(roles: str) -> str:
    """Same order as the CASE in the Leads_Analysis model."""
    if not roles:
        return "Unknown"
    for word, pool in (("Sales", "Sales"), ("SM", "Sales"), ("Retention", "Pullback"),
                       ("RM", "Pullback"), ("Quality", "Quality")):
        if word in roles:
            return pool
    return "Unknown"


def to_ist(series: pd.Series) -> pd.Series:
    """Metabase timestamps (any offset) -> naive IST times, like 'AT TIME ZONE Asia/Kolkata'."""
    return pd.to_datetime(series, utc=True, errors="coerce").dt.tz_convert(IST).dt.tz_localize(None)


def fetch_day_metabase(settings: Settings, mb: "Metabase", day: date) -> pd.DataFrame:
    return fetch_range_metabase(settings, mb, day, day)


_CACHE_LOCK = threading.Lock()
_DATA = {}                       # (kind, first day, last day) -> (monotonic time, IST time fetched, rows)
_NOTE = threading.local()        # per thread: when an answer used an older copy, its time (else None)
STALE_LIMIT = 3 * 3600           # use a copy up to 3 hours old when Metabase can't be reached


def cached(key, ttl: int, fetch, force: bool = False) -> pd.DataFrame:
    """fetch() through a kept copy.

    - a copy younger than ttl seconds is used as it is (no Metabase call)
    - otherwise Metabase is asked; if that fails, the last good copy (up to 3 hours old) is used and its time
      is noted in _NOTE.stale_as_of, so the reply can say "data from 07:45 PM"."""
    _NOTE.stale_as_of = None
    with _CACHE_LOCK:
        hit = _DATA.get(key)
    if hit and not force and time.monotonic() - hit[0] < ttl:
        log.info("%s %s to %s from the kept copy (%.0fs old)", *key, time.monotonic() - hit[0])
        return hit[2].copy()
    try:
        df = fetch()
    except RuntimeError as exc:
        if hit and time.monotonic() - hit[0] < STALE_LIMIT:
            log.warning("Metabase not reachable (%s); using the copy from %s", exc, f"{hit[1]:%I:%M %p}")
            _NOTE.stale_as_of = hit[1]
            return hit[2].copy()
        raise
    with _CACHE_LOCK:
        _DATA[key] = (time.monotonic(), datetime.now(IST), df)
        for old in [k for k, (t, _, _) in _DATA.items() if time.monotonic() - t > STALE_LIMIT]:
            del _DATA[old]
    return df.copy()


def stale_note() -> str:
    """' · data from 07:45 PM (Metabase not reachable)' when the last fetch used an older copy, else ''."""
    when = getattr(_NOTE, "stale_as_of", None)
    return f" · data from {when:%I:%M %p} (Metabase not reachable)" if when else ""
_CACHE = {}                      # (first day, last day) -> (time fetched, rows)


def fetch_range_metabase(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Cached front door to _fetch_range_metabase.

    The same period asked again soon is answered from memory: for 60 seconds when the period includes
    today (new leads keep coming), for 30 minutes when it is all in the past."""
    today = datetime.now(IST).date()
    ttl = 120 if last_day >= today else 1800
    return cached(("leads", first_day, last_day), ttl,
                  lambda: _fetch_range_metabase(settings, mb, first_day, last_day))


def _fetch_range_metabase(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Rows like fetch_day() (one per lead and tag) for IST days first_day..last_day, plus lead_source_2."""
    start_utc = datetime.combine(first_day, datetime.min.time()) - timedelta(hours=5, minutes=30)
    end_utc = datetime.combine(last_day + timedelta(days=1), datetime.min.time()) - timedelta(hours=5, minutes=30)
    window = [start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
              (end_utc - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")]

    # 1. Leads on the portal that came in, converted or first-traded today (UTC window = IST day)
    leads = mb.run_query(T_LEADS, {
        "fields": [fld(k) for k in ("lead_id", "date_of_lead", "converted_at", "closure_reason",
                                    "source_two_id", "follow_up_owner_id")],
        "filter": ["and",
                   ["=", fld("portal_id"), settings.portal_id],
                   ["is-null", fld("deleted_at")],
                   ["or",
                    ["between", fld("date_of_lead"), *window],
                    ["between", fld("converted_at"), *window],
                    ["between", fld("first_trade_date", "ctp"), *window]]],
        "joins": [{"source-table": T_CTP, "alias": "ctp", "strategy": "left-join",
                   "condition": ["=", fld("customer_id"), fld("ctp_customer_id", "ctp")],
                   "fields": [fld("zynixx_client_id", "ctp"), fld("ctp_arc_client_id", "ctp"),
                              fld("first_trade_date", "ctp")]},
                  # lead source 2 = the lead's own source (s1); lead source 1 = its parent (s2)
                  {"source-table": T_SOURCES, "alias": "s1", "strategy": "left-join",
                   "condition": ["=", fld("source_two_id"), fld("src_id", "s1")],
                   "fields": [fld("src_name", "s1")]},
                  {"source-table": T_SOURCES, "alias": "s2", "strategy": "left-join",
                   "condition": ["=", fld("src_parent_id", "s1"), fld("src_id", "s2")],
                   "fields": [fld("src_name", "s2")]}],
    }, ["lead_id", "date_of_lead", "converted_at", "closure_reason", "source_two_id",
        "follow_up_owner_id", "zynixx_client_id", "ctp_arc_client_id", "first_trade_date",
        "source_2_name", "source_1_name"])
    if leads.empty:
        return pd.DataFrame(columns=COLUMNS + ["lead_source_2"])

    # 2. Pool from the follow-up owner's roles, and 3. tags - both asked at the same time
    owners = sorted({o for o in leads["follow_up_owner_id"].dropna()})
    with ThreadPoolExecutor(max_workers=2) as pool:
        roles_job = pool.submit(mb.run_query_in, T_USER_ROLES, "ur_user_id", owners, {
            "fields": [fld("ur_user_id")],
            "joins": [{"source-table": T_ROLES, "alias": "r", "strategy": "left-join",
                       "condition": ["=", fld("ur_role_id"), fld("role_id", "r")],
                       "fields": [fld("role_name", "r")]}],
        }, ["user_id", "role_name"])
        # tags: one row per lead and tag, as in the model
        tags_job = pool.submit(mb.run_query_in, T_TAG_ASSIGN, "lta_lead_id", list(leads["lead_id"]), {
            "fields": [fld("lta_lead_id")],
            "joins": [{"source-table": T_TAGS, "alias": "lt", "strategy": "left-join",
                       "condition": ["=", fld("lta_tag_id"), fld("tag_id", "lt")],
                       "fields": [fld("tag_name", "lt")]}],
        }, ["lead_id", "tag"])
        roles, tags = roles_job.result(), tags_job.result()
    roles_of = roles.dropna().groupby("user_id")["role_name"].agg(", ".join).to_dict()

    df = leads.copy()
    # converted time: first trade date when there's no ARC client id, otherwise the lead's converted_at
    df["converted_time"] = to_ist(df["first_trade_date"].where(df["ctp_arc_client_id"].isna(), df["converted_at"]))
    df["lead_time"] = to_ist(df["date_of_lead"])
    # SQL: CASE WHEN s2.name IS NULL THEN 'Unknown' ELSE s2.name END
    df["lead_source_1"] = df["source_1_name"].fillna("Unknown").replace("", "Unknown")
    df["lead_source_2"] = df["source_2_name"].fillna("Unknown").replace("", "Unknown")
    df["pool"] = df["follow_up_owner_id"].map(lambda o: pool_from_roles(roles_of.get(o)))
    df = df.merge(tags, on="lead_id", how="left")
    df = df.drop_duplicates(subset=["lead_id", "zynixx_client_id", "tag"])
    return df[COLUMNS + ["lead_source_2"]]


_MB_LOCK = threading.Lock()
_MB = None


def get_metabase(settings: Settings) -> "Metabase":
    """One logged-in Metabase connection, shared by every report (saves a login per request)."""
    global _MB
    with _MB_LOCK:
        if _MB is None:
            _MB = Metabase(settings)
        return _MB


def hourly_from_metabase(settings: Settings, day: date, cutoff: datetime):
    mb = get_metabase(settings)
    df = fetch_day_metabase(settings, mb, day)
    leads, conv = split_window(df, day, cutoff, settings.exclude_tag)
    hourly = {h: count_hours(leads, conv, h, h + 1) for h in range(24)}
    from_today = conv[(conv["lead_time"].dt.date == day) & (conv["lead_time"] < cutoff)]
    return hourly, from_today["zynixx_client_id"].nunique()


# --------------------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------------------
@dataclass
class Report:
    day: date
    cutoff: datetime                 # IST, naive; data is counted strictly before this
    rows: list                       # [(label, [first, sales, pullback, unknown, leads] or None)]
    totals: list                     # [first, sales, pullback, unknown, leads]
    converted_today: int


def build_report(hourly: dict, converted_today: int, day: date, cutoff: datetime) -> Report:
    """Group the hourly counts into the snapshot's rows; hours from the cutoff on stay blank."""
    hours_done = int((cutoff - datetime.combine(day, datetime.min.time())) / timedelta(hours=1))

    time_rows = list(TIME_ROWS)
    if hours_done > LATE_ROW[1]:
        time_rows.append(LATE_ROW)

    rows = []
    totals = list(ZERO)
    for label, start, end in time_rows:
        if start >= hours_done:
            rows.append((label, None))
            continue
        values = list(ZERO)
        for h in range(start, min(end, hours_done)):
            values = [a + b for a, b in zip(values, hourly.get(h, ZERO))]
        rows.append((label, values))
        totals = [a + b for a, b in zip(totals, values)]

    return Report(day=day, cutoff=cutoff, rows=rows, totals=totals, converted_today=int(converted_today))


# --------------------------------------------------------------------------------------
# Picture
# --------------------------------------------------------------------------------------
SCALE = 2          # draw at 2x so the text stays sharp on phones
FONT_SIZE = 14
ROW_H = 24
PAD = 12
MARGIN = 10


def load_font(bold: bool, size: int):
    names = (["calibrib.ttf", "Carlito-Bold.ttf", "arialbd.ttf", "LiberationSans-Bold.ttf", "DejaVuSans-Bold.ttf"]
             if bold else
             ["calibri.ttf", "Carlito-Regular.ttf", "arial.ttf", "LiberationSans-Regular.ttf", "DejaVuSans.ttf"])
    # "" = system font path; /mnt/c/... = Windows fonts seen from Ubuntu (WSL)
    folders = ["", "C:/Windows/Fonts/", "/mnt/c/Windows/Fonts/", "/usr/share/fonts/truetype/crosextra/",
               "/usr/share/fonts/truetype/liberation/", "/usr/share/fonts/truetype/dejavu/"]
    for name in names:
        for folder in folders:
            try:
                return ImageFont.truetype(folder + name, size)
            except OSError:
                continue
    return ImageFont.load_default(size)


def render_png(report: Report, path: Path) -> Path:
    s = SCALE
    regular = load_font(False, FONT_SIZE * s)
    bold = load_font(True, FONT_SIZE * s)
    row_h = ROW_H * s

    def text_w(text, font):
        left, _, right, _ = font.getbbox(text)
        return right - left

    def fmt(values):
        return [""] * 5 if values is None else [f"{v:,}" for v in values]

    body = [[label] + fmt(values) for label, values in report.rows]
    total = [TOTAL_LABEL] + fmt(report.totals)

    # Column widths: fit the widest text in each column, never narrower than 120 px.
    widths = []
    for c in range(len(HEADERS)):
        w = max([text_w(r[c], regular) for r in body]
                + [text_w(HEADERS[c], bold), text_w(total[c], bold), 120 * s])
        widths.append(w + 2 * PAD * s)
    widths[1] = max(widths[1], text_w(CONVERTED_LABEL, bold) + 2 * PAD * s)

    n_rows = 3 + len(body) + 2               # title, date, header, body, total, converted
    width = sum(widths) + 2 * MARGIN * s
    height = n_rows * row_h + 2 * MARGIN * s
    img = Image.new("RGB", (width, height), WHITE)
    draw = ImageDraw.Draw(img)
    line = max(1, s)

    xs = [MARGIN * s]
    for w in widths:
        xs.append(xs[-1] + w)

    def cell(c0, c1, y, text, fill, font):
        """Draw one cell spanning columns c0..c1 (inclusive) on the row starting at y."""
        x0, x1 = xs[c0], xs[c1 + 1]
        draw.rectangle([x0, y, x1, y + row_h], fill=fill, outline=BLACK, width=line)
        if text:
            draw.text(((x0 + x1) / 2, y + row_h / 2), text, font=font, fill=BLACK, anchor="mm")

    last = len(HEADERS) - 1
    y = MARGIN * s
    cell(0, last, y, TITLE, GOLD, bold); y += row_h
    cell(0, last, y, report.day.strftime("%d/%m/%Y"), PEACH, bold); y += row_h
    for c, h in enumerate(HEADERS):
        cell(c, c, y, h, PEACH, bold)
    y += row_h
    for r in body:
        for c, text in enumerate(r):
            cell(c, c, y, text, WHITE, regular)
        y += row_h
    for c, text in enumerate(total):
        cell(c, c, y, text, PEACH, bold)
    y += row_h
    # Last line, as in the snapshot: label under column 2, value across columns 3-5.
    cell(1, 1, y, CONVERTED_LABEL, PEACH, bold)
    cell(2, 4, y, f"{report.converted_today:,}", PEACH, bold)

    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


# --------------------------------------------------------------------------------------
# Telegram
# --------------------------------------------------------------------------------------
def telegram_call(token: str, method: str, data: dict, files: dict = None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    for attempt in (1, 2):
        try:
            resp = requests.post(url, data=data, files=files, timeout=60)
            body = resp.json()
            if body.get("ok"):
                return body
            raise RuntimeError(f"Telegram said: {body.get('description', resp.status_code)}")
        except (requests.RequestException, ValueError, RuntimeError) as exc:
            if attempt == 2:
                raise RuntimeError(f"Telegram {method} failed: {exc}") from None
            time.sleep(10)
            if files:  # rewind file handles before the retry
                for f in files.values():
                    f.seek(0)


LAST_REPORT_FILE = BASE_DIR / "last_hourly_report.json"


_REPORT_FILE_LOCK = threading.Lock()


def save_last_report(chat_id, message_id):
    """Remember the latest hourly report message ID for each chat."""
    with _REPORT_FILE_LOCK:
        _save_last_report(chat_id, message_id)


def _save_last_report(chat_id, message_id):
    data = {}
    if LAST_REPORT_FILE.exists():
        try:
            data = json.loads(LAST_REPORT_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}

    data[str(chat_id)] = message_id
    LAST_REPORT_FILE.write_text(
        json.dumps(data, indent=2),
        encoding="utf-8"
    )


def delete_previous_report(settings: Settings, chat_id):
    """Delete the most recently posted hourly report in this chat."""
    if not LAST_REPORT_FILE.exists():
        reply(settings, chat_id, "No previous hourly report was found.")
        return

    try:
        data = json.loads(LAST_REPORT_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        reply(settings, chat_id, "Could not read the saved report information.")
        return

    message_id = data.get(str(chat_id))

    if not message_id:
        reply(settings, chat_id, "No previous hourly report was found.")
        return

    try:
        telegram_call(
            settings.bot_token,
            "deleteMessage",
            {
                "chat_id": chat_id,
                "message_id": message_id
            }
        )

        data.pop(str(chat_id), None)
        LAST_REPORT_FILE.write_text(
            json.dumps(data, indent=2),
            encoding="utf-8"
        )

        reply(settings, chat_id, "Previous hourly report deleted successfully.")

    except RuntimeError as exc:
        reply(settings, chat_id, f"Could not delete the previous report: {html.escape(str(exc))}")


def send_photo(settings: Settings, png: Path, caption: str):
    """Send the scheduled report and remember its Telegram message ID."""
    with open(png, "rb") as f:
        result = telegram_call(
            settings.bot_token,
            "sendPhoto",
            {"chat_id": settings.chat_id, "caption": caption},
            {"photo": f},
        )

    save_last_report(settings.chat_id, result["result"]["message_id"])


def send_error(settings: Settings, text: str):
    if settings.error_chat_id and settings.bot_token:
        try:
            telegram_call(settings.bot_token, "sendMessage",
                          {"chat_id": settings.error_chat_id, "text": text[:4000]})
        except RuntimeError:
            log.exception("Could not send the error message either")


# --------------------------------------------------------------------------------------
# On-demand commands: anyone in an allowed chat can ask the bot for a report
# --------------------------------------------------------------------------------------
HELP_TEXT = """<b>Lead bot commands</b>
/sources [period] – leads and conversions by Lead Source 1
/sourcedetail [period] – the same, by Lead Source 1 › Lead Source 2
/hourly [date] – the hourly table (today: up to the last full hour)
/deleteprevious – delete the most recently posted hourly report
/dispositions – Pullback tag violations: customers who had a connected call but whose tag is blank. Pick the period with buttons, then tap a CRE for their client ids (or type /dispositions Anushka yesterday)
/ask [question] – ask in plain words, e.g. /ask META6 conversion this month
In a private chat with the bot you can just type the question.

<b>Periods</b>: today (default), yesterday, mtd, lastmonth, 2026-12-10, 2026-12 (a month), or two dates: 2026-12-01 2026-12-10

<b>Columns</b>
Leads – leads that came in during the period
Conv – actual conversion: leads that converted on the same date they came in · Conv% – Conv ÷ Leads
AllFT – aggregated conversion: all first trades in the period, whatever date the lead came in
OldP – first trades from leads tagged "{tag}" (kept out of Conv and AllFT)"""

BOT_COMMANDS = [
    {"command": "sources", "description": "Leads & conversions by lead source (e.g. /sources yesterday)"},
    {"command": "sourcedetail", "description": "By lead source 1 and 2"},
    {"command": "hourly", "description": "Hourly lead table (e.g. /hourly 2026-12-11)"},
    {"command": "deleteprevious", "description": "Delete the most recently posted hourly report"},
    {"command": "dispositions", "description": "Pullback: connected customers with a blank tag (e.g. /dispositions Anushka)"},
    {"command": "ask", "description": "Ask in plain words (e.g. /ask leads yesterday?)"},
    {"command": "help", "description": "How to use the bot"},
]


def parse_day(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"I don't understand the date '{text}'. Use 2026-12-10 or 10-12-2026.")


def parse_period(args: list, today: date):
    """(first day, last day, label) for the words after a command."""
    words = [a.lower() for a in args]
    if not words or words[0] == "today":
        return today, today, f"Today, {today:%d %b %Y}"
    w = words[0]
    if w == "yesterday":
        d = today - timedelta(days=1)
        return d, d, f"Yesterday, {d:%d %b %Y}"
    if w in ("mtd", "month", "thismonth"):
        first = today.replace(day=1)
        return first, today, f"{first:%b %Y} to date (1–{today:%d})"
    if w == "lastmonth":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last, f"{last:%B %Y}"
    if len(words) >= 2:
        first, last = parse_day(words[0]), parse_day(words[1])
        if last < first:
            first, last = last, first
        return first, min(last, today), f"{first:%d %b} – {min(last, today):%d %b %Y}"
    if len(w) == 7 and w[4] == "-":  # 2026-12
        first = datetime.strptime(w, "%Y-%m").date()
        nxt = (first + timedelta(days=32)).replace(day=1)
        last = min(nxt - timedelta(days=1), today)
        return first, last, f"{first:%B %Y}" + (" to date" if last == today else "")
    d = parse_day(w)
    return d, d, f"{d:%a, %d %b %Y}"


def source_table(df: pd.DataFrame, first: date, last: date, cutoff: datetime,
                 exclude_tag: str, by: list) -> pd.DataFrame:
    """Per source, for IST days first..last:
    Leads  - leads that came in during the period
    Conv   - leads that converted on the same date they came in (actual conversion; Old Portal tag left out)
    AllFT  - every first trade in the period, whatever date the lead came in (Old Portal tag left out)
    OldP   - first trades in the period from leads tagged with the Old Portal tag
    """
    start = datetime.combine(first, datetime.min.time())
    end = min(datetime.combine(last + timedelta(days=1), datetime.min.time()), cutoff)

    in_leads = df[(df["lead_time"] >= start) & (df["lead_time"] < end)]
    conv_any = df[(df["converted_time"] >= start) & (df["converted_time"] < end)
                  & (df["closure_reason"] == "converted")]
    if exclude_tag:
        old_ids = set(conv_any.loc[conv_any["tag"] == exclude_tag, "lead_id"])
        old = conv_any[conv_any["lead_id"].isin(old_ids)]
        conv = conv_any[~conv_any["lead_id"].isin(old_ids)]
    else:
        old, conv = conv_any.iloc[0:0], conv_any
    # actual conversion: the lead came in and converted on the same date
    from_leads = conv[(conv["lead_time"] >= start) & (conv["lead_time"] < end)
                      & (conv["lead_time"].dt.date == conv["converted_time"].dt.date)]

    def per(frame, col):
        return frame.groupby(by)[col].nunique()

    table = pd.concat([per(in_leads, "lead_id").rename("Leads"),
                       per(from_leads, "zynixx_client_id").rename("Conv"),
                       per(conv, "zynixx_client_id").rename("AllFT"),
                       per(old, "zynixx_client_id").rename("OldP")], axis=1).fillna(0).astype(int)
    table = table[(table != 0).any(axis=1)].sort_values(["Leads", "AllFT"], ascending=False)
    # The total counts each lead / client once, even if it shows under two sources
    table.attrs["total"] = (in_leads["lead_id"].nunique(), from_leads["zynixx_client_id"].nunique(),
                            conv["zynixx_client_id"].nunique(), old["zynixx_client_id"].nunique())
    return table


def format_source_table(table: pd.DataFrame, title: str, label: str, upto: str, tag: str = "") -> list:
    """Telegram HTML messages (split under the 4096-character limit)."""
    def pct(conv, leads):
        return f"{conv / leads * 100:.1f}%" if leads else "-"

    W = 20
    def name_of(key):
        text = " > ".join(key) if isinstance(key, tuple) else str(key)
        return text if len(text) <= W else text[:W - 1] + "~"

    def row(name, leads, conv, allft, old):
        return f"{name:<{W}} {leads:>5} {conv:>4} {pct(conv, leads):>6} {allft:>5} {old:>4}"

    header = f"{'Source':<{W}} {'Leads':>5} {'Conv':>4} {'Conv%':>6} {'AllFT':>5} {'OldP':>4}"
    lines = [header, "-" * len(header)]
    if table.index.nlevels == 2:
        # detail: each Lead Source 1 as a heading (with its subtotal), its Lead Source 2 rows below
        groups = table.groupby(level=0, sort=False).sum()
        groups = groups.sort_values(["Leads", "AllFT"], ascending=False)
        for s1, g in groups.iterrows():
            lines.append(row(name_of(s1), g.Leads, g.Conv, g.AllFT, g.OldP))
            for (_, s2), r in table.loc[[s1]].iterrows():
                lines.append(row(name_of("  " + str(s2)), r.Leads, r.Conv, r.AllFT, r.OldP))
    else:
        for key, r in table.iterrows():
            lines.append(row(name_of(key), r.Leads, r.Conv, r.AllFT, r.OldP))
    lines.append("-" * len(header))
    lines.append(row("Total", *table.attrs.get("total", (0, 0, 0, 0))))

    head = f"<b>{html.escape(title)}</b>\n{html.escape(label)}{html.escape(upto)}\n"
    foot = ("\nLeads = leads in the period\n"
            "Conv = actual conversion: leads that converted on the same date they came in · Conv% = Conv ÷ Leads\n"
            "AllFT = aggregated conversion: all first trades in the period, any lead date\n"
            f"OldP = first trades from {html.escape(tag or 'Old Portal')} leads (not in Conv or AllFT)")
    messages, chunk = [], []
    for line in lines:
        if sum(len(x) + 1 for x in chunk) + len(line) > 3300:
            messages.append(chunk)
            chunk = []
        chunk.append(line)
    messages.append(chunk)
    out = []
    for i, part in enumerate(messages):
        body = f"<pre>{html.escape(chr(10).join(part))}</pre>"
        out.append((head if i == 0 else "") + body + (foot if i == len(messages) - 1 else ""))
    return out


def reply(settings: Settings, chat_id, text: str = None, png: Path = None, caption: str = "", buttons: list = None):
    """Send to Telegram, or print/save locally when chat_id is None (the --ask test mode).
    buttons: rows of (label, callback data) shown under the message."""
    if chat_id is None:
        print(text if text is not None else f"[picture saved: {png}] {caption}")
        for row in buttons or []:
            print("   [buttons]", " | ".join(f"{label} -> {data}" for label, data in row))
        return
    if buttons:
        markup = json.dumps({"inline_keyboard": [[{"text": label, "callback_data": data} for label, data in row]
                                                 for row in buttons]})
        telegram_call(settings.bot_token, "sendMessage",
                      {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                       "disable_web_page_preview": "true", "reply_markup": markup})
        return
    if png is not None:
        with open(png, "rb") as f:
            result = telegram_call(
                settings.bot_token,
                "sendPhoto",
                {"chat_id": chat_id, "caption": caption},
                {"photo": f},
            )

        save_last_report(chat_id, result["result"]["message_id"])
    else:
        telegram_call(settings.bot_token, "sendMessage",
                      {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                       "disable_web_page_preview": "true"})


# --------------------------------------------------------------------------------------
# Pullback disposition check (/dispositions)
#
# In Centric, the disposition a CRE picks after calling a customer is saved as the customer's TAG
# (customer_tags: customer, tag, assigned_at). A customer keeps one current tag; picking a new one
# replaces it and sets assigned_at to that moment. So a call is checked like this:
#   - customer calls only (call_logs.lead_id empty), Tradex portal, CREs with the Pullback (RM / Retention) role
#   - CONNECTED = the customer answered (call_logs.answered_at is set) with at least 1 second of talk time
#   - disposition made = the customer's tag was set at or after the call STARTED (during or after the call)
#   - otherwise (tag set before the call, or no tag at all) it is a miss
#   - calls that ended in the last SKIP_RECENT_MINUTES are skipped (the CRE may still be choosing)
# A tag set at a later call also counts for this one (the table keeps only the latest tag).
# --------------------------------------------------------------------------------------
T_CALL_LOGS, T_CUSTOMER_TAGS, T_TAG_NAMES, T_USER_PROFILES = 802, 807, 821, 808
F.update({
    "cl_id": 10138, "cl_customer_id": 10140, "cl_agent_id": 10141, "cl_status": 10144,
    "cl_started_at": 10146, "cl_answered_at": 10147, "cl_ended_at": 10148, "cl_duration": 10149,
    "cl_portal_id": 16370, "cl_lead_id": 18283,
    "ct_customer_id": 10207, "ct_tag_id": 10208, "ct_assigned_at": 10209,
    "tn_id": 10417, "tn_name": 10419,
    "up_user_id": 10466, "up_full_name": 10467,
})
SKIP_RECENT_MINUTES = 15


def fetch_missed_dispositions(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Kept-copy front door to _fetch_missed_dispositions (2 minutes for today, 30 minutes for past days)."""
    ttl = 120 if last_day >= datetime.now(IST).date() else 1800
    return cached(("tag violations", first_day, last_day), ttl,
                  lambda: _fetch_missed_dispositions(settings, mb, first_day, last_day))


def _fetch_missed_dispositions(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Pullback CREs' connected customer calls (IST days first..last) where the customer's tag wasn't set
    during or after the call. Columns: agent, client_id, call_time (IST), talk_seconds, tag, tag_set (IST)."""
    start_utc = datetime.combine(first_day, datetime.min.time()) - timedelta(hours=5, minutes=30)
    end_utc = datetime.combine(last_day + timedelta(days=1), datetime.min.time()) - timedelta(hours=5, minutes=30)
    window = [start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), (end_utc - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")]
    empty = pd.DataFrame(columns=["agent", "client_id", "call_time", "talk_seconds", "tag", "tag_set"])
    empty.attrs["stats"] = {"calls": 0, "updated": 0, "missed": 0}

    calls = mb.run_query(T_CALL_LOGS, {
        "fields": [fld("cl_id"), fld("cl_customer_id"), fld("cl_agent_id"), fld("cl_started_at"),
                   fld("cl_ended_at"), fld("cl_duration")],
        "filter": ["and",
                   ["between", fld("cl_started_at"), *window],
                   ["=", fld("cl_portal_id"), settings.portal_id],
                   ["is-null", fld("cl_lead_id")],                    # customer calls, not lead calls
                   ["not-null", fld("cl_answered_at")],               # connected: the customer answered
                   [">", fld("cl_duration"), 0]],                      # ...and there was real talk time (0s = dropped)
        "joins": [{"source-table": T_CUSTOMER_TAGS, "alias": "ct", "strategy": "left-join",
                   "condition": ["=", fld("cl_customer_id"), fld("ct_customer_id", "ct")],
                   "fields": [fld("ct_assigned_at", "ct")]},
                  {"source-table": T_TAG_NAMES, "alias": "tn", "strategy": "left-join",
                   "condition": ["=", fld("ct_tag_id", "ct"), fld("tn_id", "tn")],
                   "fields": [fld("tn_name", "tn")]},
                  {"source-table": T_CTP, "alias": "ctp", "strategy": "left-join",
                   "condition": ["=", fld("cl_customer_id"), fld("ctp_customer_id", "ctp")],
                   "fields": [fld("zynixx_client_id", "ctp")]}],
    }, ["call_id", "customer_id", "agent_id", "started_at", "ended_at", "talk_seconds",
        "tag_set", "tag", "client_id"])
    if calls.empty:
        return empty

    # a customer can have more than one tag row: keep each call's most recently set tag
    calls["tag_set_utc"] = pd.to_datetime(calls["tag_set"], utc=True, errors="coerce")
    calls = (calls.sort_values("tag_set_utc", na_position="first")
                  .drop_duplicates("call_id", keep="last"))
    ended = pd.to_datetime(calls["ended_at"], utc=True, errors="coerce")
    calls = calls[ended < pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=SKIP_RECENT_MINUTES)]

    agents = sorted({a for a in calls["agent_id"].dropna()})
    with ThreadPoolExecutor(max_workers=2) as pool:
        roles_job = pool.submit(mb.run_query_in, T_USER_ROLES, "ur_user_id", agents, {
            "fields": [fld("ur_user_id")],
            "joins": [{"source-table": T_ROLES, "alias": "r", "strategy": "left-join",
                       "condition": ["=", fld("ur_role_id"), fld("role_id", "r")],
                       "fields": [fld("role_name", "r")]}],
        }, ["user_id", "role_name"])
        names_job = pool.submit(mb.run_query_in, T_USER_PROFILES, "up_user_id", agents, {
            "fields": [fld("up_user_id"), fld("up_full_name")]}, ["user_id", "full_name"])
        roles, names = roles_job.result(), names_job.result()
    roles_of = roles.dropna().groupby("user_id")["role_name"].agg(", ".join).to_dict()
    name_of = dict(zip(names["user_id"], names["full_name"]))

    calls = calls[calls["agent_id"].map(lambda a: pool_from_roles(roles_of.get(a))) == "Pullback"]
    # one row per customer: their latest connected call in the period (its CRE gets the violation)
    calls = calls.assign(started_utc=pd.to_datetime(calls["started_at"], utc=True, errors="coerce"))
    n_calls = calls.groupby("customer_id").size()
    per_customer = calls.sort_values("started_utc").drop_duplicates("customer_id", keep="last")
    missed = per_customer[per_customer["tag_set_utc"].isna()]    # no customer_tags row at any date: never tagged
    out = pd.DataFrame({
        "agent": missed["agent_id"].map(lambda a: name_of.get(a) or "Unknown agent"),
        "client_id": missed["client_id"].fillna("(no client id)"),
        "call_time": to_ist(missed["started_at"]),
        "talk_seconds": pd.to_numeric(missed["talk_seconds"], errors="coerce").fillna(0).astype(int),
        "calls": missed["customer_id"].map(n_calls).fillna(1).astype(int),
        "tag": "no tag",
        "tag_set": pd.NaT,
    })
    out.attrs["stats"] = {"calls": len(per_customer), "updated": int(per_customer["tag_set_utc"].notna().sum()),
                          "missed": len(missed)}
    return out


def period_key(first: date, last: date) -> str:
    """Compact period for a button: '2026-12-07_2026-12-13' or '2026-12-14'."""
    return f"{first:%Y-%m-%d}" if first == last else f"{first:%Y-%m-%d}_{last:%Y-%m-%d}"


PERIOD_WORD = re.compile(r"^(today|yesterday|mtd|lastmonth|\d{4}-\d{2}(-\d{2})?|\d{1,2}[-/]\d{1,2}[-/]\d{4})$", re.I)


def split_agent_and_period(args: list):
    """'/dispositions Anushka yesterday' -> ('Anushka', ['yesterday'])."""
    period = [a for a in args if PERIOD_WORD.match(a)]
    name = " ".join(a for a in args if not PERIOD_WORD.match(a)).strip()
    return name, period


def pick_agent(missed: pd.DataFrame, name: str):
    """The rows for the CRE whose name matches `name` (case-insensitive part of the name)."""
    names = sorted(missed["agent"].unique())
    hits = [n for n in names if n.lower() == name.lower()] or [n for n in names if name.lower() in n.lower()]
    return hits


PERIOD_BUTTONS = [[("Today", "today"), ("Yesterday", "yesterday")],
                  [("This week", "thisweek"), ("Last week", "lastweek")],
                  [("This month", "mtd"), ("Last month", "lastmonth")],
                  [("Another date…", "other")]]


def period_from_button(key: str, today: date) -> list:
    """Period words for parse_period from a button key (worked out at click time, so 'this week' stays right)."""
    monday = today - timedelta(days=today.weekday())
    if key == "thisweek":
        return [f"{monday:%Y-%m-%d}", f"{today:%Y-%m-%d}"]
    if key == "lastweek":
        return [f"{monday - timedelta(days=7):%Y-%m-%d}", f"{monday - timedelta(days=1):%Y-%m-%d}"]
    return [part for part in key.split("_") if part]      # today / yesterday / mtd / lastmonth / dates


def disposition_picker(settings: Settings, chat_id):
    reply(settings, chat_id, "<b>Pullback disposition check</b>\nChoose the period:",
          buttons=[[(label, f"dispo|{key}") for label, key in row] for row in PERIOD_BUTTONS])


def cre_buttons(missed: pd.DataFrame, period_key: str) -> list:
    """One button per CRE with missed dispositions: tap to see their client ids."""
    rows = []
    for agent, n in missed.groupby("agent").size().sort_values(ascending=False).head(24).items():
        data = f"dispo|{period_key}|{agent}"
        if len(data.encode()) <= 64:                         # Telegram's limit for button data
            rows.append((f"{agent} ({n})", data))
    return [rows[i:i + 2] for i in range(0, len(rows), 2)]


def run_dispositions(settings: Settings, chat_id, args: list, period_key: str = ""):
    """Run the check and send it; for the per-CRE counts, add a button per CRE."""
    now = datetime.now(IST).replace(tzinfo=None)
    try:
        missed, name, label, upto = dispositions_report(settings, args, now)
    except ValueError as exc:
        reply(settings, chat_id, html.escape(str(exc)))
        return
    messages = format_dispositions(missed, name, label, upto)
    if period_key not in ("today", "yesterday"):
        period_key = missed.attrs.get("period_key", "today")   # exact dates, so the CRE buttons show the same period
    buttons = cre_buttons(missed, period_key) if not name and not missed.empty else None
    for i, message in enumerate(messages):
        last = i == len(messages) - 1
        reply(settings, chat_id, message + ("\n<i>Tap a CRE for their client ids.</i>" if last and buttons else ""),
              buttons=buttons if last else None)


def handle_button(settings: Settings, chat_id: str, message_id: int, data: str):
    """A button was pressed under one of the bot's messages."""
    parts = data.split("|")
    if parts[0] != "dispo" or len(parts) < 2:
        return
    key = parts[1]
    agent = parts[2] if len(parts) > 2 else ""
    today = datetime.now(IST).date()
    if key == "other":
        reply(settings, chat_id, "Send the date or dates after the command, e.g.\n"
                                 "<code>/dispositions 2026-12-10</code>\n"
                                 "<code>/dispositions 2026-12-01 2026-12-10</code>\n"
                                 "<code>/dispositions Anushka 2026-12-10</code>")
        return
    if not agent:   # the period picker: show the choice in place of the buttons
        label = next((lbl for row in PERIOD_BUTTONS for lbl, k in row if k == key), key)
        try:
            telegram_call(settings.bot_token, "editMessageText",
                          {"chat_id": chat_id, "message_id": message_id, "parse_mode": "HTML",
                           "text": f"<b>Pullback disposition check</b>\nPeriod: {html.escape(label)} ✓"})
        except RuntimeError:
            pass
    run_dispositions(settings, chat_id, ([agent] if agent else []) + period_from_button(key, today), key)


def dispositions_report(settings: Settings, args: list, now: datetime):
    """Returns (missed rows, agent name or "", label, upto); a ValueError carries a message for the user."""
    today = now.date()
    if settings.data_source != "metabase":
        raise ValueError("The disposition check needs DATA_SOURCE=metabase.")
    name, period_args = split_agent_and_period(args)
    if name and not period_args:
        found = period_in_text(name, today)            # "Anushka last week", "one month", "yesterday"...
        if found:
            period_args = found[0].split()
            rest = found[1].split()
            name = " ".join(w for w in name.split() if w.lower() in rest)   # keep the name's own capitals
    first, last, label = parse_period(period_args, today)
    if (last - first).days > 30:
        raise ValueError("Please ask for 31 days or less at a time for the disposition check.")
    log.info("Disposition check: %s to %s%s", first, last, f" for {name!r}" if name else "")
    missed = fetch_missed_dispositions(settings, get_metabase(settings), first, last)
    upto = (f" · up to {now:%I:%M %p} IST" if last >= today else "") + stale_note()
    missed.attrs["period_key"] = period_key(first, last)
    return missed, name, label, upto


def format_dispositions(missed: pd.DataFrame, name: str, label: str, upto: str) -> list:
    """Telegram HTML: counts per Pullback CRE, or one CRE's client ids."""
    st = missed.attrs.get("stats", {})
    head = (f"<b>Pullback: customer tag violations</b>\n"
            f"{html.escape(label)}{html.escape(upto)}\n"
            f"Customers with a connected call: {st.get('calls', 0):,} · tagged: {st.get('updated', 0):,}"
            f" · never tagged: {st.get('missed', 0):,}\n"
            "<i>Violation = the customer had a connected call in this period but has never been tagged "
            "(no disposition yet, any date).</i>\n")
    if name:
        hits = pick_agent(missed, name)
        if not hits:
            return [head + f"\nNo missed dispositions for a CRE named \"{html.escape(name)}\" in this period.\n"
                           "<i>For a period, use /dispositions and the buttons, or e.g. /dispositions yesterday.</i>"]
        if len(hits) > 1:
            return [head + "\nMore than one CRE matches: " + html.escape(", ".join(hits)) + ". Use the full name."]
        rows = missed[missed["agent"] == hits[0]].sort_values("call_time")
        lines = [f"{hits[0]}: {len(rows)} violations", ""] + [
            f"{r.client_id:<10} last call {r.call_time:%d %b %I:%M%p} {r.talk_seconds:>4}s"
            + (f"  ({r.calls} calls)" if r.calls > 1 else "") for _, r in rows.iterrows()]
    else:
        counts = missed.groupby("agent").size().sort_values(ascending=False)
        lines = [f"Violations: {int(counts.sum())}", ""] + [f"{a[:22]:<22} {n:>4}" for a, n in counts.items()]
        if counts.empty:
            lines = ["Violations: 0"]
    out, chunk = [], []
    for line in lines:
        if sum(len(x) + 1 for x in chunk) + len(line) > 3300:
            out.append(chunk)
            chunk = []
        chunk.append(line)
    out.append(chunk)
    return [(head if i == 0 else "") + f"<pre>{html.escape(chr(10).join(part))}</pre>" for i, part in enumerate(out)]


def disposition_facts(missed: pd.DataFrame, name: str, label: str, upto: str) -> str:
    """The check as plain text for the AI."""
    st = missed.attrs.get("stats", {})
    lines = [f"Report: Pullback customer tag violations, {label}{upto}. A violation is a customer who had at least "
             "one connected call (the customer answered) from a Pullback CRE in the period and who has never had a "
             "customer tag at all (no disposition yet, at any date). Each customer counts once, under the CRE of "
             "their latest connected call.",
             f"Customers with a connected call: {st.get('calls', 0)}; tagged: {st.get('updated', 0)}; "
             f"no tag (violations): {st.get('missed', 0)}."]
    hits = pick_agent(missed, name) if name else []
    if name and len(hits) == 1:
        rows = missed[missed["agent"] == hits[0]].sort_values("call_time")
        lines.append(f"{hits[0]}: {len(rows)} violations. Client ids: "
                     + ", ".join(f"{r.client_id} (last connected call {r.call_time:%d %b %I:%M %p}, {r.talk_seconds}s)"
                                 for _, r in rows.iterrows()))
    elif name and not hits:
        lines.append(f"No such calls for a CRE named {name}.")
    else:
        if name:
            lines.append(f"Several CREs match '{name}': {', '.join(hits)}.")
        counts = missed.groupby("agent").size().sort_values(ascending=False)
        lines.append(f"Total: {int(counts.sum())}")
        for agent, n in counts.items():
            ids = ", ".join(missed.loc[missed["agent"] == agent, "client_id"].astype(str).head(20))
            lines.append(f"  {agent}: {n} (client ids: {ids})")
    return "\n".join(lines)


def sources_report(settings: Settings, args: list, detail: bool, now: datetime):
    """Build the /sources table. Returns (table, title, label, upto); a ValueError carries a message for the user."""
    today = now.date()
    if settings.data_source != "metabase":
        raise ValueError("Source reports need DATA_SOURCE=metabase.")
    first, last, label = parse_period(args, today)
    if (last - first).days > 92:
        raise ValueError("Please ask for 3 months or less at a time.")
    log.info("Source report: %s to %s%s", first, last, " (detail)" if detail else "")
    df = fetch_range_metabase(settings, get_metabase(settings), first, last)
    cutoff = now if last >= today else datetime.combine(last + timedelta(days=1), datetime.min.time())
    by = ["lead_source_1", "lead_source_2"] if detail else ["lead_source_1"]
    note = stale_note()
    table = source_table(df, first, last, cutoff, settings.exclude_tag, by)
    upto = (f" · up to {now:%I:%M %p} IST" if last >= today else "") + note
    title = "Leads by source" + (" (detail)" if detail else "")
    return table, title, label, upto


def hourly_report(settings: Settings, args: list, now: datetime):
    """Build the /hourly picture. Returns (report, png, caption); a ValueError carries a message for the user."""
    today = now.date()
    word = args[0].lower() if args else "today"
    if word == "today":
        day = today
    elif word == "yesterday":
        day = today - timedelta(days=1)
    else:
        day = parse_day(args[0])
    if day >= today:
        day, cutoff = report_window(datetime.now(IST))
    else:
        cutoff = datetime.combine(day + timedelta(days=1), datetime.min.time())
    if settings.data_source == "metabase":
        hourly, converted_today = hourly_from_metabase(settings, day, cutoff)
    else:
        hourly, converted_today = hourly_from_database(settings, day, cutoff)
    note = stale_note()
    report = build_report(hourly, converted_today, day, cutoff)
    png = render_png(report, settings.output_dir / f"hourly_{day:%Y-%m-%d}_{cutoff:%H%M}_ondemand.png")
    up_to = (cutoff - timedelta(minutes=1)) if cutoff.hour == 0 else cutoff
    return report, png, f"Hourly lead update | {day:%d %b %Y} | up to {up_to:%I:%M %p} IST{note}"


def handle_command(settings: Settings, chat_id, text: str):
    if not text.strip().startswith("/"):        # plain words (e.g. --ask "leads yesterday?")
        handle_question(settings, chat_id, text.strip())
        return
    parts = text.strip().split()
    command = parts[0].split("@")[0].lower()
    args = parts[1:]
    now = datetime.now(IST).replace(tzinfo=None)

    if command == "/deleteprevious":
        delete_previous_report(settings, chat_id)
        return

    if command in ("/start", "/help"):
        reply(settings, chat_id, HELP_TEXT.format(tag=html.escape(settings.exclude_tag or "none")))
        return

    if command == "/ask":
        if not args:
            reply(settings, chat_id, "Ask after the command, e.g. <i>/ask how many leads came yesterday?</i>")
            return
        handle_question(settings, chat_id, " ".join(args))
        return

    if command in ("/sources", "/source", "/sourcedetail", "/sources2"):
        detail = command in ("/sourcedetail", "/sources2") or "detail" in [a.lower() for a in args]
        args = [a for a in args if a.lower() != "detail"]
        try:
            table, title, label, upto = sources_report(settings, args, detail, now)
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        for message in format_source_table(table, title, label, upto, settings.exclude_tag):
            reply(settings, chat_id, message)
        return

    if command in ("/dispositions", "/disposition", "/dispo", "/calls"):
        if not args and chat_id is not None:
            disposition_picker(settings, chat_id)          # choose the period with buttons
        else:
            run_dispositions(settings, chat_id, args)
        return

    if command == "/hourly":
        try:
            report, png, caption = hourly_report(settings, args, now)
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        reply(settings, chat_id, png=png, caption=caption)
        return

    reply(settings, chat_id, "I don't know that command. Send /help to see what I can do.")


# --------------------------------------------------------------------------------------
# Plain-language questions, answered by a local AI model through Ollama
#
# Steps for every plain message:
#   1. route_question(): the model reads the message (+ the last few turns) and picks what is needed:
#      a report (sources / sourcedetail / hourly), a Metabase status check, or just a chat reply (JSON only)
#   2. for a report the bot runs the real report (same code as /sources and /hourly):
#      numbers never come from the AI
#   3. talk(): the model replies like a colleague, using only the facts it was given
# Everything runs on this PC; nothing is sent to an outside AI company.
# --------------------------------------------------------------------------------------
NL_ACTIONS = ["sources", "sourcedetail", "hourly", "dispositions", "status", "chat"]
ROUTER_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": NL_ACTIONS},
                   "period": {"type": "string"},
                   "agent": {"type": "string"}},
    "required": ["action", "period"],
}

GLOSSARY = """Report words at Nexora (Tradex portal, Centric CRM):
- Lead: a person who came in through a lead source. Leads = leads that came in during the period.
- Lead Source 1 / 2: where the lead came from (e.g. META6, Meta-IMR, Referral (HOT), MAIN WEBSITE (HOT)); source 2 is the sub-source.
- First trade / conversion: a lead counts as converted when the client makes their first trade (closure reason "converted").
- Conv = "actual conversion": leads whose lead date and conversion (first trade) date are the same date.
- Conv% = Conv divided by Leads.
- AllFT = "aggregated conversion": all first trades in the period, whatever date the lead came in.
- OldP = first trades from leads tagged Old Portal_1YT; kept out of Conv and AllFT.
- FTD = first-time deposit: a client's first deposit (its date and amount). This bot does NOT count FTDs yet; its reports count first trades.
- Hourly table: Total First Trade per hour; Sales / Pull back / Unknown Referral = first trades from Referral (HOT) leads split by the owner's team (Sales = SM, Pull back = RM/Retention); Total leads per hour; Total converted lead (today) = leads that came in today and also converted today.
- Times are IST. Data comes from Metabase.
- Disposition check (/dispositions): Pullback tag violations = customers who had at least one connected call
  (the customer answered) from a Pullback CRE in the period and whose customer tag is blank. Each customer counts
  once, under the CRE of their latest connected call. Counts per CRE, or one CRE's client ids.
- Commands: /sources [period], /sourcedetail [period], /hourly [date], /dispositions [period], /ask [question], /deleteprevious, /help."""

PERSONA = """You are the lead-report assistant in Nexora's Telegram, chatting with someone from the team.
Talk like a friendly, sharp colleague on chat, not like a system message:
- warm and natural, short sentences, contractions, no "As an AI", no stiff phrases like "I can answer questions about".
- reply to greetings and small talk like a person would (a line or two), then offer to help with leads if it fits.
- match their language: English, or Manglish (Malayalam in English letters) if they write Manglish.
- 1 to 4 sentences unless they ask for more. Plain text, no markdown, no tables.
- never make up numbers, dates, times, schedules, definitions or facts. Use only the glossary, the bot
  facts and the report facts given to you.
- never promise things you can't do (like "I'll check with the team"). You can only pull reports and explain them.
- when you give numbers, name the period exactly as the report line writes it (e.g. "Sun, 13 Dec 2026"); never
  work out or change a date yourself.
- the report columns are named in words: "aggregate / aggregated / all first trades / total conversions" is the
  "Aggregated conversions (all first trades)" column; "actual conversion / conversion rate" is the
  "Actual conversions (same date)" and "Actual conversion %" columns. Read the number from that exact column.
  If it's unclear which one they mean, give both and say which is which. Copy percentages as shown.
- answer with the numbers directly; don't tell them to run a command to get what they just asked for.
  If you don't know something, say so plainly and suggest what they can ask instead."""

CHAT_HISTORY = {}          # chat id -> last few (role, text) turns, so follow-ups like "and yesterday?" work
HISTORY_TURNS = 6


def _ollama_body(messages: list, schema: dict, temperature: float, num_ctx: int, num_predict: int, stream: bool):
    body = {"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "messages": messages, "stream": stream,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "2h"),   # keep the model in memory between questions
            "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict}}
    if schema:
        body["format"] = schema          # Ollama structured output: the reply must match this JSON schema
    return body


def _ollama_post(body: dict, timeout: int, stream: bool = False):
    url = os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    try:
        resp = requests.post(f"{url}/api/chat", json=body, timeout=timeout, stream=stream)
    except requests.RequestException as exc:
        raise RuntimeError(f"The local AI (Ollama) isn't reachable at {url} ({exc.__class__.__name__}). "
                           "Start it with: sudo systemctl start ollama") from None
    if resp.status_code == 404:
        raise RuntimeError(f"Ollama doesn't have the model '{body['model']}'. Download it with: ollama pull {body['model']}")
    resp.raise_for_status()
    return resp


def ollama_chat(messages: list, schema: dict = None, timeout: int = 180, temperature: float = 0.0,
                num_ctx: int = 4096, num_predict: int = 350) -> str:
    """One chat call to the local Ollama server; returns the model's reply text."""
    body = _ollama_body(messages, schema, temperature, num_ctx, num_predict, stream=False)
    return _ollama_post(body, timeout).json()["message"]["content"].strip()


def ollama_stream(messages: list, on_text, temperature: float = 0.4, num_ctx: int = 4096,
                  num_predict: int = 350, timeout: int = 180) -> str:
    """Like ollama_chat, but calls on_text(text so far) as the words arrive. Returns the full text."""
    body = _ollama_body(messages, None, temperature, num_ctx, num_predict, stream=True)
    text = ""
    with _ollama_post(body, timeout, stream=True) as resp:
        for line in resp.iter_lines():
            if not line:
                continue
            part = json.loads(line)
            text += part.get("message", {}).get("content", "")
            on_text(text)
            if part.get("done"):
                break
    return text.strip()


def warm_up_ollama():
    """Load the model into memory in the background, so the first question isn't slow."""
    def load():
        try:
            _ollama_post({"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "messages": [],
                          "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "2h")}, timeout=300)
            log.info("Ollama model loaded and kept in memory")
        except Exception as exc:
            log.warning("Could not pre-load the Ollama model: %s", exc)
    threading.Thread(target=load, daemon=True).start()


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def dates_in_words(question: str, today: date):
    """Period words worked out in code for common date phrases (the AI is unreliable at date maths).
    Returns a period string for parse_period, or None when the question has no such phrase."""
    found = period_in_text(question, today)
    return found[0] if found else None


def period_in_text(question: str, today: date):
    """(period string, the question without those words), or None."""
    q = " " + re.sub(r"[^a-z0-9 ]", " ", question.lower()) + " "
    yday = today - timedelta(days=1)
    monday = today - timedelta(days=today.weekday())
    first_this_month = today.replace(day=1)
    last_month_end = first_this_month - timedelta(days=1)
    phrases = [
        (r" (day before yesterday|minnale) ", lambda: f"{today - timedelta(days=2):%Y-%m-%d}"),
        (r" (yesterday|yday|innale|innalathe) ", lambda: "yesterday"),
        (r" (today|todays|innu|innathe|ithuvare|now) ", lambda: "today"),
        (r" last week ", lambda: f"{monday - timedelta(days=7):%Y-%m-%d} {monday - timedelta(days=1):%Y-%m-%d}"),
        (r" (this week|ee week) ", lambda: f"{monday:%Y-%m-%d} {today:%Y-%m-%d}"),
        (r" last (7|seven) days ", lambda: f"{today - timedelta(days=7):%Y-%m-%d} {yday:%Y-%m-%d}"),
        (r" (last month|kazhinja maasam) ", lambda: "lastmonth"),
        (r" (one month|1 month|last 30 days|past month) ", lambda: f"{today - timedelta(days=30):%Y-%m-%d} {yday:%Y-%m-%d}"),
        (r" (this month|ee maasam|mtd|month to date) ", lambda: "mtd"),
    ]
    for pattern, period in phrases:
        m = re.search(pattern, q)
        if m:
            return period(), (q[:m.start()] + " " + q[m.end():]).strip()
    for i, name in enumerate(WEEKDAYS):
        m = re.search(rf" (last |previous |kazhinja |this |on )?{name}s? ", q)
        if m:
            back = (today.weekday() - i) % 7
            if back == 0 and (m.group(1) or "").strip() != "this":
                back = 7                    # "last sunday" asked on a Sunday = a week ago
            return f"{today - timedelta(days=back):%Y-%m-%d}", (q[:m.start()] + " " + q[m.end():]).strip()
    return None


def route_question(question: str, today: date, history: list):
    """Ask the model what the message needs. Returns (action, period words)."""
    yday = today - timedelta(days=1)
    week_start = today - timedelta(days=7)
    earlier = "\n".join(f"{role}: {text[:200]}" for role, text in history) or "(none)"
    system = f"""You decide what a message to a lead-report bot needs. Reply with JSON only.
Today is {today:%Y-%m-%d} ({today:%A}). Messages may be in English, Manglish (Malayalam in English letters) or Malayalam.

action, one of:
- "sources": numbers of leads, conversions, first trades or conversion rate, by lead source, for one source, or totals
- "sourcedetail": the same split by sub-source / lead source 2
- "hourly": hour-by-hour numbers, the hourly table or picture
- "dispositions": Pullback CREs' connected customer calls where the disposition/tag wasn't changed, counts per
  CRE or the client ids for one CRE. Put the CRE's name in "agent" if one is named, else "".
- "status": whether the data / Metabase / the bot is working or ready
- "chat": anything else: greetings, thanks, what a word means, how to use the bot, other topics

period, exactly one of these forms:
today | yesterday | mtd | lastmonth | YYYY-MM-DD | YYYY-MM | YYYY-MM-DD YYYY-MM-DD
Recent days for reference: {", ".join(f"{today - timedelta(days=i):%a %d %b = %Y-%m-%d}" for i in range(8))}.
Work out real dates: "last 7 days" = "{week_start:%Y-%m-%d} {yday:%Y-%m-%d}", "on the 10th" = "{today:%Y-%m}-10".
No date in the message = the period of the earlier conversation if it continues it, else "today". For "hourly" one day only.

Earlier in this conversation:
{earlier}"""
    examples = [
        ("how many leads came yesterday", {"action": "sources", "period": "yesterday"}),
        ("META6 conversion this month", {"action": "sources", "period": "mtd"}),
        ("innathe hourly report kaanikku", {"action": "hourly", "period": "today"}),
        ("sub source wise leads last 7 days", {"action": "sourcedetail", "period": f"{week_start:%Y-%m-%d} {yday:%Y-%m-%d}"}),
        ("is metabase working now?", {"action": "status", "period": "today"}),
        ("which CREs missed dispositions yesterday", {"action": "dispositions", "period": "yesterday", "agent": ""}),
        ("client ids where Anushka didn't do the disposition today", {"action": "dispositions", "period": "today", "agent": "Anushka"}),
        ("what does AllFT mean", {"action": "chat", "period": "today"}),
        ("hi", {"action": "chat", "period": "today"}),
    ]
    messages = [{"role": "system", "content": system}]
    for q, a in examples:
        messages += [{"role": "user", "content": q}, {"role": "assistant", "content": json.dumps(a)}]
    messages.append({"role": "user", "content": question})

    raw = ollama_chat(messages, ROUTER_SCHEMA, timeout=120, num_ctx=2048, num_predict=60)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return "chat", "today"
    action = data.get("action") if data.get("action") in NL_ACTIONS else "chat"
    period = str(data.get("period") or "today").strip()
    agent = str(data.get("agent") or "").strip()
    if action == "dispositions" and agent:
        period = f"{agent} {period}"                 # dispositions_report splits the name from the period
    fixed = dates_in_words(question, today)      # code beats the AI for "last sunday", "yesterday", ...
    if fixed and not period.endswith(fixed):
        log.info("Period for %r: AI said %r, using %r", question, period, fixed)
        period = f"{agent} {fixed}".strip() if action == "dispositions" and agent else fixed
    return action, period


def bot_facts(settings: Settings, now: datetime) -> str:
    """Facts about the bot itself (schedule, next post), so the model never has to guess them."""
    first, last, delay = settings.first_post_hour, settings.last_post_hour, settings.post_delay_minutes
    nxt = now.replace(minute=delay, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(hours=1)
    if nxt.hour < first:
        nxt = nxt.replace(hour=first)
    elif nxt.hour > last or nxt.date() > now.date():
        nxt = (now + timedelta(days=1)).replace(hour=first, minute=delay, second=0, microsecond=0)
    when = f"{nxt:%I:%M %p} IST" + (" tomorrow" if nxt.date() > now.date() else " today")
    return (f"Bot facts: the hourly table is posted automatically in the team Telegram group every hour at "
            f":{delay:02d}, from {first:02d}:{delay:02d} to {last:02d}:{delay:02d} IST; each post covers today "
            f"up to the start of that hour. It is now {now:%I:%M %p} IST, so the next automatic post is at {when}. "
            "Anyone can get the table any time with /hourly or by asking for it here. "
            "The bot only works while it is running on Tanvik's PC.")


def talk(question: str, history: list, facts: str = "", about_bot: str = "", on_text=None) -> str:
    """The model's reply as a colleague, from the glossary, the facts and the recent conversation."""
    system = f"{PERSONA}\n\n{GLOSSARY}"
    if about_bot:
        system += "\n\n" + about_bot
    if facts:
        system += ("\n\nFacts for this reply (copy numbers exactly; do not add, subtract or estimate; "
                   "you may point out the biggest or smallest value shown):\n" + facts)
    messages = [{"role": "system", "content": system}]
    for role, text in history:
        messages.append({"role": "user" if role == "user" else "assistant", "content": text})
    messages.append({"role": "user", "content": question})
    if on_text:
        return ollama_stream(messages, on_text)
    return ollama_chat(messages, temperature=0.4)


def sources_facts(table: pd.DataFrame, label: str, upto: str) -> str:
    """The source table as plain text for the model."""
    flat = table.reset_index()
    flat["Conv%"] = [f"{c / l * 100:.1f}%" if l else "-" for c, l in zip(flat["Conv"], flat["Leads"])]
    flat = flat.rename(columns={
        "lead_source_1": "Lead source", "lead_source_2": "Sub-source",
        "Conv": "Actual conversions (same date)", "Conv%": "Actual conversion %",
        "AllFT": "Aggregated conversions (all first trades)", "OldP": "Old Portal first trades"})
    flat = flat[[c for c in ["Lead source", "Sub-source", "Leads", "Actual conversions (same date)",
                             "Actual conversion %", "Aggregated conversions (all first trades)",
                             "Old Portal first trades"] if c in flat.columns]]
    tl, tc, ta, to = table.attrs.get("total", (0, 0, 0, 0))
    pct = f"{tc / tl * 100:.1f}%" if tl else "-"
    text = flat.to_string(index=False) if len(flat) else "(no leads or first trades in this period)"
    if len(text) > 6000:
        text = text[:6000] + "\n... (more rows not shown)"
    return (f"Report: leads by source, {label}{upto}\n{text}\n"
            f"TOTAL: Leads {tl}, Actual conversions (same date) {tc}, Actual conversion % {pct}, "
            f"Aggregated conversions (all first trades) {ta}, Old Portal first trades {to}")


def hourly_facts(report: "Report") -> str:
    """The hourly table as plain text for the model."""
    lines = [f"Report: hourly leads for {report.day:%d %b %Y}, up to {report.cutoff:%I:%M %p} IST",
             "Time | First trades | Sales referrals | Pull back referrals | Unknown referrals | Leads"]
    for label, values in report.rows:
        lines.append(f"{label} | " + (" | ".join(str(v) for v in values) if values else "not yet"))
    lines.append("TOTAL | " + " | ".join(str(v) for v in report.totals))
    lines.append(f"Total converted lead (today): {report.converted_today}")
    return "\n".join(lines)


def metabase_status(settings: Settings) -> str:
    """A one-line fact about whether Metabase answers right now."""
    if settings.data_source != "metabase":
        return "The bot reads the database directly (DATA_SOURCE=database), not Metabase."
    try:
        global _MB
        fresh = Metabase(settings)           # a real login, to check Metabase right now
        with _MB_LOCK:
            _MB = fresh
        return "Metabase status: working. I just logged in fine, so reports can be pulled now."
    except RuntimeError as exc:
        if "HTTP 405" in str(exc):
            return ("Metabase status: NOT working. The Metabase instance is suspended because of a pending "
                    "payment, so no reports can be pulled until the account is paid.")
        return f"Metabase status: NOT working. Login failed: {exc}"


def show_typing(settings: Settings, chat_id):
    if chat_id is None:
        return
    try:
        telegram_call(settings.bot_token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except RuntimeError:
        pass


def remember(chat_id, question: str, answer: str):
    turns = CHAT_HISTORY.setdefault(str(chat_id), [])
    turns += [("user", question), ("assistant", answer)]
    del turns[:-HISTORY_TURNS]


def handle_question(settings: Settings, chat_id, question: str):
    """Answer a plain-language message like a colleague: route it, get real facts if needed, reply."""
    now = datetime.now(IST).replace(tzinfo=None)
    today = now.date()
    history = CHAT_HISTORY.get(str(chat_id), [])
    show_typing(settings, chat_id)

    t0 = time.perf_counter()
    action, period = route_question(question, today, history)
    t_route = time.perf_counter() - t0
    log.info("Question from %s: %r -> %s %s (routing %.1fs)", chat_id, question, action, period, t_route)

    facts, command, png = "", "", None
    if action == "status":
        facts = metabase_status(settings)
    elif action in ("sources", "sourcedetail", "hourly", "dispositions"):
        try:
            if action == "dispositions":
                missed, name, label, upto = dispositions_report(settings, period.split(), now)
                facts, command = disposition_facts(missed, name, label, upto), f"/dispositions {period}"
            elif action == "hourly":
                report, png, _ = hourly_report(settings, period.split()[:1], now)
                facts, command = hourly_facts(report), f"/hourly {report.day:%Y-%m-%d}"
            else:
                table, _, label, upto = sources_report(settings, period.split(), action == "sourcedetail", now)
                facts, command = sources_facts(table, label, upto), f"/{action} {period}"
        except ValueError as exc:
            facts = f"Could not make the report: {exc} (the period was read as '{period}'). Ask them to give the date like 2026-12-10."
        except RuntimeError as exc:
            if "HTTP 405" in str(exc):
                facts = ("Could not get the numbers: Metabase is suspended because of a pending payment, "
                         "so no reports work until it is paid.")
            else:
                facts = f"Could not get the numbers: {exc}"
            png = None
    t1 = time.perf_counter()

    show_typing(settings, chat_id)
    live = LiveMessage(settings, chat_id) if png is None else None
    answer = talk(question, history, facts, bot_facts(settings, now), on_text=live.update if live else None)
    t2 = time.perf_counter()
    log.info("Answered %r: routing %.1fs, data %.1fs, writing %.1fs", question, t_route, t1 - t0 - t_route, t2 - t1)
    remember(chat_id, question, answer)

    final = html.escape(answer)
    if png is None and command and not facts.startswith("Could not"):
        final += f"\n\n<i>Full table: {html.escape(command)}</i>"
    if png is not None:
        reply(settings, chat_id, png=png, caption=answer[:1000])
    elif live:
        live.finish(final)
    else:
        reply(settings, chat_id, final)


class LiveMessage:
    """A Telegram message that is edited as the AI writes, so the reply appears word by word."""
    EVERY = 1.2   # seconds between edits (Telegram allows about one edit per second per chat)

    def __init__(self, settings: Settings, chat_id):
        self.s, self.chat_id, self.id, self.last, self.shown = settings, chat_id, None, 0.0, ""

    def _send(self, text: str, html_mode: bool = False):
        data = {"chat_id": self.chat_id, "text": text or "…"}
        if html_mode:
            data["parse_mode"] = "HTML"
        method = "sendMessage" if self.id is None else "editMessageText"
        if self.id is not None:
            data["message_id"] = self.id
        try:   # one quick try: a missed in-between edit doesn't matter
            body = requests.post(f"https://api.telegram.org/bot{self.s.bot_token}/{method}",
                                 data=data, timeout=20).json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("Live message %s failed: %s", method, exc)
            return
        if body.get("ok") and self.id is None:
            self.id = body["result"]["message_id"]
        elif not body.get("ok") and "not modified" not in str(body.get("description")):
            log.warning("Live message %s failed: %s", method, body.get("description"))

    def update(self, text: str):
        if self.chat_id is None or time.monotonic() - self.last < self.EVERY or text.strip() == self.shown:
            return
        self.last, self.shown = time.monotonic(), text.strip()
        self._send(self.shown + " ▍")

    def finish(self, final_html: str):
        if self.chat_id is None:
            print(final_html)
            return
        if self.id is None:
            reply(self.s, self.chat_id, final_html)
        else:
            self._send(final_html, html_mode=True)


class CommandListener:
    """Reads new Telegram messages (long polling) and answers commands from allowed chats."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.offset = None
        extra = [c.strip() for c in os.getenv("ALLOWED_CHAT_IDS", "").split(",") if c.strip()]
        self.allowed = {str(settings.chat_id), *extra}
        # people allowed by @username, in their private chat with the bot (usernames are case-insensitive)
        self.allowed_users = {u.strip().lstrip("@").lower()
                              for u in os.getenv("ALLOWED_USERNAMES", "").split(",") if u.strip()}
        try:
            telegram_call(settings.bot_token, "setMyCommands", {"commands": json.dumps(BOT_COMMANDS)})
            # skip commands that were sent while the bot was off
            old = telegram_call(settings.bot_token, "getUpdates", {"offset": -1, "timeout": 0})["result"]
            if old:
                self.offset = old[-1]["update_id"] + 1
        except RuntimeError as exc:
            log.warning("Telegram setup: %s", exc)
        # Messages are answered in worker threads, so a slow AI answer for one person doesn't hold up
        # everyone else; each chat has its own lock so one person's messages are answered in order.
        self.workers = ThreadPoolExecutor(max_workers=int(os.getenv("BOT_WORKERS", "4")))
        self.chat_locks = {}
        warm_up_ollama()
        threading.Thread(target=self.keep_today_fresh, daemon=True).start()
        log.info("Answering commands from chats: %s; private chats of: %s", ", ".join(sorted(self.allowed)),
                 ", ".join("@" + u for u in sorted(self.allowed_users)) or "nobody else")

    def poll(self, seconds: float):
        """Wait up to `seconds` for messages and answer any commands."""
        wait = int(max(1, min(50, seconds)))
        data = {"timeout": wait, "allowed_updates": json.dumps(["message", "callback_query"])}
        if self.offset is not None:
            data["offset"] = self.offset
        try:
            body = requests.post(f"https://api.telegram.org/bot{self.s.bot_token}/getUpdates",
                                 data=data, timeout=wait + 15).json()
        except (requests.RequestException, ValueError) as exc:
            log.warning("Could not read Telegram messages: %s", exc)
            time.sleep(min(10, wait))
            return
        if not body.get("ok"):
            log.warning("Telegram getUpdates: %s", body.get("description"))
            time.sleep(min(10, wait))
            return
        for update in body["result"]:
            self.offset = update["update_id"] + 1
            if update.get("callback_query"):
                self.button(update["callback_query"])
                continue
            msg = update.get("message") or {}
            text = msg.get("text") or ""
            chat_id = str(msg.get("chat", {}).get("id"))
            is_command = text.startswith("/")
            # plain words are answered only in private chats; in groups use /ask <question>
            if not text.strip() or (not is_command and msg.get("chat", {}).get("type") != "private"):
                continue
            username = ((msg.get("from") or {}).get("username") or "").lower()
            private = msg.get("chat", {}).get("type") == "private"
            if chat_id not in self.allowed and not (private and username in self.allowed_users):
                log.info("Ignored %r from chat %s, @%s (not in TELEGRAM_CHAT_ID / ALLOWED_CHAT_IDS / "
                         "ALLOWED_USERNAMES)", text, chat_id, username or "-")
                continue
            lock = self.chat_locks.setdefault(chat_id, threading.Lock())
            self.workers.submit(self.answer, chat_id, text, lock)

    def keep_today_fresh(self):
        """Every 4 minutes, fetch today's leads and tag violations in the background, so questions are
        answered from a fresh copy straight away, and a short Metabase outage only means slightly older data."""
        every = int(os.getenv("REFRESH_SECONDS", "240"))
        while True:
            if self.s.data_source == "metabase":
                today = datetime.now(IST).date()
                for name, job in (("leads", lambda: cached(("leads", today, today), 0, lambda:
                                      _fetch_range_metabase(self.s, get_metabase(self.s), today, today), force=True)),
                                  ("tag violations", lambda: cached(("tag violations", today, today), 0, lambda:
                                      _fetch_missed_dispositions(self.s, get_metabase(self.s), today, today), force=True))):
                    try:
                        started = time.perf_counter()
                        job()
                        log.info("Background refresh of today's %s took %.1fs", name, time.perf_counter() - started)
                    except Exception as exc:
                        log.warning("Background refresh of today's %s failed: %s", name, exc)
            time.sleep(every)

    def button(self, cq: dict):
        """A button press: check the chat is allowed, stop the button's spinner, run it in a worker."""
        msg = cq.get("message") or {}
        chat = msg.get("chat") or {}
        chat_id = str(chat.get("id"))
        username = ((cq.get("from") or {}).get("username") or "").lower()
        allowed = chat_id in self.allowed or (chat.get("type") == "private" and username in self.allowed_users)
        try:
            requests.post(f"https://api.telegram.org/bot{self.s.bot_token}/answerCallbackQuery",
                          data={"callback_query_id": cq.get("id"),
                                "text": "Working on it…" if allowed else "Not allowed"}, timeout=10)
        except requests.RequestException:
            pass
        if not allowed:
            log.info("Ignored a button press from chat %s, @%s", chat_id, username or "-")
            return
        lock = self.chat_locks.setdefault(chat_id, threading.Lock())
        self.workers.submit(self.press, chat_id, msg.get("message_id"), cq.get("data") or "", lock)

    def press(self, chat_id: str, message_id: int, data: str, lock: threading.Lock):
        with lock:
            started = time.perf_counter()
            try:
                handle_button(self.s, chat_id, message_id, data)
            except Exception as exc:
                log.exception("Button %r failed", data)
                try:
                    reply(self.s, chat_id, html.escape(f"Sorry, that didn't work: {exc}")[:3000])
                except Exception:
                    log.exception("Could not send the failure message")
                if str(self.s.error_chat_id) != str(chat_id):
                    send_error(self.s, f"Bot error: a button in chat {chat_id} failed.\nButton: {data}\nError: {exc}")
            log.info("Handled button %r for %s in %.1fs", data, chat_id, time.perf_counter() - started)

    def answer(self, chat_id: str, text: str, lock: threading.Lock):
        """Runs in a worker thread: answer one message."""
        with lock:
            started = time.perf_counter()
            try:
                handle_command(self.s, chat_id, text)    # also routes plain words to handle_question
            except Exception as exc:
                log.exception("Message %r failed", text)
                try:
                    reply(self.s, chat_id, html.escape(f"Sorry, that didn't work: {exc}")[:3000])
                except Exception:
                    log.exception("Could not send the failure message")
                if str(self.s.error_chat_id) != str(chat_id):
                    send_error(self.s, f"Bot error: a message from chat {chat_id} failed.\n"
                                       f"Message: {text[:200]}\nError: {exc}")
            log.info("Handled %r for %s in %.1fs", text[:60], chat_id, time.perf_counter() - started)


# --------------------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------------------
def report_window(at: datetime):
    """The report covers the IST day up to the start of the hour `at` falls in."""
    cutoff = at.astimezone(IST).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    day = (cutoff - timedelta(minutes=1)).date()   # a midnight cutoff means "all of yesterday"
    return day, cutoff


def run_once(settings: Settings, at: datetime, dry_run: bool) -> Path:
    day, cutoff = report_window(at)
    log.info("Building report for %s up to %s IST from %s", day, cutoff.strftime("%H:%M"), settings.data_source)

    if settings.data_source == "metabase":
        hourly, converted_today = hourly_from_metabase(settings, day, cutoff)
    else:
        hourly, converted_today = hourly_from_database(settings, day, cutoff)

    report = build_report(hourly, converted_today, day, cutoff)
    png = render_png(report, settings.output_dir / f"hourly_{day:%Y-%m-%d}_{cutoff:%H%M}.png")
    log.info("First trades %s, leads %s, converted today %s -> %s",
             report.totals[0], report.totals[4], report.converted_today, png.name)

    if dry_run:
        log.info("Dry run: not posting. Picture saved at %s", png)
        return png

    up_to = (cutoff - timedelta(minutes=1)) if cutoff.hour == 0 else cutoff
    caption = f"Hourly lead update | {day:%d %b %Y} | up to {up_to:%I:%M %p} IST{stale_note()}"
    send_photo(settings, png, caption)
    log.info("Posted to Telegram")
    return png


def run_loop(settings: Settings, dry_run: bool):
    listener = None if dry_run else CommandListener(settings)
    log.info("Running every hour, posting from %02d:%02d to %02d:%02d IST",
             settings.first_post_hour, settings.post_delay_minutes,
             settings.last_post_hour, settings.post_delay_minutes)
    while True:
        now = datetime.now(IST)
        next_run = now.replace(minute=settings.post_delay_minutes, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(hours=1)

        # Sleep in short steps so a laptop that slept through the hour catches up.
        while datetime.now(IST) < next_run:
            left = max(1, (next_run - datetime.now(IST)).total_seconds())
            if listener:
                listener.poll(min(50, left))   # answer /commands while waiting
            else:
                time.sleep(min(60, left))

        if not (settings.first_post_hour <= next_run.hour <= settings.last_post_hour):
            continue
        for attempt, wait in enumerate((60, 180, None), start=1):
            try:
                run_once(settings, next_run, dry_run)
                break
            except Exception as exc:  # keep the loop alive
                log.exception("Hourly update failed (try %d of 3)", attempt)
                if wait is None:
                    send_error(settings, f"Hourly lead update failed at {next_run:%d %b %H:%M} IST: {exc}")
                    break
                # wait before the next try, still answering commands meanwhile
                retry_at = datetime.now(IST) + timedelta(seconds=wait)
                while datetime.now(IST) < retry_at:
                    left = max(1, (retry_at - datetime.now(IST)).total_seconds())
                    if listener:
                        listener.poll(min(50, left))
                    else:
                        time.sleep(min(60, left))


def main():
    parser = argparse.ArgumentParser(description="Post the hourly lead table to Telegram.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="build and post one update now (default)")
    mode.add_argument("--loop", action="store_true", help="keep running and post every hour")
    parser.add_argument("--dry-run", action="store_true", help="save the PNG but don't post it")
    parser.add_argument("--at", help='pretend it is this IST time, e.g. "2026-12-12 11:00" (with --once)')
    parser.add_argument("--ask", help='run a command locally and print the answer, e.g. --ask "/sources yesterday"')
    parser.add_argument("--env", default=str(BASE_DIR / ".env"), help="path to the .env file")
    args = parser.parse_args()

    logs = BASE_DIR / "logs"
    logs.mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(logs / "bot.log", encoding="utf-8")])

    settings = load_settings(Path(args.env), need_telegram=not (args.dry_run or args.ask))

    if args.ask:
        handle_command(settings, None, args.ask)
        return

    if args.loop:
        run_loop(settings, args.dry_run)
        return

    at = datetime.now(IST)
    if args.at:
        at = datetime.strptime(args.at, "%Y-%m-%d %H:%M").replace(tzinfo=IST)
    try:
        run_once(settings, at, args.dry_run)
    except Exception as exc:
        log.exception("Hourly update failed")
        send_error(settings, f"Hourly lead update failed: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
