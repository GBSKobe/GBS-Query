import re
import pandas as pd
from functools import lru_cache
from pathlib import Path
import warnings
warnings.filterwarnings("ignore")

def _parse_date_str(s: str) -> "pd.Timestamp | None":
    """Parse m/d/yy, m/d/yyyy, m-d-yy, yyyy-mm-dd — normalizing 2-digit years to 20xx."""
    if not s:
        return None
    s = s.strip()
    m = re.match(r'^(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})$', s)
    if m:
        mo, dy, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if yr < 100:
            yr += 2000
        try:
            ts = pd.Timestamp(year=yr, month=mo, day=dy)
            return ts if 1995 <= ts.year <= 2099 else None
        except Exception:
            return None
    try:
        ts = pd.Timestamp(s)
        return ts if 1995 <= ts.year <= 2099 else None
    except Exception:
        return None


# Plausibility window for an extracted expiry — anything outside is a parse
# artifact (a part/PO/phone number that merely looks like a year). Computed
# once at import; the process is short-lived enough that the cap stays current.
_MIN_EXPIRY_YEAR = 2010
_MAX_EXPIRY_YEAR = pd.Timestamp.today().year + 8

# Range separators seen in the data: dashes, the word "to"/"thru"/"through",
# and "??" (an en/em-dash mangled during Excel import).
_DATE_SEP = r'(?:\s*[-–—]\s*|\s+to\s+|\s+thru\s+|\s+through\s+|\s*\?\?\s*)'


@lru_cache(maxsize=100_000)
def _extract_expiry_date(title: str) -> "pd.Timestamp | None":
    """Extract a contract end/expiry date from an item title, then sanity-gate it.

    The gate is the backstop: no matter which rule fires, a result outside
    [_MIN_EXPIRY_YEAR, _MAX_EXPIRY_YEAR] is rejected as a false positive
    (e.g. a part number ending in '2053')."""
    d = _extract_expiry_raw(title)
    if d is None:
        return None
    if not (_MIN_EXPIRY_YEAR <= d.year <= _MAX_EXPIRY_YEAR):
        return None
    return d


def _extract_expiry_raw(title: str) -> "pd.Timestamp | None":
    """
    Extract an explicit contract end/expiry date from an item title.
    Priority: explicit date range end > end-date keyword > fiscal year end > lone year.
    """
    if not title or not isinstance(title, str):
        return None
    t = title.strip()

    # Date range "M/D/YY(YY) <sep> M/D/YY(YY)" — sep is dash / "to" / "thru" / "??"
    # e.g. "5/29/22-5/28/23", "02/28/24 to 11/27/24", "06/30/2023 ?? 06/29/2024".
    # No trailing \b: the end date may run straight into text ("12/1/21Salesforce").
    m = re.search(
        r'\b\d{1,2}/\d{1,2}/(?:\d{4}|\d{2})' + _DATE_SEP + r'(\d{1,2}/\d{1,2}/(?:\d{4}|\d{2}))',
        t, re.IGNORECASE
    )
    if m:
        d = _parse_date_str(m.group(1))
        if d is not None:
            return d

    # ISO range "YYYY-MM-DD <sep> YYYY-MM-DD" (dash or "to")
    m = re.search(
        r'\b\d{4}-\d{2}-\d{2}(?:\s*[-–—]\s*|\s+to\s+|\s*\?\?\s*)(\d{4}-\d{2}-\d{2})\b', t, re.IGNORECASE
    )
    if m:
        d = _parse_date_str(m.group(1))
        if d is not None:
            return d

    # Keywords: "through/thru/ending/expires/exp/end date/end:/term end/valid until" + date
    m = re.search(
        r'\b(?:through|thru|ending|expires?|expiration|exp\.?|end\s*date|'
        r'term\s*end(?:ing|s)?|valid\s*(?:until|thru|through)|end)[:\s]+'
        r'(\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})|\d{4}[/-]\d{2}[/-]\d{2})',
        t, re.IGNORECASE
    )
    if m:
        d = _parse_date_str(m.group(1))
        if d is not None:
            return d

    # "DD-Mon-YYYY" like "30-Jun-2026", and range "DD-Mon-YYYY to DD-Mon-YYYY"
    m = re.search(
        r'\b\d{1,2}[-\s][A-Za-z]{3}[-\s]\d{2,4}' + _DATE_SEP + r'(\d{1,2}[-\s][A-Za-z]{3}[-\s]\d{2,4})\b',
        t, re.IGNORECASE
    )
    if m:
        try:
            return pd.Timestamp(m.group(1))
        except Exception:
            pass
    m = re.search(r'\b(\d{1,2}-[A-Za-z]{3}-\d{4})\b', t)
    if m:
        try:
            return pd.Timestamp(m.group(1))
        except Exception:
            pass

    # Short fiscal year RANGE "YY/YY - YY/YY" e.g. "21/22 - 22/23" → June 30 end year
    m = re.search(r'\b(2\d)[/-](2\d)\s*[-–]\s*(2\d)[/-](2\d)\b', t)
    if m:
        end_yy = int(m.group(4))
        try:
            return pd.Timestamp(f"{2000 + end_yy}-06-30")
        except Exception:
            pass

    # "YY to YY FY" e.g. "Year 2 24 to 25FY" → June 30 of end year
    m = re.search(r'\b(2\d)\s+to\s+(2\d)\s*FY\b', t, re.IGNORECASE)
    if m:
        try:
            return pd.Timestamp(f"{2000 + int(m.group(2))}-06-30")
        except Exception:
            pass

    # Single short fiscal year "YY/YY" e.g. "24/25" → June 30 2025 (consecutive only)
    m = re.search(r'\b(2\d)[/-](2\d)\b(?![/\d-])', t)
    if m:
        start_yy, end_yy = int(m.group(1)), int(m.group(2))
        if end_yy == (start_yy + 1) % 100:
            try:
                return pd.Timestamp(f"{2000 + end_yy}-06-30")
            except Exception:
                pass

    # Fiscal year range "YYYY-YYYY" → June 30 of end year (CA fiscal year)
    m = re.search(r'\b(20\d{2})[-/](20\d{2})\b', t)
    if m:
        try:
            return pd.Timestamp(f"{m.group(2)}-06-30")
        except Exception:
            pass

    # Mixed fiscal range "YYYY-YY" e.g. "2023-26" → June 30 2026
    # End must exceed the start's last two digits (rejects months "2023-06")
    # and span at most 10 years (rejects part numbers). Lookbehind (?<!\d)
    # stops it firing inside a longer digit run.
    m = re.search(r'(?<!\d)(20\d{2})[-/](\d{2})\b(?![/\d.-])', t)
    if m:
        start_yr, end_yy = int(m.group(1)), int(m.group(2))
        if end_yy > start_yr % 100 and (end_yy - start_yr % 100) <= 10:
            try:
                return pd.Timestamp(f"{2000 + end_yy}-06-30")
            except Exception:
                pass

    # "FY YYYY" or "FY YYYY-YY" → June 30 of that year
    m = re.search(r'\bFY\s*(20\d{2})(?:-\d{2})?\b', t, re.IGNORECASE)
    if m:
        try:
            return pd.Timestamp(f"{m.group(1)}-06-30")
        except Exception:
            pass

    # Lone 4-digit year after a renewal keyword, or standing alone at the end.
    # (?<!\d) on BOTH alternatives prevents matching the tail of a part/PO number
    # ("RENEWAEP#162057" must NOT yield 2057, "C dw# 5462033" must NOT yield 2033).
    m = re.search(
        r'\b(?:renewal|subscription|support|maintenance|license)\s+(?<!\d)(20\d{2})\b'
        r'|(?<![\d/])(20\d{2})\s*$',
        t, re.IGNORECASE
    )
    if m:
        year = m.group(1) or m.group(2)
        try:
            return pd.Timestamp(f"{year}-06-30")
        except Exception:
            pass

    return None


# Word-based cadence terms, checked in order — "semi-annual" must match before
# "annual" would ("annual" alone also matches inside "semi-annual").
_WORD_TERMS = [
    (re.compile(r'\b(?:semi|bi)[\s-]?annual(?:ly)?\b'), 182),
    (re.compile(r'\bannual(?:ly)?\b|\byearly\b|\bper\s+(?:year|yr)\b|\bone[\s-]year\b'), 365),
    (re.compile(r'\bbiennial(?:ly)?\b'), 730),
    (re.compile(r'\bquarterly\b'), 91),
    (re.compile(r'\bmonthly\b|\bper\s+month\b'), 30),
]


@lru_cache(maxsize=100_000)
def _extract_term_days(title: str) -> "int | None":
    """
    Extract a stated CONTRACT term from an item title.

    Numeric durations first ("3 year", "3-yr", "(3 y", "36 months", "36 mo"),
    then cadence words ("annual", "annually", "yearly", "quarterly", "monthly").
    Numeric wins so "3 year term billed annually" reads as 3 years — the word
    is the billing cadence, the number is the contract.

    Guards against non-term durations:
      - a "N year(s)" preceded by "retention" is a data-retention feature,
        NOT the contract length ("retention - 10 years") — skip it.
      - contracts here run ≤5 years; longer "terms" are retention/noise.
      - "annualized" never matches ("annual" must end at a word boundary).
    """
    if not title or not isinstance(title, str):
        return None
    t = title.lower()

    for m in re.finditer(r'\b(\d{1,2})\s*[-]?\s*(?:years?|yrs?|y)\b', t):
        # Skip retention/warranty durations in the ~20 chars before the number
        preceding = t[max(0, m.start() - 22):m.start()]
        if re.search(r'retention|retain|warrant|archiv', preceding):
            continue
        n = int(m.group(1))
        if 1 <= n <= 5:            # ≤5-yr contract; 10-yr "terms" are retention
            return n * 365

    m = re.search(r'\b(\d{1,3})\s*[-]?\s*(?:months?|mos?|mo)\b', t)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 60:           # ≤5 years expressed in months
            return n * 30

    for rx, days in _WORD_TERMS:
        if rx.search(t):
            return days

    return None


def _best_explicit(grp, last: "pd.Timestamp") -> "pd.Timestamp | None":
    """Best explicit expiry across ALL rows of a product group (not just the
    latest purchase) — an older line item's stated end date may still be the
    contract end. Returns the latest explicit date that is after `last`."""
    best = None
    for title in grp["item_title"].dropna().astype(str):
        d = _extract_expiry_date(title)
        if d is not None and d > last and (best is None or d > best):
            best = d
    return best


def _term_from_group(grp) -> "int | None":
    """Stated term (days) from any row in the group — prefer the latest row's."""
    for title in reversed(list(grp.sort_values("start_date")["item_title"].dropna().astype(str))):
        term = _extract_term_days(title)
        if term:
            return term
    return None


def _prep_renewal_df(df: pd.DataFrame) -> pd.DataFrame:
    """Row-level renewal features computed once (vectorized over cached extractors)."""
    d = df.dropna(subset=["start_date"]).copy()
    titles = d["item_title"].astype(str)
    d["_product"] = titles.map(_product_family)
    d["_expiry"]  = titles.map(_extract_expiry_date)
    d["_term"]    = titles.map(_extract_term_days)
    return d


def _collect_groups(d: pd.DataFrame) -> list:
    """Single O(n) pass over the sorted rows → one record per
    (agency, use_case, product): unique purchase dates, spend, best explicit
    expiry, latest stated term. Replaces ~100K per-group pandas calls."""
    d = d.sort_values(["agency", "use_case", "_product", "start_date"])
    cols = ["agency", "use_case", "_product", "start_date", "total_price", "_expiry", "_term"]
    out = []
    cur = None
    for agency, use_case, product, ts, price, expiry, term in d[cols].itertuples(index=False, name=None):
        key = (agency, use_case, product)
        if cur is None or cur["key"] != key:
            if cur is not None:
                out.append(cur)
            cur = {"key": key, "dates": [], "total": 0.0, "expiry": None, "term": None}
        if not cur["dates"] or cur["dates"][-1] != ts:
            cur["dates"].append(ts)
        cur["total"] += float(price or 0)
        if expiry is not None and (cur["expiry"] is None or expiry > cur["expiry"]):
            cur["expiry"] = expiry
        if term and term == term:  # non-null, non-NaN
            cur["term"] = int(term)  # rows are date-sorted → ends at latest stated term
    if cur is not None:
        out.append(cur)
    for g in out:
        g["deltas"] = [
            (g["dates"][i + 1] - g["dates"][i]).days
            for i in range(len(g["dates"]) - 1)
        ]
        g["real_deltas"] = [x for x in g["deltas"] if 30 <= x <= 1830]
    return out


def _priors_from_groups(groups: list) -> tuple:
    """
    Typical renewal cycle per product family, learned from the data itself.

    product_prior[(use_case, product)] = median inter-purchase interval (days)
      across ALL agencies buying that product (≥3 observations).
    category_prior[use_case] = median across the category (≥5 observations).
    Stated contract terms contribute as additional cycle evidence.
    """
    prod_intervals: dict = {}
    cat_intervals: dict = {}
    for g in groups:
        _, use_case, product = g["key"]
        obs = list(g["real_deltas"])
        if g["term"] and 90 <= g["term"] <= 1830:
            obs.append(g["term"])
        for x in obs:
            prod_intervals.setdefault((use_case, product), []).append(x)
            cat_intervals.setdefault(use_case, []).append(x)

    product_prior = {
        k: int(pd.Series(v).median())
        for k, v in prod_intervals.items() if len(v) >= 3
    }
    category_prior = {
        k: int(pd.Series(v).median())
        for k, v in cat_intervals.items() if len(v) >= 5
    }
    return product_prior, category_prior


def _renewal_priors(df: pd.DataFrame) -> tuple:
    """Compatibility wrapper: priors straight from a raw dataframe."""
    return _priors_from_groups(_collect_groups(_prep_renewal_df(df)))


# Cache of collected groups + priors per data source (data only changes on refresh)
_REN_CACHE: dict = {}


def _renewal_groups_cached(vendor_config: dict, df: pd.DataFrame) -> tuple:
    key = (vendor_config.get("data_source") or vendor_config.get("name"), len(df))
    if key not in _REN_CACHE:
        groups = _collect_groups(_prep_renewal_df(df))
        _REN_CACHE[key] = (groups, _priors_from_groups(groups))
    return _REN_CACHE[key]


@lru_cache(maxsize=100_000)
def _product_family(title: str) -> str:
    """Normalize an item title to a product family name for renewal grouping."""
    if not title or not isinstance(title, str):
        return "other"
    t = title.strip()

    # Strip anything in parentheses
    t = re.sub(r'\s*\(.*', '', t)

    # Strip after " - " when followed by license/support/date keywords
    t = re.sub(
        r'\s*[-–]\s*(\d+\s*(year|yr|mo|month|day)s?\b|'
        r'standard\b|enterprise\b|professional\b|basic\b|'
        r'license|subscription|maintenance|support|renewal|'
        r'annual|perpetual|saas|cloud|bundle|upgrade|add.?on|'
        r'hardware|software|services|pricing|\d{2}\.\d{2}\.).*$',
        '', t, flags=re.IGNORECASE,
    )

    # Strip standalone trailing noise words
    t = re.sub(
        r'\s+(license|subscription|maintenance|support|renewal|'
        r'annual|perpetual|saas|bundle|upgrade|add-on|addon|'
        r'hardware|software|services)\s*$',
        '', t, flags=re.IGNORECASE,
    )

    t = re.sub(r'\s+', ' ', t).strip()
    return t[:60] if t else title[:40]

# Source workbooks. The live OneDrive files win whenever they exist (local
# development stays on fresh data); the ./data/ snapshots created by
# prepare_deploy.py are the fallback for cloud hosts, where the OneDrive
# paths don't exist. GBS_DATA_DIR overrides the snapshot directory.
import os as _os
_DATA_DIR = Path(_os.getenv("GBS_DATA_DIR", str(Path(__file__).parent / "data")))


def _resolve_workbook(onedrive_path: str) -> Path:
    primary = Path(onedrive_path)
    if primary.exists():
        return primary
    return _DATA_DIR / primary.name


WORKSHEET = _resolve_workbook("/Users/kobe/Library/CloudStorage/OneDrive-SharedLibraries-AtholSmith/Analytics - Fortinet/Tableau Refresh/Fortinet Tableau Worksheet.xlsx")
WORKSHEET2 = _resolve_workbook("/Users/kobe/Library/CloudStorage/OneDrive-SharedLibraries-GatewayGovernmentSolutions/Communication site - NSA/GTM Data/GTM Tableau Data2.xlsx")
WORKSHEET_CV = _resolve_workbook("/Users/kobe/Library/CloudStorage/OneDrive-SharedLibraries-AtholSmith/Analytics - Commvault/Refresh notebooks/Commvault Tableau Worksheet.xlsx")

_spend_df = None
_cv_spend_df = None
_tricentis_df = None
_datadog_df = None
_horizon3_df = None
_agency_df = None
_bcp_df = None

COLS = ["start_date", "agency", "item_title", "supplier", "use_case", "total_price", "type"]


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df.iloc[:, :7].copy()
    df.columns = COLS
    df["start_date"] = pd.to_datetime(df["start_date"], errors="coerce")
    df["total_price"] = pd.to_numeric(df["total_price"], errors="coerce").fillna(0)
    df = df.dropna(subset=["agency"])
    df["agency"] = df["agency"].str.strip()
    return df


def _clean_named(df: pd.DataFrame, col_map: dict) -> pd.DataFrame:
    """Clean a df whose columns are named (not positional). col_map: raw_name → standard_name."""
    df = df.rename(columns=col_map)
    df = df[COLS]
    df["start_date"] = pd.to_datetime(df["start_date"], errors="coerce")
    df["total_price"] = pd.to_numeric(df["total_price"], errors="coerce").fillna(0)
    df = df.dropna(subset=["agency"])
    df["agency"] = df["agency"].str.strip()
    return df


_W2_COL_MAP = {
    "Start Date": "start_date",
    "Department Name": "agency",
    "First Item Title": "item_title",
    "Supplier Name": "supplier",
    "Use Case": "use_case",
    "Grand Total": "total_price",
    "Type": "type",
}


def load_spend_data() -> pd.DataFrame:
    global _spend_df
    if _spend_df is None:
        _spend_df = _clean(pd.read_excel(WORKSHEET, sheet_name="Summary Data"))
    return _spend_df


def _load_w2_sheet(sheet_name: str) -> pd.DataFrame:
    if WORKSHEET2.exists():
        return _clean_named(pd.read_excel(WORKSHEET2, sheet_name=sheet_name), _W2_COL_MAP)
    return pd.DataFrame(columns=COLS)


def load_tricentis_data() -> pd.DataFrame:
    global _tricentis_df
    if _tricentis_df is None:
        _tricentis_df = _load_w2_sheet("Tricentis Summary")
    return _tricentis_df


def load_datadog_data() -> pd.DataFrame:
    global _datadog_df
    if _datadog_df is None:
        _datadog_df = _load_w2_sheet("DataDog Summary")
    return _datadog_df


def load_horizon3_data() -> pd.DataFrame:
    global _horizon3_df
    if _horizon3_df is None:
        _horizon3_df = _load_w2_sheet("Horizon3 Summary")
    return _horizon3_df


_CV_COL_MAP = {
    "Start Date": "start_date",
    "Agency Name": "agency",
    "Line Item Description": "item_title",
    "Supplier Name": "supplier",
    "Use Case": "use_case",
    "Type": "type",
    "Total Price": "total_price",
}


def load_cv_spend_data() -> pd.DataFrame:
    global _cv_spend_df
    if _cv_spend_df is None:
        if WORKSHEET_CV.exists():
            raw = pd.read_excel(WORKSHEET_CV, sheet_name="Summary Data")
            _cv_spend_df = _clean_named(raw, _CV_COL_MAP)
        else:
            _cv_spend_df = pd.DataFrame(columns=COLS)
    return _cv_spend_df


def _known_cats(vendor_config: dict) -> set:
    return set(
        vendor_config.get("spend_categories", []) +
        vendor_config.get("competitor_categories", []) +
        vendor_config.get("complementary_categories", [])
    )


# ── Data-driven categorization ───────────────────────────────────────────────
# The dataset's `type` column is the source of truth for whether each spend
# category is the vendor's own product, a competitor, or complementary. These
# lists were previously hand-maintained in vendor_configs.py and drifted from
# the data; now they are derived here at load time.

_CATEGORY_CACHE: dict = {}


def _bucket_of(type_val) -> str:
    """Normalize a row `type` value to one of: spend | competitor | complementary.
    Handles the inconsistent 'own product' labels across datasets
    (Customer / Fortinet / Renew/Resell all mean the vendor's own spend)."""
    t = str(type_val).strip().lower()
    if t == "competitor":
        return "competitor"
    if t in ("complimentary", "complementary"):   # dataset misspells it "Complimentary"
        return "complementary"
    return "spend"   # Customer, vendor name, Renew/Resell, anything else → own product


def _derive_categories(df: pd.DataFrame) -> dict:
    """Bucket each use_case from the row `type` column. Ambiguous use_cases
    (rows with mixed types) go to their majority bucket by row count."""
    out = {"spend": [], "competitor": [], "complementary": []}
    if df is None or df.empty or "type" not in df.columns:
        return out
    work = df.dropna(subset=["use_case"])
    for use_case, sub in work.groupby("use_case"):
        winner = sub["type"].map(_bucket_of).value_counts().idxmax()
        out[winner].append(str(use_case))
    for k in out:
        out[k].sort()
    return out


def _apply_categories(vendor_config: dict, df: pd.DataFrame) -> None:
    """Populate a vendor_config's category lists from its data (cached per source)."""
    src = vendor_config.get("data_source") or vendor_config.get("name")
    if src not in _CATEGORY_CACHE:
        _CATEGORY_CACHE[src] = _derive_categories(df)
    c = _CATEGORY_CACHE[src]
    vendor_config["spend_categories"]         = list(c["spend"])
    vendor_config["competitor_categories"]    = list(c["competitor"])
    vendor_config["complementary_categories"] = list(c["complementary"])


def apply_data_categories(vendor_config: dict) -> None:
    """Public entry: ensure a vendor_config's category lists reflect the data.
    Safe to call anywhere before reading the category keys; cached after first use."""
    _get_df(vendor_config)   # populates the config as a side effect


def _get_df(vendor_config: dict) -> pd.DataFrame:
    source = vendor_config.get("data_source")
    if source == "commvault":  df = load_cv_spend_data()
    elif source == "tricentis": df = load_tricentis_data()
    elif source == "datadog":   df = load_datadog_data()
    elif source == "horizon3":  df = load_horizon3_data()
    else:                       df = load_spend_data()
    _apply_categories(vendor_config, df)
    return df


def load_agency_list() -> pd.DataFrame:
    global _agency_df
    if _agency_df is None:
        df = pd.read_excel(WORKSHEET, sheet_name="Agency List")
        df.columns = ["agency_name", "type", "cal_sic_member", "strategic_plan_url"]
        df["agency_name"] = df["agency_name"].str.strip()
        _agency_df = df
    return _agency_df


def load_bcps() -> pd.DataFrame:
    global _bcp_df
    if _bcp_df is None:
        df = pd.read_excel(WORKSHEET, sheet_name="BCPs")
        df.columns = ["year", "bcp_id", "agency_name", "bcp_title", "bcp_link", "technology", "dept_code"]
        _bcp_df = df
    return _bcp_df


def get_agency_spend_summary(vendor_config: dict) -> pd.DataFrame:
    df = _get_df(vendor_config)
    vendor_cats = vendor_config.get("spend_categories", [])
    competitor_cats = vendor_config.get("competitor_categories", [])
    complementary_cats = vendor_config.get("complementary_categories", [])

    results = []
    for agency, group in df.groupby("agency"):
        vendor_spend = group[group["use_case"].isin(vendor_cats)]["total_price"].sum()

        comp_df = group[group["use_case"].isin(competitor_cats)]
        competitor_spend = comp_df["total_price"].sum()

        compl_df = group[group["use_case"].isin(complementary_cats)]
        complementary_spend = compl_df["total_price"].sum()

        top_comp = (
            comp_df.groupby("use_case")["total_price"].sum().nlargest(3).to_dict()
            if not comp_df.empty else {}
        )
        top_compl = (
            compl_df.groupby("use_case")["total_price"].sum().nlargest(3).to_dict()
            if not compl_df.empty else {}
        )

        dates = group["start_date"].dropna()
        most_recent = dates.max().strftime("%Y-%m-%d") if not dates.empty else None
        oldest = dates.min().strftime("%Y-%m-%d") if not dates.empty else None

        results.append({
            "agency": agency,
            "vendor_spend": round(vendor_spend, 2),
            "competitor_spend": round(competitor_spend, 2),
            "complementary_spend": round(complementary_spend, 2),
            "total_spend": round(group["total_price"].sum(), 2),
            "top_competitors": top_comp,
            "top_complementary": top_compl,
            "most_recent_date": most_recent,
            "oldest_date": oldest,
        })

    result_df = pd.DataFrame(results)
    result_df = result_df[
        (result_df["vendor_spend"] > 0) |
        (result_df["competitor_spend"] > 0) |
        (result_df["complementary_spend"] > 0)
    ]
    result_df = result_df.sort_values(
        ["competitor_spend", "complementary_spend"], ascending=False
    ).reset_index(drop=True)
    return result_df


def get_agency_detail(agency_name: str, vendor_config: dict) -> dict:
    df = _get_df(vendor_config)
    agency_df = df[df["agency"].str.lower() == agency_name.lower()]

    if agency_df.empty:
        agency_df = df[df["agency"].str.contains(agency_name[:20], case=False, na=False)]

    vendor_cats = vendor_config.get("spend_categories", [])
    competitor_cats = vendor_config.get("competitor_categories", [])
    complementary_cats = vendor_config.get("complementary_categories", [])

    vendor_spend = agency_df[agency_df["use_case"].isin(vendor_cats)]["total_price"].sum()
    comp_df = agency_df[agency_df["use_case"].isin(competitor_cats)]
    competitor_by_cat = comp_df.groupby("use_case")["total_price"].sum().round(2).to_dict()

    compl_df = agency_df[agency_df["use_case"].isin(complementary_cats)]
    complementary_by_cat = compl_df.groupby("use_case")["total_price"].sum().round(2).to_dict()

    known = _known_cats(vendor_config)
    known_df = agency_df[agency_df["use_case"].isin(known)]

    recent = (
        known_df.sort_values("start_date", ascending=False)
        .head(10)[["start_date", "item_title", "supplier", "use_case", "total_price"]]
        .assign(start_date=lambda x: x["start_date"].dt.strftime("%Y-%m-%d"))
        .fillna("")
        .to_dict("records")
    )

    agency_df = agency_df.copy()
    agency_df["year"] = agency_df["start_date"].dt.year
    by_year = agency_df.groupby("year")["total_price"].sum().round(2).to_dict()
    by_year = {int(k): v for k, v in by_year.items() if k and k == k}

    # Compute renewal patterns per product (not just category)
    today = pd.Timestamp.today().normalize()
    renewal_patterns = {}
    work = known_df.copy()
    work["_product"] = work["item_title"].apply(_product_family)

    _prod_prior, _cat_prior = _renewal_priors(df[df["use_case"].isin(known)])

    for (use_case, product), grp in work.groupby(["use_case", "_product"]):
        dates = grp["start_date"].dropna().sort_values().unique()
        if len(dates) == 0:
            continue
        dates = pd.to_datetime(dates)
        last = dates[-1]
        explicit = _best_explicit(grp, last)

        if len(dates) >= 2:
            deltas = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
            real_deltas = [d for d in deltas if d >= 30]
        else:
            real_deltas = []

        if real_deltas:
            avg_days = round(sum(real_deltas) / len(real_deltas))
            if explicit is not None:
                expected_next = explicit
                date_source = "explicit"
            else:
                expected_next = last + pd.Timedelta(days=avg_days)
                date_source = "pattern"
        else:
            term = _term_from_group(grp)
            if explicit is not None:
                avg_days = max(30, int((explicit - last).days))
                expected_next = explicit
                date_source = "explicit"
            elif term:
                avg_days = term
                expected_next = last + pd.Timedelta(days=term)
                date_source = "term"
            elif (use_case, product) in _prod_prior:
                avg_days = _prod_prior[(use_case, product)]
                expected_next = last + pd.Timedelta(days=avg_days)
                date_source = "typical"
            elif use_case in _cat_prior:
                avg_days = _cat_prior[use_case]
                expected_next = last + pd.Timedelta(days=avg_days)
                date_source = "typical"
            else:
                avg_days = 365
                expected_next = last + pd.Timedelta(days=avg_days)
                date_source = "estimated"

        days_until = (expected_next - today).days
        key = f"{product} ({use_case})"
        renewal_patterns[key] = {
            "purchase_count": len(dates),
            "avg_interval_days": avg_days,
            "last_purchase": last.strftime("%Y-%m-%d"),
            "expected_next_renewal": expected_next.strftime("%Y-%m-%d"),
            "days_until_renewal": int(days_until),
            "first_renewal": not bool(real_deltas),
            "date_source": date_source,
            "status": (
                "OVERDUE" if days_until < -30
                else "DUE NOW" if days_until <= 60
                else "UPCOMING" if days_until <= 180
                else "FUTURE"
            ),
        }

    return {
        "agency": agency_name,
        "vendor_spend": round(float(vendor_spend), 2),
        "competitor_spend_by_category": competitor_by_cat,
        "complementary_spend_by_category": complementary_by_cat,
        "recent_purchases": recent,
        "spend_by_year": by_year,
        "renewal_patterns": renewal_patterns,
    }


# Overdue renewals older than this are stale (expected long ago, never repeated)
# and are dropped from the calendar — they clutter without being actionable.
_STALE_OVERDUE_DAYS = 365


def get_first_renewal_opportunities(vendor_config: dict) -> list:
    """Products bought only once — no renewal history yet.

    Estimation chain: explicit end date (any row) > stated contract term >
    product-typical cycle > category-typical cycle > 1-year assumption.
    """
    df = _get_df(vendor_config)
    vendor_cats = set(vendor_config.get("spend_categories", []))
    comp_cats   = set(vendor_config.get("competitor_categories", []))
    all_cats    = _known_cats(vendor_config)
    today = pd.Timestamp.today().normalize()
    results = []

    groups, (product_prior, category_prior) = _renewal_groups_cached(vendor_config, df)

    for g in groups:
        agency, use_case, product = g["key"]
        if use_case not in all_cats:
            continue
        # Groups with real renewal intervals belong to get_all_renewal_patterns
        if g["real_deltas"] or not g["dates"]:
            continue

        last = g["dates"][-1]
        explicit = g["expiry"] if (g["expiry"] is not None and g["expiry"] > last) else None
        term     = g["term"]

        interval = 365
        if explicit is not None:
            expected = explicit
            date_source = "explicit"
            interval = max(30, int((explicit - last).days))
        elif term:
            expected = last + pd.Timedelta(days=term)
            date_source = "term"
            interval = term
        elif (use_case, product) in product_prior:
            interval = product_prior[(use_case, product)]
            expected = last + pd.Timedelta(days=interval)
            date_source = "typical"
        elif use_case in category_prior:
            interval = category_prior[use_case]
            expected = last + pd.Timedelta(days=interval)
            date_source = "typical"
        else:
            expected = last + pd.Timedelta(days=interval)
            date_source = "estimated"
        days_until = int((expected - today).days)
        if days_until < -_STALE_OVERDUE_DAYS:
            continue   # stale overdue — expected >1yr ago, not a live opportunity

        spend_type = (
            "customer"   if use_case in vendor_cats else
            "competitor" if use_case in comp_cats   else
            "cosell"
        )

        results.append({
            "agency": str(agency),
            "category": str(product),
            "use_case": str(use_case),
            "spend_type": spend_type,
            "purchase_count": int(len(g["dates"])),
            "avg_interval_days": int(interval),
            "last_purchase": last.strftime("%Y-%m-%d"),
            "expected_next_renewal": expected.strftime("%Y-%m-%d"),
            "days_until_renewal": days_until,
            "date_source": date_source,
            "status": (
                "OVERDUE" if days_until < -30
                else "DUE NOW" if days_until <= 60
                else "UPCOMING" if days_until <= 180
                else "FUTURE"
            ),
            "total_spend": round(g["total"], 2),
            "first_renewal": True,
        })

    return sorted(results, key=lambda x: x["days_until_renewal"])


def get_all_renewal_patterns(vendor_config: dict) -> list:
    df = _get_df(vendor_config)
    vendor_cats = set(vendor_config.get("spend_categories", []))
    comp_cats   = set(vendor_config.get("competitor_categories", []))
    all_cats    = _known_cats(vendor_config)
    today = pd.Timestamp.today().normalize()
    results = []

    groups, _priors = _renewal_groups_cached(vendor_config, df)

    for g in groups:
        agency, use_case, product = g["key"]
        if use_case not in all_cats:
            continue
        if not g["real_deltas"]:
            continue
        avg_days = round(sum(g["real_deltas"]) / len(g["real_deltas"]))
        last = g["dates"][-1]
        # Explicit contract end date (from ANY row in the group) beats the pattern
        if g["expiry"] is not None and g["expiry"] > last:
            expected = g["expiry"]
            date_source = "explicit"
        else:
            expected = last + pd.Timedelta(days=avg_days)
            date_source = "pattern"
        days_until = int((expected - today).days)
        if days_until < -_STALE_OVERDUE_DAYS:
            continue   # stale overdue — expected >1yr ago, not a live opportunity
        spend_type = (
            "customer"   if use_case in vendor_cats else
            "competitor" if use_case in comp_cats   else
            "cosell"
        )
        results.append({
            "agency": str(agency),
            "category": str(product),
            "use_case": str(use_case),
            "spend_type": spend_type,
            "purchase_count": int(len(g["dates"])),
            "avg_interval_days": int(avg_days),
            "last_purchase": last.strftime("%Y-%m-%d"),
            "expected_next_renewal": expected.strftime("%Y-%m-%d"),
            "days_until_renewal": days_until,
            "date_source": date_source,
            "status": (
                "OVERDUE" if days_until < -30
                else "DUE NOW" if days_until <= 60
                else "UPCOMING" if days_until <= 180
                else "FUTURE"
            ),
            "total_spend": round(g["total"], 2),
        })
    return sorted(results, key=lambda x: x["days_until_renewal"])


def get_product_purchases(agency_name: str, product_key: str, vendor_config: dict) -> list:
    """Return all purchase records for a specific agency + product family."""
    df = _get_df(vendor_config)
    adf = df[df["agency"].str.lower() == agency_name.lower()].copy()
    if adf.empty:
        adf = df[df["agency"].str.contains(agency_name[:20], case=False, na=False)].copy()
    adf["_product"] = adf["item_title"].apply(_product_family)

    matched = adf[adf["_product"] == product_key]

    if matched.empty:
        # Case-insensitive fallback
        matched = adf[adf["_product"].str.lower() == product_key.lower().strip()]

    if matched.empty:
        # Partial match: product_key is a prefix or contained in the stored product name
        matched = adf[adf["_product"].str.lower().str.startswith(product_key.lower().strip()[:30])]

    if matched.empty:
        available = adf["_product"].unique().tolist()
        print(f"[DEBUG] get_product_purchases: no match for agency={agency_name!r} "
              f"product_key={product_key!r} available={available[:10]}")

    rows = (
        matched
        .sort_values("start_date", ascending=False)
        [["start_date", "item_title", "supplier", "use_case", "total_price"]]
        .assign(start_date=lambda x: x["start_date"].dt.strftime("%Y-%m-%d"))
        .fillna("")
        .to_dict("records")
    )
    return rows


def get_all_agencies() -> list:
    df = load_spend_data()
    return sorted(df["agency"].unique().tolist())
