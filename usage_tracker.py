"""Token usage tracking + daily 5pm email summary.

Every Gemini call appends one JSONL record (timestamp, model, token counts)
to token_usage.jsonl. A background task in main.py emails a daily summary.

SMTP config comes from .env (never committed):
    SMTP_USER=you@gmail.com          # sending account
    SMTP_PASS=xxxx xxxx xxxx xxxx    # Gmail App Password (not your real password)
    USAGE_EMAIL_TO=you@gmail.com     # recipient (defaults to SMTP_USER)
    SMTP_HOST=smtp.gmail.com         # optional, default shown
    SMTP_PORT=587                    # optional, default shown
"""

import json
import os
import smtplib
import ssl
from collections import defaultdict
from datetime import datetime, timedelta, date
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

_BASE = Path(__file__).parent
USAGE_LOG = _BASE / "token_usage.jsonl"
_STATE = _BASE / ".usage_email_state"          # last-sent date, prevents dupes

SEND_HOUR = 17  # 5pm local

# Where the daily usage email goes. Override with USAGE_EMAIL_TO in .env if needed.
DEFAULT_EMAIL_TO = "kobe@goldenbridgestrategies.com"

# $ per 1M tokens (input, output) — estimates, edit as pricing changes
_PRICES = {
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash":      (0.30, 2.50),
    "gemini-2.5-pro":        (1.25, 10.00),
}


# ── Recording ────────────────────────────────────────────────────────────────

def log_usage(model: str, usage) -> None:
    """Append one usage record. `usage` is the SDK's usage_metadata (or None).
    Never raises — usage logging must not break generation."""
    try:
        rec = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "model": model,
            "prompt_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
            "output_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
            "total_tokens": int(getattr(usage, "total_token_count", 0) or 0),
        }
        with USAGE_LOG.open("a") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


# ── Reading / summarizing ────────────────────────────────────────────────────

def read_usage(days: int = 7) -> list:
    if not USAGE_LOG.exists():
        return []
    cutoff = datetime.now() - timedelta(days=days)
    out = []
    for line in USAGE_LOG.read_text().splitlines():
        try:
            rec = json.loads(line)
            if datetime.fromisoformat(rec["ts"]) >= cutoff:
                out.append(rec)
        except Exception:
            continue
    return out


def _est_cost(model: str, prompt: int, output: int) -> float:
    inp, outp = _PRICES.get(model, (0.30, 2.50))
    return prompt / 1e6 * inp + output / 1e6 * outp


def summarize(days: int = 7) -> dict:
    """Per-day and per-model rollups for the last `days` days."""
    recs = read_usage(days)
    today = date.today().isoformat()
    by_day: dict = defaultdict(lambda: {"calls": 0, "prompt": 0, "output": 0, "cost": 0.0})
    today_by_model: dict = defaultdict(lambda: {"calls": 0, "prompt": 0, "output": 0, "cost": 0.0})

    for r in recs:
        day = r["ts"][:10]
        d = by_day[day]
        d["calls"] += 1
        d["prompt"] += r["prompt_tokens"]
        d["output"] += r["output_tokens"]
        d["cost"] += _est_cost(r["model"], r["prompt_tokens"], r["output_tokens"])
        if day == today:
            m = today_by_model[r["model"]]
            m["calls"] += 1
            m["prompt"] += r["prompt_tokens"]
            m["output"] += r["output_tokens"]
            m["cost"] += _est_cost(r["model"], r["prompt_tokens"], r["output_tokens"])

    return {
        "today": today,
        "today_by_model": dict(today_by_model),
        "by_day": dict(sorted(by_day.items(), reverse=True)),
    }


# ── Email ─────────────────────────────────────────────────────────────────────

def smtp_configured() -> bool:
    return bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASS"))


def _render_email(s: dict) -> str:
    tm = s["today_by_model"]
    t_calls = sum(m["calls"] for m in tm.values())
    t_prompt = sum(m["prompt"] for m in tm.values())
    t_output = sum(m["output"] for m in tm.values())
    t_cost = sum(m["cost"] for m in tm.values())

    model_rows = "".join(
        f"<tr><td style='padding:6px 12px;border-bottom:1px solid #e6ebf2'>{m}</td>"
        f"<td style='padding:6px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>{v['calls']}</td>"
        f"<td style='padding:6px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>{v['prompt']:,}</td>"
        f"<td style='padding:6px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>{v['output']:,}</td>"
        f"<td style='padding:6px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>${v['cost']:.4f}</td></tr>"
        for m, v in sorted(tm.items())
    ) or "<tr><td colspan='5' style='padding:12px;color:#8494ab'>No AI calls today</td></tr>"

    day_rows = "".join(
        f"<tr><td style='padding:5px 12px;border-bottom:1px solid #e6ebf2'>{d}</td>"
        f"<td style='padding:5px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>{v['calls']}</td>"
        f"<td style='padding:5px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>{v['prompt'] + v['output']:,}</td>"
        f"<td style='padding:5px 12px;border-bottom:1px solid #e6ebf2;text-align:right'>${v['cost']:.4f}</td></tr>"
        for d, v in list(s["by_day"].items())[:7]
    )

    th = "padding:7px 12px;text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:#64748b;border-bottom:2px solid #0f172a"
    thr = th + ";text-align:right"
    return f"""
<div style="font-family:-apple-system,'Segoe UI',Arial,sans-serif;max-width:640px;margin:0 auto;color:#0f172a">
  <div style="background:#0b1220;border-radius:12px 12px 0 0;padding:18px 24px">
    <div style="color:#fff;font-size:16px;font-weight:800">GTM Data Query — Daily Token Usage</div>
    <div style="color:#8fa3bd;font-size:12px;margin-top:3px">{s['today']} · Golden Bridge Strategies</div>
  </div>
  <div style="border:1px solid #e6ebf2;border-top:none;border-radius:0 0 12px 12px;padding:20px 24px">
    <div style="display:inline-block;background:#f7f9fc;border:1px solid #e6ebf2;border-radius:8px;padding:10px 16px;margin:0 8px 16px 0">
      <div style="font-size:22px;font-weight:800">{t_calls}</div>
      <div style="font-size:10px;color:#64748b;text-transform:uppercase;letter-spacing:.06em">AI calls today</div>
    </div>
    <div style="display:inline-block;background:#f7f9fc;border:1px solid #e6ebf2;border-radius:8px;padding:10px 16px;margin:0 8px 16px 0">
      <div style="font-size:22px;font-weight:800">{t_prompt + t_output:,}</div>
      <div style="font-size:10px;color:#64748b;text-transform:uppercase;letter-spacing:.06em">Tokens today</div>
    </div>
    <div style="display:inline-block;background:#f7f9fc;border:1px solid #e6ebf2;border-radius:8px;padding:10px 16px;margin:0 0 16px 0">
      <div style="font-size:22px;font-weight:800">${t_cost:.4f}</div>
      <div style="font-size:10px;color:#64748b;text-transform:uppercase;letter-spacing:.06em">Est. cost today</div>
    </div>

    <div style="font-size:12px;font-weight:800;margin:12px 0 6px">Today by model</div>
    <table style="width:100%;border-collapse:collapse;font-size:12.5px">
      <tr><th style="{th}">Model</th><th style="{thr}">Calls</th><th style="{thr}">Input</th><th style="{thr}">Output</th><th style="{thr}">Est. cost</th></tr>
      {model_rows}
    </table>

    <div style="font-size:12px;font-weight:800;margin:18px 0 6px">Last 7 days</div>
    <table style="width:100%;border-collapse:collapse;font-size:12.5px">
      <tr><th style="{th}">Day</th><th style="{thr}">Calls</th><th style="{thr}">Tokens</th><th style="{thr}">Est. cost</th></tr>
      {day_rows}
    </table>

    <div style="font-size:10px;color:#8494ab;margin-top:16px">
      Costs are estimates from published per-token pricing; check the Google AI billing console for exact figures.
    </div>
  </div>
</div>"""


def send_usage_email() -> str:
    """Send the summary now. Returns a status string. Raises on SMTP failure."""
    if not smtp_configured():
        raise RuntimeError(
            "SMTP not configured — add SMTP_USER and SMTP_PASS (Gmail App Password) to .env"
        )
    user = os.getenv("SMTP_USER")
    to = os.getenv("USAGE_EMAIL_TO") or DEFAULT_EMAIL_TO
    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = int(os.getenv("SMTP_PORT", "587"))

    s = summarize(days=7)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"GBS Query token usage — {s['today']}"
    msg["From"] = user
    msg["To"] = to

    tm = s["today_by_model"]
    plain = f"Token usage {s['today']}: " + (
        "; ".join(f"{m}: {v['calls']} calls, {v['prompt']+v['output']:,} tokens" for m, v in tm.items())
        or "no AI calls today"
    )
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(_render_email(s), "html"))

    ctx = ssl.create_default_context()
    with smtplib.SMTP(host, port, timeout=20) as server:
        server.starttls(context=ctx)
        server.login(user, os.getenv("SMTP_PASS"))
        server.sendmail(user, [to], msg.as_string())
    return f"sent to {to}"


# ── Scheduler helpers (used by the main.py background task) ─────────────────

def already_sent_today() -> bool:
    try:
        return _STATE.read_text().strip() == date.today().isoformat()
    except Exception:
        return False


def mark_sent_today() -> None:
    try:
        _STATE.write_text(date.today().isoformat())
    except Exception:
        pass


def seconds_until_send_hour() -> float:
    """Seconds until the next 5pm local (today if not yet passed, else tomorrow)."""
    now = datetime.now()
    target = now.replace(hour=SEND_HOUR, minute=0, second=0, microsecond=0)
    if now >= target:
        target += timedelta(days=1)
    return (target - now).total_seconds()
