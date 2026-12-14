import csv
import os
import pathlib
from typing import List
from urllib.parse import urlparse

import httpx
import openpyxl
from bs4 import BeautifulSoup
from docx import Document
from pypdf import PdfReader


SUPPORTED_EXTS = {".txt", ".md", ".csv", ".pdf", ".docx", ".xlsx"}


def extract_text_from_file(path: pathlib.Path, max_chars: int = 8000) -> str:
    ext = path.suffix.lower()
    try:
        if ext in {".txt", ".md"}:
            return path.read_text(encoding="utf-8", errors="ignore")[:max_chars]

        if ext == ".csv":
            rows = []
            with path.open("r", encoding="utf-8", errors="ignore") as f:
                reader = csv.reader(f)
                for idx, row in enumerate(reader):
                    if idx > 80:
                        break
                    rows.append(" | ".join(row))
            return "\n".join(rows)[:max_chars]

        if ext == ".pdf":
            reader = PdfReader(str(path))
            chunks = []
            for page in reader.pages[:15]:
                txt = page.extract_text() or ""
                if txt.strip():
                    chunks.append(txt.strip())
                if sum(len(c) for c in chunks) >= max_chars:
                    break
            return "\n".join(chunks)[:max_chars]

        if ext == ".docx":
            doc = Document(str(path))
            parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables[:5]:
                for row in table.rows[:30]:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(parts)[:max_chars]

        if ext == ".xlsx":
            wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
            parts = []
            for name in wb.sheetnames[:3]:
                ws = wb[name]
                parts.append(f"[Varaq: {name}]")
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx > 80:
                        break
                    line = " | ".join(str(v) if v is not None else "" for v in row)
                    if line.strip(" |"):
                        parts.append(line)
            wb.close()
            return "\n".join(parts)[:max_chars]
    except Exception as exc:
        return f"[Fayl o'qishda xatolik ({path.name}): {exc}]"
    return ""


def search_local_directories(dirs_raw: str, query_text: str, max_files: int = 6) -> str:
    if not dirs_raw.strip():
        return ""
    sep = ";" if ";" in dirs_raw else ","
    dirs = [pathlib.Path(d.strip().strip('"')) for d in dirs_raw.split(sep) if d.strip()]
    keywords = [w.lower() for w in query_text.split() if len(w) >= 3][:12]

    scored_files: List[tuple[int, pathlib.Path, str]] = []
    for base_dir in dirs:
        if not base_dir.exists() or not base_dir.is_dir():
            continue
        for root, _, files in os.walk(base_dir):
            for fname in files:
                fpath = pathlib.Path(root) / fname
                if fpath.suffix.lower() not in SUPPORTED_EXTS:
                    continue
                content = extract_text_from_file(fpath, max_chars=6000)
                if not content:
                    continue
                haystack = (fpath.name + "\n" + content).lower()
                score = sum(haystack.count(kw) for kw in keywords) if keywords else 1
                if score > 0 or not keywords:
                    scored_files.append((score, fpath, content[:3500]))

    scored_files.sort(key=lambda x: x[0], reverse=True)
    if not scored_files:
        return ""

    out = []
    for _, fpath, snippet in scored_files[:max_files]:
        out.append(f"=== KOMPYUTER FAYLI: {fpath.name} ===\n{snippet}")
    return "\n\n".join(out)


async def fetch_websites_data(urls_raw: str, max_chars_per_site: int = 5000) -> str:
    if not urls_raw.strip():
        return ""
    urls = [u.strip() for u in urls_raw.split(",") if u.strip()]
    results = []
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        for url in urls:
            parsed = urlparse(url)
            if not parsed.scheme:
                url = "https://" + url
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                text = " ".join(soup.get_text(separator=" ").split())
                results.append(f"=== VEB-SAYT ({url}) ===\n{text[:max_chars_per_site]}")
            except Exception as exc:
                results.append(f"=== VEB-SAYT ({url}) XATOLIK ===\n{exc}")
    return "\n\n".join(results)


async def fetch_supabase_summary(supabase_url: str, supabase_key: str) -> str:
    if not supabase_url.strip() or not supabase_key.strip():
        return ""
    base = supabase_url.rstrip("/")
    headers = {
        "apikey": supabase_key,
        "Authorization": f"Bearer {supabase_key}",
    }
    tables = ["groups", "students", "schedules", "attendance_records"]
    parts = []
    async with httpx.AsyncClient(timeout=15.0) as client:
        for tbl in tables:
            try:
                r = await client.get(f"{base}/rest/v1/{tbl}?select=*&limit=100", headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    parts.append(f"=== SUPABASE JADVAL ({tbl}: {len(data)} ta yozuv) ===\n{str(data)[:2500]}")
            except Exception:
                pass
    return "\n\n".join(parts)
