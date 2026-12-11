# =====================================================================================================
# lead_source_deep_analysis.py
#
# Lead source report-inte "deep analysis" version. Leads file + ledger-il ninnu kittunna ellaa analysis-um
# oru Excel file-il, oro analysis-um oru sheet aayi.
#
# Engane run chyyum:
#   * VS Code-il: ee file thurannu, oro "# %%" bhaagathinum mukalil "Run Cell" click chyyuka (Jupyter pole,
#     oro step aayi; oro step-inte result nokki adutha step-ilekku pokaam). Ithaanu padikkaan nallathu.
#   * Jupyter notebook-il ninnu:  %run "C:/Users/Administrator/Videos/Office/lead_source_deep_analysis.py"
#   * Terminal-il ninnu:          python lead_source_deep_analysis.py
#
# Ee file-il ulla analysis (oro section-um thazhe vishadamaayi):
#    6. Data quality            : leads, ledger, CRM vs ledger FTD, ledger-il kaanaatha divasangal
#    7. Monthly scorecard       : oro source-um oro maasavum: medians, withdrawals, net deposits, house net,
#                                 concentration (top clients), shares, small-sample flag
#    8. Vintage conversion      : lead vannu 7 / 30 / 60 divasathinullil convert / FTD aayavar (fixed window)
#    9. Funnel speed            : lead -> conversion -> FTD -> first trade, median divasangal
#   10. LTV cohorts             : lead maasam vechu, oro lead-um M0, M1, ... il ethra house net / net deposit thannu
#   11. Repeat and retention    : redeposit, 30/60/90 divasam kazhinjum trade chyyunnundo, dormant, full withdrawal
#   12. Trading quality         : trades, trade size, NBP, 30 divasathinullil FTD muzhuvan nashtappettavar
#   13. FTD size bands          : FTD valuppam anusarichu clients-um avarude value-um
#   14. Attribution             : converted lead / first touch / last touch: FTD credit ethu source-inu
#   15. Trend                   : oro source-um maasam maasam, last month vs previous, vs 3 month average
#   16. Source score            : mukalile ellaam chertthu oru ranking (directional)
#   17. Excel export
#
# Data illaathathu kondu ee file-il ILLAATHATHU (data kittumbol section 18 nokkuka):
#   marketing spend (CPL, cost per FTD, ROI, payback), dialer / CRE data (speed to lead),
#   campaign / ad set / creative breakdown.
# =====================================================================================================


# %% 0. SETTINGS: ivide maathram maattiyaal mathi ---------------------------------------------------------
# Chinthikkunna reethi: maattaan saadhyatha ulla ellaa values-um ivide. Code-il thiranju nadakkanda.

OFFICE = r"C:/Users/Administrator/Videos/Office"          # ledger_loader.py ulla folder
LEADS_FILE = r"C:\Users\Administrator\Downloads\leads_analysis_2026-12-10T11_41_42.15728116Z.xlsx"
OUTPUT_DIR = r"C:\Users\Administrator\Downloads"          # Excel ivide save aakum

REPORT_MONTHS = ['2026-11']     # scorecard maasangal (lead source report pole), eg ['2026-10', '2026-11']
ANALYSIS_START = '2026-06'      # vintage, LTV, retention: ee maasam muthal vanna leads / FTDs
ANALYSIS_END = '2026-11'        # ee maasam vare (ulpede)
TREND_START = '2026-01'         # trend sheet thudangunna maasam

INCLUDE_OLD_PORTAL = False      # True: Old Portal_1YT leads oru separate source aayi varum. False: maattum (report pole)
SOURCE_FIXES = {'(META-IMR)': 'Meta-IMR', 'Meta 1yt IMR': 'Meta-IMR'}    # same source-inte pala spellings

WINDOWS = [7, 30, 60]           # fixed-window conversion: lead vannu ethra divasathinullil
LTV_MONTHS = 6                  # LTV cohort columns: M0 ... M5
MIN_LEADS = 30                  # ithil kuravu leads / prospects ulla source "small sample" (rates vishwasikkaruthu)
TOP_N = 5                       # concentration: top 5 clients-inte share
FTD_BANDS = [0, 1_000, 5_000, 25_000, 1_00_000, float('inf')]   # FTD size bands: ninte currency anusarichu maattuka
FULL_WITHDRAW_SHARE = 0.9       # deposit-inte 90%+ withdraw chythaal "full withdrawal"
BLOWN_SHARE = 0.9               # FTD-inte 90%+ aadyathe 30 divasathil trade-il nashtam = "blown"
ACTIVE_DAYS = 30                # data-yude avasaana 30 divasathil trade = "still active"
SCORE_WINDOW = 30               # source score: "FTD within 30 days" (WINDOWS-il undaayirikkanam)
SCORE_LTV_MONTH = 2             # source score: M2-il ulla house net per lead

# Ledger types. Script puthiya / ariyaatha type kandaal warning tharum: appo ivide add chyyuka.
DEPOSIT = 'DEPOSIT'
BILL = 'BILL'
NBP = 'NEGATIVE BALANCE PROTECTION'
WITHDRAW = 'WITHDRAW'
WITHDRAW_CANCELLED = 'WITHDRAW CANCELLED'
# House P&L types: ee rows-ile money client-um house-um thammil aanu. Client-inu Credit = house-inu nashtam.
# (BROKERAGE = client-il ninnu fee: house-inu laabham. ADHOC = manual credit: house-inu chelavu.)
HOUSE_PL_TYPES = [BILL, NBP, 'BROKERAGE', 'TRADE_ERROR', 'ADHOC', 'EXPIRY SETTLE']
KEY = ['ClientID', 'CreatedAt', 'LedgerType', 'Debit', 'Credit']   # ithellaam same = repeat row


# %% 1. IMPORTS -------------------------------------------------------------------------------------------
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, OFFICE)                      # ledger_loader.py kandupidikkaan
from ledger_loader import get_final_ledger

pd.set_option('display.max_columns', None)      # print chyyumbol ellaa columns-um
pd.set_option('display.width', 220)             # oru line-il kooduthal columns


# %% 2. HELPERS: pala sthalathu venda cheriya functions ---------------------------------------------------
# Chinthikkunna reethi: oru kaaryam randu thavana ezhuthendi vannaal athu function aakkuka.

ALL = 'All sources'                             # total row-inte peru

# id / text clean: string aakki, space maatti, CAPITAL. Leads-um ledger-um ore reethiyil clean = match urappu.
up = lambda s: s.astype(str).str.strip().str.upper()


def to_naive(s):
    """Text / datetime -> timezone label illaatha datetime.
    'Z' ulla (UTC) times aanenkil IST-lekku maattum; label illaatha times (IST) athe pole."""
    s = pd.to_datetime(s, format='ISO8601')
    if s.dt.tz is not None:                     # timezone label undenkil maathram
        s = s.dt.tz_convert('Asia/Kolkata').dt.tz_localize(None)
    return s


def months_between(first, last):
    """'2026-06', '2026-11' -> [Period('2026-06'), ..., Period('2026-11')]"""
    return list(pd.period_range(first, last, freq='M'))


def ratio(a, b):
    """a / b, pakshe b 0 aanenkil NaN (0 kondu harichaal inf / error varaathirikkan)."""
    if isinstance(b, pd.Series):
        return a / b.where(b != 0)
    return a / b if b else np.nan


def days(start, end):
    """end - start, divasangalil (decimal). Ethenkilum NaT aanenkil NaN."""
    return (end - start).dt.total_seconds() / 86400


def with_all(frame, col='source'):
    """frame-inte koode athe rows 'All sources' ennu oru copy.
    Pinne groupby(col) chyyumbol oro source-inteyum koode 'All sources' (total) row automatic aayi varum.
    Median, % pole ulla values-inu total row kootti kanakkaakkaan pattilla; athukondaanu ee trick."""
    return pd.concat([frame, frame.assign(**{col: ALL})], ignore_index=True)


def sources_first(df, by=None):
    """Sources (by column vechu valuthil ninnu) aadyam, 'All sources' avasaanam."""
    rest = df.drop(index=ALL, errors='ignore')
    if by is not None:
        rest = rest.sort_values(by, ascending=False)
    return pd.concat([rest, df.loc[[ALL]]]) if ALL in df.index else rest


def banner(title):
    print(f"\n{'=' * 100}\n{title}\n{'=' * 100}")


A_MONTHS = months_between(ANALYSIS_START, ANALYSIS_END)
assert SCORE_WINDOW in WINDOWS, "SCORE_WINDOW WINDOWS list-il undaayirikkanam"


# %% 3. LEADS: vaayichu clean aakki (report-ile athe rules) ------------------------------------------------
# Chinthikkunna reethi:
#   * Report-ile athe cleaning: Old Portal_1YT, source spellings, id clean, dates. Randu file-um same numbers tharanam.
#   * Report blank source ulla leads-ine groupby-il nishabdamaayi kalayum. Ivide '(blank)' ennu oru source aakki:
#     kaanaathe pokunna data illa.
#   * Oru client-inu pala leads: report-ile pole "convert aaya lead, illenkil aadyathe lead" source edukkum.
#     Koode first touch (aadyathe lead), last touch (avasaanathe lead) koode: attribution compare chyyaan.
banner("3. Leads")
raw = pd.read_excel(LEADS_FILE)
leads = raw.rename(columns={'date_of_lead': 'lead_date', 'lead_source_1': 'source'}).copy()

is_1yt = leads['tag'].eq('Old Portal_1YT')
if INCLUDE_OLD_PORTAL:
    leads.loc[is_1yt, 'source'] = 'Old Portal_1YT'      # separate source aayi nirthi
else:
    leads = leads[~is_1yt].copy()                        # ~ = NOT: 1YT allaathavar maathram

leads['source'] = leads['source'].replace(SOURCE_FIXES)
n_blank_source = int(leads['source'].isna().sum())
leads['source'] = leads['source'].fillna('(blank)')
# id clean; id illaatha (half signup) leads NaN aayi thanne (pandas 2-il up() NaN-ine "NAN" aakkum: .where athu thadayum)
leads['cid'] = up(leads['zynixx_client_id']).where(leads['zynixx_client_id'].notna())
leads['lead_date'] = to_naive(leads['lead_date'])
leads['converted_at'] = to_naive(leads['converted_at'])
leads['lead_month'] = leads['lead_date'].dt.to_period('M')     # 2026-11-05 10:00 -> Period('2026-11')

# ---- oru client, oru row: report-ile pole source theranjedukkal ----
with_id = leads.dropna(subset=['cid'])
clients = (with_id.sort_values(['converted_at', 'lead_date'], na_position='last')   # convert aaya lead mukalil
                  .drop_duplicates('cid')                                          # oro client-inteyum aadyathe row
                  .set_index('cid')[['source', 'lead_date', 'converted_at', 'lead_month']])

# first touch / last touch: lead_date order-il aadyathethum avasaanathethum
by_time = with_id.sort_values('lead_date', kind='stable')
clients['first_touch'] = by_time.drop_duplicates('cid').set_index('cid')['source']
clients['last_touch'] = by_time.drop_duplicates('cid', keep='last').set_index('cid')['source']
clients['n_leads'] = with_id.groupby('cid').size()                  # ethra leads
clients['n_sources'] = with_id.groupby('cid')['source'].nunique()   # ethra vere vere sources

# ---- prospects: "oru aal oru thavana" ----
# Conversion rate-inu denominator: id illaatha ellaa leads-um + oro client-um orikkal maathram (theranjedutha lead).
# Ellaa lead rows-um edutthaal pala leads ulla client pala thavana ennum: rate thettum.
prospects = pd.concat([
    leads.loc[leads['cid'].isna(), ['cid', 'source', 'lead_date', 'converted_at', 'lead_month']],
    clients.reset_index()[['cid', 'source', 'lead_date', 'converted_at', 'lead_month']],
], ignore_index=True)

print(f"leads {len(leads):,} | clients {len(clients):,} | prospects {len(prospects):,} | "
      f"blank source {n_blank_source:,} | Old Portal_1YT {int(is_1yt.sum()):,} "
      f"({'separate source' if INCLUDE_OLD_PORTAL else 'excluded'})")


# %% 4. LEDGER: ee clients-inte ELLAA types-um, oro row-inum "role" columns ------------------------------------
# Chinthikkunna reethi:
#   * Report DEPOSIT, BILL, NBP maathram edukkum. Ivide withdrawals, fees, adjustments okke venam
#     (net deposits, house net). So ellaa types-um load chythu.
#   * Oro row-um enthaanu ennu oru column aakkiyaal (dep, wd, house ...) pinne ellaam saadhaarana sum aakum:
#     oro analysis-ilum "ethu type, ethu side" ennu veendum chinthikkanda.
#   * Sign rules (ellaam client-inte side-il ninnu):
#       dep     = DEPOSIT Credit
#       wd      = WITHDRAW (Debit - Credit) - WITHDRAW CANCELLED (Credit - Debit)   (cancel chythathu thirichu)
#       net_dep = dep - wd                                  (client-inte paisa ethra ippozhum akathu)
#       ggr     = BILL (Credit - Debit) + NBP Credit        (report-ile GGR, client side: + = client-inu laabham)
#       house   = -(Credit - Debit) HOUSE_PL_TYPES-il      (house view: + = house-inu laabham;
#                                                            BILL, NBP, fees, adjustments ellaam ulpede)
#       vol     = BILL Credit + Debit                       (trade volume, report pole)
banner("4. Ledger")
led = get_final_ledger(as_pandas=True, client_ids=clients.index)       # ledger_types illa = ellaa types-um
n_led_loaded = len(led)
led = led.drop_duplicates(subset=KEY)
n_dupes = n_led_loaded - len(led)
led['ClientID'], led['LedgerType'] = up(led['ClientID']), up(led['LedgerType'])
led = led[led['ClientID'].isin(clients.index)].copy()
led[['Debit', 'Credit']] = led[['Debit', 'Credit']].fillna(0).astype(float)

t = led['LedgerType']
known = {DEPOSIT, WITHDRAW, WITHDRAW_CANCELLED, *HOUSE_PL_TYPES}          # * = list-ile ellaam set-ilekku
unknown_types = sorted(set(t) - known)
if unknown_types:
    print("SHRADDHIKKUKA: ariyaatha ledger types (SETTINGS-il add chyyuka):", unknown_types)

cr_dr = led['Credit'] - led['Debit']                                    # client-inte side-il ninnu ulla maattam
led['dep'] = led['Credit'].where(t.eq(DEPOSIT), 0.0)
led['wd'] = (-cr_dr).where(t.eq(WITHDRAW), 0.0) - cr_dr.where(t.eq(WITHDRAW_CANCELLED), 0.0)
led['net_dep'] = led['dep'] - led['wd']
led['ggr'] = cr_dr.where(t.eq(BILL), 0.0) + led['Credit'].where(t.eq(NBP), 0.0)
led['house'] = (-cr_dr).where(t.isin(HOUSE_PL_TYPES), 0.0)
led['vol'] = (led['Credit'] + led['Debit']).where(t.eq(BILL), 0.0)
led['is_bill'] = t.eq(BILL)                                            # True/False: sum chythaal trades ennam
led['month'] = led['CreatedAt'].dt.to_period('M')

# Data ethu vare: ledger-inte avasaana time. Leads file athinu munpe export chythathu aanenkil athu.
DATA_END = led['CreatedAt'].max()
leads_end = pd.concat([leads['lead_date'], leads['converted_at']]).max()     # leads file-ile avasaana date (NaT skip)
AS_OF = min(DATA_END, leads_end)
# Muzhuvan data ulla avasaana maasam (DATA_END maasam paathi aanenkil athinu munpathe maasam)
LAST_FULL_MONTH = (DATA_END + pd.Timedelta(days=1)).to_period('M') - 1
print(f"ledger rows {len(led):,} (repeats removed {n_dupes:,}) | runs to {DATA_END} | "
      f"as of {AS_OF:%d %b %Y} | last full month {LAST_FULL_MONTH}")
print(led['LedgerType'].value_counts().to_string())


# %% 5. CLIENT FACTS: oro client-inum lifetime vivarangal (oru row = oru client) -------------------------------
# Chinthikkunna reethi: thazhe ulla ellaa analysis-um ee table-il ninnu. Oro fact-um orikkal maathram kanakkaakki.
#   * FTD, randaamathe deposit, deposits ennam
#   * aadyathe / avasaanathe trade, trades ennam, NBP
#   * lifetime money: dep, wd, net_dep, ggr, house, vol
#   * FTD kazhinju 0-29, 30-59, 60-89 divasangalil trade chytho (retention)
#   * aadyathe 30 divasathe trading P&L (blown aano ennu nokkaan)
#   * "mature" flags: FTD kazhinju 30 / 60 / 90 divasam aayo? Aakaatha clients-ine aa window-il ennaruthu
#     (ennum ennu vechaal puthiya clients mosham aayi thonnum: ithaanu "right censoring" problem).
banner("5. Client facts")
deps = led[t.eq(DEPOSIT)].sort_values('CreatedAt', kind='stable')
first_dep = deps.drop_duplicates('ClientID').set_index('ClientID')
clients['ftd_date'] = first_dep['CreatedAt']
clients['ftd_amt'] = first_dep['Credit']
# duplicated('ClientID') = randaamathe muthal ulla deposits; athil aadyathethu = 2nd deposit
clients['dep2_date'] = deps[deps.duplicated('ClientID')].drop_duplicates('ClientID').set_index('ClientID')['CreatedAt']
clients['n_deposits'] = deps.groupby('ClientID').size()

bills = led[t.eq(BILL)].sort_values('CreatedAt', kind='stable')
clients['first_trade'] = bills.groupby('ClientID')['CreatedAt'].min()
clients['last_trade'] = bills.groupby('ClientID')['CreatedAt'].max()
clients['n_trades'] = bills.groupby('ClientID').size()

nbp_rows = led[t.eq(NBP)]
clients['nbp_count'] = nbp_rows.groupby('ClientID').size()
clients['nbp_amt'] = nbp_rows.groupby('ClientID')['Credit'].sum()

clients = clients.join(led.groupby('ClientID')[['dep', 'wd', 'net_dep', 'ggr', 'house', 'vol']].sum())
num_cols = ['n_deposits', 'n_trades', 'nbp_count', 'nbp_amt', 'dep', 'wd', 'net_dep', 'ggr', 'house', 'vol']
clients[num_cols] = clients[num_cols].fillna(0)
clients['ftd_month'] = clients['ftd_date'].dt.to_period('M')

# ---- FTD kazhinjulla trading ----
# oro BILL row-inum: client-inte FTD kazhinju ethra divasam (map = client id vechu FTD date)
bills = bills.assign(since_ftd=days(bills['ClientID'].map(clients['ftd_date']), bills['CreatedAt']),
                     pl=bills['Credit'] - bills['Debit'])


def traded_between(lo, hi):
    """FTD kazhinju lo <= divasam < hi-il oru BILL enkilum ulla clients -> True/False (clients-inte order-il)."""
    hit = bills[(bills['since_ftd'] >= lo) & (bills['since_ftd'] < hi)]
    return clients.index.isin(hit['ClientID'])


clients['trade_d0_29'] = traded_between(0, 30)
clients['trade_d30_59'] = traded_between(30, 60)
clients['trade_d60_89'] = traded_between(60, 90)
clients['pl_30d'] = bills[bills['since_ftd'].between(0, 30, inclusive='left')].groupby('ClientID')['pl'].sum()
clients['pl_30d'] = clients['pl_30d'].fillna(0)

# ---- flags ----
clients['ftd_age'] = (AS_OF - clients['ftd_date']).dt.total_seconds() / 86400   # FTD kazhinju ethra divasam
for w in (30, 60, 90):
    clients[f'mature_{w}'] = clients['ftd_age'] >= w                             # NaT -> False
clients['dep2_days'] = days(clients['ftd_date'], clients['dep2_date'])
clients['redep_30d'] = clients['dep2_days'] < 30                                 # NaN < 30 = False
clients['active_recent'] = clients['last_trade'] >= DATA_END - pd.Timedelta(days=ACTIVE_DAYS)
clients['dormant'] = clients['n_trades'].gt(0) & ~clients['active_recent']        # trade chythittundu, ippol illa
clients['full_withdraw'] = clients['dep'].gt(0) & (clients['wd'] >= FULL_WITHDRAW_SHARE * clients['dep'])
clients['blown_30d'] = clients['pl_30d'] <= -BLOWN_SHARE * clients['ftd_amt']    # FTD-inte 90%+ trade-il poyi
print(f"clients with FTD {clients['ftd_date'].notna().sum():,} | traded {clients['n_trades'].gt(0).sum():,}")


# %% 6. DATA QUALITY: numbers vishwasikkaamo? -----------------------------------------------------------------
# Chinthikkunna reethi: report-inu munpe data-ye samshayikkuka. 10 Dec-il November files missing aayappol
# traders 645-il ninnu 45 aayi: ithu pole ulla prashnangal ivide aadyam thanne kaanum.
banner("6. Data quality")
dq = []


def add_check(check, value, note=''):
    dq.append({'Check': check, 'Value': value, 'Note': note})


add_check('Leads in file', len(raw))
add_check('Old Portal_1YT leads', int(is_1yt.sum()), 'separate source' if INCLUDE_OLD_PORTAL else 'excluded')
add_check('Leads analysed', len(leads))
add_check('Leads with blank source', n_blank_source, "shown as '(blank)'")
add_check('Leads with a client ID', f"{leads['cid'].notna().mean():.1%}", 'the rest are half signups')
add_check('Unique clients', len(clients))
add_check('Clients with 2+ leads', int((clients['n_leads'] > 1).sum()))
add_check('Clients with leads from 2+ sources', int((clients['n_sources'] > 1).sum()), 'see the Attribution sheet')
add_check('Clients found in the ledger', f"{clients.index.isin(led['ClientID']).mean():.1%}",
          'leads file clients with at least one ledger row')
add_check('Ledger rows loaded', n_led_loaded)
add_check('Repeated ledger rows removed', n_dupes)
add_check('Ledger runs to', f"{DATA_END:%d %b %Y %H:%M}")
add_check('Last complete month', str(LAST_FULL_MONTH), 'LTV cells after this month are left blank')
add_check('Maturity date (as of)', f"{AS_OF:%d %b %Y}", 'windows count only leads / FTDs at least this old')
add_check('Unknown ledger types', ', '.join(unknown_types) or 'none', 'add them to HOUSE_PL_TYPES or the funding types')
add_check('Clients whose FTD is before their lead date', int((clients['ftd_date'] < clients['lead_date']).sum()),
          'existing clients who came back as leads')

# ---- ledger-il ethenkilum divasam kaanaathundo (report maasangalil) ----
for m in REPORT_MONTHS:
    p = pd.Period(m, 'M')
    last_day = min(p.end_time.normalize(), DATA_END.normalize())
    all_days = pd.date_range(p.start_time, last_day, freq='D')                    # maasathile ellaa divasavum
    in_m = led[led['month'] == p]
    per_day = in_m.groupby(in_m['CreatedAt'].dt.normalize()).size().reindex(all_days, fill_value=0)
    empty = per_day.index[per_day.eq(0)]
    thin = per_day.index[(per_day > 0) & (per_day < 0.2 * per_day[per_day > 0].median())]
    add_check(f"{p.strftime('%b %Y')}: days with no ledger rows", len(empty), ', '.join(f"{d:%d %b}" for d in empty[:20]))
    add_check(f"{p.strftime('%b %Y')}: thin days (under 20% of the median)", len(thin), ', '.join(f"{d:%d %b}" for d in thin[:20]))

# ---- CRM FTD vs ledger FTD (leads file-il aa columns undenkil maathram) ----
if {'deposit_observed_at', 'first_deposit_amount'} <= set(leads.columns):
    crm = leads.dropna(subset=['cid'])
    crm_ids = set(crm.loc[crm['deposit_observed_at'].notna(), 'cid'])
    led_ids = set(clients.index[clients['ftd_date'].notna()])
    add_check('FTD in both CRM and ledger', len(crm_ids & led_ids))
    add_check('FTD in CRM only', len(crm_ids - led_ids), 'deposit not in the ledger: missing ledger days?')
    add_check('FTD in ledger only', len(led_ids - crm_ids), 'CRM did not record the deposit')
    crm_amt = (crm.dropna(subset=['first_deposit_amount']).drop_duplicates('cid')
                  .set_index('cid')['first_deposit_amount'])
    # CRM amount "8,000" pole text aayi varaam: comma maatti number aakki (pattaathathu NaN)
    crm_amt = pd.to_numeric(crm_amt.astype(str).str.replace(',', '', regex=False), errors='coerce').dropna()
    both = sorted(set(crm_amt.index) & led_ids)
    if both:
        same = (crm_amt[both] - clients.loc[both, 'ftd_amt']).abs() <= 0.01 * clients.loc[both, 'ftd_amt']
        add_check('FTD amount matches (within 1%)', f"{same.mean():.1%}", 'CRM first_deposit_amount vs ledger first DEPOSIT')

dq = pd.DataFrame(dq)
print(dq.to_string(index=False))


# %% 7. MONTHLY SCORECARD: oro source, oro report maasam --------------------------------------------------------
# Chinthikkunna reethi (report-il ninnu enthu kooduthal):
#   * Medians: averages oru valiya client kaaranam thettaam. Avg FTD 20,000, median 3,000 ennu kandaal
#     source "nallathu" alla, oru whale aanu.
#   * Withdrawals, net deposits: deposit 10 lakh, withdraw 9 lakh aanenkil source-inte yathaartha sambhaavana 1 lakh.
#   * House net: house-inte kannil ninnu (fees, adjustments, NBP ellaam ulpede). GGR client side aanu; ithu revenue.
#   * Top N share: source-inte deposit-inte ethra % top 5 clients-il ninnu (concentration risk).
#   * Share: firm total-il ee source-inte bhaagam (report-ile contribution_pct-ekkaal upayogam).
#   * Small sample: MIN_LEADS-il kuravu leads ulla source-inte % vishwasikkaruthu.
#   * Per-lead values ivide illa: ee maasathe deposits pala maasathe leads-il ninnu varunnu; ee maasathe leads kondu
#     harichaal thettaaya number. Per lead value LTV sheet-il (lead maasam vechu) aanu sheri.
banner("7. Monthly scorecard")


def top_share(x):
    """Ee values-il top N-inte total / ellaattinteyum total. Total 0 or kuravu aanenkil NaN."""
    total = x.sum()
    return x.nlargest(TOP_N).sum() / total if total > 0 else np.nan


def scorecard(month):
    p = pd.Period(month, 'M')
    s, e = p.start_time, (p + 1).start_time                     # [maasam thudakkam, adutha maasam thudakkam)
    in_m = lambda x: (x >= s) & (x < e)

    lead_m = with_all(leads[in_m(leads['lead_date'])])
    lead_part = lead_m.groupby('source').agg(leads=('source', 'size'), with_id=('cid', 'count'))
    agg_conv = with_all(leads[in_m(leads['converted_at'])]).groupby('source').size()
    act_conv = lead_m[in_m(lead_m['converted_at'])].groupby('source').size()
    ftd = with_all(clients[in_m(clients['ftd_date'])].reset_index()).groupby('source')['ftd_amt']

    # ee maasathe ledger, oro client-inum oru row; trades = BILL rows ennam
    month_rows = led[led['month'] == p]
    per_client = month_rows.groupby('ClientID').agg(
        dep=('dep', 'sum'), wd=('wd', 'sum'), net_dep=('net_dep', 'sum'), ggr=('ggr', 'sum'),
        house=('house', 'sum'), vol=('vol', 'sum'), trades=('is_bill', 'sum'))
    per_client['source'] = per_client.index.map(clients['source'])
    per_client = with_all(per_client.reset_index())
    g = per_client.groupby('source')
    depositors = per_client[per_client['dep'] > 0].groupby('source')
    traders = per_client[per_client['trades'] > 0].groupby('source')

    out = pd.DataFrame({
        'Leads': lead_part['leads'],
        'With Client ID %': ratio(lead_part['with_id'], lead_part['leads']),
        'Aggregate Conversion': agg_conv,
        'Actual Conversion': act_conv,
        'FTD': ftd.size(),
        'FTD Amount': ftd.sum(),
        'Avg FTD': ftd.mean(),
        'Median FTD': ftd.median(),
        'Depositors': depositors.size(),
        'Deposits': g['dep'].sum(),
        'Withdrawals': g['wd'].sum(),
        'Net Deposits': g['net_dep'].sum(),
        'Median Deposit per Depositor': depositors['dep'].median(),
        'Traders': traders.size(),
        'Trade Volume': g['vol'].sum(),
        'GGR (client side)': g['ggr'].sum(),
        'House Net': g['house'].sum(),
        'House Net per Trader': ratio(traders['house'].sum(), traders.size()),
        'Median House Net per Trader': traders['house'].median(),
        f'Top {TOP_N} Deposit Share %': g['dep'].apply(top_share),
        f'Top {TOP_N} House Share %': g['house'].apply(lambda x: top_share(x.clip(lower=0))),   # laabham thanna clients maathram
    })
    counts = ['Leads', 'Aggregate Conversion', 'Actual Conversion', 'FTD', 'Depositors', 'Traders']
    money = ['FTD Amount', 'Deposits', 'Withdrawals', 'Net Deposits', 'Trade Volume', 'GGR (client side)', 'House Net']
    out[counts] = out[counts].fillna(0).astype(int)
    out[money] = out[money].fillna(0)
    out['Deposit Share %'] = ratio(out['Deposits'], out.loc[ALL, 'Deposits'])
    out['House Net Share %'] = ratio(out['House Net'], out.loc[ALL, 'House Net'])
    out['Small Sample'] = np.where(out['Leads'] < MIN_LEADS, 'yes', '')
    out.loc[ALL, 'Small Sample'] = ''
    out.index.name = 'Lead Source'
    return sources_first(out, by='Leads')


scorecards = {m: scorecard(m) for m in REPORT_MONTHS}
for m, sc in scorecards.items():
    print(m)
    print(sc[['Leads', 'FTD', 'Median FTD', 'Net Deposits', 'House Net', f'Top {TOP_N} Deposit Share %']].round(2).to_string())


# %% 8. VINTAGE CONVERSION: fixed windows (7 / 30 / 60 divasam) ------------------------------------------------
# Chinthikkunna reethi:
#   * Report-ile "actual conversion" (same maasam) 28-aam theeyathi vanna lead-inu 3 divasam maathram tharum,
#     2-aam theeyathi vannathinu 29 divasam. Athu neethiyalla. Ellaa lead-inum same samayam: "lead vannu 30 divasathinullil".
#   * Puthiya leads-inu 30 divasam aayittilla: avare ennaruthu (mature aayavar maathram). Illenkil avasaana maasam
#     eppozhum mosham aayi thonnum.
#   * Denominator = prospects (oru aal oru thavana). FTD = ledger-ile client-inte aadyathe deposit.
#   * FTD lead-inu munpe aanenkil (pazhaya client veendum lead aayi vannathu) conversion aayi ennilla.
banner("8. Vintage conversion")
P = prospects[prospects['lead_month'].isin(A_MONTHS)].copy()
P['ftd_date'] = P['cid'].map(clients['ftd_date'])
P['age'] = (AS_OF - P['lead_date']).dt.total_seconds() / 86400          # lead vannu ethra divasam
P['to_conv'] = days(P['lead_date'], P['converted_at'])
P['to_ftd'] = days(P['lead_date'], P['ftd_date'])
for w in WINDOWS:
    mature = P['age'] >= w
    P[f'mature_{w}'] = mature
    # mature aanenkil 1.0 / 0.0, allenkil NaN: .mean() NaN-ine ozhivaakkum = mature aayavaril ulla rate
    P[f'conv_{w}'] = np.where(mature, P['to_conv'].between(0, w), np.nan)
    P[f'ftd_{w}'] = np.where(mature, P['to_ftd'].between(0, w), np.nan)


def vintage_table(frame, keys):
    g = frame.groupby(keys)
    out = pd.DataFrame({'Prospects': g.size()})
    for w in WINDOWS:
        out[f'Converted within {w}d %'] = g[f'conv_{w}'].mean()
        out[f'FTD within {w}d %'] = g[f'ftd_{w}'].mean()
        out[f'Mature for {w}d'] = g[f'mature_{w}'].sum().astype(int)
    return out


vintage_by_month = vintage_table(with_all(P), ['source', 'lead_month'])
vintage_by_source = sources_first(vintage_table(with_all(P), ['source']), by='Prospects')
vintage_by_source.index.name = 'Lead Source'
print(vintage_by_source.round(3).to_string())


# %% 9. FUNNEL SPEED: ethra vegam? -------------------------------------------------------------------------
# Chinthikkunna reethi: lead -> conversion -> FTD -> first trade, oro step-um median ethra divasam.
#   * Median (average alla): 1 aal 200 divasam eduthaal average thettum.
#   * Negative divasangal (FTD lead-inu munpe) ozhivaakki; avarude % vere column.
#   * Vegam kuravu = lead-inu intent kuravu, allenkil team vaikiyaanu vilichathu. Randum thammil
#     theerumaanikkaan dialer data venam (section 18).
banner("9. Funnel speed")
C = clients[clients['lead_month'].isin(A_MONTHS)].reset_index()
C['lead_to_conv'] = days(C['lead_date'], C['converted_at'])
C['lead_to_ftd'] = days(C['lead_date'], C['ftd_date'])
C['ftd_to_trade'] = days(C['ftd_date'], C['first_trade'])
C['ftd_before_lead'] = C['lead_to_ftd'] < 0
CA = with_all(C)
g = CA.groupby('source')
nonneg_median = lambda x: x[x >= 0].median()
speed = pd.DataFrame({
    'Clients': g.size(),
    'Median days lead to conversion': g['lead_to_conv'].apply(nonneg_median),
    'Median days lead to FTD': g['lead_to_ftd'].apply(nonneg_median),
    'Median days FTD to first trade': g['ftd_to_trade'].apply(nonneg_median),
    'FTD before lead %': g['ftd_before_lead'].mean(),
})
speed = sources_first(speed, by='Clients')
speed.index.name = 'Lead Source'
print(speed.round(1).to_string())


# %% 10. LTV COHORTS: oro lead-um ethra value thannu? -----------------------------------------------------------
# Chinthikkunna reethi: "ethu source aanu kooduthal value" ennathinte ettavum nalla utharam.
#   * Clients-ine avarude lead maasam vechu groups (vintage). Oro group-um lead maasam (M0) muthal
#     M1, M2, ... vare ethra house net, net deposit thannu: cumulative (koodi koodi varunnathu).
#   * Per prospect: marketing oru lead-inu ethra vare chelavaakkaam ennu ithu parayum (spend kittumbol ROI).
#   * Muzhuvan aakaatha maasangal (LAST_FULL_MONTH kazhinju) blank: illenkil puthiya vintages mosham aayi thonnum.
#   * Lead maasathinu munpulla activity (pazhaya clients) M0-il chertthu (clip). Data quality sheet-il ennam undu.
#   * Summary: oro source-inum, aa Mk vare ethiya vintages maathram chertthu (weighted per prospect).
banner("10. LTV cohorts")
monthly = led.groupby(['ClientID', 'month'])[['house', 'net_dep']].sum().reset_index()
monthly['source'] = monthly['ClientID'].map(clients['source'])
monthly['lead_month'] = monthly['ClientID'].map(clients['lead_month'])
monthly = monthly[monthly['lead_month'].isin(A_MONTHS)].copy()
# Period - Period = offset ("<3 * MonthEnds>"); .n = 3. clip: lead maasathinu munpullathu M0
monthly['k'] = (monthly['month'] - monthly['lead_month']).apply(lambda x: x.n).clip(lower=0)
monthly = monthly[monthly['k'] < LTV_MONTHS]
cells = with_all(monthly).groupby(['source', 'lead_month', 'k'])[['house', 'net_dep']].sum()
prospect_count = with_all(P).groupby(['source', 'lead_month']).size()      # denominator


def ltv_grid(col):
    """(source, lead_month) x M0..M(n-1): cumulative total. Activity illaatha vintages 0."""
    grid = (cells[col].unstack('k').reindex(columns=range(LTV_MONTHS)).fillna(0)
                      .cumsum(axis=1)                                         # M0, M0+M1, M0+M1+M2 ...
                      .reindex(prospect_count.index).fillna(0))
    return grid


def ltv_per_prospect(grid):
    per = grid.div(prospect_count, axis=0)
    lead_months = per.index.get_level_values('lead_month')
    for k in range(LTV_MONTHS):
        per.loc[(lead_months + k) > LAST_FULL_MONTH, k] = np.nan              # muzhuvan aakaatha maasam: blank
    per.columns = [f'M{k}' for k in range(LTV_MONTHS)]
    per.insert(0, 'Prospects', prospect_count)
    return per


def ltv_summary(grid):
    lead_months = grid.index.get_level_values('lead_month')
    rows = {}
    for k in range(LTV_MONTHS):
        ok = np.asarray((lead_months + k) <= LAST_FULL_MONTH)                # Mk vare ethiya vintages
        num = grid.loc[ok, k].groupby(level='source').sum()
        den = prospect_count[ok].groupby(level='source').sum()
        rows[f'M{k}'] = ratio(num, den)
    out = pd.DataFrame(rows)
    out.insert(0, 'Prospects', prospect_count.groupby(level='source').sum())
    out.index.name = 'Lead Source'
    return sources_first(out, by='Prospects')


house_grid, netdep_grid = ltv_grid('house'), ltv_grid('net_dep')
ltv_house = ltv_per_prospect(house_grid)
ltv_netdep = ltv_per_prospect(netdep_grid)
ltv_house_summary = ltv_summary(house_grid)
ltv_netdep_summary = ltv_summary(netdep_grid)
print("House net per prospect (cumulative):")
print(ltv_house_summary.round(1).to_string())


# %% 11. REPEAT AND RETENTION (ANALYSIS maasangalil FTD aaya clients) -----------------------------------------------
# Chinthikkunna reethi: oru source-inte clients orikkal deposit chythu poyaal valiya value illa.
#   * Redeposit: 30 divasathinullil (mature aayavaril), ithu vare, 2nd deposit-inu ethra divasam.
#   * FTD kazhinju days 0-29, 30-59, 60-89: oro window-ilum trade chythavar (aa window ethiyavaril).
#   * Ippozhum active, dormant, full withdrawal.
#   * Oro FTD client-um ithu vare ethra net deposit, house net thannu (mean-um median-um).
banner("11. Repeat and retention")
F = clients[clients['ftd_month'].isin(A_MONTHS)].reset_index()
FA = with_all(F)
g = FA.groupby('source')
m30 = FA[FA['mature_30']].groupby('source')
m60 = FA[FA['mature_60']].groupby('source')
m90 = FA[FA['mature_90']].groupby('source')
retention = pd.DataFrame({
    'FTD Clients': g.size(),
    'Redeposit within 30d %': m30['redep_30d'].mean(),
    'Redeposit ever %': g['n_deposits'].apply(lambda x: (x >= 2).mean()),
    'Median days FTD to 2nd deposit': g['dep2_days'].median(),
    'Deposits per Client': g['n_deposits'].mean(),
    'Traded ever %': g['n_trades'].apply(lambda x: (x > 0).mean()),
    'Traded days 0-29 %': m30['trade_d0_29'].mean(),
    'Traded days 30-59 %': m60['trade_d30_59'].mean(),
    'Traded days 60-89 %': m90['trade_d60_89'].mean(),
    f'Active last {ACTIVE_DAYS}d %': g['active_recent'].mean(),
    'Dormant %': g['dormant'].mean(),
    'Full Withdrawal %': g['full_withdraw'].mean(),
    'Net Deposit per Client': g['net_dep'].mean(),
    'House Net per Client': g['house'].mean(),
    'Median House Net per Client': g['house'].median(),
})
retention = sources_first(retention, by='FTD Clients')
retention.index.name = 'Lead Source'
print(retention.round(2).to_string())


# %% 12. TRADING QUALITY ---------------------------------------------------------------------------------------
# Chinthikkunna reethi: trade chyyunna clients engane trade chyyunnu?
#   * Trades ennam, trade size (volume / trades), volume per trader.
#   * NBP: balance negative aayi house reset chythavar (house-inu chelavu, risky clients).
#   * Blown: aadyathe 30 divasathil FTD-inte 90%+ trade-il nashtam. Kooduthal aanenkil clients pettennu pokum:
#     house-inu ippozhathe laabham, pakshe adutha deposit illa.
banner("12. Trading quality")
traders_f = FA[FA['n_trades'] > 0]
gt = traders_f.groupby('source')
blown_base = FA[FA['mature_30'] & FA['ftd_amt'].gt(0)].groupby('source')
trading = pd.DataFrame({
    'Traders': gt.size(),
    'Trades per Trader': gt['n_trades'].mean(),
    'Median Trades per Trader': gt['n_trades'].median(),
    'Avg Trade Size': ratio(gt['vol'].sum(), gt['n_trades'].sum()),
    'Volume per Trader': gt['vol'].mean(),
    'NBP Clients %': gt['nbp_count'].apply(lambda x: (x > 0).mean()),
    'NBP Amount per Trader': gt['nbp_amt'].mean(),
    'House Net per Trader': gt['house'].mean(),
    'Blown in first 30d %': blown_base['blown_30d'].mean(),
})
trading = sources_first(trading, by='Traders')
trading.index.name = 'Lead Source'
print(trading.round(2).to_string())


# %% 13. FTD SIZE BANDS ------------------------------------------------------------------------------------------
# Chinthikkunna reethi: valiya FTD-kal valiya value tharunno? Ethu source valiya FTD konduvarunnu?
#   pd.cut = number-ine bands-ilekku (right=False: [0, 1000) ennathu 0 muthal 999.99 vare).
banner("13. FTD size bands")


def band_label(lo, hi):
    return f"{lo:,.0f}+" if hi == float('inf') else f"{lo:,.0f} - {hi:,.0f}"


BAND_LABELS = [band_label(lo, hi) for lo, hi in zip(FTD_BANDS[:-1], FTD_BANDS[1:])]
FB = FA.dropna(subset=['ftd_amt']).copy()
FB['FTD Band'] = pd.cut(FB['ftd_amt'], FTD_BANDS, labels=BAND_LABELS, right=False)
bands = FB.groupby(['source', 'FTD Band'], observed=False).agg(**{
    'Clients': ('cid', 'size'),
    'Net Deposit per Client': ('net_dep', 'mean'),
    'House Net per Client': ('house', 'mean'),
    'Active %': ('active_recent', 'mean'),
})
bands['Share of Source %'] = ratio(bands['Clients'], bands.groupby(level='source')['Clients'].transform('sum'))
band_share = bands['Share of Source %'].unstack('FTD Band')
band_share.columns = band_share.columns.astype(str)        # category columns -> text (puthiya column add chyyaan)
band_share = sources_first(band_share.assign(_n=FB.groupby('source').size()), by='_n').drop(columns='_n')
band_share.index.name = 'Lead Source'
print(band_share.round(3).to_string())


# %% 14. ATTRIBUTION: FTD credit ethu source-inu? ------------------------------------------------------------------
# Chinthikkunna reethi: report "convert aaya lead"-inte source edukkunnu. Pakshe client aadyam vere source-il
#   ninnu vannathu aakaam. Moonnu rules-ilum FTD count kaanichaal: ethu source "assist" chyyunnu, ethu "close" chyyunnu.
#   Randum orupole aanenkil attribution prashnam illa.
banner("14. Attribution")
attribution = pd.DataFrame({
    'FTD (converted lead, used in reports)': F.groupby('source').size(),
    'FTD (first touch)': F.groupby('first_touch').size(),
    'FTD (last touch)': F.groupby('last_touch').size(),
    'FTD clients with 2+ sources': F[F['n_sources'] > 1].groupby('source').size(),
}).fillna(0).astype(int)
attribution.loc[ALL] = attribution.sum()
attribution = sources_first(attribution, by='FTD (converted lead, used in reports)')
attribution.index.name = 'Lead Source'
print(attribution.to_string())


# %% 15. TREND: oro source, maasam maasam ----------------------------------------------------------------------------
# Chinthikkunna reethi: oru maasam maathram nokkiyaal "ithu nallathaano" ennu ariyilla. Trend-umaayi compare:
#   last full month vs previous month, vs athinu munpathe 3 maasathinte average.
banner("15. Trend")
T_MONTHS = months_between(TREND_START, DATA_END.to_period('M'))


def by_month(frame, month_col, value=None):
    """source x maasam table: value illenkil rows ennam, undenkil value-inte sum."""
    fa = with_all(frame)
    grp = fa.groupby(['source', month_col])
    s = grp.size() if value is None else grp[value].sum()
    return s.unstack(month_col).reindex(columns=T_MONTHS).fillna(0)


ledger_src = led.assign(source=led['ClientID'].map(clients['source']))
trader_months = ledger_src[ledger_src['LedgerType'].eq(BILL)].drop_duplicates(['ClientID', 'month'])
trend = {
    'Leads': by_month(leads, 'lead_month'),
    'Aggregate Conversions': by_month(leads.dropna(subset=['converted_at'])
                                           .assign(m=lambda d: d['converted_at'].dt.to_period('M')), 'm'),
    'FTD': by_month(clients.dropna(subset=['ftd_date']).reset_index(), 'ftd_month'),
    'Deposits': by_month(ledger_src, 'month', 'dep'),
    'Net Deposits': by_month(ledger_src, 'month', 'net_dep'),
    'House Net': by_month(ledger_src, 'month', 'house'),
    'Traders': by_month(trader_months, 'month'),
}
for name, tab in trend.items():
    last, prev = LAST_FULL_MONTH, LAST_FULL_MONTH - 1
    base3 = [last - i for i in (1, 2, 3)]
    if last in tab.columns and prev in tab.columns:
        tab[f"{last.strftime('%b')} vs {prev.strftime('%b')} %"] = ratio(tab[last] - tab[prev], tab[prev].abs())
    cols3 = [m for m in base3 if m in tab.columns]
    if last in tab.columns and cols3:
        avg3 = tab[cols3].mean(axis=1)
        tab[f"{last.strftime('%b')} vs 3-month avg %"] = ratio(tab[last] - avg3, avg3.abs())
    tab.columns = [c.strftime('%b %Y') if isinstance(c, pd.Period) else c for c in tab.columns]   # Period f-string format sweekarikkilla: strftime
    order = tab.drop(columns=[c for c in tab.columns if '%' in c]).sum(axis=1)
    trend[name] = sources_first(tab.assign(_n=order), by='_n').drop(columns='_n')
    trend[name].index.name = 'Lead Source'
print(trend['FTD'].to_string())


# %% 16. SOURCE SCORE (directional) -------------------------------------------------------------------------------
# Chinthikkunna reethi: oro source-um 4 kaaryathil rank chythu, average rank = score (0-100).
#   * FTD within 30d % (lead quality + conversion)
#   * House net per prospect at M2 (value)
#   * Traded days 30-59 % (clients nilkkunnundo)
#   * Net deposit per FTD client (paisa akathu nilkkunnundo)
#   Small sample sources ozhivaakki. Spend illaathathu kondu ithu "cost-adjusted" alla: directional maathram.
#   Score maathram nokkaruthu: components koode nokkuka (ethu kaaranam score kooduthal / kuravu).
banner("16. Source score")
components = pd.DataFrame({
    'Prospects': vintage_by_source['Prospects'],
    f'FTD within {SCORE_WINDOW}d %': vintage_by_source[f'FTD within {SCORE_WINDOW}d %'],
    f'House Net per Prospect M{SCORE_LTV_MONTH}': ltv_house_summary.get(f'M{SCORE_LTV_MONTH}'),
    'Traded days 30-59 %': retention['Traded days 30-59 %'],
    'Net Deposit per FTD Client': retention['Net Deposit per Client'],
}).drop(index=ALL, errors='ignore')
eligible = components['Prospects'] >= MIN_LEADS
ranks = components.loc[eligible].drop(columns='Prospects').rank(pct=True)   # 1.0 = ettavum nallathu
score = components.copy()
score['Score (0-100)'] = (ranks.mean(axis=1) * 100).round(0)
score['Note'] = np.where(eligible, '', f'under {MIN_LEADS} prospects: not scored')
score = score.sort_values('Score (0-100)', ascending=False)
score.index.name = 'Lead Source'
print(score.round(3).to_string())


# %% 17. EXCEL EXPORT ----------------------------------------------------------------------------------------------
# Chinthikkunna reethi: oro analysis-um oru sheet. Header style, number formats header-il ninnu theerumaanikkum:
#   header-il '%' undenkil 0.0% (values 0.25 pole fraction aanu), 'days' / 'per Client' counts 0.0, baakki #,##0.
banner("17. Export")
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

NUM_FMT = '#,##0;[Red]-#,##0;"-"'          # Indian commas venel: Excel-il Format Cells-il maattaam
DEC_FMT = '#,##0.0;[Red]-#,##0.0;"-"'
PCT_FMT = '0.0%'
HEAD_FILL = PatternFill('solid', fgColor='1F3864')
HEAD_FONT = Font(name='Arial', bold=True, color='FFFFFF', size=10)
TITLE_FONT = Font(name='Arial', bold=True, size=12, color='1F3864')
BODY_FONT = Font(name='Arial', size=10)


def flat(frame):
    """Index-ine columns aakki, Period-ukal text aakki (Excel Period ezhuthilla)."""
    out = frame.reset_index()
    out.columns = [str(c) for c in out.columns]
    for c in out.columns:
        if isinstance(out[c].dtype, pd.PeriodDtype):
            out[c] = out[c].dt.strftime('%b %Y')
    return out


def number_format(header):
    h = header.lower()
    if '%' in header:
        return PCT_FMT
    if 'days' in h or 'per client' in h or 'per trader' in h and 'trades' in h:
        return DEC_FMT
    return NUM_FMT


def write_block(xw, sheet, frame, startrow=0, title=None, id_cols=1):
    """Oru table sheet-il startrow muthal; title undenkil athinu mukalil. Adutha free row return chyyum."""
    data = flat(frame)
    first = startrow + (1 if title else 0)
    data.to_excel(xw, sheet_name=sheet, startrow=first, index=False)
    ws = xw.sheets[sheet]
    if title:
        ws.cell(startrow + 1, 1, title).font = TITLE_FONT
    head = first + 1                                        # openpyxl rows 1 muthal
    for j, name in enumerate(data.columns, 1):
        c = ws.cell(head, j)
        c.font, c.fill = HEAD_FONT, HEAD_FILL
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        fmt = number_format(name)
        for r in range(head + 1, head + 1 + len(data)):
            cell = ws.cell(r, j)
            cell.font = BODY_FONT
            if j > id_cols and isinstance(cell.value, (int, float)):
                cell.number_format = fmt
        width = max(12, min(40, len(name) + 2)) if j > id_cols else max(16, int(data[name].astype(str).str.len().max() or 0) + 2)
        ws.column_dimensions[get_column_letter(j)].width = max(ws.column_dimensions[get_column_letter(j)].width or 0, width)
    ws.row_dimensions[head].height = 32
    for r in range(head + 1, head + 1 + len(data)):
        if ws.cell(r, 1).value == ALL:                      # total row bold
            for j in range(1, len(data.columns) + 1):
                ws.cell(r, j).font = Font(name='Arial', size=10, bold=True)
    return head + len(data) + 2


README = pd.DataFrame([
    ('Data Quality', 'Checks on the leads file and the ledger before reading any number: missing ledger days, '
                     'CRM vs ledger FTD, repeated rows, clients not found in the ledger.'),
    ('Scorecard <month>', 'One row per lead source for the month. Adds medians, withdrawals, net deposits '
                          '(deposits - withdrawals), house net (the house view of BILL, NBP, fees and adjustments: '
                          'positive = house gained), top-client concentration, shares of the total, and a small-sample flag.'),
    ('Vintage Conversion', 'Leads from the analysis months: % converted (CRM converted_at) and % with an FTD (ledger) '
                           'within 7 / 30 / 60 days of the lead. Only leads old enough for each window are counted. '
                           'Prospects = leads without a client ID + each client once.'),
    ('Funnel Speed', 'Median days lead to conversion, lead to FTD, FTD to first trade.'),
    ('LTV House / LTV Net Dep', 'Cumulative house net (or net deposit) per prospect, by lead month, from the lead month '
                                '(M0) onwards. Cells after the last complete month are blank. Summary = mature vintages only.'),
    ('Repeat & Retention', 'Clients whose FTD falls in the analysis months: redeposits, trading in days 0-29 / 30-59 / '
                           '60-89 after the FTD, still active, dormant, full withdrawal, value per client.'),
    ('Trading Quality', 'Trades, trade size, NBP, house net per trader, and clients who lost 90%+ of their FTD '
                        'in the first 30 days.'),
    ('FTD Bands', 'FTD clients by FTD size: share of each source, and the value of each band.'),
    ('Attribution', 'FTDs credited by three rules: the converted lead (used in reports), first touch, last touch.'),
    ('Trend', 'Each source by month, with the last complete month against the previous month and the 3-month average.'),
    ('Source Score', 'Directional ranking from four components (FTD within 30d, house net per prospect at M2, '
                     'trading in days 30-59, net deposit per FTD client). Not cost-adjusted: no spend data.'),
    ('Not included', 'Marketing spend (cost per lead / FTD, ROI, payback), dialer and CRE data (speed to lead), '
                     'campaign and ad-set breakdown: the data is not in the leads file or the ledger.'),
], columns=['Sheet', 'What it shows'])

settings_text = (f"Report months {', '.join(REPORT_MONTHS)} | analysis {ANALYSIS_START} to {ANALYSIS_END} | "
                 f"ledger to {DATA_END:%d %b %Y %H:%M} IST | Old Portal_1YT {'included' if INCLUDE_OLD_PORTAL else 'excluded'}")

out_path = Path(OUTPUT_DIR) / f"Lead_Source_Deep_Analysis_{pd.Timestamp.now():%Y%m%d_%H%M%S}.xlsx"
with pd.ExcelWriter(out_path, engine='openpyxl') as xw:
    r = write_block(xw, 'README', README.set_index('Sheet'), title=settings_text)
    xw.sheets['README'].column_dimensions['B'].width = 120
    for row in xw.sheets['README'].iter_rows(min_row=3, min_col=2, max_col=2):
        row[0].alignment = Alignment(wrap_text=True, vertical='top')
    write_block(xw, 'Data Quality', dq.set_index('Check'))
    for m, sc in scorecards.items():
        write_block(xw, f"Scorecard {pd.Period(m, 'M').strftime('%b %Y')}", sc)
    r = write_block(xw, 'Vintage Conversion', vintage_by_source, title='All analysis months together')
    write_block(xw, 'Vintage Conversion', vintage_by_month, startrow=r, title='By lead month', id_cols=2)
    write_block(xw, 'Funnel Speed', speed)
    r = write_block(xw, 'LTV House', ltv_house_summary, title='House net per prospect, cumulative (mature vintages)')
    write_block(xw, 'LTV House', ltv_house, startrow=r, title='By lead month', id_cols=2)
    r = write_block(xw, 'LTV Net Dep', ltv_netdep_summary, title='Net deposit per prospect, cumulative (mature vintages)')
    write_block(xw, 'LTV Net Dep', ltv_netdep, startrow=r, title='By lead month', id_cols=2)
    write_block(xw, 'Repeat & Retention', retention)
    write_block(xw, 'Trading Quality', trading)
    r = write_block(xw, 'FTD Bands', band_share, title='Share of each source\'s FTD clients')
    write_block(xw, 'FTD Bands', bands, startrow=r, title='Value by band', id_cols=2)
    write_block(xw, 'Attribution', attribution)
    r = 0
    for name, tab in trend.items():
        r = write_block(xw, 'Trend', tab, startrow=r, title=name)
    write_block(xw, 'Source Score', score)
    for ws in xw.book.worksheets:
        ws.sheet_view.showGridLines = False

print("Saved:", out_path)


# %% 18. DATA KITTUMBOL ADD CHYYENDATHU (ippol data illa) -----------------------------------------------------------
# 1. Marketing spend (Meta / Google Ads export: maasam, source, spend):
#       spend table source x maasam -> scorecard-il 'Cost per Lead' = spend / Leads, 'Cost per FTD' = spend / FTD;
#       LTV sheet-il 'House Net per Prospect' / 'Cost per Lead' = ROI; M ethra-il 1 kadakkunnu = payback maasam.
# 2. Dialer / CRM call data (lead id, first call time, CRE):
#       lead vannu aadyathe call-inu ethra minute (speed to lead), contact rate; source x CRE conversion.
#       Source mosham aano, team vaikiyaano ennu ithu kondu ariyaam.
# 3. Campaign / ad set / creative (leads file-il column undenkil):
#       SOURCE column 'source' ennathinu pakaram 'source + campaign' aakki scorecard, vintage, LTV veendum run.
