import requests
import pypdf
import io
import re
import hashlib
import warnings
import sys
import pandas as pd
from pathlib import Path
from typing import Optional, List

warnings.filterwarnings("ignore")
requests.packages.urllib3.disable_warnings()  # type: ignore

from spend_processor import load_agency_list, load_bcps
from vectorstore import add_documents

CHUNK_WORDS = 500
OVERLAP_WORDS = 80
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GoldenBridgeBot/1.0)"}


def _chunk(text: str) -> List[str]:
    words = text.split()
    chunks, start = [], 0
    while start < len(words):
        end = min(start + CHUNK_WORDS, len(words))
        chunk = " ".join(words[start:end])
        if len(chunk.split()) >= 50:
            chunks.append(chunk)
        start += CHUNK_WORDS - OVERLAP_WORDS
    return chunks


def _fetch_pdf(url: str) -> Optional[str]:
    try:
        resp = requests.get(url, timeout=20, verify=False, headers=HEADERS)
        resp.raise_for_status()
        reader = pypdf.PdfReader(io.BytesIO(resp.content))
        text = " ".join(page.extract_text() or "" for page in reader.pages)
        return re.sub(r"\s+", " ", text).strip() or None
    except Exception as e:
        print(f"    [skip] {url[:70]} — {e}")
        return None


def ingest_strategic_plans(max_docs: int = 50, verbose: bool = True) -> int:
    df = load_agency_list().dropna(subset=["strategic_plan_url"])
    added = 0
    for _, row in df.head(max_docs).iterrows():
        agency = str(row["agency_name"])
        url = str(row["strategic_plan_url"])
        if verbose:
            print(f"  Strategic plan: {agency}")
        text = _fetch_pdf(url)
        if not text:
            continue
        docs = [
            {
                "id": hashlib.md5(f"{agency}|sp|{i}".encode()).hexdigest(),
                "text": chunk,
                "metadata": {
                    "agency_name": agency,
                    "doc_type": "strategic_plan",
                    "source_url": url,
                    "chunk_index": i,
                },
            }
            for i, chunk in enumerate(_chunk(text))
        ]
        if docs:
            add_documents(docs)
            added += len(docs)
            if verbose:
                print(f"    ✓ {len(docs)} chunks")
    return added


def ingest_bcps(max_docs: int = 150, verbose: bool = True) -> int:
    df = load_bcps()
    # Prioritize technology-related BCPs
    tech_keywords = r"technology|cyber|network|security|data|digital|IT\b|information|cloud|telecom|software|hardware"
    is_tech = df["bcp_title"].str.contains(tech_keywords, case=False, na=False)
    df = pd.concat([df[is_tech], df[~is_tech]]).reset_index(drop=True)  # type: ignore

    added = 0
    for _, row in df.head(max_docs).iterrows():
        url = row.get("bcp_link")
        if not url or not isinstance(url, str):
            continue
        agency = str(row["agency_name"])
        bcp_id = str(row["bcp_id"])
        year = str(row.get("year", ""))
        title = str(row.get("bcp_title", ""))
        if verbose:
            print(f"  BCP {bcp_id}: {title[:60]}")
        text = _fetch_pdf(url)
        if not text:
            continue
        docs = [
            {
                "id": hashlib.md5(f"{agency}|bcp|{bcp_id}|{i}".encode()).hexdigest(),
                "text": chunk,
                "metadata": {
                    "agency_name": agency,
                    "doc_type": "bcp",
                    "bcp_id": bcp_id,
                    "year": year,
                    "bcp_title": title,
                    "source_url": url,
                    "chunk_index": i,
                },
            }
            for i, chunk in enumerate(_chunk(text))
        ]
        if docs:
            add_documents(docs)
            added += len(docs)
            if verbose:
                print(f"    ✓ {len(docs)} chunks")
    return added


def ingest_local_files(folder=None, verbose: bool = True) -> int:
    if folder is None:
        folder = Path(__file__).parent / "agency_docs"
    added = 0
    for pdf_path in sorted(Path(folder).glob("*.pdf")):
        agency = pdf_path.stem.replace("_", " ").title()
        if verbose:
            print(f"  Local file: {pdf_path.name}")
        try:
            reader = pypdf.PdfReader(str(pdf_path))
            text = " ".join(p.extract_text() or "" for p in reader.pages)
            text = re.sub(r"\s+", " ", text).strip()
        except Exception as e:
            print(f"    [skip] {e}")
            continue
        if len(text) < 200:
            continue
        docs = [
            {
                "id": hashlib.md5(f"{pdf_path.name}|{i}".encode()).hexdigest(),
                "text": chunk,
                "metadata": {
                    "agency_name": agency,
                    "doc_type": "local",
                    "source_file": pdf_path.name,
                    "chunk_index": i,
                },
            }
            for i, chunk in enumerate(_chunk(text))
        ]
        if docs:
            add_documents(docs)
            added += len(docs)
            if verbose:
                print(f"    ✓ {len(docs)} chunks")
    return added


def ingest_uploaded_bytes(content: bytes, filename: str, agency_name: str, doc_type: str = "upload") -> int:
    """Ingest a PDF uploaded in-memory for a specific agency into the RAG."""
    try:
        if filename.lower().endswith(".pdf"):
            reader = pypdf.PdfReader(io.BytesIO(content))
            text = " ".join(p.extract_text() or "" for p in reader.pages)
        else:
            return 0
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 100:
            return 0
    except Exception as e:
        print(f"[upload] parse error: {e}")
        return 0

    docs = [
        {
            "id": hashlib.md5(f"{agency_name}|upload|{filename}|{i}".encode()).hexdigest(),
            "text": chunk,
            "metadata": {
                "agency_name": agency_name,
                "doc_type": doc_type,
                "source_file": filename,
                "chunk_index": i,
            },
        }
        for i, chunk in enumerate(_chunk(text))
    ]
    if docs:
        add_documents(docs)
    return len(docs)


# Allow running as a script: python doc_ingester.py [strategic_plans|bcps|local|all]
if __name__ == "__main__":
    source = sys.argv[1] if len(sys.argv) > 1 else "all"
    total = 0
    if source in ("all", "strategic_plans"):
        print("\n=== Strategic Plans ===")
        total += ingest_strategic_plans()
    if source in ("all", "bcps"):
        print("\n=== BCPs ===")
        total += ingest_bcps()
    if source in ("all", "local"):
        print("\n=== Local Files ===")
        total += ingest_local_files()
    print(f"\nDone — {total} chunks indexed.")
