import base64
import io
import json as _json
import re as _re
from pathlib import Path

import pypdf

from gemini_client import generate

_STATIC = Path(__file__).parent / "frontend" / "static"

SYSTEM = (
    "You are a business development analyst at Golden Bridge Strategies creating "
    "a structured year-end meeting report card. Analyse the provided meeting notes "
    "and extract factual insights only — do not invent details not present in the notes."
)


def _extract_text(content: bytes, filename: str) -> str:
    if filename.lower().endswith(".pdf"):
        reader = pypdf.PdfReader(io.BytesIO(content))
        text = " ".join(p.extract_text() or "" for p in reader.pages)
    else:
        text = content.decode("utf-8", errors="replace")
    return _re.sub(r"\s+", " ", text).strip()


def _logo_b64() -> str:
    path = _STATIC / "gbs-logo.avif"
    if not path.exists():
        path = _STATIC / "gbs-icon.png"
    if not path.exists():
        return ""
    ext = path.suffix.lower().lstrip(".")
    mime = {"avif": "image/avif", "png": "image/png"}.get(ext, "image/png")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _ai_analysis(notes: str) -> dict:
    prompt = f"""MEETING NOTES:
{notes[:8000]}

Analyse these meeting notes and return a JSON report card for a year-end review.

Return exactly this JSON structure:
{{
  "period": "<year or date range inferred from the notes, e.g. '2025' or 'Q3–Q4 2025'>",
  "agencies_mentioned": ["<agency name>", ...],
  "vendors_mentioned": ["<vendor name>", ...],
  "executive_summary": "<3–4 sentence overview of what was covered and key outcomes>",
  "key_themes": ["<theme>", "<theme>", ...],
  "wins": ["<specific win with detail>", ...],
  "challenges": ["<challenge with context>", ...],
  "action_items": ["<specific outstanding follow-up>", ...],
  "next_steps": ["<recommended next step>", ...],
  "relationship_score": <integer 1–10>,
  "relationship_notes": "<1–2 sentences on overall relationship health>",
  "overall_grade": "<letter grade A/B/C/D with optional +/- e.g. B+>",
  "grade_rationale": "<1–2 sentences explaining the grade>"
}}"""

    raw = generate(SYSTEM, prompt, json_mode=True)
    clean = raw.strip()
    if clean.startswith("```"):
        clean = _re.sub(r"^```(?:json)?\s*\n?", "", clean)
        clean = _re.sub(r"\n?```\s*$", "", clean.strip())
    try:
        return _json.loads(clean)
    except Exception:
        return {
            "period": "—",
            "agencies_mentioned": [],
            "vendors_mentioned": [],
            "executive_summary": raw[:500],
            "key_themes": [],
            "wins": [],
            "challenges": [],
            "action_items": [],
            "next_steps": [],
            "relationship_score": None,
            "relationship_notes": "",
            "overall_grade": "—",
            "grade_rationale": "",
        }


def _render_html(d: dict) -> str:
    logo_src = _logo_b64()
    logo_img = f'<img src="{logo_src}" alt="GBS" style="height:40px;object-fit:contain" />' if logo_src else ""

    grade = d.get("overall_grade", "—")
    first_letter = grade[0].upper() if grade and grade[0].isalpha() else ""
    grade_color = {"A": "#22c55e", "B": "#4ade80", "C": "#facc15", "D": "#f87171"}.get(first_letter, "#94a3b8")

    score = d.get("relationship_score")
    score_display = str(score) if score is not None else "—"
    score_color = "#22c55e" if (score or 0) >= 8 else "#facc15" if (score or 0) >= 5 else "#f87171"

    def ul(items):
        if not items:
            return '<li style="color:#64748b">None noted</li>'
        return "".join(f"<li>{item}</li>" for item in items)

    def tags(items):
        return "".join(
            f'<span style="display:inline-block;background:#1e293b;border:1px solid #334155;'
            f'color:#94a3b8;border-radius:4px;padding:2px 9px;font-size:11px;margin:2px">{t}</span>'
            for t in items
        ) or '<span style="color:#64748b;font-size:11px">—</span>'

    agencies = ", ".join(d.get("agencies_mentioned", [])) or "—"
    vendors  = ", ".join(d.get("vendors_mentioned",  [])) or "—"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Meeting Report Card — {d.get("period","Year End")}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ font-family: -apple-system, 'Inter', Arial, sans-serif; background: #f1f5f9; color: #1e293b; }}
  @media print {{ body {{ background: #fff; }} .no-print {{ display: none !important; }} }}

  .wrap {{ max-width: 900px; margin: 0 auto; padding: 28px 24px; display: flex; flex-direction: column; gap: 16px; }}

  /* Header */
  .header {{ background: #0f172a; border-radius: 12px; padding: 20px 24px; display: flex; align-items: center; justify-content: space-between; }}
  .header-left {{ display: flex; align-items: center; gap: 16px; }}
  .header-title h1 {{ color: #fff; font-size: 20px; font-weight: 800; }}
  .header-title p  {{ color: #64748b; font-size: 12px; margin-top: 3px; }}
  .header-right {{ text-align: right; }}
  .grade-box {{ display: inline-flex; align-items: center; justify-content: center; width: 64px; height: 64px; border-radius: 12px; font-size: 30px; font-weight: 900; background: {grade_color}22; border: 2px solid {grade_color}; color: {grade_color}; }}

  /* Score cards */
  .score-row {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
  .score-card {{ background: #fff; border-radius: 10px; padding: 16px; border: 1px solid #e2e8f0; text-align: center; }}
  .score-val {{ font-size: 28px; font-weight: 800; }}
  .score-lbl {{ font-size: 10px; color: #64748b; text-transform: uppercase; letter-spacing: 0.08em; margin-top: 4px; }}

  /* Sections */
  .section {{ background: #fff; border-radius: 10px; padding: 18px 20px; border: 1px solid #e2e8f0; }}
  .section-title {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.1em; color: #64748b; padding-bottom: 8px; border-bottom: 2px solid #3b82f6; margin-bottom: 12px; }}
  .summary {{ font-size: 13.5px; line-height: 1.75; color: #334155; }}
  .meta-row {{ display: flex; gap: 24px; font-size: 12px; color: #64748b; margin-top: 10px; }}
  .meta-row strong {{ color: #334155; }}

  /* Two-col grid */
  .two-col {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}

  /* Lists */
  ul {{ padding-left: 18px; }}
  li {{ font-size: 12.5px; color: #334155; line-height: 1.7; padding: 1px 0; }}
  li::marker {{ color: #3b82f6; }}

  .rationale {{ font-size: 12px; color: #64748b; margin-top: 8px; line-height: 1.6; }}

  /* Print button */
  .no-print {{ text-align: center; padding: 24px; }}
  .print-btn {{ background: #3b82f6; color: #fff; border: none; padding: 10px 28px; border-radius: 8px; font-size: 14px; font-weight: 600; cursor: pointer; }}
</style>
</head>
<body>
<div class="wrap">

  <!-- Header -->
  <div class="header">
    <div class="header-left">
      {logo_img}
      <div class="header-title">
        <h1>Year-End Meeting Report Card</h1>
        <p>Golden Bridge Strategies · Period: {d.get("period","—")}</p>
      </div>
    </div>
    <div class="header-right">
      <div class="grade-box">{grade}</div>
    </div>
  </div>

  <!-- Score row -->
  <div class="score-row">
    <div class="score-card">
      <div class="score-val" style="color:{grade_color}">{grade}</div>
      <div class="score-lbl">Overall Grade</div>
    </div>
    <div class="score-card">
      <div class="score-val" style="color:{score_color}">{score_display}<span style="font-size:16px;font-weight:400;color:#94a3b8">/10</span></div>
      <div class="score-lbl">Relationship Score</div>
    </div>
    <div class="score-card">
      <div class="score-val" style="color:#60a5fa">{len(d.get("agencies_mentioned",[]))}</div>
      <div class="score-lbl">Agencies Covered</div>
    </div>
  </div>

  <!-- Executive Summary -->
  <div class="section">
    <div class="section-title">Executive Summary</div>
    <div class="summary">{d.get("executive_summary","—")}</div>
    <div class="meta-row">
      <span><strong>Agencies:</strong> {agencies}</span>
      <span><strong>Vendors:</strong> {vendors}</span>
    </div>
  </div>

  <!-- Key Themes -->
  <div class="section">
    <div class="section-title">Key Themes</div>
    {tags(d.get("key_themes", []))}
  </div>

  <!-- Wins + Challenges -->
  <div class="two-col">
    <div class="section">
      <div class="section-title" style="border-color:#22c55e">Wins</div>
      <ul>{ul(d.get("wins",[]))}</ul>
    </div>
    <div class="section">
      <div class="section-title" style="border-color:#f87171">Challenges</div>
      <ul>{ul(d.get("challenges",[]))}</ul>
    </div>
  </div>

  <!-- Action Items + Next Steps -->
  <div class="two-col">
    <div class="section">
      <div class="section-title" style="border-color:#f59e0b">Outstanding Action Items</div>
      <ul>{ul(d.get("action_items",[]))}</ul>
    </div>
    <div class="section">
      <div class="section-title" style="border-color:#a78bfa">Recommended Next Steps</div>
      <ul>{ul(d.get("next_steps",[]))}</ul>
    </div>
  </div>

  <!-- Relationship + Grade rationale -->
  <div class="two-col">
    <div class="section">
      <div class="section-title">Relationship Health</div>
      <div class="summary" style="font-size:13px">{d.get("relationship_notes","—")}</div>
    </div>
    <div class="section">
      <div class="section-title">Grade Rationale</div>
      <div class="summary" style="font-size:13px">{d.get("grade_rationale","—")}</div>
    </div>
  </div>

</div>
<div class="no-print">
  <button class="print-btn" onclick="window.print()">🖨&nbsp; Print / Save as PDF</button>
</div>
</body>
</html>"""


def generate_report_card(content: bytes, filename: str) -> str:
    text = _extract_text(content, filename)
    if len(text) < 50:
        raise ValueError("Meeting notes are too short or could not be extracted.")
    data = _ai_analysis(text)
    return _render_html(data)
