# =====================================================================================================
#  hourly_lead_bot_explained.py  -  hourly_lead_bot.py-nte padikkaan ulla copy (Manglish comments)
#
#  Thaazhe ulla CODE hourly_lead_bot.py-nte ATHE code aanu (automatic aayi check cheythu: ore program).
#  Comments maathram cherthu. Odikkaan real file; vaayikkaan ithu.
#
#  Engane vaayikkanam:
#    Part A  = code, pradhaana lines-nte mukalil comments (thaazhottu scroll cheyyuka).
#    Parts B-E ivide mukalil: reasoning, execution walkthrough, concepts, improvements.
# =====================================================================================================
#
# B. PROGRAMMER-nte REASONING - valiya design theerumaanangal
# ----------------------------------------------------------
# 1. ORU FILE, PALA SECTIONS. Settings -> data sources -> report kanakku -> pictures -> Telegram -> commands
#    -> AI -> listener -> main loop. Oro section-um mukalil ullava maathram upayogikkunnu, athukondu mukalil
#    ninnu thaazhottu vaayikkaam. Valiya project aanel ivaye modules aakkum (settings.py, metabase.py, reports.py ...).
#
# 2. DATA SOURCE "ADAPTER"-nte pinnil. Metabase-um nerittu PostgreSQL-um ATHE columns (COLUMNS) tharunnu.
#    Report code (count_hours, source_table ...) data evide ninnu ennu ariyunnilla. Athukondaanu
#    DATA_SOURCE maattiyaal vere onnum maattenda.
#
# 3. STRUCTURED QUERIES (MBQL), SQL ALLA. Metabase account-nu SQL odikkaan pattilla, athukondu queries
#    number table/field ids (F dict) ulla JSON aayi ezhuthunnu. Valiya logic (Leads_Analysis rules) pandas-il
#    veendum cheyyunnu. Trade-off: kooduthal Python code, pakshe kuranja permission-ilum work aakum, offline test cheyyaam.
#
# 4. MRIDHUVAAYI POTTUKA, MINDAATHE ALLA. Purathe services pottum (Metabase busy, Telegram reset). Oro call-num
#    timeout, retry, fallback (cache), owner-nu error message. Bot odikkondirikkum; pattumenkil users-nu error-nu
#    pakaram "data from 07:45 PM" kaanum.
#
# 5. DATABASE SAMRAKSHIKKUKA. Cache (innu 5 min / pazhaya divasam 6 mani), 2-request limit (SLOTS), "too many
#    connections" kazhinju 10-minute pause, working hours-il maathram 30-minute refresh - ellaam undu, kaaranam
#    shared metabase_user account-nu connection limit cheruthaanu.
#
# 6. AI ORIKKALUM NUMBERS UNDAAKKILLA. Ollama (a) ethu report odikkanam ennu thiranjedukkum, (b) code kanakkaakkiya
#    facts vechu marupadi ezhuthum - athra maathram. Chodyangalile dates code kanakkaakkunnu (period_in_text),
#    kaaranam language models date kanakkil vishwasikkaan pattilla.
#
# 7. ELLAAYIDATHUM TEST MODE. chat_id=None aanel reply() ayakkaathe print cheyyum, athukondu `--ask "/sources"`
#    Telegram illaathe terminal-il ethu command-um test cheyyaam. Thudakkam muthale testability-kku design
#    cheyyunnathu nalla sheelam.
#
# 8. USER ERRORS vs BUGS. ValueError = user thettaayi type cheythu -> maryaadayulla message. Mattu enthum =
#    failure -> traceback-oode log + owner-nu alert.
#
# C. EXECUTION WALKTHROUGH - `python hourly_lead_bot.py --loop` odikkumbol enthu nadakkunnu
# ----------------------------------------------------------------------------------------
#  1. Python file mukalil ninnu thaazhottu execute cheyyunnu: imports, constants, ella `def`/`class` statements.
#     `def` function UNDAAKKUKA maathram - onnum odunnilla. F.update(...) lines udane odum (dict maattam).
#  2. Avasaana line `if __name__ == "__main__": main()` program thudangunnu.
#  3. main(): argparse --loop vaayikkunnu; logging set up (screen + logs/bot.log); load_settings() .env vaayikkunnu,
#     enthelum illel vyakthamaaya message-oode nirthum; load_cache() disk-il ninnu saved data load cheyyunnu.
#  4. run_loop(): CommandListener undaakkunnu -> Telegram command menu set, pazhaya messages skip, 4 worker threads,
#     AI model load thudangunnu, background-refresh thread start. Koode 9:10 daily thread (daily_conversions_loop).
#  5. Main thread ippol ennennum loop cheyyunnu:
#       a. adutha post samayam (HH:02) kanakkaakkunnu;
#       b. athu vare listener.poll() aavarthikkunnu - oro call-um Telegram messages-nu <=50s kaathirikkum;
#          oro message-um worker thread-nu (answer -> handle_command -> report -> reply);
#       c. 9 muthal 19 vare HH:02-nu: run_once() -> data (cache allenkil Metabase) -> split_window ->
#          count_hours x24 -> build_report -> render_png -> send_photo. Pottiyo? 60s, 180s kazhinju retry,
#          pinne send_error() owner-nte chat-ilekku.
#  6. Athe samayam mattu threads-il: 9:10 post, background refreshes, user requests parallel aayi odunnu,
#     locks (_CACHE_LOCK, per-chat locks, SLOTS) vechu ekopippikkunnu.
#  7. Oru saadhaarana command, e.g. group-il "/sources yesterday":
#       poll() -> allowed chat? -> worker: handle_command -> sources_report -> parse_period ->
#       fetch_range_metabase -> cached() (copy allenkil Metabase) -> source_table -> format_source_table -> reply.
#  8. Private chat-il saadhaarana chodyam:
#       handle_question -> route_question (AI action + period thiranjedukkum, code dates thiruthum) -> real report ->
#       talk() AI-yude marupadi live aayi valarunna Telegram message-ilekku stream cheyyunnu (LiveMessage).
#
# D. UPAYOGICHA PRADHAANA CONCEPTS
# --------------------------------
#  - f-strings: f"{day:%d %b %Y}" braces-nullil format cheyyum; ":" kazhinju format spec
#    (%d %b dates-nu, :, thousands separator, :>5 = 5 aksharathil right-align).
#  - Type hints (x: int, -> pd.DataFrame): manushyarkkum editors-num documentation; Python nirbandhikkilla.
#  - Default arguments (force: bool = False), keyword arguments (timeout=30): optional parameters.
#  - *args / **kwargs unpacking: ["=", fld(key), *values] list virikkum; {**a, **b} dicts merge;
#    psycopg2.connect(**settings.db) dict keyword arguments aayi kodukkunnu.
#  - Comprehensions: [x for x in ...], {k: v for ...}, {x for ...} - lists/dicts/sets oru expression-il.
#  - lambda: oru line, peru illaatha function - function argument aayi kodukkumbol (cached-nte fetch).
#  - Closures / ullile functions: load_settings-nullil get(), render_png-nullil cell() - purathe function-nte
#    variables kaanunna, vere evideyum kaanaatha helpers.
#  - Context managers (`with ...:`): clean-up urappu - files close, locks release, thread pools shut down,
#    exception vannaalum.
#  - Exceptions: try/except/finally; `raise X from None` chained traceback olippikkum; verum `raise` re-raise.
#  - Classes: __init__ undaakkumbol odum; self = aa object; CLASS attributes (SLOTS, busy_until) ella objects-um
#    share cheyyum; munnil underscore = "internal" peru.
#  - @dataclass: data vekkunna classes-nu __init__ okke swayam.
#  - Threads, Lock, BoundedSemaphore, threading.local: network-nu parallel aayi kaathirikkal, shared data safe aakkal.
#    Python GIL kaaranam threads CPU pani vegam aakkilla, pakshe I/O-kku ideal.
#  - pandas: DataFrame/Series, & | vechu boolean masks, .loc, groupby().nunique(), merge (SQL join), concat,
#    .map (lookup), .where (vectorised if/else), drop_duplicates, attrs.
#  - HTTP: status codes (200 OK, 400 bad request, 401 login illa, 403 forbidden, 405 method not allowed),
#    JSON bodies, timeouts, long polling.
#  - Time zones: UTC-il sookshikkuka/compare cheyyuka, IST-il kaanikkuka; "naive" datetimes-nu zone illa - randu
#    tharavum orikkalum mix cheyyaruthu.
#
# E. MECHAPPEDUTHAAVUNNATHU (comment ezhuthumbol kandathu - ee file-il MAATTIYITTILLA)
# ---------------------------------------------------------------------------------
#  BUGS
#  1. handle_question(): ("sources", "sourcedetail", "hourly", "dispositions") tuple-il "conversions", "leadsummary"
#     illa - AI aa actions thiranjedutthaal report odilla, AI numbers illaathe marupadi parayum.
#     Fix: randu perum tuple-il cherkkuka.
#  2. Button data [:64] AKSHARANGAL aayi murikkunnu (sop_tl_buttons, run_sop_tl), pakshe Telegram limit 64 BYTES.
#     English allaatha aksharangal ulla peru limit kadakkaam (Telegram message muzhuvan reject cheyyum), murinja
#     peru TL/CRE-umaayi match aakilla. cre_buttons() bytes check cheyyunnundu - athe check upayogikkuka.
#  3. Hourly post-um Telegram polling-um main thread share cheyyunnu: run_once() slow Metabase-nu kaathirikkumbol
#     puthiya messages-um kaathirikkum. Fix: oro post-um swantham thread-il.
#  PAZHAYA TEXT
#  4. fetch_range_metabase / fetch_missed_dispositions docstrings-il ippozhum "60 seconds / 2 minutes / 30 minutes";
#     code ippol 5 minute, 6 mani. keep_today_fresh-nte perumaattavum maari.
#  5. HELP_TEXT, BOT_COMMANDS ippozhum /sop "Excel" ayakkum ennu parayunnu; ippol ayakkilla. GLOSSARY command list-il
#     /conversions, /leadsummary, /sop illa.
#  UPAYOGIKKAATHA CODE (delete cheyyaam)
#  6. _CACHE = {}, sql_text(), CONVERTED_TODAY_SQL, Metabase.run_card_for_day(), Metabase.run_sql(),
#     Metabase._rows() (aa randinu maathram), period_in_text()-ile first_this_month / last_month_end.
#     _login()-ile `if True:` onnum cheyyunnilla.
#  DUPLICATION
#  7. run_query() _one_page()-nte request/response code aavarthikkunnu; run_query loop-il _one_page vilichaal
#     bugs fix cheyyaan oru sthalam maathram. Athe pole conversions_report-um lead_summary_report-um divasam
#     thiranjedukkunna code share cheyyunnu - oru cheriya pick_day(args, today) helper copy ozhivaakkum.
#  ROBUSTNESS
#  8. cached() RuntimeError-nu maathram fallback. Fetch-il ninnu vere tharam network error vannaal fallback skip aakum;
#     ella purathe failures-um oru custom exception class (e.g. DataUnavailable) aakkiyaal ithu vyakthamaakum.
#  9. CHAT_HISTORY pala threads lock illaathe maattunnu; race saadhyatha kuravaanu (oru chat = oru lock), pakshe
#     oru Lock allenkil per-chat storage strictly safe aakkum.
# 10. reply(png=...) ella pictures-um /deleteprevious-nu ormikkunnu - on-demand /hourly, AI pictures ulpede, athukondu
#     /deleteprevious scheduled post-nu pakaram on-demand picture delete cheythekkaam.
# 11. pool_from_roles() substrings match cheyyunnu (ethu role peril-um "SM"). Metabase model-ne manapoorvam
#     anukarikkunnathaanu; roles peru maariyaal exact matching kooduthal safe.
#  STRUCTURE (project valarumbol)
# 12. Modules aayi pirikkuka (config, metabase_client, reports, telegram_bot, ai), pure functions-nu unit tests
#     (parse_period, source_table, count_hours, period_in_text) - avakku network venda, thettukal kooduthalum
#     olikkunnathu avideyaanu.
# =====================================================================================================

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

# IMPORTS - thazhe ulla ella modules-um standard library aanu (Python-inte koode varunnathu), athukondu
# install cheyyenda. Ellaam file-nte mukalil oru sthalathu import cheyyunnu (PEP 8 convention): vaayikkunna
# aalkku dependencies ellaam ore nokkil kaanaam, module illenkil bot start aakumbol thanne error varum,
# report-nte naduvil alla.
# argparse: main()-il command-line options (--loop, --once, --ask ...) vaayikkaan. Alternative: sys.argv
# kai kondu - oru flag-nu cheruthaanu, pakshe argparse --help, validation, error messages free aayi tharum.
import argparse
# html: html.escape() <, >, & ivaye &lt; &gt; &amp; aakkunnu. Telegram messages parse_mode=HTML-il aanu
# ayakkunnathu - "A<B" pole oru lead source undel message pottum allenkil tag aayi vaayikkum.
import html
# json: Telegram-nte buttons (reply_markup), setMyCommands - ivakku JSON string venam; Ollama JSON-il
# marupadi tharunnu; /deleteprevious file-um JSON. str() pattilla - Python-nte 'single quotes', None, True
# JSON alla.
import json
# pickle: cache (dict-nullil pandas tables) oru call-il disk-il save cheyyaan. Alternative: oro table-um
# CSV/Parquet - vere programs-num vaayikkaam, pakshe pickle Python objects (date keys, DataFrames) athupole
# sookshikkum. Security: vere aarudeyum pickle file load cheyyaruthu - unpickle cheyyumbol code odaam.
# Ivide bot swantham ezhuthiya file maathram vaayikkunnu.
import pickle
# print()-nu pakaram logging: oro line-num samayam + level (INFO / WARNING) kittum, screen-ilum
# logs/bot.log-ilum pokum - odikkondirikkunna bot-nu pinne enthu pattiyennu nokkaam. print() aanel nashtamaakum.
import logging
# os: load_dotenv() environment-il itta settings os.getenv() vazhi vaayikkaan.
import os
# re (regular expressions): text-il pattern kandupidikkaan - "ee vaakku date aano?", "chodyathil 'last week'
# undo?". `in`, startswith() pole simple methods-nu "4 digit, dash, 2 digit" ennu parayaan pattilla.
import re
# sys: .env-il enthelum kuravundel sys.exit() vazhi manassilaakunna message-oode nirthaan.
import sys
# threading: bot ore samayam pala kaaryangal cheyyunnu - adutha hourly post-nu kaathirikkumbol Telegram-nu
# marupadi, 9:10 report, background refresh. Ee jolikal kooduthalum network-nu KAATHIRIKKAL aanu; kaathirikkumbol
# Python global lock (GIL) vidunnathu kondu threads ivide nannaayi work aakum.
# Lock / BoundedSemaphore / local → threads parasparam idikkaathirikkaan.
import threading
# time: time.sleep() kaathirikkaan; time.time() 1970 muthal ulla seconds (restart kazhinjaalum compare cheyyaam);
# time.perf_counter() ethra neram eduthu ennu alakkaan; time.monotonic() PC clock maattiyaalum chaadaatha intervals.
import time
# uuid: PORTAL_ID sherikkum UUID aano ennu nokkaan (allenkil uuid.UUID() error tharum), Metabase template tag ids-num.
import uuid
# ThreadPoolExecutor: ready-made worker threads-nte pool. pool.submit(fn, args) free aaya worker-il fn odikkum,
# oru Future tharum; .result() athu theerunnavare kaathirikkum. Randu Metabase queries ore samayam odikkaanum,
# pala Telegram users-nu ore samayam marupadi kodukkaanum. Alternative: threading.Thread kai kondu - kooduthal
# code, results-um errors-um swantham collect cheyyanam.
from concurrent.futures import ThreadPoolExecutor
# dataclass: data maathram vekkunna classes-nu (Settings, Report) __init__, __repr__, __eq__ Python thanne ezhuthum.
# Alternative: plain dict - autocomplete illa, key-yile spelling mistake run cheyyumbol maathrame ariyoo.
from dataclasses import dataclass
# datetime pieces: date (oru divasam), datetime (divasam + samayam), timedelta (neelam, e.g. 5h30m),
# timezone (fixed UTC offset). Ella report periods-um cutoffs-um ivakondaanu undaakkunnathu.
from datetime import date, datetime, timedelta, timezone
# pathlib.Path: file paths objects aayi - BASE_DIR / "reports" Windows-ilum Linux-ilum sheriyaayi join aakum.
# Alternative: os.path.join() strings - work aakum, pakshe Path cheruthaanu, .exists(), .read_text() okke undu.
from pathlib import Path

# THIRD-PARTY packages (pip install -r requirements.txt).
# pandas: Metabase-il ninnu varunna rows DataFrame (memory-ile table) aakunnu. Filter, lead source anusarichu
# group, distinct clients count (nunique) - ellaam oro line. "as pd" ellaarum upayogikkunna convention.
import pandas as pd
# requests: Metabase, Telegram, Ollama - ella HTTP calls-num. Alternative: standard library-ile urllib -
# install venda, pakshe JSON, sessions, timeouts, file upload okke kashtamaanu.
import requests
# python-dotenv: .env-ile KEY=value lines environment-ilekku idunnu - password, token code-nullil varilla
# (Git-ilo code-nte screenshot-ilo pokilla).
from dotenv import load_dotenv
# Pillow (charitra kaaranam PIL ennu import): report tables PNG aayi varakkaan.
# Image = canvas, ImageDraw = pen (box, text), ImageFont = .ttf fonts load cheyyaan.
# Alternative: matplotlib tables - bhaaram kooduthal, Excel snapshot pole aakkaan kashtam.
from PIL import Image, ImageDraw, ImageFont

# IST has no daylight saving, so a fixed +05:30 offset is exact (and needs no tzdata on Windows).
# Module-level CONSTANT (UPPER_CASE = "run cheyyumbol maattaruthu" ennu convention). Ella reports-um IST
# divasangale patti aanu, Metabase UTC-il aanu sookshikkunnathu - athukondu ee offset ellaayidathum venam.
# zoneinfo("Asia/Kolkata") um work aakum, pakshe Windows-il tzdata package venam; India-yil daylight saving
# illaathathu kondu fixed offset exact aanu.
IST = timezone(timedelta(hours=5, minutes=30), "IST")

# __file__ = ee script-nte path. .resolve() full path aakkum, .parent athinte folder. Kaaranam: vere folder-il
# ninnu (e.g. scheduler) start cheythaalum .env, reports/, cache/ script-nte aduthu thanne kandupidikkanam.
# Path.cwd() upayogichaal angane ulla samayathu pottum.
BASE_DIR = Path(__file__).resolve().parent
# Peru ulla logger. Pinne ee program-nte messages maathram kooduthal/kuravu aakkaan pattum - libraries-nte
# (requests, urllib3...) loggers thodaathe.
log = logging.getLogger("lead_bot")

# --------------------------------------------------------------------------------------
# Report layout
# --------------------------------------------------------------------------------------
# REPORT LAYOUT CONSTANTS - team-nte Excel snapshot-il ninnu copy cheythathu, picture athupole irikkaan.
# Text constants-il vechaal (drawing code-nte ullil olippikkaathe) wording maattaan oru line maathram maattiyaal mathi.
TITLE = "Centric (CRM Data)"
HEADERS = ["Timing in IST", "Total First Trade", "Sales Referrals",
           "Pull back Referrals", "Unknown Referral", "Total leads"]
TOTAL_LABEL = "Total Trade"
CONVERTED_LABEL = "Total converted lead (today)"

# (label, first IST hour, hour it ends before). Matches the snapshot's rows.
# Oro tuple = (label, thudangunna mani, theerunna mani - athu ulpedilla). Half-open range [start, end) oru
# common programming convention: idavelayum double count-um illaathe join aakum (9-10, pinne 10-11).
# Raathri leads kuravaayathu kondu "12AM-9AM" oru row aakki.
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
# 7 PM kazhinjaal maathram cherkkum - 3 PM post-il kaali "7PM-12AM" row varaathirikkaan.
LATE_ROW = ("07PM-12AM", 19, 24)

# Referral columns-nu ulla lead source-nte exact text. Constant aakkiyaal pala sthalathu spelling thettilla.
REFERRAL_SOURCE = "Referral (HOT)"

# Colours picked from the Excel snapshot.
GOLD = "#FFC000"
PEACH = "#F4B084"
WHITE = "#FFFFFF"
BLACK = "#000000"

# Every hourly count is a list in this order:
# [first trades, sales referrals, pull back referrals, unknown referrals, leads]
# Kaali hourly row. ⚠️ Python-ile classic trap: lists maattaavunnathaanu (mutable), athukondu swantham copy
# venamenkil list(ZERO); values = ZERO ennu ezhuthi values maattiyaal ZERO-um maarum - ellaarkkum.
ZERO = [0, 0, 0, 0, 0]


# --------------------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------------------
# SETTINGS - .env-il ninnu vaayichathu ellaam oru object-il. Functions-nu 20 arguments-nu pakaram `settings`
# maathram kodukkunnu; type hints (str, int, Path) oro value-um enthaanu ennu parayunnu.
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


# .env vaayichu Settings undaakkunnu. Validation IVIDE, start aakumbol thanne - password illenkil udane
# vyakthamaaya message, raavile 9:02-nu manassilaakaatha crash alla.
def load_settings(env_file: Path, need_telegram: bool) -> Settings:
    # KEY=value lines os.environ-ilekku. Munpe ulla environment variables jayikkum (override=False default) -
    # server-il .env maattaathe override cheyyaam.
    load_dotenv(env_file)

    # Ullile function (closure): purathe function-nte env_file kaanaam. Repetition kurakkunnu - value enganeyaanu
    # vaayikkendathu, required illenkil enthu cheyyanam ennu oru sthalathu maathram theerumaanikkunnu.
    def get(name, default="", required=False):
        value = os.getenv(name, default)
        if required and not value:
            # sys.exit("text") text print cheythu exit code 1-oode nirthum. KeyError raise cheyyunnathilum nallathu:
            # user-nu traceback alla, nirdesham kittum.
            sys.exit(f"Missing {name} in {env_file}. Copy .env.example to .env and fill it in.")
        return value

    # .strip().lower() → " Metabase " um "metabase" um ore pole - settings aalukal kai kondu type cheyyunnathaanu.
    source = get("DATA_SOURCE", "metabase").strip().lower()
    if source not in ("metabase", "database"):
        sys.exit(f"DATA_SOURCE must be 'metabase' or 'database', not '{source}'.")

    db = {}
    if source == "metabase":
        url = get("METABASE_URL", required=True)
        # .env.example-ile placeholder maattaan marannaal pidikkunnu - allenkil manassilaakaatha DNS error aayi varum.
        if "yourcompany" in url or "example" in url or not url.startswith(("http://", "https://")):
            sys.exit(f"METABASE_URL is '{url}'. Put your company's real Metabase address there, "
                     "copied from the browser (e.g. https://metabase.<your company>.com).")
        if not get("METABASE_API_KEY") and not (get("METABASE_USERNAME") and get("METABASE_PASSWORD")):
            sys.exit(f"Set METABASE_USERNAME and METABASE_PASSWORD (or METABASE_API_KEY) in {env_file}.")
    else:
        # DATA_SOURCE=database aanel maathram. Ee keys psycopg2.connect()-nte parameters thanne - athukondu
        # **settings.db (dictionary unpacking → keyword arguments) aayi kodukkaam.
        db = {
            "host": get("DB_HOST", required=True),
            "port": int(get("DB_PORT", "5432")),
            "dbname": get("DB_NAME", required=True),
            "user": get("DB_USER", required=True),
            "password": get("DB_PASSWORD"),
            "connect_timeout": 15,
            # Server-side safety: 120 second-il kooduthal odunna query PostgreSQL thanne nirthum - bot hang aakilla.
            "options": "-c statement_timeout=120000",  # stop any query after 2 minutes
        }
        if get("DB_SSLMODE"):
            db["sslmode"] = get("DB_SSLMODE")

    portal_id = get("PORTAL_ID", "9d49d719-12e6-489d-89db-c55d325bdfad")
    # Side effect-nu vendi maathram vilikkunnu: UUID allenkil ValueError. Veendum - nerathe validate cheyyal.
    uuid.UUID(portal_id)  # stops here if it isn't a valid id

    # int(...) .env-ile text number aakkunnu; .rstrip("/") avasaanathe slash kalayunnu, f"{url}/api/..." "//api"
    # aakaathirikkaan. BASE_DIR / get(...) reports folder path undaakkunnu.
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


# Single quote double aakki SQL-nu safe aakkunnu. NAMMUDE settings values-nu maathram. User type cheyyunnathinu
# parameterised queries (cur.execute(sql, params)) aanu sheri - SQL injection asaadhyamaakum; fetch_day() athaanu cheyyunnathu.
def sql_text(value: str) -> str:
    """A safe SQL string literal for a value from our own settings."""
    return "'" + value.replace("'", "''") + "'"


# --------------------------------------------------------------------------------------
# Data source 1: Metabase
# --------------------------------------------------------------------------------------
# Leads that came in today AND converted today, both before the cutoff.
# {{#...}} is Metabase's way of using a saved question or model inside SQL.
# Pazhaya native-SQL query (Metabase-il SQL permission venam, ee account-nu illa). Reference-nu vendi
# vechittundu; ippol structured queries aanu. {{{{ }}}} double aanu - .format() single braces placeholder aayi edukkum.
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


# METABASE CLIENT - Metabase-umaayi ulla ellaam oru class-il: login, retries, paging, limits.
# Class aakkiyaal session (headers/login) self.http-il oru thavana vechu pinne veendum upayogikkaam.
class Metabase:
    def __init__(self, settings: Settings):
        self.s = settings
        # Session ella requests-num headers (login token) koode kondu pokum - oro query-kkum login venda.
        self.http = requests.Session()
        # Metabase Cloud silently drops connections left idle for a few minutes. Don't keep them:
        # every request opens a fresh connection (a fraction of a second slower, but never "reset by peer").
        # Trade-off: saadhaarana keep-alive connections vegam koodum, pakshe Metabase Cloud idle connections mindathe
        # cut cheyyum, adutha request "connection reset by peer" aayi pottum. Oro thavanayum close cheythaal kurachu
        # milliseconds nashtam - aa error muzhuvanaayi illaathaakum.
        self.http.headers["Connection"] = "close"
        # Randu vazhi: API key (Google login accounts-nu nallathu), allenkil username/password → session.
        if settings.metabase_api_key:
            self.http.headers["x-api-key"] = settings.metabase_api_key
        else:
            self._login()

    # At most this many Metabase requests at once for the whole bot (each one uses a database connection,
    # and the centric-crm account metabase_user has a small connection limit). Others wait their turn.
    # CLASS attribute (ella Metabase objects-um share cheyyum). Semaphore = free "slots"-nte counter:
    # `with self.SLOTS:` oru slot edukkum, free illel KAATHIRIKKUM, block theerumbol thirike kodukkum.
    # Enthinu: oro Metabase request-um oru database connection edukkunnu, metabase_user account-nu limit cheruthaanu;
    # muzhuvan bot-num N-il kooduthal ore samayam illa. Bounded = edutthathil kooduthal thirike koduthaal error (bug pidikkaan).
    SLOTS = threading.BoundedSemaphore(int(os.getenv("METABASE_MAX_PARALLEL", "2")))

    # When the database says it has no free connections, every Metabase query waits this long before
    # anyone asks again (answers use the kept copies meanwhile), instead of adding to the crowd.
    # Circuit-breaker pattern: database "free connections illa" ennu paranjaal, udane veendum chodichu
    # overload koottaathe kurachu neram nirthunnu. busy_until class attribute aayathu kondu ella threads-um
    # ore pause kaanum.
    BUSY_PAUSE = int(os.getenv("METABASE_BUSY_PAUSE_MINUTES", "10")) * 60
    busy_until = 0.0
    BUSY_WORDS = ("unable-to-acquire-connection", "too many connections")

    # Munnil ulla underscore = "class-nte ullil maathram upayogikkaan" (convention, nirbandham alla).
    # Ella Metabase requests-um ithu vazhi aayathu kondu pause check oru sthalathu maathram.
    def _post(self, url: str, payload: dict, timeout: int):
        """POST to Metabase. Gives up connecting after 10 s (not minutes), and retries a failed try twice."""
        # Data queries maathram nirthunnu; login (/api/session) database connection edukkilla.
        # RuntimeError raise cheythaal cached() avasaanathe nalla copy-ilekku maarum.
        if "/api/dataset" in url and time.time() < Metabase.busy_until:
            back = datetime.fromtimestamp(Metabase.busy_until, IST)
            raise RuntimeError(f"Metabase's database is out of connections; not asking again until {back:%I:%M %p}")
        resp = self._post_once(url, payload, timeout)
        # any(...) generator-oode - oru vaakku match aayaal udane True (short-circuit, list undaakkilla).
        # Metabase pool prashnam HTTP 400 + ee vaakkukal aayi parayunnu, athukondu vaakkukal nokkunnu.
        if resp.status_code >= 400 and any(w in resp.text for w in self.BUSY_WORDS):
            Metabase.busy_until = time.time() + self.BUSY_PAUSE
            log.warning("Metabase's database is out of connections: pausing Metabase queries for %d minutes",
                        self.BUSY_PAUSE // 60)
            raise RuntimeError("Metabase's database is out of connections (too many connections for metabase_user)")
        return resp

    # Network prashnangalkku RETRY LOOP (thetta query-kku alla). 3 try, idayil koodi varunna wait (1s, 2s) -
    # simple back-off; sherikkum ulla failure ~3s-il ariyum, hang aakilla.
    def _post_once(self, url: str, payload: dict, timeout: int):
        for attempt in range(3):
            try:
                with self.SLOTS:
                    # json=payload: requests dict JSON aakki Content-Type set cheyyum.
                    # timeout=(connect, read): 10s-il connect aayillel vidum, valiya queries-nu neenda read allow. Timeout illenkil
                    # requests ENNENNEKKUM kaathirikkum - "bot freeze aayi" ennathinte ettavum common kaaranam.
                    return self.http.post(url, json=payload, timeout=(10, timeout))   # (connect, read) limits
            # Retry kondu sheriyaakunna errors maathram pidikkunnu. Ellaa exceptions-um pidichaal programming bugs-um retry aakum.
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == 2:
                    # `from None` neenda chained traceback olippikkum - user-nu oru vyakthamaaya vaakyam. Bot muzhuvan RuntimeError
                    # "purathe service pottu" ennu aanu edukkunnathu; cached() athaanu pidikkunnathu.
                    raise RuntimeError(f"Metabase didn't answer after 3 tries: {exc.__class__.__name__}") from None
                log.warning("Metabase connection problem (%s); retrying", exc.__class__.__name__)
                # Retry-kku munpu paathi potti connection kalayunnu.
                self.http.close()
                time.sleep(1 + attempt)

    # POST /api/session username + password-oode → session id; athu header-il vechu pinne ella requests-um
    # authenticated. `if True:` pazhaya edit-nte baaki - doshamilla, kalayaam.
    def _login(self):
        settings = self.s
        if True:
            resp = self._post(f"{settings.metabase_url}/api/session",
                              {"username": settings.metabase_username,
                               "password": settings.metabase_password}, timeout=30)
            # Vere vere HTTP codes = vere prashnangal; orononnum swantham message kodukkunnathu kure samayam laabhikkum:
            # 405 = instance suspended, 400/401 = login thettu.
            if resp.status_code not in (200, 400, 401):
                raise RuntimeError(f"Metabase server refused the login request (HTTP {resp.status_code}). "
                                   f"This is not a wrong password: check that {settings.metabase_url} opens "
                                   "in a browser; the server may be down or the address may have changed.")
            if resp.status_code != 200:
                raise RuntimeError(f"Metabase login failed (HTTP {resp.status_code}): {resp.text[:300]} | "
                                   f"user={settings.metabase_username!r}, password length={len(settings.metabase_password)}. "
                                   "Check METABASE_USERNAME and METABASE_PASSWORD; if you sign in with Google, use METABASE_API_KEY.")
            self.http.headers["X-Metabase-Session"] = resp.json()["id"]

    # Metabase-nte {data: {cols, rows}} column peru vechulla dicts list aakkunnu. Pazhaya SQL/card vazhikalkku maathram.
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

    # Pazhayathu: saved question #2443 Date filter-oode. Fallback aayi vechittundu; ippol reports upayogikkunnilla.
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

    # Pazhaya native SQL vazhi (SQL permission venam). Ippol upayogikkunnilla.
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

    # Metabase /api/dataset 2,000 rows-il kooduthal orikkalum tharilla. Athil kooduthal varaavunna query pages
    # aayi edukkanam - ithu marannathu kondaanu oru thavana referral counts thettiyathu (aadyathe 2,000 sources maathram vannu).
    PAGE_ROWS = 2000   # Metabase's /api/dataset returns at most 2,000 rows per request

    # Pradhaana panikkaran: STRUCTURED (MBQL) query odichu ELLA rows-um nammude column perukalode DataFrame aayi.
    # SQL-nu pakaram structured - account-nu SQL odikkaan permission illaathathu kondu.
    def run_query(self, table_id: int, query: dict, names: list, parallel: int = 1) -> pd.DataFrame:
        """Run a structured (non-SQL) query and return ALL its rows with our own column names.

        Metabase cuts every answer at 2,000 rows, so this asks page by page (sorted by the first
        field, so pages don't overlap) until a page comes back short."""
        # Stable sort undenkil maathrame paging vishwasikkaan pattoo - allenkil database oro page-ilum vere order-il
        # rows tharaam, chilathu randu thavana, chilathu kittaathe. `a or b` → a None/kaali aanel b.
        order = query.get("order-by") or [["asc", query["fields"][0]]]
        # Conditional expression (x if cond else y). Nested queries (SOP report) swantham source-query kondu varum.
        source = {} if "source-query" in query else {"source-table": table_id}
        if parallel > 1:
            return self._run_pages_parallel(source, query, order, names, parallel)
        rows, page = [], 1
        while True:
            # {**source, **query, ...} dicts merge cheyyunnu (pinnathe keys jayikkum) - request body undaakkaan cheriya vazhi.
            payload = {"database": self.s.metabase_database_id, "type": "query",
                       "query": {**source, **query, "order-by": order,
                                 "page": {"page": page, "items": self.PAGE_ROWS}}}
            resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=180)
            # Sessions kure divasam kazhinju expire aakum. 401 vannaal veendum login cheythu oru thavana koode - neenda
            # neram odunna bot restart illaathe swayam sheriyaakum.
            if resp.status_code == 401 and not self.s.metabase_api_key:
                self._login()                       # the saved login expired: log in again and retry once
                resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=180)
            if resp.status_code in (401, 403):
                raise RuntimeError(f"Metabase refused the query (HTTP {resp.status_code}): {resp.text[:300]}")
            # Metabase-nte swantham error text (e.g. "too many connections") kaanikkaan - raise_for_status() athu olippikkum.
            if resp.status_code >= 400:
                raise RuntimeError(f"Metabase rejected the query (HTTP {resp.status_code}): {resp.text[:600]}")
            body = resp.json()
            if body.get("status") != "completed":
                raise RuntimeError(f"Metabase query failed: {body.get('error', body)}")
            batch = body["data"]["rows"]
            rows += batch
            # Cheriya page = "ini rows illa" - Metabase-inodu total count chodikkunnathilum cheap.
            if len(batch) < self.PAGE_ROWS:
                return pd.DataFrame(rows, columns=names)
            page += 1
            # Ennennekkum odunna loop / niyanthranam illaatha query-kku safety valve (500 x 2,000 = 10 lakh rows).
            if page > 500:
                raise RuntimeError("Metabase query returned over a million rows; ask for a shorter period.")

    # Oru page maathram - _run_pages_parallel() pala pages ore samayam chodikkaan.
    def _one_page(self, source: dict, query: dict, order: list, page: int) -> list:
        payload = {"database": self.s.metabase_database_id, "type": "query",
                   "query": {**source, **query, "order-by": order,
                             "page": {"page": page, "items": self.PAGE_ROWS}}}
        resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=300)
        if resp.status_code == 401 and not self.s.metabase_api_key:
            self._login()
            resp = self._post(f"{self.s.metabase_url}/api/dataset", payload, timeout=300)
        if resp.status_code in (401, 403):
            raise RuntimeError(f"Metabase refused the query (HTTP {resp.status_code}): {resp.text[:300]}")
        if resp.status_code >= 400:
            raise RuntimeError(f"Metabase rejected the query (HTTP {resp.status_code}): {resp.text[:600]}")
        body = resp.json()
        if body.get("status") != "completed":
            raise RuntimeError(f"Metabase query failed: {body.get('error', body)}")
        return body["data"]["rows"]

    # `workers` pages ore samayam (e.g. 1-2, pinne 3-4). pool.map page order sookshikkum.
    # Valiya tables (44k customers) vegam kittum; SLOTS ennittum total connections limit cheyyum.
    def _run_pages_parallel(self, source: dict, query: dict, order: list, names: list, workers: int) -> pd.DataFrame:
        """Like run_query, but asks for `workers` pages at a time (for big tables, e.g. all customers)."""
        rows, page = [], 1
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while page <= 500:
                batches = list(pool.map(lambda n: self._one_page(source, query, order, n),
                                        range(page, page + workers)))
                for batch in batches:
                    rows += batch
                    if len(batch) < self.PAGE_ROWS:
                        return pd.DataFrame(rows, columns=names)
                page += workers
        raise RuntimeError("Metabase query returned over a million rows.")

    # "key ee ids-il ulla rows". 300 ids veetham chunks - request orikkalum valuthaakilla (size limits, slow
    # query plans). pd.concat chunks yojippikkunnu; aadyathe kaali DataFrame - values kaali aayaalum columns undaakum.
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
# DATA SOURCE 2 (nerittu PostgreSQL). Metabase model-nte athe rules ore SQL-il. CTE-kalkku pakaram nested
# subqueries (author-nu athaanu vaayikkaan eluppam). %(portal_id)s psycopg2 named parameters - driver values
# safe aayi idum. Angane ulla query-yil %% = oru %.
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

# Ella data sources-um tharenda columns. Thaazhe ulla code ee perukale aashrayikkunnu, athukondu randu
# sources-um (database, Metabase) ithe shape tharunnu - "adapter" idea.
COLUMNS = ["lead_id", "lead_time", "converted_time", "closure_reason",
           "zynixx_client_id", "lead_source_1", "pool", "tag"]


# "Oru IST divasathe leads tharoo" - nerittu database version.
def fetch_day(settings: Settings, day: date) -> pd.DataFrame:
    """Every lead that came in on `day` or converted on `day` (IST), one row per lead and tag."""
    # Function-nte ULLIL import: psycopg2 DATA_SOURCE=database-nu maathram venam, Metabase upayogikkunnavar install
    # cheyyenda. (Lazy import - "imports mukalil" ennathinu manapoorvam ulla exception.)
    import psycopg2  # only needed for DATA_SOURCE=database

    conn = psycopg2.connect(**settings.db)
    try:
        # Defence in depth: bug ulla query-kku polum CRM data maattaan pattilla.
        conn.set_session(readonly=True)  # the bot never writes
        with conn.cursor() as cur:
            cur.execute(DAY_SQL, {"portal_id": settings.portal_id, "day": day})
            rows = cur.fetchall()
    # `finally` query jayichaalum error vannaalum odum - connection eppozhum close aakum (leak illa).
    finally:
        conn.close()

    df = pd.DataFrame(rows, columns=COLUMNS)
    df["lead_time"] = pd.to_datetime(df["lead_time"])
    df["converted_time"] = pd.to_datetime(df["converted_time"])
    return df


# Divasathe rows randaayi pirikkunnu: (a) vanna leads, (b) nadanna first trades - randum cut-off-nu munpu
# maathram; `hour` column cherkkunnu, appol per-hour count oru simple filter aakum.
def split_window(df: pd.DataFrame, day: date, cutoff: datetime, exclude_tag: str):
    """Today's leads and today's conversions, both before the cutoff, with an `hour` column."""
    # Boolean mask: oro row-num True/False ulla Series. & = element-wise AND (Python-nte `and` Series-il work aakilla).
    # & == -inekkaal munpu bind aakunnathu kondu brackets nirbandham.
    lead_mask = (df["lead_time"].dt.date == day) & (df["lead_time"] < cutoff)
    # .copy() → adutha line-il hour column cherkkumbol pandas SettingWithCopyWarning varaathirikkaan.
    leads = df.loc[lead_mask].copy()
    leads["hour"] = leads["lead_time"].dt.hour

    conv_mask = ((df["converted_time"].dt.date == day)
                 & (df["converted_time"] < cutoff)
                 & (df["closure_reason"] == "converted"))
    if exclude_tag:
        # SQL "tag IS DISTINCT FROM ...": a missing tag is kept.
        # .ne() = "not equal". NaN (tag illa) um "not equal" aanu, athukondu tag illaatha leads ULPEDUM - SQL-ile
        # `IS DISTINCT FROM` pole, original Metabase question-il ullathu athaanu.
        conv_mask &= df["tag"].ne(exclude_tag)
    conv = df.loc[conv_mask].copy()
    conv["hour"] = conv["converted_time"].dt.hour
    return leads, conv


# Oru time slot count cheyyunnu. nunique() DISTINCT values ennum - randu rows (randu tags) ulla oru client
# oru first trade maathram. NaN ids ennilla, SQL-ile COUNT(DISTINCT ...) pole.
def count_hours(leads: pd.DataFrame, conv: pd.DataFrame, start: int, end: int) -> list:
    """[first trades, sales, pull back, unknown, leads] for IST hours start <= h < end."""
    lead_rows = leads[(leads["hour"] >= start) & (leads["hour"] < end)]
    conv_rows = conv[(conv["hour"] >= start) & (conv["hour"] < end)]
    referrals = conv_rows[conv_rows["lead_source_1"] == REFERRAL_SOURCE]

    first_trades = conv_rows["zynixx_client_id"].nunique()      # NULL ids are not counted, as in SQL
    referral_total = referrals["zynixx_client_id"].nunique()
    pullback = referrals.loc[referrals["pool"] == "Pullback", "zynixx_client_id"].nunique()
    sales = referrals.loc[referrals["pool"] == "Sales", "zynixx_client_id"].nunique()
    # Unknown kuracheduthu kittunnu - moonnu referral columns eppozhum referral total-nu thulyam.
    unknown = referral_total - (pullback + sales)
    total_leads = lead_rows["lead_id"].nunique()
    return [first_trades, sales, pullback, unknown, total_leads]


# 24 hourly rows undaakkunnu. Dict comprehension {h: ... for h in range(24)} oru line-il.
def hourly_from_database(settings: Settings, day: date, cutoff: datetime):
    df = fetch_day(settings, day)
    leads, conv = split_window(df, day, cutoff, settings.exclude_tag)
    hourly = {h: count_hours(leads, conv, h, h + 1) for h in range(24)}
    # "Total converted lead (today)" = innu convert aayi, innu thanne vannathu.
    from_today = conv[(conv["lead_time"].dt.date == day) & (conv["lead_time"] < cutoff)]
    return hourly, from_today["zynixx_client_id"].nunique()


# Centric tables (database centric-crm) and the Metabase field ids used below.
# Structured queries only: they work for accounts that aren't allowed to run SQL.
# MBQL tables-um columns-um NUMBER id vechaanu, peru vechalla. Ee ids Metabase data browser-il ninnu.
# Tuple unpacking - 7 constants oru line-il.
T_LEADS, T_CTP, T_SOURCES, T_USER_ROLES, T_ROLES, T_TAG_ASSIGN, T_TAGS = 2246, 813, 2256, 823, 830, 2776, 2244
# Vaayikkaan pattunna perukal → Metabase field ids. Metabase re-sync cheythu ids maariyaal ee dict maathram maattiyaal mathi.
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


# MBQL field reference undaakkunnu. Alias koduthaal JOIN cheytha table-nte column.
# Itharam cheriya helper functions neenda query definitions-ile repetition-um typos-um kurakkunnu.
def fld(name, alias=None):
    return ["field", F[name], {"join-alias": alias} if alias else None]


# Role perukal → team. Checks-nte ORDER pradhaanam (SQL CASE-nte athe order): "Sales" um "RM" um ulla aal Sales.
# Note: "SM" vere vaakkukalude ullilum match aakum - Metabase model-umaayi numbers match aakaan manapoorvam angane thanne.
def pool_from_roles(roles: str) -> str:
    """Same order as the CASE in the Leads_Analysis model."""
    if not roles:
        return "Unknown"
    for word, pool in (("Sales", "Sales"), ("SM", "Sales"), ("Retention", "Pullback"),
                       ("RM", "Pullback"), ("Quality", "Quality")):
        if word in roles:
            return pool
    return "Unknown"


# utc=True: timestamps UTC aayi edukkum; errors="coerce": vaayikkaan pattaathathu NaT aakum, crash illa;
# tz_localize(None) timezone label kalayunnu - plain IST datetimes-umaayi compare cheyyaan.
def to_ist(series: pd.Series) -> pd.Series:
    """Metabase timestamps (any offset) -> naive IST times, like 'AT TIME ZONE Asia/Kolkata'."""
    return pd.to_datetime(series, utc=True, errors="coerce").dt.tz_convert(IST).dt.tz_localize(None)


# Pazhaya call sites work aakaan vendi ulla cheriya wrapper.
def fetch_day_metabase(settings: Settings, mb: "Metabase", day: date) -> pd.DataFrame:
    return fetch_range_metabase(settings, mb, day, day)


# CACHE. Lock → "dict vaayikkal/maattal" oru samayam oru thread maathram - illenkil randu threads ore
# samayam _DATA ezhuthi kedaakkaam.
_CACHE_LOCK = threading.Lock()
_DATA = {}                       # (kind, first day, last day) -> (time.time() fetched, IST time fetched, rows)
# threading.local(): oro thread-num swantham _NOTE.stale_as_of - oraalude "data pazhayathaanu" note ore
# samayam odunna vere aalude reply-il varilla.
_NOTE = threading.local()        # per thread: when an answer used an older copy, its time (else None)
STALE_LIMIT = 3 * 3600           # use a copy up to 3 hours old when Metabase can't be reached


# Expiry-oode ulla memoisation ("cache-aside"). `fetch` oru FUNCTION aanu (saadhaarana lambda) - venamenkil
# maathram vilikkum. Gunangal: vegam marupadi, database load kuravu, Metabase down aayaalum work aakum.
def cached(key, ttl: int, fetch, force: bool = False) -> pd.DataFrame:
    """fetch() through a kept copy.

    - a copy younger than ttl seconds is used as it is (no Metabase call)
    - otherwise Metabase is asked; if that fails, the last good copy (up to 3 hours old) is used and its time
      is noted in _NOTE.stale_as_of, so the reply can say "data from 07:45 PM"."""
    _NOTE.stale_as_of = None
    with _CACHE_LOCK:
        hit = _DATA.get(key)
    # Mathiyaaya puthiyathaanel oru COPY tharunnu - vilichavar DataFrame maattiyaalum cache-ile copy kedaakilla.
    if hit and not force and time.time() - hit[0] < ttl:
        log.info("%s %s to %s from the kept copy (%.0fs old)", *key, time.time() - hit[0])
        return hit[2].copy()
    try:
        df = fetch()
    # Metabase pottu: STALE_LIMIT-il kuravu praayamulla avasaana nalla copy undel athu tharum, samayam
    # ormikkum (reply-il "data from 07:45 PM"). Illel re-raise (verum `raise` original traceback sookshikkum).
    except RuntimeError as exc:
        if hit and time.time() - hit[0] < STALE_LIMIT:
            log.warning("Metabase not reachable (%s); using the copy from %s", exc, f"{hit[1]:%I:%M %p}")
            _NOTE.stale_as_of = hit[1]
            return hit[2].copy()
        raise
    with _CACHE_LOCK:
        # Monotonic alla, time.time() (wall clock) - restart kazhinju disk-il ninnu load cheyyumbozhum praayam sheriyaakum.
        _DATA[key] = (time.time(), datetime.now(IST), df)
        # AADYAM list undaakki, PINNE delete: dict-iloode pokumbol athil ninnu delete cheythaal RuntimeError.
        for old in [k for k, (t, _, _) in _DATA.items() if time.time() - t > KEEP_LIMIT]:
            del _DATA[old]
    # Oro update kazhinjum disk-il ezhuthunnu - restart aayaal onnum nashtamaakilla.
    save_cache()
    return df.copy()


# Cache-nte disk copy.
CACHE_FILE = BASE_DIR / "cache" / "data_cache.pkl"
KEEP_LIMIT = 7 * 3600            # copies older than this are dropped (past days are reused for 6 hours)
_SAVE_LOCK = threading.Lock()


# Lock-nullil snapshot (vegam), pinne lock-nu purathu ezhuthunnu (slow I/O) - mattu threads block aakilla.
def save_cache():
    """Write the kept copies to disk, so after a restart the bot answers from them without asking Metabase."""
    try:
        with _CACHE_LOCK:
            snapshot = dict(_DATA)
        with _SAVE_LOCK:
            CACHE_FILE.parent.mkdir(exist_ok=True)
            tmp = CACHE_FILE.with_suffix(".tmp")
            with open(tmp, "wb") as f:
                pickle.dump(snapshot, f)
            # Atomic write pattern: temp file ezhuthi, pinne rename. Ezhuthunnathinte idayil crash aayaal pazhaya file
            # nilanilkkum - paathi ezhuthiya, load aakaatha file undaakilla.
            tmp.replace(CACHE_FILE)            # swap in one step: a crash never leaves half a file
    except Exception as exc:
        log.warning("Could not save the data cache: %s", exc)


# save_cache-nte thirichu; pazhaya entries skip. Enthu error vannaalum kaali cache-il thudangum - cache oru
# optimisation maathram, athu bot-ne nirthaan paadilla.
def load_cache():
    """Read the copies saved by an earlier run (skips anything older than KEEP_LIMIT)."""
    if not CACHE_FILE.exists():
        return
    try:
        with open(CACHE_FILE, "rb") as f:
            saved = pickle.load(f)
    except Exception as exc:
        log.warning("Could not read the saved data cache (%s); starting empty", exc)
        return
    fresh = {k: v for k, v in saved.items() if time.time() - v[0] < KEEP_LIMIT}
    with _CACHE_LOCK:
        _DATA.update(fresh)
    log.info("Loaded %d saved data copies from %s", len(fresh), CACHE_FILE.name)


# getattr(obj, name, default) - ee thread note set cheythittillenkil AttributeError varaathirikkaan.
def stale_note() -> str:
    """' · data from 07:45 PM (Metabase not reachable)' when the last fetch used an older copy, else ''."""
    when = getattr(_NOTE, "stale_as_of", None)
    return f" · data from {when:%I:%M %p} (Metabase not reachable)" if when else ""
# Pazhaya version-nte baaki - upayogikkunnilla (improvements nokkuka).
_CACHE = {}                      # (first day, last day) -> (time fetched, rows)


# Lead data-yude cache front door: innathe data maarum - 5 min; pazhaya divasangal maarilla - 6 mani.
def fetch_range_metabase(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Cached front door to _fetch_range_metabase.

    The same period asked again soon is answered from memory: for 60 seconds when the period includes
    today (new leads keep coming), for 30 minutes when it is all in the past."""
    today = datetime.now(IST).date()
    ttl = 300 if last_day >= today else 6 * 3600
    return cached(("leads", first_day, last_day), ttl,
                  lambda: _fetch_range_metabase(settings, mb, first_day, last_day))


# IST divasangal first..last-nte leads ORU structured query + randu cheriya lookups vechu edukkunnu,
# pinne Leads_Analysis rules pandas-il.
def _fetch_range_metabase(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Rows like fetch_day() (one per lead and tag) for IST days first_day..last_day, plus lead_source_2."""
    # IST arddharaathri = UTC munpathe divasam 18:30. Window UTC aakkiyaal DATABASE thanne rows filter cheyyum
    # (vegam, cheriya transfer) - ellaam download cheythu Python-il filter cheyyenda.
    start_utc = datetime.combine(first_day, datetime.min.time()) - timedelta(hours=5, minutes=30)
    end_utc = datetime.combine(last_day + timedelta(days=1), datetime.min.time()) - timedelta(hours=5, minutes=30)
    # "between" randu attavum ulpedum, athukondu end 1 second pinnottu - adutha divasathe 00:00:00 rows ennaathirikkaan.
    window = [start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
              (end_utc - timedelta(seconds=1)).strftime("%Y-%m-%dT%H:%M:%SZ")]

    # 1. Leads on the portal that came in, converted or first-traded today (UTC window = IST day)
    leads = mb.run_query(T_LEADS, {
        "fields": [fld(k) for k in ("lead_id", "date_of_lead", "converted_at", "closure_reason",
                                    "source_two_id", "follow_up_owner_id", "customer_id")],
        "filter": ["and",
                   ["=", fld("portal_id"), settings.portal_id],
                   ["is-null", fld("deleted_at")],
                   # Lead relevant aakunnathu: window-il vannu, ALLENKIL convert aayi, ALLENKIL first trade cheythu - moonnil ethelum.
                   ["or",
                    ["between", fld("date_of_lead"), *window],
                    ["between", fld("converted_at"), *window],
                    ["between", fld("first_trade_date", "ctp"), *window]]],
        # LEFT joins → trading profile / source illaatha leads-um nilkkum (inner join aanel apratyakshamaakum).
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
        "follow_up_owner_id", "customer_id", "zynixx_client_id", "ctp_arc_client_id", "first_trade_date",
        "source_2_name", "source_1_name"])
    if leads.empty:
        return pd.DataFrame(columns=COLUMNS + ["lead_source_2", "customer_id"])

    # 2. Pool from the follow-up owner's roles, and 3. tags - both asked at the same time
    # Set comprehension duplicates kalayunnu; sorted() request eppozhum ore pole aakkunnu.
    owners = sorted({o for o in leads["follow_up_owner_id"].dropna()})
    # Roles query-um tags query-um ore samayam - total samayam randinteyum koottal alla, slow aaya onninte maathram.
    # `with` block randum theerunnavare kaathirunnu pool adakkum.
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
    # Oro user-nteyum roles oru string aakkunnu ("Centric RM, Sales") - SQL-ile string_agg pole.
    roles_of = roles.dropna().groupby("user_id")["role_name"].agg(", ".join).to_dict()

    df = leads.copy()
    # converted time: first trade date when there's no ARC client id, otherwise the lead's converted_at
    # Series.where(cond, other): ARC client id ILLAATHIDATHU first trade date, allenkil converted_at - model-nte
    # CASE rule, vectorised (rows-iloode Python loop illa).
    df["converted_time"] = to_ist(df["first_trade_date"].where(df["ctp_arc_client_id"].isna(), df["converted_at"]))
    df["lead_time"] = to_ist(df["date_of_lead"])
    # SQL: CASE WHEN s2.name IS NULL THEN 'Unknown' ELSE s2.name END
    df["lead_source_1"] = df["source_1_name"].fillna("Unknown").replace("", "Unknown")
    df["lead_source_2"] = df["source_2_name"].fillna("Unknown").replace("", "Unknown")
    df["pool"] = df["follow_up_owner_id"].map(lambda o: pool_from_roles(roles_of.get(o)))
    # Oro lead-num tag-num oru row, SQL model pole - randu tags ulla lead randu thavana varum. Athukondaanu counts
    # rows ennaathe ids-nte nunique() upayogikkunnathu.
    df = df.merge(tags, on="lead_id", how="left")
    df = df.drop_duplicates(subset=["lead_id", "zynixx_client_id", "tag"])
    return df[COLUMNS + ["lead_source_2", "customer_id"]]


# Program muzhuvanum oru shared logged-in Metabase object (avashyam varumbol undaakkunna singleton).
_MB_LOCK = threading.Lock()
_MB = None


# `global _MB` → function module-level variable maattaan. Lock → randu threads ore samayam login cheyyilla.
# Return type "Metabase" quotes-il (forward reference) - ivide doshamilla.
def get_metabase(settings: Settings) -> "Metabase":
    """One logged-in Metabase connection, shared by every report (saves a login per request)."""
    global _MB
    with _MB_LOCK:
        if _MB is None:
            _MB = Metabase(settings)
        return _MB


# hourly_from_database-nte athe output, Metabase data-yil ninnu: randum build_report()-ilekku.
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
# Oru hourly picture-nte data. rows-il None = "aa mani-kkoor ethiyittilla" (blank cells).
class Report:
    day: date
    cutoff: datetime                 # IST, naive; data is counted strictly before this
    rows: list                       # [(label, [first, sales, pullback, unknown, leads] or None)]
    totals: list                     # [first, sales, pullback, unknown, leads]
    converted_today: int


# 24 hourly counts snapshot-nte rows aakki group cheythu totals kanakkaakkunnu.
def build_report(hourly: dict, converted_today: int, day: date, cutoff: datetime) -> Report:
    """Group the hourly counts into the snapshot's rows; hours from the cutoff on stay blank."""
    # timedelta / timedelta = float - ivide: divasathile ethra muzhuvan mani-kkoor report aayi.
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
            # zip randu lists-ile 5 numbers jodi aakkunnu; comprehension sthaanam anusarichu koottunnu.
            # hourly.get(h, ZERO) → data illaatha mani-kkoorinu KeyError illa.
            values = [a + b for a, b in zip(values, hourly.get(h, ZERO))]
        rows.append((label, values))
        totals = [a + b for a, b in zip(totals, values)]

    return Report(day=day, cutoff=cutoff, rows=rows, totals=totals, converted_today=int(converted_today))


# --------------------------------------------------------------------------------------
# Picture
# --------------------------------------------------------------------------------------
# PICTURE SETTINGS. 2x-il varachu phone cherukkumbol high-density screens-il text sharp aayi irikkum.
SCALE = 2          # draw at 2x so the text stays sharp on phones
FONT_SIZE = 14
ROW_H = 24
PAD = 12
MARGIN = 10


# Pala folders-il pala fonts try cheyyum - ore code Windows, WSL, Linux-il odum. Onnum kittiyillel crash illaathe
# Pillow default font.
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


# Hourly table cell-cell aayi varakkunnu, Excel style.
def render_png(report: Report, path: Path) -> Path:
    s = SCALE
    regular = load_font(False, FONT_SIZE * s)
    bold = load_font(True, FONT_SIZE * s)
    row_h = ROW_H * s

    # Text-nte veethi pixels-il alakkunnu - columns ettavum neelamulla value-nu anusarichu.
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

    # Ullile helper: oru box + naduvil text; c0..c1 → oru cell pala columns-il (merged cells).
    def cell(c0, c1, y, text, fill, font):
        """Draw one cell spanning columns c0..c1 (inclusive) on the row starting at y."""
        x0, x1 = xs[c0], xs[c1 + 1]
        draw.rectangle([x0, y, x1, y + row_h], fill=fill, outline=BLACK, width=line)
        if text:
            draw.text(((x0 + x1) / 2, y + row_h / 2), text, font=font, fill=BLACK, anchor="mm")

    last = len(HEADERS) - 1
    y = MARGIN * s
    # ; vechu oru line-il randu statements - allowed, saadhaarana ozhivaakkunnu; ivide oro table row-um oru line aakkaan.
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
# TELEGRAM. Ella Bot API calls-um (sendMessage, sendPhoto, getFile...) ore URL pattern-ilekku oru POST - athukondu
# oru function ellaam handle cheyyunnu, 10s kazhinju oru retry-oode.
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
                    # Aadyathe try photo file avasaanam vare vaayichu kazhinju; thudakkathilekku pokiyillel retry 0 bytes upload cheyyum.
                    f.seek(0)


# /deleteprevious-nu oro chat-ileyum avasaana hourly message id - restart kazhinjum nilkkaan disk-il.
LAST_REPORT_FILE = BASE_DIR / "last_hourly_report.json"


_REPORT_FILE_LOCK = threading.Lock()


# Public wrapper lock edukkunnu; _ version pani cheyyunnu. Randu threads ore samayam JSON ezhuthilla.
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


# /deleteprevious: saved id vaayichu, Telegram-ine kondu delete cheyyichu, marakkunnu. Oro failure-num swantham reply.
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


# `with open(...) as f` upload pottiyaalum file swayam close aakum.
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


# Owner-nte chat-ilekku error alerts. Ithu pottiyaal log maathram - error handler orikkalum bot-ne crash
# aakkaruthu. text[:4000] → Telegram-nte 4,096 akshara limit.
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
# /help message. {tag} pinne .format() vechu nirakkum. Triple quotes = pala lines ulla string.
HELP_TEXT = """<b>Lead bot commands</b>
/sources [period] – leads and conversions by Lead Source 1
/sourcedetail [period] – the same, by Lead Source 1 › Lead Source 2
/conversions [date] – conversions by lead source (Total / Pullback / Sales / Unknown), yesterday by default; posted to the group every day at 9:10 AM
/leadsummary [date] – leads, half / full sign-ups, actual / aggregated / 1YT conversions by lead source (yesterday by default; also posted at 9:10 AM)
/hourly [date] – the hourly table (today: up to the last full hour)
/deleteprevious – delete the most recently posted hourly report
/dispositions – Pullback tag violations: customers who had a connected call but whose tag is blank. Pick the period with buttons, then tap a CRE for their client ids (or type /dispositions Anushka yesterday)
/sop – Pullback SOP report (P1–P4 by TL and CRE, picture + Excel) from Metabase; /sop fresh pulls the data again. Or send the Centric customer export CSV (in a group, with /sop as the caption)
/ask [question] – ask in plain words, e.g. /ask META6 conversion this month
In a private chat with the bot you can just type the question.

<b>Periods</b>: today (default), yesterday, mtd, lastmonth, 2026-12-10, 2026-12 (a month), or two dates: 2026-12-01 2026-12-10

<b>Columns</b>
Leads – leads that came in during the period
Conv – actual conversion: leads that converted on the same date they came in · Conv% – Conv ÷ Leads
AllFT – aggregated conversion: all first trades in the period, whatever date the lead came in
OldP – first trades from leads tagged "{tag}" (kept out of Conv and AllFT)"""

# setMyCommands vazhi Telegram-nu - "/" type cheyyumbol users-nu command menu kaanaam.
BOT_COMMANDS = [
    {"command": "sources", "description": "Leads & conversions by lead source (e.g. /sources yesterday)"},
    {"command": "sourcedetail", "description": "By lead source 1 and 2"},
    {"command": "hourly", "description": "Hourly lead table (e.g. /hourly 2026-12-11)"},
    {"command": "conversions", "description": "Yesterday's conversions by lead source (e.g. /conversions 2026-12-13)"},
    {"command": "leadsummary", "description": "Leads, sign-ups and conversions by source (e.g. /leadsummary today)"},
    {"command": "deleteprevious", "description": "Delete the most recently posted hourly report"},
    {"command": "dispositions", "description": "Pullback: connected customers with a blank tag (e.g. /dispositions Anushka)"},
    {"command": "sop", "description": "Pullback SOP report (P1–P4 by TL and CRE, Excel) from Metabase"},
    {"command": "ask", "description": "Ask in plain words (e.g. /ask leads yesterday?)"},
    {"command": "help", "description": "How to use the bot"},
]


# Pala date formats try cheyyum; aadyam parse aakunnathu jayikkum (try/except control flow aayi - Pythonic,
# "permission chodikkunnathilum eluppam kshama chodikkal"). User-nu manassilaakunna ValueError.
def parse_day(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"I don't understand the date '{text}'. Use 2026-12-10 or 10-12-2026.")


# Command-nte shesham ulla vaakkukal → (first day, last day, label). Tuple return cheyyunnathu kondu
# first, last, label = parse_period(...) ennu unpack cheyyaam. min(last, today) → bhaavi chodikkaan pattilla.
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


# /sources calculation. Oro column-um source-wise distinct count; definitions team-nte metrics thanne
# (Conv = same-date conversion, AllFT = ella first trades, OldP = Old Portal tag, mattullavayil ninnu ozhivaakki).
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
        # Lead ids-nte set → `.isin()` vegam aakum; aa tag ulla row maathramalla, lead muzhuvan (ella tag rows-um) ozhivaakum.
        old_ids = set(conv_any.loc[conv_any["tag"] == exclude_tag, "lead_id"])
        old = conv_any[conv_any["lead_id"].isin(old_ids)]
        conv = conv_any[~conv_any["lead_id"].isin(old_ids)]
    else:
        old, conv = conv_any.iloc[0:0], conv_any
    # actual conversion: the lead came in and converted on the same date
    from_leads = conv[(conv["lead_time"] >= start) & (conv["lead_time"] < end)
                      & (conv["lead_time"].dt.date == conv["converted_time"].dt.date)]

    # groupby(by)[col].nunique(): source-wise distinct ids. pd.concat(axis=1) naalu results source anusarichu
    # nirathunnu; fillna(0) oru column-il illaatha sources nirakkunnu.
    def per(frame, col):
        return frame.groupby(by)[col].nunique()

    table = pd.concat([per(in_leads, "lead_id").rename("Leads"),
                       per(from_leads, "zynixx_client_id").rename("Conv"),
                       per(conv, "zynixx_client_id").rename("AllFT"),
                       per(old, "zynixx_client_id").rename("OldP")], axis=1).fillna(0).astype(int)
    table = table[(table != 0).any(axis=1)].sort_values(["Leads", "AllFT"], ascending=False)
    # The total counts each lead / client once, even if it shows under two sources
    # DataFrame.attrs: extra info-kku oru dict. Oru client randu sources-il varaam - column koottiyaal double count
    # aakum, athukondu total prathyekam kanakkaakkunnu.
    table.attrs["total"] = (in_leads["lead_id"].nunique(), from_leads["zynixx_client_id"].nunique(),
                            conv["zynixx_client_id"].nunique(), old["zynixx_client_id"].nunique())
    return table


# Telegram-nu monospace text tables (<pre> columns align aakkum); neenda tables Telegram size limit-nu thaazhe
# pala messages aayi pirikkunnu.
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


# Purathekku pokunna ELLA messages-num ORU function. chat_id=None = "test mode": ayakkaathe print - ella commands-um
# Telegram illaathe terminal-il (--ask) test cheyyaam.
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
# DISPOSITION CHECK tables. F.update() avayude field ids fld() upayogikkunna athe dict-il cherkkunnu.
T_CALL_LOGS, T_CUSTOMER_TAGS, T_TAG_NAMES, T_USER_PROFILES = 802, 807, 821, 808
F.update({
    "cl_id": 10138, "cl_customer_id": 10140, "cl_agent_id": 10141, "cl_status": 10144,
    "cl_started_at": 10146, "cl_answered_at": 10147, "cl_ended_at": 10148, "cl_duration": 10149,
    "cl_portal_id": 16370, "cl_lead_id": 18283,
    "ct_customer_id": 10207, "ct_tag_id": 10208, "ct_assigned_at": 10209,
    "tn_id": 10417, "tn_name": 10419,
    "up_user_id": 10466, "up_full_name": 10467,
})
# Grace period: ippo theernna call-nu CRE ippozhum disposition thiranjedukkukayaavum.
SKIP_RECENT_MINUTES = 15


# Cache front door (innathekku 5 min, pazhaya divasangalkku 6 mani).
def fetch_missed_dispositions(settings: Settings, mb: "Metabase", first_day: date, last_day: date) -> pd.DataFrame:
    """Kept-copy front door to _fetch_missed_dispositions (2 minutes for today, 30 minutes for past days)."""
    ttl = 300 if last_day >= datetime.now(IST).date() else 6 * 3600
    return cached(("tag violations", first_day, last_day), ttl,
                  lambda: _fetch_missed_dispositions(settings, mb, first_day, last_day))


# Rule: period-il CONNECTED call (edutthu, talk > 0s) undaaya, oru tag-um illaatha Pullback customer = violation.
# Oro customer-um oru thavana, avarude avasaana connected call-nte CRE-kku.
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
    # sort + drop_duplicates(keep="last") = "oro call-num ettavum puthiya tag" - common pandas idiom.
    calls = (calls.sort_values("tag_set_utc", na_position="first")
                  .drop_duplicates("call_id", keep="last"))
    ended = pd.to_datetime(calls["ended_at"], utc=True, errors="coerce")
    # 15-minute grace period apply cheyyunnu.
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
    # Oro customer-num oru row: avasaana connected call aanu violation ethu CRE-kku ennu theerumaanikkunnathu.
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


# Buttons-nu cheriya text - Telegram callback_data 64 bytes-il othukkanam.
def period_key(first: date, last: date) -> str:
    """Compact period for a button: '2026-12-07_2026-12-13' or '2026-12-14'."""
    return f"{first:%Y-%m-%d}" if first == last else f"{first:%Y-%m-%d}_{last:%Y-%m-%d}"


# re.compile import samayathu oru thavana: oro call-ilum pattern compile cheyyunnathilum vegam. re.I = capital nokkilla.
PERIOD_WORD = re.compile(r"^(today|yesterday|mtd|lastmonth|\d{4}-\d{2}(-\d{2})?|\d{1,2}[-/]\d{1,2}[-/]\d{4})$", re.I)


# Mukalile regex vechu "Anushka yesterday" → peru + period vaakkukal.
def split_agent_and_period(args: list):
    """'/dispositions Anushka yesterday' -> ('Anushka', ['yesterday'])."""
    period = [a for a in args if PERIOD_WORD.match(a)]
    name = " ".join(a for a in args if not PERIOD_WORD.match(a)).strip()
    return name, period


# Aadyam exact match; illel "contains" - "anu" "Anushka"-ye kandupidikkum. `a or b` → a kaali aanel b.
def pick_agent(missed: pd.DataFrame, name: str):
    """The rows for the CRE whose name matches `name` (case-insensitive part of the name)."""
    names = sorted(missed["agent"].unique())
    hits = [n for n in names if n.lower() == name.lower()] or [n for n in names if name.lower() in n.lower()]
    return hits


# Inline keyboard-nu (label, key) rows. 64-byte limit-nu keys cheruthaakki.
PERIOD_BUTTONS = [[("Today", "today"), ("Yesterday", "yesterday")],
                  [("This week", "thisweek"), ("Last week", "lastweek")],
                  [("This month", "mtd"), ("Last month", "lastmonth")],
                  [("Another date…", "other")]]


# Button KAANICHAPPOL alla, PRESS cheyyumbol kanakkaakkunnu - divasangal kazhinjaalum "This week" sheriyaakum.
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


# Oro CRE-kkum oru button (max 24). len(data.encode()) BYTES alakkunnu, aksharangalalla - English allaatha
# aksharangal kooduthal bytes edukkum. Phone screen-nu oru row-il 2 buttons.
def cre_buttons(missed: pd.DataFrame, period_key: str) -> list:
    """One button per CRE with missed dispositions: tap to see their client ids."""
    rows = []
    for agent, n in missed.groupby("agent").size().sort_values(ascending=False).head(24).items():
        data = f"dispo|{period_key}|{agent}"
        if len(data.encode()) <= 64:                         # Telegram's limit for button data
            rows.append((f"{agent} ({n})", data))
    return [rows[i:i + 2] for i in range(0, len(rows), 2)]


# Report → messages → avasaana message-il maathram CRE buttons.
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


# Inline buttons-nte ROUTER: callback_data-yude aadya bhaagam ("sopc", "sop", "dispo") enthu odikkanam ennu parayum.
# "|".join(parts[3:]) → peru-ilum "|" undenkil athu thirike undaakkunnu.
def handle_button(settings: Settings, chat_id: str, message_id: int, data: str):
    """A button was pressed under one of the bot's messages."""
    parts = data.split("|")
    if parts[0] == "sopc" and len(parts) >= 4:             # a CRE button under a TL's picture
        try:
            run_sop_cre(settings, chat_id, parts[1], parts[2], "|".join(parts[3:]))
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
        return
    if parts[0] == "sop" and len(parts) >= 3:              # a TL button under the SOP picture
        try:
            run_sop_tl(settings, chat_id, parts[1], "|".join(parts[2:]))
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
        return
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


# Request parse cheythu, 31 divasathil othukki (database-ne samrakshikkaan), data edukkunnu.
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


# Telegram text: totals-oode heading, pinne CRE-wise counts allenkil oru CRE-yude client ids.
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


# Athe data AI-kku plain text aayi - AI ee facts maathram aavarthikkaam, numbers undaakkaruthu.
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


# --------------------------------------------------------------------------------------
# Yesterday's conversions (/conversions, and posted to the group every day at DAILY_CONVERSIONS_AT)
#
# Same rules as the saved Metabase question #2872 "yesterday Conversions" (Sahil / telegram reports):
#   leads on the Tradex portal, not deleted, closure reason 'converted', tag IS DISTINCT FROM 'Old Portal_1YT',
#   converted on the given IST day (converted time = first trade date, or converted_at for ARC clients),
#   counted as distinct zynixx_client_id per Lead Source 1, split by the follow-up owner's pool.
# --------------------------------------------------------------------------------------
# CONVERSIONS REPORT - Metabase question #2872-nte athe rules.
CONV_HEADERS = ["lead_source", "Total_Conversion", "Pullback Conversion", "Sales Conversion", "Unknown conversion"]


# Lead source-wise distinct converted clients, total + team (pool) anusarichu.
def conversions_table(df: pd.DataFrame, day: date, exclude_tag: str) -> pd.DataFrame:
    """Rows: lead sources (A-Z). Columns: the four counts of CONV_HEADERS."""
    start = datetime.combine(day, datetime.min.time())
    end = start + timedelta(days=1)
    c = df[(df["closure_reason"] == "converted") & (df["converted_time"] >= start) & (df["converted_time"] < end)]
    if exclude_tag:
        c = c[c["tag"].ne(exclude_tag)]                       # SQL: tag IS DISTINCT FROM 'Old Portal_1YT'

    def per_source(rows):
        return rows.groupby("lead_source_1")["zynixx_client_id"].nunique()

    table = pd.concat([per_source(c).rename(CONV_HEADERS[1]),
                       per_source(c[c["pool"] == "Pullback"]).rename(CONV_HEADERS[2]),
                       per_source(c[c["pool"] == "Sales"]).rename(CONV_HEADERS[3]),
                       per_source(c[c["pool"] == "Unknown"]).rename(CONV_HEADERS[4])], axis=1)
    table = table.fillna(0).astype(int)
    # key= capital nokkaathe sort ("meta" "Meta"-yude aduthu). lambda = peru illaatha cheriya function.
    return table.sort_index(key=lambda s: s.str.lower())


# --------------------------------------------------------------------------------------
# A styled table picture, shared by the daily reports. Each report passes its own colours.
# --------------------------------------------------------------------------------------
# Colour themes dicts aayi: ore drawing function vere vere colour reports undaakkum.
NAVY_STYLE = {"title": "#1F3864", "sub": "#C9D6E8", "head": "#2E75B6", "zebra": "#EEF4FB",
              "total": "#D6E4F5", "grid": "#C9D6E8", "rule": "#1F3864"}
PLUM_STYLE = {"title": "#3B1F5C", "sub": "#D9CCEA", "head": "#7A4FA8", "zebra": "#F5F0FB",
              "total": "#E6DAF3", "grid": "#DCCFEB", "rule": "#3B1F5C"}


# Conversions, lead summary, SOP pictures-nu ulla generic "pretty card" table. Oru function, pala reports -
# DRY principle (Don't Repeat Yourself).
def render_table_png(path: Path, title: str, subtitle: str, headers: list, body: list, totals: list,
                     style: dict, bold_cols=(1,), underline: dict = None) -> Path:
    """A rounded card: coloured title bar, header band, zebra rows, totals band. body/totals: lists of strings."""
    INK, SOFT, WHITE_TXT = "#1B2A41", "#5B6B82", "#FFFFFF"
    s = SCALE
    regular, bold = load_font(False, FONT_SIZE * s), load_font(True, FONT_SIZE * s)
    title_font, small = load_font(True, int(FONT_SIZE * 1.35) * s), load_font(False, int(FONT_SIZE * 0.95) * s)
    row_h, head_h, title_h = ROW_H * s, int(ROW_H * 1.35) * s, int(ROW_H * 2.4) * s

    def text_w(text, font):
        left, _, right, _ = font.getbbox(text)
        return right - left

    widths = [max([text_w(r[i], bold if i in bold_cols else regular) for r in body]
                  + [text_w(headers[i], bold), text_w(totals[i], bold), (150 if i == 0 else 70) * s]) + 3 * PAD * s
              for i in range(len(headers))]
    margin = 2 * MARGIN * s
    width = sum(widths) + 2 * margin
    height = title_h + head_h + max(len(body), 1) * row_h + row_h + 2 * margin
    width = max(width, text_w(subtitle, small) + 4 * PAD * s + 2 * margin)
    img = Image.new("RGB", (width, height), "#FFFFFF")
    draw = ImageDraw.Draw(img)
    xs = [margin]
    for w in widths:
        xs.append(xs[-1] + w)
    xs[-1] = width - margin                      # stretch the last column if the subtitle is wider
    left, right = xs[0], xs[-1]

    def write(i, y, h, text, font, fill, align):
        x0, x1 = xs[i], xs[i + 1]
        tw = text_w(text, font)
        x = x0 + 1.5 * PAD * s if align == "left" else x1 - 1.5 * PAD * s - tw
        draw.text((x, y + h / 2), text, fill=fill, font=font, anchor="lm")

    y = margin
    draw.rounded_rectangle([left, y, right, y + title_h + head_h], radius=10 * s, fill=style["title"])
    draw.text((left + 1.5 * PAD * s, y + title_h * 0.36), title, fill=WHITE_TXT, font=title_font, anchor="lm")
    draw.text((left + 1.5 * PAD * s, y + title_h * 0.74), subtitle, fill=style["sub"], font=small, anchor="lm")
    y += title_h
    draw.rectangle([left, y, right, y + head_h], fill=style["head"])
    for i, h in enumerate(headers):
        write(i, y, head_h, h, bold, WHITE_TXT, "left" if i == 0 else "right")
    for i, colour in (underline or {}).items():
        draw.rectangle([xs[i + 1] - 1.5 * PAD * s - text_w(headers[i], bold), y + head_h - 4 * s,
                        xs[i + 1] - 1.5 * PAD * s, y + head_h - 2 * s], fill=colour)
    y += head_h
    if not body:
        draw.rectangle([left, y, right, y + row_h], fill=style["zebra"])
        write(0, y, row_h, "No data", regular, SOFT, "left")
        y += row_h
    for n, r in enumerate(body):
        draw.rectangle([left, y, right, y + row_h], fill=style["zebra"] if n % 2 else "#FFFFFF")
        for i, v in enumerate(r):
            write(i, y, row_h, v, bold if i in bold_cols else regular, SOFT if v == "0" else INK,
                  "left" if i == 0 else "right")
        draw.line([left, y + row_h, right, y + row_h], fill=style["grid"], width=max(1, s // 2))
        y += row_h
    draw.rounded_rectangle([left, y, right, y + row_h], radius=10 * s, fill=style["total"])
    draw.rectangle([left, y, right, y + row_h // 2], fill=style["total"])
    draw.line([left, y, right, y], fill=style["rule"], width=2 * s)
    for i, v in enumerate(totals):
        write(i, y, row_h, v, bold, style["rule"], "left" if i == 0 else "right")
    draw.rounded_rectangle([left, margin, right, y + row_h], radius=10 * s, outline=style["grid"], width=max(1, s))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


# Navy conversions picture; sherikkum innale aanel maathram title-il "Yesterday's".
def render_conversions_png(table: pd.DataFrame, day: date, path: Path) -> Path:
    """Yesterday's conversions: navy style."""
    yesterday = datetime.now(IST).date() - timedelta(days=1)
    body = [[str(src)] + [f"{v:,}" for v in r] for src, r in zip(table.index, table.values.tolist())]
    totals = ["Grand totals"] + [f"{int(table[c].sum()):,}" for c in CONV_HEADERS[1:]]
    return render_table_png(path, "Yesterday's Conversions" if day == yesterday else "Conversions",
                            f"{day:%A, %d %B %Y}  ·  by lead source",
                            ["Lead source", "Total", "Pullback", "Sales", "Unknown"], body, totals, NAVY_STYLE,
                            underline={2: "#7B4FA0", 3: "#2E8B57", 4: "#8A8A8A"})


# --------------------------------------------------------------------------------------
# Lead summary by source (/leadsummary, and posted with the daily 9:10 AM report)
#   total_leads           leads that came in on the IST day
#   half_sign_up          of those, leads with no customer account (leads.customer_id empty)
#   full_sign_up          of those, leads with a customer account
#   actual_convertion     of those, converted on the same day (tag not Old Portal_1YT), distinct clients
#   aggregated_conversion every conversion on the day, any lead date (tag not Old Portal_1YT), distinct clients
#   1 yt Conversion       conversions on the day from leads tagged Old Portal_1YT, distinct clients
# --------------------------------------------------------------------------------------
# LEAD SUMMARY columns (team ezhuthunna pole thanne, typos ulpede - avarude sheet-umaayi match aakaan).
SUMMARY_HEADERS = ["lead_source_1", "total_leads", "half_sign_up", "full_sign_up",
                   "actual_convertion", "aggregated_conversion", "1 yt Conversion"]


# Half sign-up = customer account illaatha lead (customer_id kaali); full = account ullathu.
def lead_summary_table(df: pd.DataFrame, day: date, exclude_tag: str) -> pd.DataFrame:
    start = datetime.combine(day, datetime.min.time())
    end = start + timedelta(days=1)
    leads = df[(df["lead_time"] >= start) & (df["lead_time"] < end)].drop_duplicates("lead_id")
    conv = df[(df["closure_reason"] == "converted") & (df["converted_time"] >= start) & (df["converted_time"] < end)]
    old_ids = set(conv.loc[conv["tag"] == exclude_tag, "lead_id"]) if exclude_tag else set()
    old = conv[conv["lead_id"].isin(old_ids)]
    conv = conv[~conv["lead_id"].isin(old_ids)]
    same_day = conv[(conv["lead_time"] >= start) & (conv["lead_time"] < end)]

    def per(rows, col):
        return rows.groupby("lead_source_1")[col].nunique()

    table = pd.concat([per(leads, "lead_id").rename("total_leads"),
                       per(leads[leads["customer_id"].isna()], "lead_id").rename("half_sign_up"),
                       per(leads[leads["customer_id"].notna()], "lead_id").rename("full_sign_up"),
                       per(same_day, "zynixx_client_id").rename("actual_convertion"),
                       per(conv, "zynixx_client_id").rename("aggregated_conversion"),
                       per(old, "zynixx_client_id").rename("1 yt Conversion")], axis=1)
    table = table.fillna(0).astype(int)
    return table.sort_index(key=lambda s: s.str.lower())


# Divasam theerumaanichu, data eduthu, table + purple picture, (table, png, caption) tharunnu.
def lead_summary_report(settings: Settings, args: list, now: datetime):
    """Returns (table, png, caption) for one IST day (yesterday by default)."""
    today = now.date()
    if settings.data_source != "metabase":
        raise ValueError("The lead summary needs DATA_SOURCE=metabase.")
    if not args or args[0].lower() == "yesterday":
        day = today - timedelta(days=1)
    elif args[0].lower() == "today":
        day = today
    else:
        day = parse_day(args[0])
    df = fetch_range_metabase(settings, get_metabase(settings), day, day)
    note = stale_note()
    table = lead_summary_table(df, day, settings.exclude_tag)
    body = [[str(src)] + [f"{v:,}" for v in r] for src, r in zip(table.index, table.values.tolist())]
    totals = ["Total"] + [f"{int(table[c].sum()):,}" for c in SUMMARY_HEADERS[1:]]
    title = "Yesterday's Lead Summary" if day == today - timedelta(days=1) else "Lead Summary"
    png = render_table_png(settings.output_dir / f"lead_summary_{day:%Y-%m-%d}.png", title,
                           f"{day:%A, %d %B %Y}  ·  by lead source" + (" (so far)" if day >= today else ""),
                           ["Lead source", "Leads", "Half sign-up", "Full sign-up", "Actual conv.",
                            "Aggregated conv.", "1YT conv."], body, totals, PLUM_STYLE, bold_cols=(1, 5))
    caption = (f"Lead summary | {day:%a, %d %b %Y} | {int(table['total_leads'].sum())} leads, "
               f"{int(table['aggregated_conversion'].sum())} aggregated conversions" + note)
    return table, png, caption


# AI-kku text version.
def lead_summary_facts(table: pd.DataFrame, caption: str) -> str:
    lines = [f"Report: lead summary by lead source ({caption}). Columns: total_leads; half_sign_up (no customer "
             "account); full_sign_up (has a customer account); actual_convertion (came in and converted that same "
             "day); aggregated_conversion (all conversions that day, any lead date); 1 yt Conversion (conversions "
             "from Old Portal_1YT leads)."]
    for src, r in table.iterrows():
        lines.append(f"  {src}: " + ", ".join(f"{c} {int(v)}" for c, v in r.items()))
    lines.append("Total: " + ", ".join(f"{c} {int(table[c].sum())}" for c in table.columns))
    return "\n".join(lines)


# lead_summary_report-nte athe structure - functions ore shape aayaal code predictable aakum.
def conversions_report(settings: Settings, args: list, now: datetime):
    """Build the conversions picture for one IST day (yesterday by default). Returns (table, png, caption)."""
    today = now.date()
    if settings.data_source != "metabase":
        raise ValueError("The conversions report needs DATA_SOURCE=metabase.")
    if not args or args[0].lower() == "yesterday":
        day = today - timedelta(days=1)
    elif args[0].lower() == "today":
        day = today
    else:
        day = parse_day(args[0])
    log.info("Conversions report for %s", day)
    df = fetch_range_metabase(settings, get_metabase(settings), day, day)
    note = stale_note()
    table = conversions_table(df, day, settings.exclude_tag)
    png = render_conversions_png(table, day, settings.output_dir / f"conversions_{day:%Y-%m-%d}.png")
    caption = (f"Conversions | {day:%a, %d %b %Y} | Total {int(table[CONV_HEADERS[1]].sum())}"
               + (" (so far)" if day >= today else "") + note)
    return table, png, caption


# AI-kku text version. r.iloc[0] = STHAANAM vechu aadyathe column.
def conversions_facts(table: pd.DataFrame, caption: str) -> str:
    lines = [f"Report: conversions by lead source ({caption}). Columns: Total_Conversion (distinct clients who "
             "converted that day), Pullback / Sales / Unknown conversion (by the follow-up owner's team)."]
    for src, r in table.iterrows():
        lines.append(f"  {src}: total {r.iloc[0]}, pullback {r.iloc[1]}, sales {r.iloc[2]}, unknown {r.iloc[3]}")
    lines.append(f"Grand totals: total {int(table.iloc[:, 0].sum())}, pullback {int(table.iloc[:, 1].sum())}, "
                 f"sales {int(table.iloc[:, 2].sum())}, unknown {int(table.iloc[:, 3].sum())}")
    return "\n".join(lines)


# RANDU pictures-um aadyam undaakki, pinne maathram ayakkunnu: undaakkal pottiyaal onnum post aakilla - retry
# aadyathe picture randu thavana idilla (order vechulla idempotency).
def post_daily_conversions(settings: Settings, dry_run: bool):
    """The 9:10 AM post: yesterday's conversions and lead summary pictures to the group.
    Both are built first, then sent, so a retry never posts the first one twice."""
    now = datetime.now(IST).replace(tzinfo=None)
    _, png, caption = conversions_report(settings, [], now)
    _, png2, caption2 = lead_summary_report(settings, [], now)
    log.info("Daily reports: %s | %s", caption, caption2)
    if dry_run:
        return
    _send_plain_photo(settings, settings.chat_id, png, caption)
    _send_plain_photo(settings, settings.chat_id, png2, caption2)
    log.info("Daily conversions and lead summary posted to the group")


# Swantham thread-il ennennum odum. Adutha 9:10 kanakkaakki, 60 second steps-il urangum (PC urangiyaal
# unarumbol catch up), pinne 3 try vare post.
def daily_conversions_loop(settings: Settings, dry_run: bool):
    """Runs in its own thread: every day at DAILY_CONVERSIONS_AT (IST), post yesterday's conversions.
    Like the hourly post: if it fails, try again after 1 and 3 minutes, then tell the error chat."""
    hh, mm = (int(x) for x in os.getenv("DAILY_CONVERSIONS_AT", "09:10").split(":"))
    log.info("Daily conversions report: every day at %02d:%02d IST", hh, mm)
    while True:
        now = datetime.now(IST)
        next_run = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if next_run <= now:
            next_run += timedelta(days=1)
        while datetime.now(IST) < next_run:
            time.sleep(min(60, max(1, (next_run - datetime.now(IST)).total_seconds())))
        for attempt, wait in enumerate((60, 180, None), start=1):
            try:
                post_daily_conversions(settings, dry_run)
                break
            except Exception as exc:
                log.exception("Daily conversions failed (try %d of 3)", attempt)
                if wait is None:
                    send_error(settings, f"Daily conversions report failed at {next_run:%d %b %H:%M} IST: {exc}")
                    break
                time.sleep(wait)


# Period validate (max 3 maasam - database samrakshikkaan), /sources table undaakkunnu.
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


# /hourly on demand: innu = ee mani-kkoor vare; pazhaya divasam = muzhuvan divasam.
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


# reply(png=...) pole, pakshe /deleteprevious-nu ormikkilla, buttons support undu.
def _send_plain_photo(settings: Settings, chat_id, png: Path, caption: str, buttons: list = None):
    """Send a picture without remembering it for /deleteprevious (that's only for the hourly table).
    buttons: rows of (label, callback data) shown under the picture."""
    data = {"chat_id": chat_id, "caption": caption}
    if buttons:
        data["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": label, "callback_data": cb}
                                                                 for label, cb in row] for row in buttons]})
    with open(png, "rb") as f:
        telegram_call(settings.bot_token, "sendPhoto", data, {"photo": f})


# --------------------------------------------------------------------------------------
# Pullback SOP report (/sop)
#   Send the Centric customer export (Customers > Export, trading-customers.csv) to the bot.
#   The bot runs sop_report.py (same logic as the notebook script) and replies with a summary picture
#   (cases per TL) and the Excel file (SOP sheet + P1..P4 client lists).
#   The last file is kept in sop_exports/, so "/sop last" rebuilds without sending it again.
#   Note: "days since" are counted from today, so an old export gives shifted numbers.
# --------------------------------------------------------------------------------------
# PULLBACK SOP REPORT. Upload cheytha exports sookshikkunnu - "/sop last" veendum upload illaathe rebuild cheyyaan.
SOP_DIR = BASE_DIR / "sop_exports"
SOP_LAST = SOP_DIR / "latest_export"          # + the file's own extension (.csv / .xlsx)
SOP_EXTENSIONS = (".csv", ".xlsx", ".xls")
TEAL_STYLE = {"title": "#0E3546", "sub": "#BFD9E0", "head": "#1F6F7A", "zebra": "#EEF6F7",
              "total": "#D3E9EC", "grid": "#C6DFE3", "rule": "#0E3546"}
SOP_HELP = ("<b>Pullback SOP report</b>\n<b>/sop</b> – built from Metabase now (customer data, refreshed "
            "every 30 min; <b>/sop fresh</b> pulls it again).\nYou can also send me the Centric customer export "
            "CSV (in a group, with <b>/sop</b> as the caption); <b>/sop last</b> rebuilds from the last file sent.")


# Where the export's columns come from in Metabase (checked against an export on 15 Dec 2026):
#   Client ID         customer_trading_profiles.zynixx_client_id
#   Real-Time Status  the customer's latest customer_status_history.new_status
#   Current owner     customer_admin_assignments.admin_external_id -> users.external_admin_id -> user_profiles.full_name
#   Manager (TL)      admin_reports_to: the owner's manager_external_admin_id -> name, as above
#   Last Transaction  customer_trading_profiles.last_txn_date
#   Last Call         customers.last_call_at
# Oro export column-um Metabase-il evide ennu mukalile comment-il.
T_STATUS_HISTORY, T_ASSIGNMENTS, T_USERS, T_REPORTS_TO, T_CUSTOMERS = 2222, 796, 2261, 2216, 814
F.update({
    "sh_customer_id": 25958, "sh_portal_id": 25959, "sh_new_status": 25961, "sh_occurred_at": 25965,
    "c_id": 10234, "c_last_call_at": 32506, "ctp_last_txn_date": 10229,
    "aa_customer_id": 10181, "aa_admin_id": 10182,
    "u_id": 26478, "u_admin_id": 26488, "rt_member": 25916, "rt_manager": 25917,
})
# SOP pull valuthaanu (~44k customers) - 30 minute veendum upayogikkunnu.
SOP_REFRESH_SECONDS = 1800           # one Metabase pull is reused for 30 minutes
# Only these TLs' teams are in the SOP report (Manager column; capital letters don't matter)
# .env-il ninnu maattaavunna TL list; list comprehension spaces kalanju kaali items ozhivaakkunnu.
SOP_TLS = [t.strip() for t in os.getenv("SOP_TLS", "parth,swathi,Rajinder").split(",") if t.strip()]


# Filter-nu munpu perukal sheriyaakkunnu ("PARTH " → "parth" → canonical "parth") - real data-yil spelling
# orupole alla; illenkil ore TL randu thavana varum.
def sop_only_tls(customers: pd.DataFrame) -> pd.DataFrame:
    """Keep the clients whose TL (Manager) is one of SOP_TLS."""
    canonical = {t.lower(): t for t in SOP_TLS}
    tl = customers["Manager"].astype(str).str.strip().str.lower().map(canonical)
    out = customers[tl.notna()].copy()
    out["Manager"] = tl[tl.notna()]                 # "PARTH " and "parth" are the same TL
    return out


# Nested MBQL query-yil munpathe step-nte columns PERU (+ type) vechaanu, id vechalla.
def _prev(name: str, base_type: str):
    """A column from the previous step of a nested query."""
    return ["field", name, {"base-type": base_type}]


# Centric export-nte athe 6 columns undaakkunnu - sop_report.py randu source-ilum maattam illaathe work aakum.
def fetch_sop_customers(settings: Settings, mb: "Metabase") -> pd.DataFrame:
    """Every Tradex customer with the export's columns: Client ID, Real-Time Status, Manager,
    Current owner, Last Transaction, Last Call."""
    # Step 1 (source-query): oro customer-nteyum avasaana status samayam (GROUP BY + MAX). Step 2: aa row thirike join
    # cheythu status, koode last call, client id, last transaction, owner. Ithu "greatest-n-per-group" pattern;
    # SQL-il window function upayogikkaam, MBQL-il nerittu pattilla.
    latest = mb.run_query(None, {
        # step 1: each customer's latest status time; step 2: that status row + the other columns
        "source-query": {"source-table": T_STATUS_HISTORY,
                         "filter": ["=", fld("sh_portal_id"), settings.portal_id],
                         "breakout": [fld("sh_customer_id")],
                         "aggregation": [["max", fld("sh_occurred_at")]]},
        "fields": [_prev("customer_id", "type/UUID")],
        "joins": [{"source-table": T_STATUS_HISTORY, "alias": "h", "strategy": "inner-join",
                   "condition": ["and",
                                 ["=", _prev("customer_id", "type/UUID"), fld("sh_customer_id", "h")],
                                 ["=", _prev("max", "type/DateTimeWithLocalTZ"), fld("sh_occurred_at", "h")]],
                   "fields": [fld("sh_new_status", "h")]},
                  {"source-table": T_CUSTOMERS, "alias": "c", "strategy": "left-join",
                   "condition": ["=", _prev("customer_id", "type/UUID"), fld("c_id", "c")],
                   "fields": [fld("c_last_call_at", "c")]},
                  {"source-table": T_CTP, "alias": "p", "strategy": "left-join",
                   "condition": ["=", _prev("customer_id", "type/UUID"), fld("ctp_customer_id", "p")],
                   "fields": [fld("zynixx_client_id", "p"), fld("ctp_last_txn_date", "p")]},
                  {"source-table": T_ASSIGNMENTS, "alias": "a", "strategy": "left-join",
                   "condition": ["=", _prev("customer_id", "type/UUID"), fld("aa_customer_id", "a")],
                   "fields": [fld("aa_admin_id", "a")]}],
        "order-by": [["asc", _prev("customer_id", "type/UUID")]],
    }, ["customer_id", "status", "last_call", "client_id", "last_txn", "owner_admin_id"], parallel=2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        names_job = pool.submit(mb.run_query, T_USERS, {
            "fields": [fld("u_admin_id")],
            "joins": [{"source-table": T_USER_PROFILES, "alias": "up", "strategy": "left-join",
                       "condition": ["=", fld("u_id"), fld("up_user_id", "up")],
                       "fields": [fld("up_full_name", "up")]}],
        }, ["admin_id", "name"])
        managers_job = pool.submit(mb.run_query, T_REPORTS_TO, {
            "fields": [fld("rt_member"), fld("rt_manager")]}, ["admin_id", "manager_id"])
        names, managers = names_job.result(), managers_job.result()
    # Series lookup table aayi: owner.map(name_of) oro id-yum peru aakkunnu (vectorised dictionary lookup).
    name_of = names.dropna(subset=["admin_id"]).drop_duplicates("admin_id").set_index("admin_id")["name"]
    manager_of = managers.drop_duplicates("admin_id").set_index("admin_id")["manager_id"]

    df = latest.drop_duplicates("customer_id")
    owner = df["owner_admin_id"]
    return pd.DataFrame({
        "Client ID": df["client_id"],
        "Real-Time Status": df["status"],
        # Randu chaattam: owner id → manager id → manager peru.
        "Manager": owner.map(manager_of).map(name_of),
        "Current owner": owner.map(name_of),
        "Last Transaction": df["last_txn"],
        "Last Call": df["last_call"],
    }).reset_index(drop=True)


# Cache cheytha SOP data; "/sop fresh"-nu force=True.
def sop_customers(settings: Settings, force: bool = False) -> pd.DataFrame:
    today = datetime.now(IST).date()
    return cached(("sop customers", today, today), SOP_REFRESH_SECONDS,
                  lambda: fetch_sop_customers(settings, get_metabase(settings)), force=force)


# Telegram file_id-nu file_path tharum, pinne bytes vere download URL-il ninnu.
def download_telegram_file(settings: Settings, file_id: str, dest: Path) -> Path:
    info = telegram_call(settings.bot_token, "getFile", {"file_id": file_id})["result"]
    url = f"https://api.telegram.org/file/bot{settings.bot_token}/{info['file_path']}"
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(resp.content)
    return dest


# max(..., key=mtime) = ettavum puthiya file. Onnum upload cheythittillel conditional expression None tharum.
def last_sop_export():
    found = [p for p in SOP_DIR.glob("latest_export.*") if p.suffix.lower() in SOP_EXTENSIONS]
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


# Function-nte ullil `from sop_report import ...`: SOP report chodikkumbol maathram module load aakum (start vegam,
# aa file illenkilum bot odum).
def render_sop_png(result: dict, path: Path) -> Path:
    from sop_report import tl_summary
    return _render_sop_table(tl_summary(result), "Pullback SOP Report", "TL", "cases per TL",
                             result["report_date"], path)


def _render_sop_table(table: pd.DataFrame, title: str, first_col: str, what: str, when, path: Path) -> Path:
    body = [[str(name)] + [f"{v:,}" for v in r] for name, r in zip(table.index, table.values.tolist())]
    totals = ["Total"] + [f"{int(table[c].sum()):,}" for c in table.columns]
    return render_table_png(path, title, f"{when:%A, %d %B %Y}  ·  {what}",
                            [first_col, "P1 2nd day", "P1 3rd day", "P1 total", "P2", "P3", "P4"], body, totals,
                            TEAL_STYLE, bold_cols=(0, 3))


# dict.fromkeys(list) order sookshichu duplicates kalayunnu (sets order sookshikkilla).
def sop_tl_buttons(result: dict, source: str) -> list:
    """One button per TL (3 a row); pressing it shows that TL's CREs. source: m = Metabase, f = last file."""
    tls = sorted(result["tl_tables"]["P1"]["TL"].tolist() + [t for p in ("P2", "P3", "P4")
                 for t in result["tl_tables"][p]["TL"].tolist()], key=str.lower)
    tls = [t for t in dict.fromkeys(tls) if t != "Total"]
    buttons = [(f"👥 {t}", f"sop|{source}|{t}"[:64]) for t in tls]
    return [buttons[i:i + 3] for i in range(0, len(buttons), 3)]


# Buttons picture-nte ATHE data upayogikkunnu ("m" = cache cheytha Metabase copy, "f" = avasaana upload) - button-nte
# thaazhe ulla numbers mukalile picture-umaayi eppozhum match aakum.
def sop_rows(settings: Settings, source: str):
    """(priority rows, IST time of the data) for the TL buttons: the kept Metabase copy, or the last file."""
    from sop_report import prepare, priority_rows, read_export
    if source == "m":
        customers = sop_customers(settings)
        fetched = _DATA.get(("sop customers", datetime.now(IST).date(), datetime.now(IST).date()), (0, None))[1]
    else:
        last = last_sop_export()
        if last is None:
            raise ValueError("I don't have the export file any more. Send it again, or use /sop.")
        customers, fetched = read_export(last), datetime.fromtimestamp(last.stat().st_mtime, IST)
    return priority_rows(prepare(sop_only_tls(customers))), fetched


# TL button → CRE-wise picture + oro CRE-kkum button.
def run_sop_tl(settings: Settings, chat_id, source: str, tl: str):
    """CRE-wise cases for one TL (a TL button under the SOP picture)."""
    from sop_report import cre_summary
    rows, fetched = sop_rows(settings, source)
    table = cre_summary(rows, tl)
    if table.empty:
        reply(settings, chat_id, f"{html.escape(tl)} has no cases in the SOP report right now.")
        return
    when = datetime.now(IST)
    # File peru-il idunnathinu munpu peru safe aakkunnu (space, slash, quotes path pottikkum).
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", tl)
    png = _render_sop_table(table, f"Pullback SOP · {tl}", "CRE", f"cases per CRE in {tl}'s team",
                            when, settings.output_dir / f"sop_{when:%Y-%m-%d_%H%M}_{safe}.png")
    totals = table.sum()
    caption = (f"{tl}'s team | P1: {totals['P1 total']:,} · P2: {totals['P2']:,} · P3: {totals['P3']:,} · "
               f"P4: {totals['P4']:,}" + (f" | data from {fetched:%I:%M %p}" if fetched else ""))
    names = [str(c) for c in table.index]
    buttons = [(f"👤 {c}", f"sopc|{source}|{tl}|{c}"[:64]) for c in names]
    buttons = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    if chat_id is None:
        print(caption)
        print(table.to_string())
        print(f"[picture saved: {png}]")
        for row in buttons:
            print("   [buttons]", " | ".join(f"{label} -> {data}" for label, data in row))
        return
    _send_plain_photo(settings, chat_id, png, caption, buttons)


# CRE button → aa CRE-yude client ids priority-wise, Telegram limit-nu thaazhe messages aayi.
def run_sop_cre(settings: Settings, chat_id, source: str, tl: str, cre: str):
    """Client IDs of one CRE (in one TL's team), by priority (a CRE button under a TL's picture)."""
    from sop_report import CRE_COL, TL_COL
    rows, fetched = sop_rows(settings, source)
    head = (f"<b>{html.escape(cre)}</b> · {html.escape(tl)}'s team · Pullback SOP clients"
            + (f" · data from {fetched:%I:%M %p}" if fetched else ""))
    sections, total = [], 0
    for p, df in rows.items():
        mine = df[(df[TL_COL] == tl) & (df[CRE_COL] == cre)]
        if p == "P1":
            groups = [(f"P1 {d} day", mine[mine["Last Transaction_from_today"] == n], "Last Transaction_from_today",
                       "since last transaction") for n, d in ((2, "2nd"), (3, "3rd"))]
        else:
            groups = [(p, mine, "Last Call_from_today", "since last call")]
        for label, g, days_col, since in groups:
            total += len(g)
            if g.empty:
                sections.append(f"<b>{label}</b>: none")
                continue
            g = g.sort_values(days_col, ascending=False)
            ids = ", ".join(f"{html.escape(str(c))} ({int(d)}d)" if pd.notna(d) else html.escape(str(c))
                            for c, d in zip(g["Client ID"], g[days_col]))
            sections.append(f"<b>{label}</b> – {len(g):,} (days {since}):\n{ids}")
    if total == 0:
        reply(settings, chat_id, f"{html.escape(cre)} has no clients in the SOP report right now.")
        return
    # Telegram allows 4,096 characters per message: send the sections in as few messages as fit
    messages, current = [], head + f"\nTotal: {total:,}"
    for part in sections:
        # Neenda list comma-yil murikkunnu - oru client id-um paathi aakilla.
        while len(part) > 3800:                     # one very long list: cut it at a comma
            cut = part.rfind(", ", 0, 3800)
            messages.append(current); current = part[:cut]
            part = "(continued) " + part[cut + 2:]
        if len(current) + len(part) + 2 > 3900:
            messages.append(current); current = part
        else:
            current += "\n\n" + part
    messages.append(current)
    for text in messages:
        reply(settings, chat_id, text)


# isinstance() input type theerumaanikkunnu: DataFrame (Metabase) allenkil file path (upload). Oru function randinum.
def run_sop(settings: Settings, chat_id, export_path, file_note: str = ""):
    from sop_report import build_sop_report, read_export
    from_metabase = isinstance(export_path, pd.DataFrame)
    customers = export_path if from_metabase else read_export(export_path)
    result = build_sop_report(sop_only_tls(customers), settings.output_dir, write_excel=False)
    counts = result["counts"]
    caption = (f"Pullback SOP report | {result['report_date']:%a, %d %b %Y} | "
               + " · ".join(f"{p}: {n:,}" for p, n in counts.items())
               + f" | {', '.join(SOP_TLS)}" + (f" |{file_note}" if file_note else ""))
    png = render_sop_png(result, settings.output_dir / f"sop_{result['report_date']:%Y-%m-%d_%H%M}.png")
    buttons = sop_tl_buttons(result, "m" if from_metabase else "f")
    if chat_id is None:                                       # --ask test mode
        print(caption)
        print(f"[picture saved: {png}]")
        for row in buttons:
            print("   [buttons]", " | ".join(f"{label} -> {data}" for label, data in row))
        return result
    _send_plain_photo(settings, chat_id, png, caption, buttons)
    return result


# Upload cheytha file download-nu munpu check: type, 20 MB (Telegram bot limit).
def handle_sop_file(settings: Settings, chat_id, document: dict):
    """A customer export was sent to the bot: save it as the latest export and build the report."""
    name = document.get("file_name") or "export.csv"
    suffix = Path(name).suffix.lower()
    if suffix not in SOP_EXTENSIONS:
        reply(settings, chat_id, "Please send the export as a .csv (or .xlsx) file.")
        return
    if (document.get("file_size") or 0) > 20 * 1024 * 1024:
        reply(settings, chat_id, "That file is over 20 MB, which is more than a Telegram bot can download.")
        return
    reply(settings, chat_id, f"Got <i>{html.escape(name)}</i>, building the SOP report…")
    for old in SOP_DIR.glob("latest_export.*"):
        old.unlink()
    path = download_telegram_file(settings, document["file_id"], SOP_LAST.with_suffix(suffix))
    try:
        run_sop(settings, chat_id, path)
    except ValueError as exc:
        reply(settings, chat_id, html.escape(str(exc)))


# PRADHAANA COMMAND ROUTER. `return`-il theerunna if-blocks chain ~10 commands-nu simple-um vaayikkaan eluppavum.
# Alternative: dict {"/sources": handler, ...} - kure commands aakumbol nallathu.
def handle_command(settings: Settings, chat_id, text: str):
    if not text.strip().startswith("/"):        # plain words (e.g. --ask "leads yesterday?")
        handle_question(settings, chat_id, text.strip())
        return
    parts = text.strip().split()
    # Groups-il Telegram "/sources@YourBot" ennu ayakkum - split("@") bot peru kalayunnu.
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
        # ValueError = "user input thettu" (thetta date...) → message kaanikkum. Mattu errors answer()-ilekku pokum,
        # avide failure aayi report cheyyum. Exception TYPES vechu user mistakes-um bugs-um pirikkunnathu manapoorvam ulla design.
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

    if command in ("/conversions", "/conversion", "/yesterday"):
        try:
            table, png, caption = conversions_report(settings, args, now)
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        if chat_id is None:                                  # --ask test mode: print instead of sending
            print(conversions_facts(table, caption))
            print(f"[picture saved: {png}]")
        else:
            _send_plain_photo(settings, chat_id, png, caption)
        return

    if command in ("/leadsummary", "/summary", "/signups"):
        try:
            table, png, caption = lead_summary_report(settings, args, now)
        except ValueError as exc:
            reply(settings, chat_id, html.escape(str(exc)))
            return
        if chat_id is None:
            print(lead_summary_facts(table, caption))
            print(f"[picture saved: {png}]")
        else:
            _send_plain_photo(settings, chat_id, png, caption)
        return

    # /sop sub-commands: last | file path (test mode) | help | fresh | default.
    if command in ("/sop", "/sopreport", "/pullbacksop"):
        if args and args[0].lower() in ("last", "again", "latest"):
            last = last_sop_export()
            if last is None:
                reply(settings, chat_id, "I don't have an export yet. " + SOP_HELP)
                return
            saved = datetime.fromtimestamp(last.stat().st_mtime, IST).replace(tzinfo=None)
            note = f" (file received {saved:%d %b %I:%M %p})"
            if saved.date() != now.date():
                reply(settings, chat_id, f"Heads up: the last export is from {saved:%d %b}, so the day counts "
                                         "won't match today's data. Send a fresh export for an exact report.")
            run_sop(settings, chat_id, last, note)
        elif args and Path(" ".join(args)).exists() and chat_id is None:   # --ask "/sop C:/path/file.csv"
            run_sop(settings, chat_id, Path(" ".join(args)))
        elif args and args[0].lower() in ("help", "?"):
            reply(settings, chat_id, SOP_HELP)
        elif settings.data_source != "metabase":
            reply(settings, chat_id, "Metabase isn't the data source, so send me the export file. " + SOP_HELP)
        else:
            if chat_id is not None:
                show_typing(settings, chat_id)
            fresh = bool(args) and args[0].lower() in ("fresh", "now", "refresh")
            customers = sop_customers(settings, force=fresh)
            fetched = _DATA.get(("sop customers", now.date(), now.date()), (0, None))[1]
            note = stale_note() or (f" (Metabase data from {fetched:%I:%M %p})" if fetched is not None else "")
            run_sop(settings, chat_id, customers, note)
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
# NATURAL-LANGUAGE BHAAGAM. AI action THIRANJEDUKKUKA maathram; real numbers eppozhum report code-il ninnu.
# JSON schema → model machine-readable shape-il marupadi tharaan nirbandham.
NL_ACTIONS = ["sources", "sourcedetail", "hourly", "conversions", "leadsummary", "dispositions", "status", "chat"]
ROUTER_SCHEMA = {
    "type": "object",
    "properties": {"action": {"type": "string", "enum": NL_ACTIONS},
                   "period": {"type": "string"},
                   "agent": {"type": "string"}},
    "required": ["action", "period"],
}

# Oro chodyathinum AI-kku kodukkunna context - guess cheyyaathe team-nte definitions upayogikkaan.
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

# AI-yude perumaattam: tone, bhaasha, kaduppamulla "numbers undaakkaruthu".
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

# Oro chat-num cheriya memory - "and yesterday?" work aakaan. Prompts vegam aakaan cheruthaakki (6 turns).
CHAT_HISTORY = {}          # chat id -> last few (role, text) turns, so follow-ups like "and yesterday?" work
HISTORY_TURNS = 6


# Ollama /api/chat request. keep_alive → chodyangalkkidayil model memory-il; num_predict → marupadi neelam limit (speed);
# temperature 0 = predictable (routing), 0.4 = kooduthal natural (chat).
def _ollama_body(messages: list, schema: dict, temperature: float, num_ctx: int, num_predict: int, stream: bool):
    body = {"model": os.getenv("OLLAMA_MODEL", "qwen2.5:7b"), "messages": messages, "stream": stream,
            "keep_alive": os.getenv("OLLAMA_KEEP_ALIVE", "2h"),   # keep the model in memory between questions
            "options": {"temperature": temperature, "num_ctx": num_ctx, "num_predict": num_predict}}
    if schema:
        body["format"] = schema          # Ollama structured output: the reply must match this JSON schema
    return body


# Low-level errors nirdeshangal aakkunnu ("ollama start cheyyuka", "model pull cheyyuka").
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


# Oru muzhuvan marupadi.
def ollama_chat(messages: list, schema: dict = None, timeout: int = 180, temperature: float = 0.0,
                num_ctx: int = 4096, num_predict: int = 350) -> str:
    """One chat call to the local Ollama server; returns the model's reply text."""
    body = _ollama_body(messages, schema, temperature, num_ctx, num_predict, stream=False)
    return _ollama_post(body, timeout).json()["message"]["content"].strip()


# Streaming: Ollama oro kashnam text-num oru JSON line ayakkum; on_text() ithuvare ulla text-oode vilikkunna
# CALLBACK - Telegram message live aayi valarum.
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


# Start-il daemon thread-il model load (daemon = program nirthumbol athine kaathirikkilla).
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


# Date kanakku CODE cheyyunnu, AI alla - language models "last Sunday" pathivaayi thettikkum.
def dates_in_words(question: str, today: date):
    """Period words worked out in code for common date phrases (the AI is unreliable at date maths).
    Returns a period string for parse_period, or None when the question has no such phrase."""
    found = period_in_text(question, today)
    return found[0] if found else None


# English + Manglish date phrases regex vechu. Spaces padding cheythaal complex \b illaathe muzhuvan vaakkukal match
# aakum. Phrase match aakumbol maathram kanakku cheyyaan lambdas.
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
            # % 7 aazhcha chuttum (e.g. Monday minus Wednesday = -2 → 5 divasam pinnottu).
            back = (today.weekday() - i) % 7
            if back == 0 and (m.group(1) or "").strip() != "this":
                back = 7                    # "last sunday" asked on a Sunday = a week ago
            return f"{today - timedelta(days=back):%Y-%m-%d}", (q[:m.start()] + " " + q[m.end():]).strip()
    return None


# Few-shot prompting: example chodyam → JSON jodikal format udaharanam vechu padippikkunnu.
# AI marupadi kazhinju, date phrase kandaal CODE athinte period thiruthunnu.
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
- "conversions": the conversions report: conversions by lead source split into Pullback / Sales / Unknown
  (the daily "yesterday Conversions" report). One day only.
- "leadsummary": half / full sign-ups, total leads with sign-ups and actual / aggregated / 1YT conversions per source. One day only.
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
    # Model thetta JSON thannaal crash illaathe saadhaarana chat marupadi.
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


# Adutha post samayam code kanakkaakki AI-kku fact aayi kodukkunnu (munpu thettaayi guess cheythirunnu).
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


# Final prompt: persona + glossary + facts + recent history + chodyam.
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


# AI sheriyaaya column edukkaan columns muzhuvan vaakkukal aakki peru maattunnu.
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


# Hourly table AI-kku text aayi.
def hourly_facts(report: "Report") -> str:
    """The hourly table as plain text for the model."""
    lines = [f"Report: hourly leads for {report.day:%d %b %Y}, up to {report.cutoff:%I:%M %p} IST",
             "Time | First trades | Sales referrals | Pull back referrals | Unknown referrals | Leads"]
    for label, values in report.rows:
        lines.append(f"{label} | " + (" | ".join(str(v) for v in values) if values else "not yet"))
    lines.append("TOTAL | " + " | ".join(str(v) for v in report.totals))
    lines.append(f"Total converted lead (today): {report.converted_today}")
    return "\n".join(lines)


# "Metabase work aakunnundo?" ennathinu sathyasandhamaaya marupadi = sherikkum oru login try.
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


# Telegram-il "typing..." kaanikkunnu; pottiyaal saaramilla, errors ignore.
def show_typing(settings: Settings, chat_id):
    if chat_id is None:
        return
    try:
        telegram_call(settings.bot_token, "sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except RuntimeError:
        pass


# del turns[:-HISTORY_TURNS] → avasaana N items maathram, same list-il (slice deletion).
def remember(chat_id, question: str, answer: str):
    turns = CHAT_HISTORY.setdefault(str(chat_id), [])
    turns += [("user", question), ("assistant", answer)]
    del turns[:-HISTORY_TURNS]


# Pipeline: route (AI) → real data (code) → marupadi ezhuthal (AI, facts-il ninnu maathram) → ayakkal.
# time.perf_counter() timings log cheyyunnu - ethu step aanu slow ennu kandupidikkaan.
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
    # BUG (improvements nokkuka): "conversions", "leadsummary" ee tuple-il illa, athukondu thaazhe ulla avayude
    # branches orikkalum odilla.
    elif action in ("sources", "sourcedetail", "hourly", "dispositions"):
        try:
            if action == "leadsummary":
                table, png, caption = lead_summary_report(settings, period.split()[:1], now)
                facts, command = lead_summary_facts(table, caption), f"/leadsummary {period.split()[0] if period else ''}"
            elif action == "conversions":
                table, png, caption = conversions_report(settings, period.split()[:1], now)
                facts, command = conversions_facts(table, caption), f"/conversions {period.split()[0] if period else ''}"
            elif action == "dispositions":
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
    # Text marupadi live aayi stream; picture marupadi AI text caption aakki oru thavana.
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


# Oru message ayachu, AI ezhuthunnathinu anusarichu athu EDIT cheyyunnu. Telegram edits rate-limit cheyyunnathu
# kondu 1.2s-il oru edit maathram.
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


# TELEGRAM LISTENER: long polling - getUpdates puthiya messages-nu 50s vare kaathirikkum, public web server illaathe
# udane react cheyyum. Alternative: webhooks - Telegram ninte URL-ilekku push cheyyum; valiya scale-il vegam,
# pakshe public HTTPS address venam.
class CommandListener:
    """Reads new Telegram messages (long polling) and answers commands from allowed chats."""

    def __init__(self, settings: Settings):
        self.s = settings
        self.offset = None
        extra = [c.strip() for c in os.getenv("ALLOWED_CHAT_IDS", "").split(",") if c.strip()]
        # Unpacking-oode set literal (*extra). Set → "ee chat allowed aano?" O(1) check.
        self.allowed = {str(settings.chat_id), *extra}
        # people allowed by @username, in their private chat with the bot (usernames are case-insensitive)
        self.allowed_users = {u.strip().lstrip("@").lower()
                              for u in os.getenv("ALLOWED_USERNAMES", "").split(",") if u.strip()}
        try:
            telegram_call(settings.bot_token, "setMyCommands", {"commands": json.dumps(BOT_COMMANDS)})
            # skip commands that were sent while the bot was off
            # offset=-1 ettavum puthiya update maathram; athinu shesham thudangiyaal bot off aayirunnappol vanna messages skip -
            # start aakumbol pazhaya commands-nte vellappokkam illa.
            old = telegram_call(settings.bot_token, "getUpdates", {"offset": -1, "timeout": 0})["result"]
            if old:
                self.offset = old[-1]["update_id"] + 1
        except RuntimeError as exc:
            log.warning("Telegram setup: %s", exc)
        # Messages are answered in worker threads, so a slow AI answer for one person doesn't hold up
        # everyone else; each chat has its own lock so one person's messages are answered in order.
        # 4 messages vare ore samayam; per-chat locks oraalude messages order-il.
        self.workers = ThreadPoolExecutor(max_workers=int(os.getenv("BOT_WORKERS", "4")))
        self.chat_locks = {}
        warm_up_ollama()
        threading.Thread(target=self.keep_today_fresh, daemon=True).start()
        log.info("Answering commands from chats: %s; private chats of: %s", ", ".join(sorted(self.allowed)),
                 ", ".join("@" + u for u in sorted(self.allowed_users)) or "nobody else")

    # Oru long-poll round. Errors log cheythu kaathirikkum maathram - main loop veendum poll() vilikkum.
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
            # Update acknowledge: adutha getUpdates athu veendum tharilla.
            self.offset = update["update_id"] + 1
            if update.get("callback_query"):
                self.button(update["callback_query"])
                continue
            msg = update.get("message") or {}
            text = msg.get("text") or ""
            chat_id = str(msg.get("chat", {}).get("id"))
            if msg.get("document"):
                self.file(msg, chat_id)
                continue
            is_command = text.startswith("/")
            # plain words are answered only in private chats; in groups use /ask <question>
            # Groups-il saadhaarana samsaaram ignore - /commands maathram. Private chat-il ethu text-um AI-kku.
            if not text.strip() or (not is_command and msg.get("chat", {}).get("type") != "private"):
                continue
            username = ((msg.get("from") or {}).get("username") or "").lower()
            private = msg.get("chat", {}).get("type") == "private"
            if chat_id not in self.allowed and not (private and username in self.allowed_users):
                log.info("Ignored %r from chat %s, @%s (not in TELEGRAM_CHAT_ID / ALLOWED_CHAT_IDS / "
                         "ALLOWED_USERNAMES)", text, chat_id, username or "-")
                continue
            # setdefault: chat-nte lock edukkum, aadyathe thavana undaakkum. Vere chats parallel; ore chat order-il.
            lock = self.chat_locks.setdefault(chat_id, threading.Lock())
            self.workers.submit(self.answer, chat_id, text, lock)

    # Upload cheytha files: SOP report-nu ulla CSV exports maathram.
    def file(self, msg: dict, chat_id: str):
        """A file sent to the bot: a customer export for the SOP report (private chat, or /sop caption)."""
        caption = (msg.get("caption") or "").strip().lower()
        private = msg.get("chat", {}).get("type") == "private"
        if not (private or caption.split("@")[0].startswith("/sop")):
            return
        username = ((msg.get("from") or {}).get("username") or "").lower()
        if chat_id not in self.allowed and not (private and username in self.allowed_users):
            log.info("Ignored a file from chat %s, @%s", chat_id, username or "-")
            return
        lock = self.chat_locks.setdefault(chat_id, threading.Lock())
        self.workers.submit(self.answer_file, chat_id, msg["document"], lock)

    # answer()-nte athe error handling: user-nodu parayuka, owner-ne ariyikkuka, traceback log cheyyuka.
    def answer_file(self, chat_id: str, document: dict, lock: threading.Lock):
        with lock:
            started = time.perf_counter()
            try:
                handle_sop_file(self.s, chat_id, document)
            except Exception as exc:
                log.exception("SOP file failed")
                try:
                    reply(self.s, chat_id, html.escape(f"Sorry, the SOP report didn't work: {exc}")[:3000])
                except Exception:
                    log.exception("Could not send the failure message")
                if str(self.s.error_chat_id) != str(chat_id):
                    send_error(self.s, f"Bot error: SOP report from chat {chat_id} failed.\nError: {exc}")
            log.info("Handled SOP file %r for %s in %.1fs", document.get("file_name"), chat_id,
                     time.perf_counter() - started)

    # Kure neram onnum illaathe kazhinju varunna aadya chodyam vegam aakaan background refresh. Database load
    # kurakkaan working hours-il maathram, Metabase pause-il skip.
    def keep_today_fresh(self):
        """Every REFRESH_SECONDS (default 30 minutes, 9 AM - 8 PM IST), fetch today's leads and tag violations in the background, so questions are
        answered from a fresh copy straight away, and a short Metabase outage only means slightly older data."""
        every = int(os.getenv("REFRESH_SECONDS", "1800"))
        if every <= 0:                                   # REFRESH_SECONDS=0: no background refresh at all
            log.info("Background refresh is off (REFRESH_SECONDS=0): data is fetched only when asked")
            return
        # Lower bound - valare cheriya setting-il ninnu database samrakshikkunnu.
        every = max(every, 300)                          # never more often than every 5 minutes
        start_h, end_h = (int(x) for x in os.getenv("REFRESH_HOURS", "9-20").split("-"))
        while True:
            hour = datetime.now(IST).hour
            if time.time() < Metabase.busy_until:
                log.info("Background refresh skipped: Metabase's database is busy")
            elif self.s.data_source == "metabase" and start_h <= hour < end_h:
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

    # answerCallbackQuery button-ile spinner udane nirthum; sherikkum ulla pani worker-il.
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

    # Chat-nte lock-nullil, muzhuvan error handling-oode button action.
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

    # Oru message-nu top-level safety net: ivide ELLAAM pidikkunnu (except Exception) - oru mosham message listener-ne
    # konnu kalayilla. log.exception() debugging-nu muzhuvan traceback.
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
# 11:02-le post 11:00 vare. 00:02-nu cut-off arddharaathri, athu INNALEYUDE - "1 minute kurakkal" trick sheriyaaya
# divasam edukkunnu.
def report_window(at: datetime):
    """The report covers the IST day up to the start of the hour `at` falls in."""
    cutoff = at.astimezone(IST).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    day = (cutoff - timedelta(minutes=1)).date()   # a midnight cutoff means "all of yesterday"
    return day, cutoff


# Oru muzhuvan hourly post: data → table → picture → Telegram. PNG path tharunnu (tests-nu upakaaram).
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


# --loop-nte MAIN LOOP. Oru mani-kkoor urangunnathinu pakaram adutha post vare ≤50s steps-il Telegram poll cheyyunnu -
# oru thread thanne kaathirikkukayum commands-nu marupadi kodukkukayum. Cheriya steps → PC urangiyaal unarumbol catch up.
def run_loop(settings: Settings, dry_run: bool):
    listener = None if dry_run else CommandListener(settings)
    if settings.data_source == "metabase":
        threading.Thread(target=daily_conversions_loop, args=(settings, dry_run), daemon=True).start()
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

        # Chained comparison (a <= x <= b) - Python-specific, valare readable.
        if not (settings.first_post_hour <= next_run.hour <= settings.last_post_hour):
            continue
        # Retry schedule data aayi: try, 60s wait, try, 180s wait, try; None = avasaana attempt.
        # enumerate(start=1) log-nu attempts number cheyyunnu.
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


# ENTRY POINT. Options parse, logging set up, settings + saved cache load, pinne mode:
# --ask (oru command test), --loop (ennennum), allenkil oru post (default).
def main():
    parser = argparse.ArgumentParser(description="Post the hourly lead table to Telegram.")
    # --once um --loop um ore samayam pattilla; argparse athu nirbandhamaakkunnu.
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
    # Randu handlers: screen + file. encoding="utf-8" → emoji / Malayalam text Windows-il log crash aakkilla.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(logs / "bot.log", encoding="utf-8")])

    # Enthelum sherikkum ayakkumenkil maathram Telegram settings nirbandham.
    settings = load_settings(Path(args.env), need_telegram=not (args.dry_run or args.ask))
    load_cache()                     # answer from the last saved copies straight away after a restart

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


# Ee file RUN cheyyumbol (python hourly_lead_bot.py) maathram True; IMPORT cheyyumbol alla (e.g. find_disposition_link.py).
# Appol mattu files-nu bot start aakaathe functions upayogikkaam.
if __name__ == "__main__":
    main()
