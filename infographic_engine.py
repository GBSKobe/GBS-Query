"""GTM strategy infographic generator — public-sector battlecard style.

Two-phase design per GTM spec:
  PHASE 1 (Python): deterministic GTM scoring 0-100 per agency —
    footprint 20 | displacement 20 | BCP relevance 20 | strategic plan 15 |
    channel access 10 | timing 10 | account size 5.
    BCP / strategic-plan relevance comes from the ChromaDB vectorstore
    (real ingested documents), renewal timing from purchase-interval models.
  PHASE 1b (AI): qualitative layer only — focus messages, sales motions,
    advantages, workshops, outcomes. The AI never produces numbers;
    all figures are computed here so nothing can be invented.
  PHASE 2 (Python): fixed HTML template — dark header, white content cards,
    single vendor accent, A3 landscape, print-exact colors.
"""

import base64
import json as _json
import math
import re as _re
import urllib.request
from pathlib import Path

from spend_processor import (
    get_agency_spend_summary,
    get_all_renewal_patterns,
    get_first_renewal_opportunities,
    apply_data_categories,
    _get_df,
)
from vectorstore import query_docs
from gemini_client import generate

_STATIC = Path(__file__).parent / "frontend" / "static"
_LOGOS  = _STATIC / "logos"
_MODEL  = "gemini-2.5-flash-lite"


# ── Vendor category → GTM value themes ───────────────────────────────────────
# All copy (AI prompt, fallbacks, vector queries) adapts to these themes.

_CATEGORY_THEMES = {
    "observability":     ["uptime", "incident response", "logs, metrics & traces",
                          "cloud visibility", "public-facing application reliability"],
    "backup_resilience": ["ransomware recovery", "disaster recovery", "SaaS backup",
                          "immutable backups", "compliance", "operational continuity"],
    "test_automation":   ["software quality", "release speed", "application modernization",
                          "risk reduction", "manual testing reduction"],
    "cybersecurity":     ["threat detection", "compliance", "zero trust",
                          "endpoint, cloud & network protection", "risk reduction"],
    "cloud":             ["modernization", "scalability", "cost optimization",
                          "migration risk", "resilience"],
    "crm_workflow":      ["case management", "citizen experience", "automation",
                          "service delivery", "data visibility"],
    "erp_finance":       ["budget transparency", "process efficiency", "compliance",
                          "workforce productivity"],
}

_VENDOR_CATEGORY = {
    "datadog":   "observability",
    "commvault": "backup_resilience",
    "tricentis": "test_automation",
    "fortinet":  "cybersecurity",
    "horizon3":  "cybersecurity",
}


def _vendor_themes(vendor_config: dict) -> tuple:
    """(category, themes) for a vendor; config 'category' key overrides the map."""
    cat = vendor_config.get("category") or _VENDOR_CATEGORY.get(
        vendor_config["name"].lower(), "cybersecurity"
    )
    return cat, _CATEGORY_THEMES.get(cat, _CATEGORY_THEMES["cybersecurity"])


# ── Vendor accent helpers ─────────────────────────────────────────────────────

def _palette(hex_color: str) -> dict:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    def rgba(a):
        return f"rgba({r},{g},{b},{a})"

    def darken(pct):
        return f"#{int(r*(1-pct)):02x}{int(g*(1-pct)):02x}{int(b*(1-pct)):02x}"

    return {
        "primary":  hex_color,
        "deep":     darken(0.25),
        "tint_05":  rgba(0.05),
        "tint_08":  rgba(0.08),
        "tint_14":  rgba(0.14),
        "border_v": rgba(0.30),
        "shadow_v": rgba(0.28),
    }


# ── Logos ─────────────────────────────────────────────────────────────────────

_VENDOR_LOGO_SOURCES = {
    "fortinet":  ("fortinet.svg",  "https://commons.wikimedia.org/wiki/Special:FilePath/Fortinet%20logo.svg"),
    "commvault": ("commvault.svg", "https://commons.wikimedia.org/wiki/Special:FilePath/Commvault%20logo%202019.svg"),
    "tricentis": ("tricentis.png", "https://commons.wikimedia.org/wiki/Special:FilePath/Tricentis%20logo%20200px.png"),
    "datadog":   ("datadog.svg",   "https://en.wikipedia.org/wiki/Special:FilePath/Datadog_logo.svg"),
    "horizon3":  ("horizon3.png",  "https://horizon3.ai/wp-content/uploads/2022/11/cropped-Horizon3ai_Logo_Bug_RGB-192x192.png"),
}
_MIME = {"svg": "image/svg+xml", "png": "image/png", "avif": "image/avif", "jpg": "image/jpeg"}


def _file_b64(path: Path) -> str:
    if not path.exists() or path.stat().st_size == 0:
        return ""
    mime = _MIME.get(path.suffix.lower().lstrip("."), "image/png")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _vendor_logo_b64(vname: str) -> str:
    key = vname.lower()
    entry = _VENDOR_LOGO_SOURCES.get(key)
    if entry:
        fname, url = entry
        path = _LOGOS / fname
        cached = _file_b64(path)
        if cached:
            return cached
        try:
            _LOGOS.mkdir(exist_ok=True)
            req = urllib.request.Request(url, headers={"User-Agent": "GBSQuery/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                path.write_bytes(resp.read())
            return _file_b64(path)
        except Exception:
            return ""
    for ext in ("svg", "png", "jpg"):
        cached = _file_b64(_LOGOS / f"{key}.{ext}")
        if cached:
            return cached
    return ""


def _gbs_logo_b64() -> str:
    return _file_b64(_STATIC / "gbs-logo.avif") or _file_b64(_STATIC / "gbs-icon.png")


# ── Inline SVG icons (lucide paths) — no emoji, consistent print rendering ──

_IC_PATHS = {
    "target":  '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "clock":   '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "check":   '<path d="M20 6 9 17l-5-5"/>',
    "link":    '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
    "star":    '<path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01z"/>',
    "zap":     '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    "cart":    '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57L23 6H6"/>',
    "shield":  '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1 1 0 0 1 1.52 0C14.5 3.8 17 5 19 5a1 1 0 0 1 1 1z"/>',
    "dollar":  '<line x1="12" y1="2" x2="12" y2="22"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
    "chart":   '<path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M7 13v4M12 9v8M17 5v12"/>',
    "file":    '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    "users":   '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>',
    "server":  '<rect x="2" y="2" width="20" height="8" rx="2"/><rect x="2" y="14" width="20" height="8" rx="2"/><path d="M6 6h.01M6 18h.01"/>',
    "compass": '<circle cx="12" cy="12" r="10"/><path d="m16.24 7.76-2.12 6.36-6.36 2.12 2.12-6.36z"/>',
}


def _ic(name: str, size: int = 12, color: str = "currentColor") -> str:
    path = _IC_PATHS.get(str(name).strip().lower(), _IC_PATHS["check"])
    return (
        f'<svg class="ic" width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" '
        f'aria-hidden="true">{path}</svg>'
    )


# ── Formatting ────────────────────────────────────────────────────────────────

def _fmt(n: float) -> str:
    if n >= 1_000_000_000: return f"${n/1_000_000_000:.1f}B"
    if n >= 1_000_000:     return f"${n/1_000_000:.1f}M"
    if n >= 1_000:         return f"${n/1_000:.0f}K"
    return f"${n:.0f}"


def _fmt_short(n: float) -> str:
    if n >= 1_000_000_000: return f"${n/1_000_000_000:.0f}B+"
    if n >= 1_000_000:     return f"${n/1_000_000:.0f}M+"
    if n >= 1_000:         return f"${n/1_000:.0f}K+"
    return f"${n:.0f}"


# ── PHASE 1: deterministic GTM scoring ───────────────────────────────────────

def _doc_signals(agency: str, domain_query: str) -> dict:
    """Best BCP / strategic-plan evidence for an agency from the vectorstore."""
    out = {"bcp_rel": 0.0, "bcp_snip": "", "plan_rel": 0.0, "plan_snip": "", "has_docs": False}
    try:
        chunks = query_docs(domain_query, agency_name=agency, n_results=8)
    except Exception:
        return out
    for ch in chunks:
        meta = ch.get("metadata") or {}
        if meta.get("agency_name") != agency:
            continue  # global fallback hits are not evidence for this agency
        out["has_docs"] = True
        rel = ch.get("relevance", 0)
        snip = _re.sub(r"\s+", " ", ch.get("text", ""))[:110]
        if meta.get("doc_type") == "bcp" and rel > out["bcp_rel"]:
            out["bcp_rel"], out["bcp_snip"] = rel, snip
        elif meta.get("doc_type") == "strategic_plan" and rel > out["plan_rel"]:
            out["plan_rel"], out["plan_snip"] = rel, snip
    return out


def _rel_to_unit(rel: float) -> float:
    """Map cosine relevance (~0.38 weak … 0.62 strong) onto 0..1."""
    return max(0.0, min(1.0, (rel - 0.35) / 0.25))


def _pct_ranks(values) -> list:
    """Percentile rank per value within the pool; zeros stay 0.

    Prioritization is relative — rank-based scoring keeps a long-tail spend
    distribution from crushing every account below the #1 outlier.
    """
    nonzero = sorted(v for v in values if v > 0)
    n = len(nonzero)
    out = []
    for v in values:
        if v <= 0 or n == 0:
            out.append(0.0)
        else:
            below = sum(1 for x in nonzero if x <= v)
            out.append(below / n)
    return out


def _score_agencies(df, vendor_config, ren_status_by_agency) -> tuple:
    """Score candidates 0-100 per the GTM model. Returns (scored, evidence_gaps)."""
    products  = vendor_config.get("products", [])
    cats      = vendor_config.get("spend_categories", [])
    signals   = vendor_config.get("opportunity_signals", [])
    _, themes = _vendor_themes(vendor_config)
    domain_q  = " ".join(list(themes) + list(products[:4]) + list(cats[:3]) + list(signals[:4])) or vendor_config["name"]

    pool = df.copy()
    pool["_raw"] = pool["competitor_spend"] + pool["complementary_spend"] + pool["vendor_spend"]
    # Evidence rule: every candidate must carry at least one real spend signal
    pool = pool[pool["_raw"] > 0]
    pool = pool.sort_values("_raw", ascending=False).head(20).reset_index(drop=True)

    pct_v  = _pct_ranks(pool["vendor_spend"].tolist())
    pct_c  = _pct_ranks(pool["competitor_spend"].tolist())
    pct_co = _pct_ranks(pool["complementary_spend"].tolist())
    pct_t  = _pct_ranks(pool["total_spend"].tolist())

    scored, gaps = [], []
    docs_seen = False
    for i, a in pool.iterrows():
        sig = _doc_signals(a["agency"], domain_q)
        docs_seen = docs_seen or sig["has_docs"]

        s_foot   = 20 * pct_v[i]
        s_disp   = 20 * pct_c[i]
        s_bcp    = 20 * _rel_to_unit(sig["bcp_rel"])
        s_plan   = 15 * _rel_to_unit(sig["plan_rel"])
        s_access = 10 * pct_co[i]
        ren      = ren_status_by_agency.get(a["agency"], "")
        s_time   = {"OVERDUE": 10, "DUE NOW": 10, "UPCOMING": 6, "FUTURE": 3}.get(ren, 0)
        s_size   = 5 * pct_t[i]

        total = round(s_foot + s_disp + s_bcp + s_plan + s_access + s_time + s_size)
        bcp_snip  = sig["bcp_snip"] if sig["bcp_rel"] > 0.40 else ""
        plan_snip = sig["plan_snip"] if sig["plan_rel"] > 0.40 else ""

        # Evidence-density confidence — counted, not vibed
        n_signals = sum([
            a["vendor_spend"] > 0,
            a["competitor_spend"] > 0,
            a["complementary_spend"] > 0,
            ren in ("OVERDUE", "DUE NOW", "UPCOMING"),
            bool(bcp_snip or plan_snip),
        ])
        confidence = "high" if n_signals >= 3 else "medium" if n_signals == 2 else "low"

        scored.append({
            "agency": a["agency"],
            "score": total,
            "vendor_spend": a["vendor_spend"],
            "competitor_spend": a["competitor_spend"],
            "complementary_spend": a["complementary_spend"],
            "total_spend": a["total_spend"],
            "top_competitors": list((a.get("top_competitors") or {}).keys())[:2],
            "top_complementary": list((a.get("top_complementary") or {}).keys())[:2],
            "renewal": ren,
            "bcp_snip": bcp_snip,
            "plan_snip": plan_snip,
            "has_docs": sig["has_docs"],
            "confidence": confidence,
        })

    scored.sort(key=lambda x: x["score"], reverse=True)
    if not docs_seen:
        gaps.append("No BCP or strategic-plan documents indexed — those components scored 0 for all agencies.")
    else:
        n_no_docs = sum(1 for s in scored[:10] if not s["has_docs"])
        if n_no_docs:
            gaps.append(f"{n_no_docs} of the top 10 agencies have no BCP/plan documents indexed — their document scores default to 0.")
    return scored, gaps


# ── PHASE 1b: AI qualitative layer ───────────────────────────────────────────

def _ai_content(vendor_config, primary_comp, scored_top) -> dict:
    vname    = vendor_config["name"]
    products = vendor_config.get("products", [])
    category, themes = _vendor_themes(vendor_config)
    theme_str = ", ".join(themes)

    agency_lines = []
    for s in scored_top[:6]:
        parts = [f"{s['agency']} (score {s['score']})"]
        if s["competitor_spend"] > 0:
            comp = s["top_competitors"][0] if s["top_competitors"] else "competitors"
            parts.append(f"{_fmt(s['competitor_spend'])} on {comp}")
        if s["vendor_spend"] > 0:
            parts.append(f"existing {vname} customer ({_fmt(s['vendor_spend'])})")
        if s["renewal"]:
            parts.append(f"renewal {s['renewal']}")
        if s["bcp_snip"]:
            parts.append(f"BCP: \"{s['bcp_snip'][:80]}\"")
        if s["plan_snip"]:
            parts.append(f"Plan: \"{s['plan_snip'][:80]}\"")
        agency_lines.append(" | ".join(parts))

    ctx = (
        f"VENDOR: {vname} (products: {', '.join(products[:8])})\n"
        f"VENDOR CATEGORY: {category} — value themes: {theme_str}\n"
        f"PRIMARY DISPLACEMENT TARGET: {primary_comp}\n"
        f"TOP SCORED AGENCIES (from real procurement + document data):\n- "
        + "\n- ".join(agency_lines)
    )

    prompt = f"""{ctx}

You are writing the qualitative layer of a {vname} GTM battlecard for California state government.
Rules: no brochure language, no invented numbers (all figures already live on the sheet),
every line must be grounded in the data above or clearly generic-safe. Short, sales-ready copy.
ADAPT ALL LANGUAGE to the {category} value themes: {theme_str}.
Focus messages, advantages, workshops and outcomes must speak in these terms — not generic IT language.

Return exactly this JSON:
{{
  "one_line_value_prop": "<{vname} for CA government in 10-16 words — outcome language from the {category} themes, no superlatives>",
  "agency_gtm": [
    {{"agency": "<exact agency name from the list>",
      "focus_message": "<the account-specific angle in 8-14 words, referencing their actual signals and a {category} theme>",
      "recommended_motion": "<the sales motion in 3-6 words, e.g. 'Renewal displacement play' or 'Expand via co-sell'>"}}
    // one entry per agency above, same order
  ],
  "advantages": [
    {{"icon": "<one of: shield|clock|check|dollar|chart|zap|server|users|link|file>", "title": "<2-4 words, drawn from a {category} theme>", "description": "<one sentence, what the buyer gets>"}},
    {{"icon": "<name from the list>", "title": "<2>", "description": "<...>"}},
    {{"icon": "<name from the list>", "title": "<3>", "description": "<...>"}},
    {{"icon": "<name from the list>", "title": "<4>", "description": "<...>"}}
  ],
  "partners": [
    {{"name": "<reseller/distributor/vehicle for {vname} in CA SLED>", "role": "<use for..., 5-9 words>"}},
    {{"name": "<2>", "role": "<...>"}},
    {{"name": "<3>", "role": "<...>"}},
    {{"name": "<4>", "role": "<...>"}},
    {{"name": "<5>", "role": "<...>"}}
  ],
  "workshops": [
    {{"title": "<workshop name 3-6 words, anchored in a {category} theme>", "persona": "<buyer title>", "pain": "<the pain it opens, 6-12 words>"}},
    {{"title": "<2>", "persona": "<...>", "pain": "<...>"}},
    {{"title": "<3>", "persona": "<...>", "pain": "<...>"}},
    {{"title": "<4>", "persona": "<...>", "pain": "<...>"}}
  ],
  "outcomes": [
    {{"icon": "<one of: shield|clock|check|dollar|chart|zap|server|users|link|file>", "title": "<2-3 words, a measurable {category} outcome>", "description": "<one short clause>"}},
    {{"icon": "<name from the list>", "title": "<2>", "description": "<...>"}},
    {{"icon": "<name from the list>", "title": "<3>", "description": "<...>"}},
    {{"icon": "<name from the list>", "title": "<4>", "description": "<...>"}}
  ],
  "assumptions": [
    "<anything above not directly evidenced by the data, stated honestly, 1-3 items>"
  ]
}}"""

    try:
        raw = generate(
            f"You are a public-sector GTM strategist for {vname}. You write grounded, "
            f"actionable battlecard copy. Brochure language and invented facts are failures.",
            prompt, json_mode=True, model=_MODEL, max_tokens=4096,
        )
    except Exception:
        raw = ""
    clean = raw.strip()
    if clean.startswith("```"):
        clean = _re.sub(r"^```(?:json)?\s*\n?", "", clean)
        clean = _re.sub(r"\n?```\s*$", "", clean.strip())

    # Theme-driven fallbacks — even without the AI, copy speaks the category language
    _icons = ["shield", "zap", "chart", "check", "dollar", "server"]
    theme_advantages = [
        {"icon": _icons[i % len(_icons)], "title": t.title(),
         "description": f"{vname} delivers measurable gains in {t} for CA agencies."}
        for i, t in enumerate(themes[:4])
    ]
    theme_workshops = [
        {"title": f"{themes[0].title()} Assessment", "persona": "CISO / IT Director",
         "pain": f"Unknown posture on {themes[0]} against audit expectations"},
        {"title": f"{themes[1].title()} Review", "persona": "CIO",
         "pain": f"Budget pressure with no baseline on {themes[1]}"},
        {"title": f"{themes[2].title()} Working Session", "persona": "IT Operations",
         "pain": f"Staff stretched thin covering {themes[2]} manually"},
        {"title": "Procurement Fast-Path Briefing", "persona": "Procurement Officer",
         "pain": "RFP cycles delaying critical projects"},
    ]
    theme_outcomes = [
        {"icon": _icons[i % len(_icons)], "title": t.title()[:22],
         "description": f"Measurable improvement in {t}"}
        for i, t in enumerate(themes[:4])
    ]

    fallback = {
        "one_line_value_prop": f"{vname} for CA government — {themes[0]} and {themes[1]} grounded in real procurement data.",
        "agency_gtm": [
            {"agency": s["agency"],
             "focus_message": (f"Expand the existing footprint at renewal — lead with {themes[0]}" if s["vendor_spend"] > 0
                               else f"Displace incumbent spend before the next renewal — lead with {themes[0]}"),
             "recommended_motion": ("Customer expansion play" if s["vendor_spend"] > 0
                                    else "Renewal displacement play")}
            for s in scored_top[:6]
        ],
        "advantages": theme_advantages,
        "partners": [
            {"name": "Carahsoft", "role": "Quote via existing SLED contracts"},
            {"name": "CDW-G", "role": "Delivery arm for multi-site rollouts"},
            {"name": "SHI", "role": "Competitive pricing pressure on renewals"},
            {"name": "Insight Public Sector", "role": "Infrastructure attach opportunities"},
            {"name": "CMAS / NASPO", "role": "Skip RFP with pre-negotiated vehicles"},
        ],
        "workshops": theme_workshops,
        "outcomes": theme_outcomes,
        "assumptions": [
            "Partner routes reflect standard CA SLED channel patterns, not vendor-confirmed agreements.",
        ],
    }

    try:
        data = _json.loads(clean)
        merged = {k: (data.get(k) or v) for k, v in fallback.items()}
        return merged
    except Exception:
        return fallback


# ── PHASE 2: render ───────────────────────────────────────────────────────────

def generate_infographic(vendor_config: dict) -> str:
    apply_data_categories(vendor_config)   # categories from the data's `type` column
    vname     = vendor_config["name"]
    vcolor    = vendor_config.get("color", "#0066CC")
    p         = _palette(vcolor)
    products  = vendor_config.get("products", [])
    comp_cats = vendor_config.get("competitor_categories", [])

    df             = get_agency_spend_summary(vendor_config)
    raw_df         = _get_df(vendor_config)
    total_agencies = len(df)
    n_customers    = int((df["vendor_spend"] > 0).sum())
    total_vendor   = df["vendor_spend"].sum()
    total_comp     = df["competitor_spend"].sum()
    total_cosell   = df["complementary_spend"].sum()
    n_transactions = len(raw_df)

    comp_spend_by_cat = (
        raw_df[raw_df["use_case"].isin(comp_cats)]
        .groupby("use_case")["total_price"].sum()
        .sort_values(ascending=False)
    )
    primary_comp = (
        str(comp_spend_by_cat.index[0]) if len(comp_spend_by_cat)
        else (comp_cats[0] if comp_cats else "Incumbent")
    )

    # Renewal timing per agency (competitor products only)
    try:
        renewals = get_all_renewal_patterns(vendor_config) + get_first_renewal_opportunities(vendor_config)
    except Exception:
        renewals = []
    comp_ren = [r for r in renewals if r.get("spend_type") == "competitor"]
    _rank = {"OVERDUE": 0, "DUE NOW": 1, "UPCOMING": 2, "FUTURE": 3}
    ren_status_by_agency: dict = {}
    for r in comp_ren:
        cur = ren_status_by_agency.get(r["agency"])
        if cur is None or _rank.get(r["status"], 9) < _rank.get(cur, 9):
            ren_status_by_agency[r["agency"]] = r["status"]
    ren_in_window = sum(1 for r in comp_ren if r["days_until_renewal"] <= 180)

    # PHASE 1: score
    scored, gaps = _score_agencies(df, vendor_config, ren_status_by_agency)
    top6, top10 = scored[:6], scored[:10]

    # PHASE 1b: AI qualitative layer
    c = _ai_content(vendor_config, primary_comp, top6)
    gtm_by_agency = {g.get("agency", ""): g for g in c["agency_gtm"]}

    gbs_src   = _gbs_logo_b64()
    vlogo_src = _vendor_logo_b64(vname)
    vendor_mark = (
        f'<img src="{vlogo_src}" alt="{vname}" style="max-height:32px;max-width:170px;object-fit:contain;display:block"/>'
        if vlogo_src else
        f'<div style="color:{vcolor};font-size:14px;font-weight:900;letter-spacing:.4px">{vname.upper()}</div>'
    )

    INK, BODY, FAINT = "#0f172a", "#475569", "#8494ab"
    PAPER, CANVAS, SOFT, LINE = "#ffffff", "#f1f4f8", "#f7f9fc", "#e6ebf2"
    GREEN, AMBER, RED, SKY = "#16a34a", "#d97706", "#dc2626", "#0369a1"

    def band(score):
        return GREEN if score >= 60 else AMBER if score >= 40 else FAINT

    # ── Priority agency cards (top 6, compact one-page format) ───────────────
    agency_cards = ""
    for i, s in enumerate(top6):
        g = gtm_by_agency.get(s["agency"], {})
        focus  = g.get("focus_message", "Displace incumbent spend before renewal.")
        motion = g.get("recommended_motion", "Displacement play")
        conf   = s["confidence"]  # evidence-density, computed in scoring — never AI-assigned

        chips = ""
        if s["vendor_spend"] > 0:
            chips += f'<span class="chip chip-green">{_fmt(s["vendor_spend"])} {vname}</span>'
        if s["competitor_spend"] > 0:
            comp_n = s["top_competitors"][0][:14] if s["top_competitors"] else "competitor"
            chips += f'<span class="chip chip-red">{_fmt(s["competitor_spend"])} {comp_n}</span>'
        if s["complementary_spend"] > 0:
            chips += f'<span class="chip chip-amber">{_fmt(s["complementary_spend"])} co-sell</span>'
        if s["renewal"] in ("OVERDUE", "DUE NOW", "UPCOMING"):
            chips += f'<span class="chip chip-red">{_ic("clock", 8)} renewal {s["renewal"].lower()}</span>'
        if not chips:
            chips = '<span class="chip chip-slate">Relevant signal present</span>'

        signal = s["bcp_snip"] or s["plan_snip"]
        signal_html = (
            f'<div class="card-signal">{_ic("file", 9)} “{signal[:105]}…”</div>' if signal else ""
        )

        agency_cards += f"""
        <div class="acard">
          <div class="acard-rank">{i+1}</div>
          <div class="acard-main">
            <div class="acard-top">
              <span class="acard-name">{s['agency'][:52]}</span>
              <span class="acard-score" style="--sc:{band(s['score'])}">{s['score']}</span>
            </div>
            <div class="acard-chips">{chips}</div>
            {signal_html}
            <div class="acard-gtm">
              <span class="motion">{motion}</span>
              <span class="focus">{focus}</span>
              <span class="conf conf-{conf}">{conf.capitalize()}</span>
            </div>
          </div>
        </div>"""

    # ── Advantage panel ───────────────────────────────────────────────────────
    adv_rows = "".join(
        f"""<div class="adv-row">
          <span class="adv-icon">{_ic(a.get('icon', 'check'), 12, vcolor)}</span>
          <div><span class="adv-title">{a.get('title','')}</span>
          <span class="adv-desc">{a.get('description','')}</span></div>
        </div>"""
        for a in c["advantages"][:4]
    )

    partner_rows = "".join(
        f"""<div class="partner-row">
          <span class="partner-dot"></span>
          <div><span class="partner-name">{cp.get('name','')}</span>
          <span class="partner-role">{cp.get('role','')}</span></div>
        </div>"""
        for cp in c["partners"][:5]
    )

    workshop_rows = "".join(
        f"""<div class="wshop">
          <div class="wshop-top"><span class="wshop-title">{w.get('title','')}</span>
          <span class="wshop-persona">{w.get('persona','')}</span></div>
          <div class="wshop-pain">{w.get('pain','')}</div>
        </div>"""
        for w in c["workshops"][:4]
    )

    top10_rows = "".join(
        f"""<div class="t10-row">
          <span class="t10-rank">{i+1}</span>
          <span class="t10-name">{s['agency'][:40]}</span>
          <span class="t10-score" style="color:{band(s['score'])}">{s['score']}</span>
        </div>"""
        for i, s in enumerate(top10)
    )

    outcome_tiles = "".join(
        f"""<div class="outcome">
          <span class="outcome-icon">{_ic(o.get('icon', 'check'), 14, vcolor)}</span>
          <div><span class="outcome-title">{o.get('title','')}</span>
          <span class="outcome-desc">{o.get('description','')}</span></div>
        </div>"""
        for o in c["outcomes"][:4]
    )

    notes = [f"Assumption: {a}" for a in c["assumptions"][:2]] + [f"Evidence gap: {g}" for g in gaps[:1]]
    notes_html = " · ".join(notes) if notes else "All items grounded in tracked procurement and document data."

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>{vname} — GTM for California State Government</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}}
  body{{font-family:-apple-system,'Segoe UI','Inter',Arial,sans-serif;
    background:{CANVAS};color:{INK};-webkit-font-smoothing:antialiased}}

  /* One-page constraint: 1400×975 = aspect 0.696, inside A3 landscape
     (287×410mm printable at 5mm margins = 0.700) → always a single page. */
  @page{{size:A3 landscape;margin:5mm}}
  @media print{{
    body{{background:{PAPER}}}
    .no-print{{display:none!important}}
    .wrap{{box-shadow:none;margin:0}}
  }}
  .wrap{{width:1400px;height:975px;margin:18px auto;background:{PAPER};
    box-shadow:0 2px 24px rgba(15,23,42,.12);border:1px solid {LINE};
    display:flex;flex-direction:column;overflow:hidden}}

  .ic{{display:inline-block;vertical-align:-2px;flex-shrink:0}}

  /* ═ HEADER — light vendor-tinted band so the GBS logo's dark text reads ═ */
  .hdr{{
    flex:0 0 78px;display:grid;grid-template-columns:150px 1fr 200px;gap:20px;
    align-items:center;padding:0 26px;
    background:linear-gradient(120deg,{p['tint_14']} 0%,{p['tint_05']} 55%,{p['tint_08']} 100%),#ffffff;
    border-bottom:3px solid {vcolor};position:relative;overflow:hidden;
  }}
  .hdr::after{{content:'';position:absolute;top:-90px;right:-50px;width:320px;height:320px;
    background:radial-gradient(circle,{p['tint_14']},transparent 65%);pointer-events:none}}
  .hdr-gbs{{display:flex;align-items:center;justify-content:center;
    border-right:1px solid {p['border_v']};padding-right:20px;position:relative;z-index:1}}
  .hdr-mid{{position:relative;z-index:1}}
  .hdr-eyebrow{{font-size:8px;font-weight:800;letter-spacing:.24em;text-transform:uppercase;
    color:{p['deep']};opacity:.75;margin-bottom:3px}}
  .hdr-mid h1{{font-size:19px;font-weight:900;letter-spacing:-.3px;line-height:1.1;color:{INK}}}
  .hdr-mid h1 b{{color:{p['deep']}}}
  .hdr-vp{{font-size:10px;font-weight:600;color:{BODY};margin-top:4px;
    line-height:1.4;max-width:760px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
  .hdr-right{{display:flex;align-items:center;justify-content:center;position:relative;z-index:1}}
  .vendor-chip{{background:#fff;border-radius:9px;padding:8px 13px;
    border:1px solid {LINE};box-shadow:0 2px 10px rgba(15,23,42,.10)}}

  /* ═ METRIC BAR ═ */
  .metrics{{flex:0 0 62px;display:grid;grid-template-columns:repeat(4,1fr);gap:8px;
    padding:8px 12px 0}}
  .metric{{background:{PAPER};border:1px solid {LINE};border-top:3px solid var(--accent);
    border-radius:8px;padding:6px 12px;display:flex;align-items:center;gap:10px;
    box-shadow:0 1px 4px rgba(15,23,42,.05)}}
  .metric-ic{{width:26px;height:26px;border-radius:7px;flex-shrink:0;
    display:flex;align-items:center;justify-content:center;
    background:color-mix(in srgb,var(--accent) 10%,#fff);
    border:1px solid color-mix(in srgb,var(--accent) 30%,#fff);color:var(--accent)}}
  .metric-val{{font-size:17px;font-weight:900;color:var(--accent);letter-spacing:-.4px;line-height:1}}
  .metric-label{{font-size:7.5px;font-weight:800;text-transform:uppercase;letter-spacing:.08em;
    color:{INK};opacity:.75;line-height:1.3;margin-top:2px}}

  /* ═ MAIN GRID — fills remaining height ═ */
  .main{{flex:1;display:grid;grid-template-columns:46fr 27fr 27fr;gap:8px;
    padding:8px 12px;min-height:0}}
  .col{{display:flex;flex-direction:column;gap:8px;min-height:0}}
  .panel{{background:{PAPER};border:1px solid {LINE};border-radius:9px;padding:9px 11px;
    box-shadow:0 1px 4px rgba(15,23,42,.05);display:flex;flex-direction:column;min-height:0}}
  .panel-head{{display:flex;align-items:center;gap:7px;padding-bottom:6px;margin-bottom:7px;
    border-bottom:2px solid {vcolor};flex-shrink:0}}
  .panel-ic{{width:19px;height:19px;border-radius:5px;flex-shrink:0;
    display:flex;align-items:center;justify-content:center;
    color:#fff;background:{vcolor}}}
  .panel-title{{font-size:8.5px;font-weight:800;text-transform:uppercase;letter-spacing:.09em;color:{INK};
    line-height:1.3}}
  .fill{{flex:1;display:flex;flex-direction:column;justify-content:space-evenly;min-height:0}}

  /* agency cards */
  .acard{{display:flex;gap:8px;padding:6px 8px;background:{SOFT};
    border:1px solid {LINE};border-radius:7px}}
  .acard-rank{{width:19px;height:19px;border-radius:50%;flex-shrink:0;margin-top:1px;
    display:flex;align-items:center;justify-content:center;
    font-size:9.5px;font-weight:900;color:#fff;background:{vcolor}}}
  .acard-main{{flex:1;min-width:0}}
  .acard-top{{display:flex;justify-content:space-between;align-items:center;gap:8px}}
  .acard-name{{font-size:9.5px;font-weight:800;color:{INK};
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .acard-score{{flex-shrink:0;font-size:9px;font-weight:900;color:var(--sc);
    background:{PAPER};border:1.5px solid var(--sc);border-radius:99px;padding:0 6px}}
  .acard-chips{{display:flex;flex-wrap:wrap;gap:3px;margin-top:3px}}
  .chip{{font-size:7px;font-weight:800;padding:1.5px 5px;border-radius:99px;white-space:nowrap;
    display:inline-flex;align-items:center;gap:3px}}
  .chip-green{{background:#dcfce7;color:{GREEN}}}
  .chip-red{{background:#fee2e2;color:{RED}}}
  .chip-amber{{background:#fef3c7;color:{AMBER}}}
  .chip-slate{{background:{LINE};color:{BODY}}}
  .card-signal{{font-size:7.5px;color:{BODY};font-style:italic;line-height:1.35;margin-top:3px;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .card-signal .ic{{color:{FAINT};font-style:normal}}
  .acard-gtm{{display:flex;align-items:center;gap:5px;margin-top:4px;min-width:0}}
  .motion{{font-size:7px;font-weight:800;text-transform:uppercase;letter-spacing:.03em;
    color:{p['deep']};background:{p['tint_08']};border:1px solid {p['border_v']};
    border-radius:4px;padding:1.5px 5px;white-space:nowrap;flex-shrink:0}}
  .focus{{font-size:7.5px;color:{BODY};flex:1;min-width:0;line-height:1.3;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .conf{{font-size:6.5px;font-weight:800;text-transform:uppercase;border-radius:99px;
    padding:1px 5px;flex-shrink:0}}
  .conf-high{{background:#dcfce7;color:{GREEN}}}
  .conf-medium{{background:#fef3c7;color:{AMBER}}}
  .conf-low{{background:{LINE};color:{FAINT}}}

  /* advantage */
  .adv-panel{{background:linear-gradient(160deg,{p['tint_05']},{PAPER} 60%)}}
  .adv-row{{display:flex;gap:7px;align-items:flex-start}}
  .adv-icon{{width:20px;height:20px;border-radius:6px;flex-shrink:0;
    display:flex;align-items:center;justify-content:center;
    background:{p['tint_08']};border:1px solid {p['border_v']}}}
  .adv-title{{font-size:9px;font-weight:800;color:{INK};display:block}}
  .adv-desc{{font-size:7.5px;color:{BODY};line-height:1.35;display:block}}

  /* workshops */
  .wshop{{background:{SOFT};border:1px solid {LINE};border-left:3px solid {vcolor};
    border-radius:6px;padding:5px 8px}}
  .wshop-top{{display:flex;justify-content:space-between;align-items:baseline;gap:6px}}
  .wshop-title{{font-size:8.5px;font-weight:800;color:{INK}}}
  .wshop-persona{{font-size:6.5px;font-weight:800;text-transform:uppercase;
    letter-spacing:.04em;color:{p['deep']};white-space:nowrap}}
  .wshop-pain{{font-size:7.5px;color:{BODY};line-height:1.35;margin-top:1px;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}

  /* partners */
  .partner-row{{display:flex;gap:7px;align-items:baseline}}
  .partner-dot{{width:5px;height:5px;border-radius:50%;background:{GREEN};flex-shrink:0;
    position:relative;top:-1px}}
  .partner-name{{font-size:8.5px;font-weight:700;color:{INK}}}
  .partner-role{{font-size:7.5px;color:{FAINT};line-height:1.3;display:block}}
  .partner-note{{font-size:6.5px;color:{FAINT};font-style:italic;flex-shrink:0;margin-top:4px}}

  /* top 10 */
  .t10-row{{display:flex;align-items:center;gap:6px;padding:2px 0;border-bottom:1px solid {LINE}}}
  .t10-row:last-child{{border-bottom:none}}
  .t10-rank{{width:14px;font-size:7.5px;font-weight:900;color:{FAINT};flex-shrink:0;text-align:right}}
  .t10-name{{flex:1;font-size:8px;font-weight:600;color:{INK};
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .t10-score{{font-size:8px;font-weight:900;flex-shrink:0}}

  /* ═ OUTCOME BAR ═ */
  .outcomes{{flex:0 0 52px;display:grid;grid-template-columns:repeat(4,1fr);gap:8px;
    padding:0 12px 8px}}
  .outcome{{display:flex;gap:8px;align-items:center;background:{PAPER};
    border:1px solid {LINE};border-radius:8px;padding:5px 11px;
    box-shadow:0 1px 4px rgba(15,23,42,.05)}}
  .outcome-icon{{width:24px;height:24px;border-radius:7px;flex-shrink:0;
    display:flex;align-items:center;justify-content:center;
    background:{p['tint_08']};border:1px solid {p['border_v']}}}
  .outcome-title{{font-size:9px;font-weight:800;color:{INK};display:block}}
  .outcome-desc{{font-size:7px;color:{FAINT};line-height:1.3;display:block}}

  /* ═ FOOTER BAND ═ */
  .foot{{flex:0 0 46px;display:flex;align-items:center;gap:16px;
    padding:0 26px;background:{PAPER};border-top:3px solid {vcolor}}}
  .foot-notes{{flex:1;min-width:0}}
  .foot-note{{font-size:6.5px;color:{FAINT};line-height:1.5;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .foot-url{{font-size:9px;font-weight:700;color:{p['deep']};flex-shrink:0}}

  .no-print{{text-align:center;padding:16px}}
  .print-btn{{background:{vcolor};color:#fff;border:none;padding:11px 30px;border-radius:9px;
    font-size:13px;font-weight:700;cursor:pointer;box-shadow:0 4px 16px {p['shadow_v']}}}
</style>
</head>
<body>
<div class="wrap">

<!-- 1. DARK HEADER -->
<div class="hdr">
  <div class="hdr-gbs">
    {f'<img src="{gbs_src}" alt="Golden Bridge Strategies" style="height:58px;object-fit:contain;display:block"/>' if gbs_src else f'<div style="font-weight:800;font-size:13px;color:{INK}">GBS</div>'}
  </div>
  <div class="hdr-mid">
    <div class="hdr-eyebrow">GTM for California State Government</div>
    <h1><b>{vname}</b> Account Prioritization &amp; Attack Plan</h1>
    <div class="hdr-vp">{c['one_line_value_prop']}</div>
  </div>
  <div class="hdr-right">
    <div class="vendor-chip">{vendor_mark}</div>
  </div>
</div>

<!-- 2. METRIC BAR -->
<div class="metrics">
  <div class="metric" style="--accent:{RED}">
    <span class="metric-ic">{_ic("target", 13)}</span>
    <div><div class="metric-val">{_fmt_short(total_comp)}</div>
    <div class="metric-label">Displacement pool · led by {primary_comp[:22]}</div></div>
  </div>
  <div class="metric" style="--accent:{AMBER}">
    <span class="metric-ic">{_ic("clock", 13)}</span>
    <div><div class="metric-val">{ren_in_window}</div>
    <div class="metric-label">Competitor renewals ≤ 180 days</div></div>
  </div>
  <div class="metric" style="--accent:{GREEN}">
    <span class="metric-ic">{_ic("check", 13)}</span>
    <div><div class="metric-val">{n_customers}</div>
    <div class="metric-label">Existing customers · {_fmt(total_vendor)} footprint</div></div>
  </div>
  <div class="metric" style="--accent:{SKY}">
    <span class="metric-ic">{_ic("link", 13)}</span>
    <div><div class="metric-val">{_fmt_short(total_cosell)}</div>
    <div class="metric-label">Complementary tech · co-sell entry</div></div>
  </div>
</div>

<!-- 3-7. MAIN GRID -->
<div class="main">

  <!-- Col A: Priority agencies -->
  <div class="panel">
    <div class="panel-head">
      <span class="panel-ic">{_ic("target", 11)}</span>
      <span class="panel-title">Top Priority Agencies — scored 0-100 · footprint · displacement · BCP · plan · channel · timing · size</span>
    </div>
    <div class="fill">{agency_cards}</div>
  </div>

  <!-- Col B: Advantage + Workshops -->
  <div class="col">
    <div class="panel adv-panel" style="flex:1">
      <div class="panel-head">
        <span class="panel-ic">{_ic("star", 11)}</span>
        <span class="panel-title">The {vname} Advantage</span>
      </div>
      <div class="fill">{adv_rows}</div>
    </div>
    <div class="panel" style="flex:1.15">
      <div class="panel-head">
        <span class="panel-ic">{_ic("compass", 11)}</span>
        <span class="panel-title">Workshops &amp; Campaign Plays</span>
      </div>
      <div class="fill">{workshop_rows}</div>
    </div>
  </div>

  <!-- Col C: Partners + Top 10 -->
  <div class="col">
    <div class="panel" style="flex:1">
      <div class="panel-head">
        <span class="panel-ic">{_ic("cart", 11)}</span>
        <span class="panel-title">Partners &amp; Procurement</span>
      </div>
      <div class="fill">{partner_rows}</div>
      <div class="partner-note">Standard CA SLED routes — validate per deal (assumption).</div>
    </div>
    <div class="panel" style="flex:1.3">
      <div class="panel-head">
        <span class="panel-ic">{_ic("chart", 11)}</span>
        <span class="panel-title">Top 10 Target List</span>
      </div>
      <div class="fill">{top10_rows}</div>
    </div>
  </div>

</div>

<!-- 8. OUTCOME BAR -->
<div class="outcomes">{outcome_tiles}</div>

<!-- FOOTER BAND -->
<div class="foot">
  {f'<img src="{gbs_src}" alt="GBS" style="height:30px;object-fit:contain;flex-shrink:0"/>' if gbs_src else '<span style="font-weight:800;font-size:11px">GBS</span>'}
  <div class="foot-notes">
    <div class="foot-note"><b>Notes:</b> {notes_html}</div>
    <div class="foot-note">Source: California state procurement records ({n_transactions:,} transactions, {total_agencies:,} organizations, 5-year history) · BCP &amp; strategic-plan signals from indexed agency documents · Prepared by Golden Bridge Strategies</div>
  </div>
  <div class="foot-url">www.goldenbridgestrategies.com</div>
</div>

</div>
<div class="no-print">
  <button class="print-btn" onclick="window.print()">🖨&nbsp; Print / Save as PDF &nbsp;(A3 Landscape · one page)</button>
</div>
</body>
</html>"""
