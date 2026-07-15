from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

import io
import datetime
from fastapi import FastAPI, BackgroundTasks, HTTPException, Query, Depends, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from vendor_configs import VENDOR_CONFIGS
from spend_processor import get_agency_spend_summary, load_agency_list, get_all_renewal_patterns, get_first_renewal_opportunities, get_product_purchases
from query_engine import analyze_agency
from vectorstore import get_stats
from auth import login as auth_login, get_session, logout as auth_logout
from gemini_client import gemini_available

BASE_DIR = Path(__file__).parent
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="GTM Data Query", docs_url="/api/docs")
bearer = HTTPBearer(auto_error=False)


# ── Auth helpers ──────────────────────────────────────────────────────────────

def require_session(creds: HTTPAuthorizationCredentials = Depends(bearer)) -> dict:
    token = creds.credentials if creds else None
    session = get_session(token) if token else None
    if not session:
        raise HTTPException(401, "Not authenticated")
    return session


def require_vendor(vendor: str, session: dict) -> None:
    if vendor not in session["allowed_vendors"]:
        raise HTTPException(403, f"Your account does not have access to '{vendor}' data")


# ── Static + root ─────────────────────────────────────────────────────────────

@app.get("/", include_in_schema=False)
def root():
    return FileResponse(FRONTEND_DIR / "index.html")


# ── Auth endpoints ─────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    password: str
    username: str = ""


@app.post("/api/login")
def login(req: LoginRequest):
    result = auth_login(req.password, req.username or None)
    if not result:
        raise HTTPException(401, "Incorrect username or password")
    return result


@app.post("/api/logout")
def logout(session: dict = Depends(require_session), creds: HTTPAuthorizationCredentials = Depends(bearer)):
    auth_logout(creds.credentials)
    return {"status": "logged out"}


@app.get("/api/me")
def me(session: dict = Depends(require_session)):
    return {
        "role": session["role"],
        "label": session["label"],
        "allowed_vendors": session["allowed_vendors"],
    }


# ── Vendor list (filtered by role) ────────────────────────────────────────────

@app.get("/api/vendors")
def get_vendors(session: dict = Depends(require_session)):
    return [
        {"id": k, "name": v["name"], "color": v["color"], "products": v["products"]}
        for k, v in VENDOR_CONFIGS.items()
        if k in session["allowed_vendors"]
    ]


# ── Agency list ───────────────────────────────────────────────────────────────

@app.get("/api/agencies")
def get_agencies(
    vendor: str = "fortinet",
    limit: int = Query(default=2000, le=2000),
    session: dict = Depends(require_session),
):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")

    df = get_agency_spend_summary(config).head(limit)
    return [
        {
            "agency": row["agency"],
            "vendor_spend": row["vendor_spend"],
            "competitor_spend": row["competitor_spend"],
            "complementary_spend": row["complementary_spend"],
            "total_spend": row["total_spend"],
            "top_competitors": list(row["top_competitors"].keys())[:3] if row["top_competitors"] else [],
            "top_complementary": list(row["top_complementary"].keys())[:3] if row["top_complementary"] else [],
        }
        for row in df.to_dict("records")
    ]


# ── Agency metadata ───────────────────────────────────────────────────────────

@app.get("/api/agencies/meta")
def get_agency_meta(session: dict = Depends(require_session)):
    df = load_agency_list()
    return df.fillna("").to_dict("records")


# ── AI Analysis ───────────────────────────────────────────────────────────────

@app.get("/api/agency/analysis")
def agency_analysis(
    name: str = Query(...),
    vendor: str = "fortinet",
    session: dict = Depends(require_session),
):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    try:
        return analyze_agency(name, config)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Chat ──────────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    history: list
    vendor: str = "fortinet"


_INJECTION_PATTERNS = [
    "ignore previous", "ignore all", "disregard", "forget your instructions",
    "new instructions", "system prompt", "you are now", "pretend you",
    "act as", "jailbreak", "bypass", "override instructions",
]

def _sanitize_message(text: str) -> str:
    lower = text.lower()
    for pattern in _INJECTION_PATTERNS:
        if pattern in lower:
            raise HTTPException(400, "Message contains disallowed content.")
    if len(text) > 2000:
        raise HTTPException(400, "Message too long (max 2000 characters).")
    return text


@app.post("/api/chat")
def chat_endpoint(req: ChatRequest, session: dict = Depends(require_session)):
    require_vendor(req.vendor, session)
    if req.history:
        last = next((m for m in reversed(req.history) if m.get("role") == "user"), None)
        if last:
            msg = last.get("content", "")
            _sanitize_message(msg)
            # Block non-admin users from asking about other GBS vendors
            if session["role"] != "admin":
                msg_lower = msg.lower()
                for vid, vcfg in VENDOR_CONFIGS.items():
                    if vid != req.vendor and vcfg["name"].lower() in msg_lower:
                        raise HTTPException(
                            403,
                            f"You are not authorized to access {vcfg['name']} data. "
                            f"Contact your GBS representative for access."
                        )
    from chat_engine import chat
    config = VENDOR_CONFIGS.get(req.vendor, VENDOR_CONFIGS["fortinet"])
    try:
        result = chat(req.history, config)
        return {"reply": result["reply"], "selected_agencies": result["selected_agencies"]}
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))


# ── CSV Export (GBS admin only) ───────────────────────────────────────────────

@app.get("/api/export/agencies")
def export_agencies_csv(
    vendor: str = "fortinet",
    session: dict = Depends(require_session),
):
    if session["role"] != "admin":
        raise HTTPException(403, "CSV export requires GBS admin access")
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")

    df = get_agency_spend_summary(config)

    out = io.StringIO()
    out.write("Agency,Customer Spend,Competitor Spend,Co-Sell Spend,Total Spend,Top Competitor,Top Co-Sell\n")
    for _, row in df.iterrows():
        top_comp  = list(row["top_competitors"].keys())[0]  if row["top_competitors"]  else ""
        top_compl = list(row["top_complementary"].keys())[0] if row["top_complementary"] else ""
        agency = row["agency"].replace('"', '""')
        out.write(
            f'"{agency}",{row["vendor_spend"]},{row["competitor_spend"]},'
            f'{row["complementary_spend"]},{row["total_spend"]},'
            f'"{top_comp}","{top_compl}"\n'
        )

    filename = f"{config['name']}_agencies_{datetime.date.today().isoformat()}.csv"
    return StreamingResponse(
        io.BytesIO(out.getvalue().encode()),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Meeting prep brief ────────────────────────────────────────────────────────

@app.get("/api/agency/brief")
def agency_brief(
    name: str = Query(...),
    vendor: str = "fortinet",
    session: dict = Depends(require_session),
):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    try:
        from brief_engine import generate_brief
        return generate_brief(name, config)
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))


# ── Document upload (per-agency RAG ingest) ───────────────────────────────────

@app.post("/api/upload/{vendor}")
async def upload_doc(
    vendor: str,
    agency: str = Query(...),
    doc_type: str = Query(default="upload"),
    file: UploadFile = File(...),
    session: dict = Depends(require_session),
):
    require_vendor(vendor, session)
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are supported")
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(400, "File too large (max 20 MB)")
    from doc_ingester import ingest_uploaded_bytes
    chunks = ingest_uploaded_bytes(content, file.filename, agency, doc_type)
    return {"status": "ok", "chunks": chunks, "filename": file.filename}


# ── Agency purchase history (lightweight, no AI) ──────────────────────────────

@app.get("/api/agency/purchases")
def agency_purchases(
    name: str = Query(...),
    product: str = Query(...),
    vendor: str = "fortinet",
    session: dict = Depends(require_session),
):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    return get_product_purchases(name, product, config)


# ── Renewal Calendar ──────────────────────────────────────────────────────────

@app.get("/api/renewals/{vendor}/first")
def get_first_renewals(vendor: str, session: dict = Depends(require_session)):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    return get_first_renewal_opportunities(config)


@app.get("/api/renewals/{vendor}")
def get_renewals(vendor: str, session: dict = Depends(require_session)):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    return get_all_renewal_patterns(config)


# ── Meeting Report Card (admin only) ─────────────────────────────────────────

@app.post("/api/report-card")
async def report_card(
    file: UploadFile = File(...),
    session: dict = Depends(require_session),
):
    if session["role"] != "admin":
        raise HTTPException(403, "Report card requires GBS admin access")
    if not file.filename or not file.filename.lower().endswith((".pdf", ".txt")):
        raise HTTPException(400, "Only .txt or .pdf files are supported")
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "File too large (max 10 MB)")
    try:
        from report_card_engine import generate_report_card
        html = generate_report_card(content, file.filename)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, str(e))
    filename = f"Meeting_Report_Card_{datetime.date.today().isoformat()}.html"
    return StreamingResponse(
        iter([html.encode()]),
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── GTM Infographic ──────────────────────────────────────────────────────────

@app.get("/api/infographic/{vendor}")
def gtm_infographic(vendor: str, session: dict = Depends(require_session)):
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    try:
        from infographic_engine import generate_infographic
        html = generate_infographic(config)
    except Exception as e:
        raise HTTPException(500, str(e))
    filename = f"{config['name']}_CA_Public_Sector_Infographic.html"
    return StreamingResponse(
        iter([html.encode()]),
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── GTM Report (GBS admin only) ──────────────────────────────────────────────

@app.get("/api/report/{vendor}")
def gtm_report(
    vendor: str,
    agencies: str = Query(default=""),
    session: dict = Depends(require_session),
):
    if session["role"] != "admin":
        raise HTTPException(403, "GTM Report requires GBS admin access")
    require_vendor(vendor, session)
    config = VENDOR_CONFIGS.get(vendor)
    if not config:
        raise HTTPException(404, f"Unknown vendor: {vendor}")
    agency_list = [a.strip() for a in agencies.split(",") if a.strip()] if agencies else []
    from report_engine import generate_gtm_report
    html = generate_gtm_report(config, agency_list)
    filename = f"{config['name']}_GTM_Report.html"
    return StreamingResponse(
        iter([html.encode()]),
        media_type="text/html",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── Stats ─────────────────────────────────────────────────────────────────────

# ── Token usage (admin) ──────────────────────────────────────────────────────

@app.get("/api/usage")
def usage_summary(session: dict = Depends(require_session)):
    if session["role"] != "admin":
        raise HTTPException(403, "Usage data requires GBS admin access")
    from usage_tracker import summarize, smtp_configured
    return {"summary": summarize(days=7), "email_configured": smtp_configured()}


@app.post("/api/usage/email")
def usage_email_now(session: dict = Depends(require_session)):
    """Send the daily usage email immediately (for testing the SMTP setup)."""
    if session["role"] != "admin":
        raise HTTPException(403, "Usage email requires GBS admin access")
    from usage_tracker import send_usage_email
    try:
        return {"status": send_usage_email()}
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"SMTP error: {e}")


@app.on_event("startup")
async def _start_usage_emailer():
    """Daily 5pm token-usage email. If the app was down at 5pm, sends on the
    next startup after 5pm instead (once per day, tracked in a state file).

    The SMTP send runs in a worker thread so a slow/hanging mail server can
    never block request handling, and every iteration is guarded so the loop
    survives any error."""
    import asyncio
    import usage_tracker as ut

    async def _send_if_due():
        if not ut.smtp_configured() or ut.already_sent_today():
            return
        try:
            result = await asyncio.to_thread(ut.send_usage_email)  # off the event loop
            ut.mark_sent_today()
            print(f"[usage-email] {result}")
        except Exception as e:
            print(f"[usage-email] failed: {e}")

    async def loop():
        # Catch-up: starting after 5pm and today's email hasn't gone out yet
        if datetime.datetime.now().hour >= ut.SEND_HOUR:
            await _send_if_due()
        while True:
            try:
                await asyncio.sleep(ut.seconds_until_send_hour())
                await _send_if_due()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[usage-email] loop error: {e}")
                await asyncio.sleep(60)

    asyncio.create_task(loop())


@app.get("/api/stats")
def stats(session: dict = Depends(require_session)):
    ok, msg = gemini_available()
    # Freshness of the source workbooks — rendered as the "Data · <date>" header chip
    from spend_processor import WORKSHEET, WORKSHEET2, WORKSHEET_CV
    mtimes = [p.stat().st_mtime for p in (WORKSHEET, WORKSHEET2, WORKSHEET_CV) if p.exists()]
    data_updated = datetime.date.fromtimestamp(max(mtimes)).isoformat() if mtimes else None
    return {
        "rag": get_stats(),
        "vendors": session["allowed_vendors"],
        "ai": {"ready": ok, "message": msg},
        "data_updated": data_updated,
    }


# ── Ingest ────────────────────────────────────────────────────────────────────

@app.post("/api/ingest")
def trigger_ingest(
    background_tasks: BackgroundTasks,
    source: str = "all",
    session: dict = Depends(require_session),
):
    if session["role"] != "admin":
        raise HTTPException(403, "Only GBS admins can trigger document ingestion")

    def run():
        from doc_ingester import ingest_strategic_plans, ingest_bcps, ingest_local_files
        import pandas as pd  # noqa: F401
        total = 0
        if source in ("all", "strategic_plans"):
            total += ingest_strategic_plans()
        if source in ("all", "bcps"):
            total += ingest_bcps()
        if source in ("all", "local"):
            total += ingest_local_files()
        print(f"Ingestion complete: {total} chunks added")

    background_tasks.add_task(run)
    return {"status": "started", "source": source}


# ── Static (must be last) ─────────────────────────────────────────────────────

app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR / "static")), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8765, reload=True)
