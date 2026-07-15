import json as _json
import re as _re
from spend_processor import get_agency_detail
from vectorstore import query_docs
from gemini_client import generate

BRIEF_SYSTEM = """You are a sales intelligence analyst creating meeting prep briefs for vendor sales reps.
Your output must be grounded exclusively in the data provided — do not add facts from training knowledge.
Be specific and concise. Reference exact dollar amounts and dates from the data."""

def generate_brief(agency_name: str, vendor_config: dict) -> dict:
    spend = get_agency_detail(agency_name, vendor_config)
    vname = vendor_config["name"]

    comp_spend = spend["competitor_spend_by_category"]
    compl_spend = spend["complementary_spend_by_category"]
    total_comp = sum(comp_spend.values())
    total_compl = sum(compl_spend.values())

    comp_lines = [f"  {k}: ${v:,.0f}" for k, v in sorted(comp_spend.items(), key=lambda x: -x[1])]
    compl_lines = [f"  {k}: ${v:,.0f}" for k, v in sorted(compl_spend.items(), key=lambda x: -x[1])]
    recent_lines = [
        f"  [{p['start_date']}] {p['item_title'][:60]} | {p['use_case']} | ${p['total_price']:,.0f}"
        for p in spend["recent_purchases"][:8]
        if isinstance(p.get("total_price"), (int, float))
    ]
    renewal_lines = []
    for cat, r in sorted(spend.get("renewal_patterns", {}).items(), key=lambda x: x[1]["days_until_renewal"]):
        if r["status"] in ("OVERDUE", "DUE NOW", "UPCOMING"):
            renewal_lines.append(
                f"  [{r['status']}] {cat}: next {r['expected_next_renewal']} ({r['days_until_renewal']}d)"
            )
    by_year = spend.get("spend_by_year", {})
    year_lines = [f"  {y}: ${v:,.0f}" for y, v in sorted(by_year.items())]

    rag_chunks = []
    seen: set = set()
    for kw in vendor_config["keywords"][:4]:
        for chunk in query_docs(kw, agency_name=agency_name, n_results=4):
            key = chunk["text"][:80]
            if key not in seen:
                seen.add(key)
                rag_chunks.append(chunk)

    doc_context = ""
    if rag_chunks:
        lines = []
        for c in rag_chunks[:6]:
            label = c["metadata"].get("bcp_title") or c["metadata"].get("source_file") or c["metadata"].get("source_url", "doc")
            lines.append(f"[{c['metadata'].get('doc_type','doc').upper()}] {str(label)[:70]}")
            lines.append(c["text"][:400] + "...")
        doc_context = "\nAGENCY DOCUMENTS:\n" + "\n".join(lines)
    else:
        doc_context = "\n(No agency documents indexed)"

    context = f"""AGENCY: {agency_name}
{vname} spend (5yr): ${spend['vendor_spend']:,.0f}
Competitor spend: ${total_comp:,.0f}
{chr(10).join(comp_lines) if comp_lines else '  (none)'}
Co-sell spend: ${total_compl:,.0f}
{chr(10).join(compl_lines) if compl_lines else '  (none)'}
Spend by year:
{chr(10).join(year_lines) if year_lines else '  (none)'}
Recent purchases:
{chr(10).join(recent_lines) if recent_lines else '  (none)'}
Renewal alerts:
{chr(10).join(renewal_lines) if renewal_lines else '  (none in next 180 days)'}
{doc_context}"""

    prompt = f"""{context}

Create a meeting prep brief for a {vname} sales rep about to engage {agency_name}.
Vendor products: {', '.join(vendor_config['products'][:5])}

Return a JSON object with exactly these keys:
{{
  "executive_summary": "<2-3 sentences on this agency as a prospect or customer — their profile, relationship status, and strategic importance>",
  "spend_snapshot": "<2-3 sentences summarising their spend with {vname} and with competitors, with specific dollar figures>",
  "renewal_alerts": ["<specific renewal alert with date>", "<another if present — omit if none>"],
  "competitor_context": "<1-2 sentences on which competitors are incumbent and the displacement angle>",
  "cosell_context": "<1-2 sentences on co-sell tools they use and how {vname} integrates with them>",
  "talking_points": [
    "<data-driven talking point with specific figure>",
    "<second talking point>",
    "<third talking point>"
  ],
  "risk_factors": "<1-2 sentences on likely objections or risks to watch for>",
  "doc_insights": "<2-3 sentences on what their strategic plan or BCP reveals about upcoming priorities, or 'No documents indexed for this agency.' if absent>"
}}"""

    raw = generate(BRIEF_SYSTEM, prompt, json_mode=True)
    clean = raw.strip()
    if clean.startswith("```"):
        clean = _re.sub(r'^```(?:json)?\s*\n?', '', clean)
        clean = _re.sub(r'\n?```\s*$', '', clean.strip())

    try:
        brief = _json.loads(clean)
    except Exception:
        brief = {"executive_summary": raw, "error": "parse_failed"}

    brief["agency"] = agency_name
    brief["vendor"] = vname
    brief["vendor_spend"] = spend["vendor_spend"]
    brief["competitor_spend"] = total_comp
    brief["complementary_spend"] = total_compl
    brief["has_documents"] = len(rag_chunks) > 0
    return brief
