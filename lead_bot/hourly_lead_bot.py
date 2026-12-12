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
import sys
import time
import uuid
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
        if settings.metabase_api_key:
            self.http.headers["x-api-key"] = settings.metabase_api_key
        else:
            resp = self.http.post(f"{settings.metabase_url}/api/session",
                                  json={"username": settings.metabase_username,
                                        "password": settings.metabase_password}, timeout=30)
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

    def run_query(self, table_id: int, query: dict, names: list) -> pd.DataFrame:
        """Run a structured (non-SQL) query and return its rows with our own column names."""
        payload = {"database": self.s.metabase_database_id, "type": "query",
                   "query": {"source-table": table_id, **query},
                   "constraints": {"max-results": 200000, "max-results-bare-rows": 200000}}
        resp = self.http.post(f"{self.s.metabase_url}/api/dataset", json=payload, timeout=180)
        if resp.status_code in (401, 403):
            raise RuntimeError(f"Metabase refused the query (HTTP {resp.status_code}): {resp.text[:300]}")
        resp.raise_for_status()
        body = resp.json()
        if body.get("status") != "completed":
            raise RuntimeError(f"Metabase query failed: {body.get('error', body)}")
        return pd.DataFrame(body["data"]["rows"], columns=names)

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


def fetch_range_metabase(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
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
                              fld("first_trade_date", "ctp")]}],
    }, ["lead_id", "date_of_lead", "converted_at", "closure_reason", "source_two_id",
        "follow_up_owner_id", "zynixx_client_id", "ctp_arc_client_id", "first_trade_date"])
    if leads.empty:
        return pd.DataFrame(columns=COLUMNS + ["lead_source_2"])

    # 2. Lead source 1 = the parent of the lead's source two
    sources = mb.run_query(T_SOURCES, {"fields": [fld("src_id"), fld("src_name"), fld("src_parent_id")]},
                           ["id", "name", "parent_id"])
    name_of = dict(zip(sources["id"], sources["name"]))
    parent_of = dict(zip(sources["id"], sources["parent_id"]))

    def source_1(source_two_id):
        name = name_of.get(parent_of.get(source_two_id))
        return name if name else "Unknown"

    # 3. Pool from the follow-up owner's roles
    owners = sorted({o for o in leads["follow_up_owner_id"].dropna()})
    roles = mb.run_query_in(T_USER_ROLES, "ur_user_id", owners, {
        "fields": [fld("ur_user_id")],
        "joins": [{"source-table": T_ROLES, "alias": "r", "strategy": "left-join",
                   "condition": ["=", fld("ur_role_id"), fld("role_id", "r")],
                   "fields": [fld("role_name", "r")]}],
    }, ["user_id", "role_name"])
    roles_of = roles.dropna().groupby("user_id")["role_name"].agg(", ".join).to_dict()

    # 4. Tags (one row per lead and tag, as in the model)
    tags = mb.run_query_in(T_TAG_ASSIGN, "lta_lead_id", list(leads["lead_id"]), {
        "fields": [fld("lta_lead_id")],
        "joins": [{"source-table": T_TAGS, "alias": "lt", "strategy": "left-join",
                   "condition": ["=", fld("lta_tag_id"), fld("tag_id", "lt")],
                   "fields": [fld("tag_name", "lt")]}],
    }, ["lead_id", "tag"])

    df = leads.copy()
    # converted time: first trade date when there's no ARC client id, otherwise the lead's converted_at
    df["converted_time"] = to_ist(df["first_trade_date"].where(df["ctp_arc_client_id"].isna(), df["converted_at"]))
    df["lead_time"] = to_ist(df["date_of_lead"])
    df["lead_source_1"] = df["source_two_id"].map(source_1)
    df["lead_source_2"] = df["source_two_id"].map(lambda s: name_of.get(s) or "Unknown")
    df["pool"] = df["follow_up_owner_id"].map(lambda o: pool_from_roles(roles_of.get(o)))
    df = df.merge(tags, on="lead_id", how="left")
    df = df.drop_duplicates(subset=["lead_id", "zynixx_client_id", "tag"])
    return df[COLUMNS + ["lead_source_2"]]


def hourly_from_metabase(settings: Settings, day: date, cutoff: datetime):
    mb = Metabase(settings)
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


def send_photo(settings: Settings, png: Path, caption: str):
    with open(png, "rb") as f:
        telegram_call(settings.bot_token, "sendPhoto",
                      {"chat_id": settings.chat_id, "caption": caption}, {"photo": f})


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

<b>Periods</b>: today (default), yesterday, mtd, lastmonth, 2026-12-10, 2026-12 (a month), or two dates: 2026-12-01 2026-12-10

<b>Columns</b>
Leads – leads that came in during the period
Conv – of those leads, how many converted in the period · Conv% – Conv ÷ Leads
AllFT – all first trades in the period, whatever date the lead came in
OldP – first trades from leads tagged "{tag}" (kept out of Conv and AllFT)"""

BOT_COMMANDS = [
    {"command": "sources", "description": "Leads & conversions by lead source (e.g. /sources yesterday)"},
    {"command": "sourcedetail", "description": "By lead source 1 and 2"},
    {"command": "hourly", "description": "Hourly lead table (e.g. /hourly 2026-12-11)"},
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
    Conv   - of those leads, how many converted during the period (Old Portal tag left out)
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
    from_leads = conv[(conv["lead_time"] >= start) & (conv["lead_time"] < end)]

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
            "Conv = of those leads, converted in the period · Conv% = Conv ÷ Leads\n"
            "AllFT = all first trades in the period, any lead date\n"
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


def reply(settings: Settings, chat_id, text: str = None, png: Path = None, caption: str = ""):
    """Send to Telegram, or print/save locally when chat_id is None (the --ask test mode)."""
    if chat_id is None:
        print(text if text is not None else f"[picture saved: {png}] {caption}")
        return
    if png is not None:
        with open(png, "rb") as f:
            telegram_call(settings.bot_token, "sendPhoto", {"chat_id": chat_id, "caption": caption}, {"photo": f})
    else:
        telegram_call(settings.bot_token, "sendMessage",
                      {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                       "disable_web_page_preview": "true"})


def handle_command(settings: Settings, chat_id, text: str):
    parts = text.strip().split()
    command = parts[0].split("@")[0].lower()
    args = parts[1:]
    now = datetime.now(IST).replace(tzinfo=None)
    today = now.date()

    if command in ("/start", "/help"):
        reply(settings, chat_id, HELP_TEXT.format(tag=html.escape(settings.exclude_tag or "none")))
        return

    if command in ("/sources", "/source", "/sourcedetail", "/sources2"):
        if settings.data_source != "metabase":
            reply(settings, chat_id, "Source reports need DATA_SOURCE=metabase.")
            return
        try:
            first, last, label = parse_period(args, today)
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        if (last - first).days > 92:
            reply(settings, chat_id, "Please ask for 3 months or less at a time.")
            return
        detail = command in ("/sourcedetail", "/sources2") or "detail" in [a.lower() for a in args]
        log.info("Command %s from %s: %s to %s", command, chat_id, first, last)
        df = fetch_range_metabase(settings, Metabase(settings), first, last)
        cutoff = now if last >= today else datetime.combine(last + timedelta(days=1), datetime.min.time())
        by = ["lead_source_1", "lead_source_2"] if detail else ["lead_source_1"]
        table = source_table(df, first, last, cutoff, settings.exclude_tag, by)
        upto = f" · up to {now:%I:%M %p} IST" if last >= today else ""
        title = "Leads by source" + (" (detail)" if detail else "")
        for message in format_source_table(table, title, label, upto, settings.exclude_tag):
            reply(settings, chat_id, message)
        return

    if command == "/hourly":
        try:
            day = parse_day(args[0]) if args else today
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        if day >= today:
            day, cutoff = report_window(datetime.now(IST))
        else:
            cutoff = datetime.combine(day + timedelta(days=1), datetime.min.time())
        if settings.data_source == "metabase":
            hourly, converted_today = hourly_from_metabase(settings, day, cutoff)
        else:
            hourly, converted_today = hourly_from_database(settings, day, cutoff)
        report = build_report(hourly, converted_today, day, cutoff)
        png = render_png(report, settings.output_dir / f"hourly_{day:%Y-%m-%d}_{cutoff:%H%M}_ondemand.png")
        up_to = (cutoff - timedelta(minutes=1)) if cutoff.hour == 0 else cutoff
        reply(settings, chat_id, png=png, caption=f"Hourly lead update | {day:%d %b %Y} | up to {up_to:%I:%M %p} IST")
        return

    reply(settings, chat_id, "I don't know that command. Send /help to see what I can do.")


class CommandListener:
    """Reads new Telegram messages (long polling) and answers commands from allowed chats."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.offset = None
        extra = [c.strip() for c in os.getenv("ALLOWED_CHAT_IDS", "").split(",") if c.strip()]
        self.allowed = {str(settings.chat_id), *extra}
        try:
            telegram_call(settings.bot_token, "setMyCommands", {"commands": json.dumps(BOT_COMMANDS)})
            # skip commands that were sent while the bot was off
            old = telegram_call(settings.bot_token, "getUpdates", {"offset": -1, "timeout": 0})["result"]
            if old:
                self.offset = old[-1]["update_id"] + 1
        except RuntimeError as exc:
            log.warning("Telegram setup: %s", exc)
        log.info("Answering commands from chats: %s", ", ".join(sorted(self.allowed)))

    def poll(self, seconds: float):
        """Wait up to `seconds` for messages and answer any commands."""
        wait = int(max(1, min(50, seconds)))
        data = {"timeout": wait, "allowed_updates": json.dumps(["message"])}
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
            msg = update.get("message") or {}
            text = msg.get("text") or ""
            chat_id = str(msg.get("chat", {}).get("id"))
            if not text.startswith("/"):
                continue
            if chat_id not in self.allowed:
                log.info("Ignored %r from chat %s (not in TELEGRAM_CHAT_ID / ALLOWED_CHAT_IDS)", text, chat_id)
                continue
            try:
                handle_command(self.s, chat_id, text)
            except Exception as exc:
                log.exception("Command %r failed", text)
                try:
                    reply(self.s, chat_id, html.escape(f"Sorry, that didn't work: {exc}")[:3000])
                except Exception:
                    log.exception("Could not send the failure message")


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
    caption = f"Hourly lead update | {day:%d %b %Y} | up to {up_to:%I:%M %p} IST"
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
        try:
            run_once(settings, next_run, dry_run)
        except Exception as exc:  # keep the loop alive; the next hour tries again
            log.exception("Hourly update failed")
            send_error(settings, f"Hourly lead update failed at {next_run:%d %b %H:%M} IST: {exc}")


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
