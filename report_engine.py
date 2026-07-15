import base64
from pathlib import Path
from spend_processor import get_agency_spend_summary, apply_data_categories

GBS_LOGO_PATH = Path(__file__).parent / "frontend" / "static" / "gbs-icon.png"


def _logo_b64() -> str:
    if GBS_LOGO_PATH.exists():
        data = GBS_LOGO_PATH.read_bytes()
        return f"data:image/png;base64,{base64.b64encode(data).decode()}"
    return ""


def _fmt(n: float) -> str:
    if n >= 1_000_000_000:
        return f"${n/1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"${n/1_000_000:.1f}M"
    if n >= 1_000:
        return f"${n/1_000:.0f}K"
    return f"${n:.0f}"


def _signal_count(vendor_config: dict) -> int:
    from spend_processor import _get_df
    df = _get_df(vendor_config)
    cats = vendor_config.get("complementary_categories", [])
    return int(df["use_case"].isin(cats).sum())


def _category_color(cat: str, kind: str) -> str:
    if kind == "vendor":
        return "#16a34a"
    if kind == "competitor":
        return "#dc2626"
    cat_l = cat.lower()
    if any(x in cat_l for x in ["aws", "azure", "google", "cloud"]):
        return "#f59e0b"
    if any(x in cat_l for x in ["salesforce", "servicenow", "workday", "jira", "oracle"]):
        return "#8b5cf6"
    if any(x in cat_l for x in ["crowd", "palo", "darktrace", "arctic", "semperis", "okta"]):
        return "#ef4444"
    if any(x in cat_l for x in ["vmware", "veeam", "rubrik", "cohesity", "veritas"]):
        return "#3b82f6"
    return "#f59e0b"


def _cols(n: int) -> int:
    if n <= 3:   return n
    if n <= 6:   return 3
    if n <= 8:   return 4
    if n <= 10:  return 5
    return min(n, 6)


def generate_gtm_report(vendor_config: dict, agency_names: list = None) -> str:
    apply_data_categories(vendor_config)   # categories from the data's `type` column
    df = get_agency_spend_summary(vendor_config)

    total_cosell = df["complementary_spend"].sum()
    total_comp   = df["competitor_spend"].sum()
    signals      = _signal_count(vendor_config)
    vendor_name  = vendor_config["name"]
    vc           = vendor_config["color"]
    logo_src     = _logo_b64()
    products     = vendor_config.get("products", [])[:5]

    # Select agencies
    if agency_names:
        order = {a.lower(): i for i, a in enumerate(agency_names)}
        sel = df[df["agency"].str.lower().isin(order)].copy()
        sel["_o"] = sel["agency"].str.lower().map(order)
        agencies = sel.sort_values("_o").to_dict("records")
    else:
        agencies = df.head(7).to_dict("records")

    top10 = df.head(10)["agency"].tolist()
    n_cols = _cols(len(agencies))

    # ── Agency cards ──────────────────────────────────────────────────────────
    cards = ""
    max_spend = max((r["total_spend"] for r in agencies), default=1) or 1

    for i, row in enumerate(agencies):
        rank       = i + 1
        agency     = row["agency"]
        total      = row["total_spend"]
        v_spend    = row["vendor_spend"]
        c_spend    = row["competitor_spend"]
        cs_spend   = row["complementary_spend"]
        top_cosell = row["top_complementary"]
        top_comp   = row["top_competitors"]

        # Merge and sort all spend items by amount
        items = []
        for cat, amt in top_cosell.items():
            items.append((cat, amt, "cosell"))
        for cat, amt in top_comp.items():
            items.append((cat, amt, "competitor"))
        if v_spend > 0:
            items.append((vendor_name, v_spend, "vendor"))
        items.sort(key=lambda x: -x[1])
        items = items[:5]

        lines = ""
        for cat, amt, kind in items:
            dot_color = _category_color(cat, kind)
            bar_w = max(4, int(amt / max_spend * 60))
            lines += f"""
            <div class="si">
              <div class="si-left">
                <span class="dot" style="background:{dot_color}"></span>
                <span class="si-name">{cat}</span>
              </div>
              <div class="si-right">
                <div class="si-bar" style="width:{bar_w}px;background:{dot_color}22;border-left:3px solid {dot_color}"></div>
                <span class="si-amt" style="color:{dot_color}">{_fmt(amt)}</span>
              </div>
            </div>"""

        if v_spend > 0 and c_spend > 0:
            focus = f"Existing customer. Displace {next(iter(top_comp), 'competitor')} and expand footprint."
        elif c_spend > 0:
            top_c = next(iter(top_comp), "")
            focus = f"Displace {top_c}. Strong replacement opportunity for {vendor_name}."
        else:
            top_cs = ", ".join(list(top_cosell.keys())[:2])
            focus = f"Land {vendor_name} via {top_cs} ecosystem."

        comp_badge = ""
        if top_comp and c_spend > 0:
            comp_items = " · ".join(f"{k} {_fmt(v)}" for k, v in list(top_comp.items())[:2])
            comp_badge = f'<div class="comp-tag">⚡ COMPETITORS: {comp_items}</div>'

        spend_bar_w = max(8, int(total / max_spend * 100))

        cards += f"""
        <div class="card">
          <div class="card-top" style="background:linear-gradient(135deg,{vc}ee,{vc}99)">
            <div class="card-top-row">
              <span class="rank">{rank}</span>
              <div class="spend-pill">{_fmt(total)}</div>
            </div>
            <div class="aname">{agency}</div>
            <div class="spend-track"><div class="spend-fill" style="width:{spend_bar_w}%"></div></div>
            <div class="spend-label">Total Tech Spend</div>
          </div>
          <div class="card-body">
            <div class="items">{lines}</div>
            <div class="focus">📌 {focus}</div>
            {comp_badge}
          </div>
        </div>"""

    # ── Target list ───────────────────────────────────────────────────────────
    col1 = "".join(
        f'<div class="ti"><span class="tn" style="background:{vc}">{i+1}</span><span>{a}</span></div>'
        for i, a in enumerate(top10[:5])
    )
    col2 = "".join(
        f'<div class="ti"><span class="tn" style="background:{vc}">{i+6}</span><span>{a}</span></div>'
        for i, a in enumerate(top10[5:])
    )

    # ── Value props ───────────────────────────────────────────────────────────
    signals_cfg = vendor_config.get("opportunity_signals", [])[:4]
    icons = ["🔒", "☁️", "🛡️", "📊"]
    footer = "".join(
        f'<div class="fp"><div class="fp-icon" style="border-color:{vc}">{icons[i % len(icons)]}</div>'
        f'<div class="fp-txt"><strong>{s.replace("_"," ").title()}</strong></div></div>'
        for i, s in enumerate(signals_cfg)
    )

    adv = "".join(
        f'<div class="adv-item"><span class="adv-check" style="color:{vc}">✓</span>{p}</div>'
        for p in products
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>{vendor_name} GTM Report — California State Government</title>
<style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{font-family:"Arial",sans-serif;background:#0f172a;color:#1e293b}}
.page{{max-width:1400px;margin:0 auto;background:#f1f5f9}}

/* ── Header ── */
.hdr{{background:linear-gradient(135deg,#0f172a 0%,#1a2e4a 60%,#0f172a 100%);
      padding:24px 36px;display:flex;align-items:center;gap:20px;
      border-bottom:4px solid {vc}}}
.hdr img{{width:72px;height:72px;object-fit:contain;filter:drop-shadow(0 2px 8px rgba(0,0,0,.5))}}
.hdr-mid{{flex:1}}
.hdr-eyebrow{{font-size:10px;color:#64748b;text-transform:uppercase;letter-spacing:3px;margin-bottom:3px}}
.hdr-vendor{{font-size:32px;font-weight:900;color:{vc};text-transform:uppercase;
             letter-spacing:2px;line-height:1;text-shadow:0 0 30px {vc}55}}
.hdr-title{{font-size:18px;font-weight:700;color:#fff;margin-top:4px;letter-spacing:.5px}}
.hdr-sub{{font-size:11px;color:#475569;margin-top:4px}}
.hdr-badge{{background:{vc}22;border:1px solid {vc}55;border-radius:8px;padding:10px 18px;text-align:right}}
.hdr-badge-val{{font-size:22px;font-weight:900;color:{vc}}}
.hdr-badge-lbl{{font-size:9px;color:#64748b;text-transform:uppercase;letter-spacing:1px}}

/* ── Stats ── */
.stats{{background:#1e293b;padding:18px 36px;display:flex;gap:0;border-bottom:1px solid #334155}}
.stat{{flex:1;border-right:1px solid #334155;padding:0 28px}}
.stat:first-child{{padding-left:0}}
.stat:last-child{{border-right:none}}
.stat-val{{font-size:34px;font-weight:900;color:{vc};line-height:1}}
.stat-lbl{{font-size:10px;color:#94a3b8;text-transform:uppercase;letter-spacing:1px;margin-top:3px}}
.stat-sub{{font-size:10px;color:#475569;margin-top:2px}}

/* ── Section title ── */
.sec{{background:{vc};color:#fff;text-align:center;padding:7px 12px;
      font-size:12px;font-weight:800;letter-spacing:3px;text-transform:uppercase}}

/* ── Cards grid ── */
.grid{{display:grid;grid-template-columns:repeat({n_cols},1fr);gap:8px;padding:10px;background:#e2e8f0}}

/* ── Card ── */
.card{{background:#fff;border-radius:6px;overflow:hidden;
       box-shadow:0 2px 8px rgba(0,0,0,.08);display:flex;flex-direction:column}}
.card-top{{padding:10px 10px 8px;color:#fff}}
.card-top-row{{display:flex;align-items:center;justify-content:space-between;margin-bottom:5px}}
.rank{{width:22px;height:22px;background:rgba(0,0,0,.25);border-radius:50%;
       display:flex;align-items:center;justify-content:center;
       font-size:11px;font-weight:800;flex-shrink:0}}
.spend-pill{{background:rgba(0,0,0,.2);border-radius:20px;padding:2px 8px;
             font-size:11px;font-weight:700}}
.aname{{font-size:10px;font-weight:800;text-transform:uppercase;
        line-height:1.25;margin-bottom:6px;letter-spacing:.3px}}
.spend-track{{height:3px;background:rgba(255,255,255,.2);border-radius:2px;margin-bottom:3px}}
.spend-fill{{height:100%;background:rgba(255,255,255,.6);border-radius:2px}}
.spend-label{{font-size:8px;opacity:.75;text-transform:uppercase;letter-spacing:1px}}

.card-body{{padding:8px;flex:1;display:flex;flex-direction:column;gap:4px}}
.items{{flex:1}}
.si{{display:flex;align-items:center;justify-content:space-between;
     padding:2.5px 0;border-bottom:1px solid #f1f5f9}}
.si-left{{display:flex;align-items:center;gap:5px;min-width:0}}
.dot{{width:7px;height:7px;border-radius:50%;flex-shrink:0}}
.si-name{{font-size:8.5px;color:#374151;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.si-right{{display:flex;align-items:center;gap:4px;flex-shrink:0}}
.si-bar{{height:8px;border-radius:2px;min-width:4px}}
.si-amt{{font-size:8.5px;font-weight:700;white-space:nowrap}}
.focus{{font-size:8px;color:#64748b;line-height:1.4;padding-top:4px;
        border-top:1px dashed #e2e8f0;margin-top:3px}}
.comp-tag{{font-size:7.5px;color:#dc2626;margin-top:3px;font-weight:600;line-height:1.3}}

/* ── Bottom ── */
.bottom{{display:grid;grid-template-columns:1fr 1fr 200px;gap:8px;padding:8px 10px;background:#e2e8f0}}
.panel{{background:#fff;border-radius:6px;padding:12px;box-shadow:0 2px 8px rgba(0,0,0,.06)}}
.panel h3{{font-size:10px;font-weight:800;text-transform:uppercase;letter-spacing:2px;
           color:#1e293b;border-bottom:3px solid {vc};padding-bottom:5px;margin-bottom:8px}}
.tcols{{display:grid;grid-template-columns:1fr 1fr;gap:2px}}
.ti{{display:flex;align-items:center;gap:6px;font-size:9px;color:#374151;
     padding:3px 0;border-bottom:1px solid #f1f5f9}}
.tn{{width:17px;height:17px;border-radius:50%;color:#fff;font-size:8px;font-weight:700;
     display:flex;align-items:center;justify-content:center;flex-shrink:0}}
.adv-item{{display:flex;align-items:flex-start;gap:6px;font-size:9px;
           color:#374151;padding:3px 0;border-bottom:1px solid #f8fafc}}
.adv-check{{font-weight:700;font-size:11px;line-height:1}}

/* ── Footer ── */
.footer{{background:linear-gradient(135deg,#0f172a,#1e293b);
         padding:14px 20px;display:grid;
         grid-template-columns:repeat(4,1fr);gap:10px;
         border-top:3px solid {vc}}}
.fp{{display:flex;align-items:center;gap:10px}}
.fp-icon{{width:34px;height:34px;border-radius:50%;border:2px solid;
          display:flex;align-items:center;justify-content:center;
          font-size:16px;flex-shrink:0}}
.fp-txt{{font-size:9px;color:#94a3b8;line-height:1.4}}
.fp-txt strong{{display:block;color:#cbd5e1;margin-bottom:1px}}

/* ── Legend ── */
.legend{{background:#1e293b;padding:6px 36px;display:flex;gap:20px;align-items:center}}
.leg-item{{display:flex;align-items:center;gap:5px;font-size:9px;color:#64748b}}
.leg-dot{{width:8px;height:8px;border-radius:50%}}

@media print{{
  body{{background:#fff}}
  .page{{max-width:100%}}
  @page{{margin:.25in;size:landscape}}
}}
</style>
</head>
<body>
<div class="page">

  <!-- Header -->
  <div class="hdr">
    {'<img src="'+logo_src+'">' if logo_src else ''}
    <div class="hdr-mid">
      <div class="hdr-eyebrow">Golden Bridge Strategies · Procurement Intelligence</div>
      <div class="hdr-vendor">{vendor_name}</div>
      <div class="hdr-title">GTM for California State Government</div>
      <div class="hdr-sub">5-Year California State &amp; Local Agency Procurement Data</div>
    </div>
    <div class="hdr-badge">
      <div class="hdr-badge-val">{len(agencies)}</div>
      <div class="hdr-badge-lbl">Agencies Profiled</div>
    </div>
  </div>

  <!-- Stats -->
  <div class="stats">
    <div class="stat">
      <div class="stat-val">{_fmt(total_cosell)}</div>
      <div class="stat-lbl">Total Co-Sell Technology Spend</div>
      <div class="stat-sub">Cloud, security &amp; SaaS in ecosystem</div>
    </div>
    <div class="stat">
      <div class="stat-val">{signals:,}</div>
      <div class="stat-lbl">Co-Sell Signals</div>
      <div class="stat-sub">Procurement records indicating fit</div>
    </div>
    <div class="stat">
      <div class="stat-val">{_fmt(total_comp)}</div>
      <div class="stat-lbl">Competitor Spend Identified</div>
      <div class="stat-sub">Displacement opportunities</div>
    </div>
    <div class="stat">
      <div class="stat-val">{len(df[df["vendor_spend"]>0])}</div>
      <div class="stat-lbl">Existing Customers</div>
      <div class="stat-sub">Active {vendor_name} spend on record</div>
    </div>
  </div>

  <!-- Legend -->
  <div class="legend">
    <span style="font-size:9px;color:#475569;font-weight:600;text-transform:uppercase;letter-spacing:1px">Spend Type:</span>
    <span class="leg-item"><span class="leg-dot" style="background:#f59e0b"></span>Cloud</span>
    <span class="leg-item"><span class="leg-dot" style="background:#8b5cf6"></span>SaaS</span>
    <span class="leg-item"><span class="leg-dot" style="background:#ef4444"></span>Security</span>
    <span class="leg-item"><span class="leg-dot" style="background:#3b82f6"></span>Infrastructure</span>
    <span class="leg-item"><span class="leg-dot" style="background:#dc2626"></span>Competitor</span>
    <span class="leg-item"><span class="leg-dot" style="background:#16a34a"></span>Existing Customer</span>
  </div>

  <!-- Section title -->
  <div class="sec">{'Selected' if agency_names else 'Top Priority'} California State Agencies</div>

  <!-- Cards -->
  <div class="grid">{cards}</div>

  <!-- Bottom -->
  <div class="bottom">
    <div class="panel" style="grid-column:span 2">
      <h3>Top 10 California State Target List</h3>
      <div class="tcols"><div>{col1}</div><div>{col2}</div></div>
    </div>
    <div class="panel">
      <h3>The {vendor_name} Advantage</h3>
      {adv}
    </div>
  </div>

  <!-- Footer -->
  <div class="footer">{footer}</div>

</div>
</body>
</html>"""
