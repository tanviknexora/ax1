"""
ledger_checks.py - quick daily checks on the ledger folders and cache.

Put this file next to ledger_loader.py (Videos\\Office) and, in Jupyter:

    import ledger_checks as C
    C.daily()                              # the morning routine: every check below, in order

or one at a time:

    C.folder_report()                      # every CSV: rows, first/last time, blank dates, cached?
    C.missing_days("2026-11-01", "2026-11-30")   # days with no ledger rows
    C.rows_per_day("2026-11-01", "2026-12-01")   # rows per day (spot thin days)
    C.files_for("2026-11-01", "2026-12-01")      # which files hold rows in a date range
    C.peek("Sep 10")                       # raw first rows of one CSV: dates as written, columns
    C.stray_folders()                      # CSVs sitting in backup / "removed" folders next to the append folder
    C.restore("zynix_led_append_removed")  # move them back into the append folder (asks first)
    C.repeats()                            # repeated append rows (removed) and identical base rows (kept)

Nothing here deletes or edits a CSV. restore() is the only function that moves files,
and only after you type "yes".
"""
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import polars as pl

import ledger_loader as L

pd.set_option("display.width", 200)
pd.set_option("display.max_columns", 20)


# ---- helpers ----------------------------------------------------------------
def _d(value):
    """'2026-11-01' / date / datetime -> datetime at midnight."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return datetime.fromisoformat(str(value))


def _sources():
    """[(csv path, kind, cache path)] for every CSV the loader reads."""
    out = []
    for csv, reader, name in L._sources(L.BASE_LEDGER_PATH, L.APPEND_FOLDER):
        kind = "base" if name.startswith("base__") else "append"
        out.append((Path(csv), kind, Path(L.CACHE_DIR) / name))
    return out


def _ranges(days):
    """[1 Nov, 2 Nov, 3 Nov, 7 Nov] -> ['2026-11-01 to 2026-11-03 (3 days)', '2026-11-07']"""
    out, run = [], [days[0]]
    for d in days[1:] + [None]:
        if d is not None and d - run[-1] == timedelta(days=1):
            run.append(d)
            continue
        out.append(str(run[0]) if len(run) == 1 else f"{run[0]} to {run[-1]} ({len(run)} days)")
        run = [d]
    return out


# ---- 1. what files are there ---------------------------------------------------
def folder_report(build=True):
    """
    One row per CSV the loader reads: rows, first and last CreatedAt, blank dates, cache state.
    build=True first brings the cache up to date (as get_final_ledger would).
    """
    if build:
        L.build_cache()
    rows = []
    for csv, kind, cache in _sources():
        info = {"file": csv.name, "kind": kind, "size MB": round(csv.stat().st_size / 1e6, 1) if csv.exists() else None}
        if cache.exists():
            s = (pl.scan_parquet(cache)
                   .select(pl.len().alias("rows"),
                           pl.col("CreatedAt").null_count().alias("blank dates"),
                           pl.col("CreatedAt").min().alias("first"),
                           pl.col("CreatedAt").max().alias("last"))
                   .collect().row(0, named=True))
            info.update(s)
            info["cached"] = "yes" if cache.stat().st_mtime >= csv.stat().st_mtime else "STALE"
        else:
            info["cached"] = "NO"
        rows.append(info)
    df = pd.DataFrame(rows).sort_values("first", na_position="first").reset_index(drop=True)
    bad = df[(df["blank dates"].fillna(0) > 0) | (df["cached"] != "yes")]
    print(f"{len(df)} files ({(df['kind'] == 'append').sum()} append + base) | "
          f"ledger from {df['first'].min()} to {df['last'].max()}")
    if len(bad):
        print(f"ATTENTION: {len(bad)} file(s) with blank dates or no/stale cache - see the 'blank dates' and 'cached' columns")
    return df


# ---- 2. are any days missing -------------------------------------------------
def rows_per_day(start, end):
    """Rows per day between start (included) and end (excluded), from the final ledger (repeats removed)."""
    led = L.get_final_ledger(start=_d(start), end=_d(end), columns=["ClientID", "CreatedAt", "LedgerType"])
    per = (led.group_by(pl.col("CreatedAt").dt.date().alias("day")).len().sort("day").to_pandas()
              .rename(columns={"len": "rows"}).set_index("day")["rows"])
    days = pd.date_range(_d(start), _d(end) - timedelta(days=1), freq="D").date
    return per.reindex(days, fill_value=0)


def missing_days(start, end_inclusive=None):
    """
    Days with no ledger rows from start to end_inclusive (default: yesterday).
    Also lists 'thin' days: under 20% of the median day, often a half export.
    """
    end_inclusive = _d(end_inclusive) if end_inclusive else datetime.combine(date.today() - timedelta(days=1), datetime.min.time())
    per = rows_per_day(start, end_inclusive + timedelta(days=1))
    missing = [d for d, n in per.items() if n == 0]
    median = per[per > 0].median() if (per > 0).any() else 0
    thin = [(d, int(n)) for d, n in per.items() if 0 < n < 0.2 * median]
    print(f"{len(per)} days from {per.index[0]} to {per.index[-1]}: {len(missing)} missing, {len(thin)} thin "
          f"(median {median:,.0f} rows a day)")
    if missing:
        print("  missing:", ", ".join(_ranges(missing)))
    if thin:
        print("  thin   :", ", ".join(f"{d} ({n:,})" for d, n in thin))
    return missing


# ---- 3. which files cover a period -------------------------------------------
def files_for(start, end):
    """Each cached file with rows between start (included) and end (excluded), and how many of its rows fall there."""
    s, e = _d(start), _d(end)
    out = []
    for csv, kind, cache in _sources():
        if not cache.exists():
            continue
        r = (pl.scan_parquet(cache)
               .select(pl.len().alias("total"),
                       ((pl.col("CreatedAt") >= s) & (pl.col("CreatedAt") < e)).sum().alias("in range"),
                       pl.col("CreatedAt").filter((pl.col("CreatedAt") >= s) & (pl.col("CreatedAt") < e)).min().alias("first"),
                       pl.col("CreatedAt").filter((pl.col("CreatedAt") >= s) & (pl.col("CreatedAt") < e)).max().alias("last"))
               .collect().row(0, named=True))
        if r["in range"]:
            out.append({"file": csv.name, "kind": kind, **r,
                        "only this range": r["in range"] == r["total"]})
    return pd.DataFrame(out).sort_values("first").reset_index(drop=True) if out else pd.DataFrame()


# ---- 4. look inside one CSV --------------------------------------------------
def peek(name_part, n=5):
    """
    The first n rows of the CSV whose name contains name_part, read as text (exactly as written),
    plus what the loader made of its dates. Use it when a file 'doesn't show up'.
    """
    matches = [c for c, _, _ in _sources() if name_part.lower() in c.name.lower()]
    if not matches:
        print(f"No CSV with '{name_part}' in its name in {L.APPEND_FOLDER} or the base path.")
        return None
    csv, kind, cache = next((c, k, p) for c, k, p in _sources() if c == matches[0])
    raw = pl.read_csv(csv, n_rows=n, infer_schema_length=0)
    print(f"{csv.name} ({kind}) | columns: {raw.columns}")
    date_col = "date_time" if "date_time" in raw.columns else next((c for c in raw.columns if c.lower().replace(' ', '') == "createdat"), None)
    if date_col:
        print(f"  raw {date_col}: {raw[date_col].to_list()}")
        if any(str(v).endswith("Z") for v in raw[date_col].to_list()):
            print("  note: times end in 'Z' (UTC by convention). The loader reads them as local clock times.")
    if cache.exists():
        c = pl.read_parquet(cache)
        print(f"  cached: {len(c):,} rows | blank dates {c['CreatedAt'].null_count():,} | "
              f"{c['CreatedAt'].min()} to {c['CreatedAt'].max()}")
    return raw


# ---- 5. files parked outside the append folder ------------------------------
def stray_folders():
    """CSV files in folders next to the append folder (backups, '_removed', '_old' ...): the loader doesn't read them."""
    parent = Path(L.APPEND_FOLDER).parent
    found = {}
    skip = {Path(L.APPEND_FOLDER).resolve(), Path(L.CACHE_DIR).resolve(), Path(L.BASE_LEDGER_PATH).parent.resolve()}
    for folder in sorted(p for p in parent.iterdir() if p.is_dir() and p.resolve() not in skip):
        csvs = sorted(folder.glob("*.csv"))
        if csvs:
            found[folder.name] = [c.name for c in csvs]
    if not found:
        print("No CSVs parked next to the append folder.")
    for name, files in found.items():
        print(f"{name}: {len(files)} CSV(s) NOT read by the loader, e.g. {files[:5]}")
    return found


def restore(folder_name):
    """Move every CSV from a folder next to the append folder back into it. Asks before moving."""
    src = Path(L.APPEND_FOLDER).parent / folder_name
    csvs = sorted(src.glob("*.csv"))
    if not csvs:
        print(f"No CSVs in {src}.")
        return 0
    clash = [c.name for c in csvs if (Path(L.APPEND_FOLDER) / c.name).exists()]
    if clash:
        print(f"Stopped: {len(clash)} file(s) already exist in the append folder with the same name: {clash[:5]}")
        return 0
    if input(f"Move {len(csvs)} CSV(s) from {src.name} into {Path(L.APPEND_FOLDER).name}? Type yes: ").strip().lower() != "yes":
        print("Nothing moved.")
        return 0
    for c in csvs:
        shutil.move(str(c), str(Path(L.APPEND_FOLDER) / c.name))
    print(f"Moved {len(csvs)} file(s). The next get_final_ledger() re-caches them.")
    return len(csvs)


# ---- 6. repeats ---------------------------------------------------------------
def repeats():
    """How many repeated append rows get_final_ledger removes, per day, and identical base rows (kept)."""
    return L.repeat_report()


# ---- the morning routine --------------------------------------------------------
def daily(days_back=45):
    """Every check, in order. Read the ATTENTION lines; everything else is for reference."""
    print("=" * 100, "\n1. Loader version:", getattr(L, "LOADER_VERSION", "OLD (no LOADER_VERSION)"))
    print("=" * 100, "\n2. Files and cache")
    report = folder_report()
    try:
        from IPython.display import display
        display(report.tail(10))
    except ImportError:
        print(report.tail(10).to_string())
    print("=" * 100, "\n3. Files parked outside the append folder")
    stray_folders()
    print("=" * 100, f"\n4. Missing or thin days in the last {days_back} days")
    start = date.today() - timedelta(days=days_back)
    missing_days(start)
    last = report["last"].max()
    print("=" * 100, f"\n5. Latest ledger time: {last}  (yesterday's data should end near 23:59)")
    return report


if __name__ == "__main__":
    daily()
