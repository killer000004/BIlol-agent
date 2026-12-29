import re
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
                    if idx > 500:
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
                    if idx > 500:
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


async def fetch_websites_data(urls_raw: str, max_chars_per_site: int = 6000) -> str:
    if not urls_raw.strip():
        return ""
    urls = [u.strip() for u in urls_raw.split(",") if u.strip()]
    results = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    }
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
        for url in urls:
            parsed = urlparse(url)
            if not parsed.scheme:
                url = "https://" + url
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                soup = BeautifulSoup(resp.text, "html.parser")
                script_srcs = [s.get("src") for s in soup.find_all("script") if s.get("src")]
                inline_scripts = " ".join((s.string or "") for s in soup.find_all("script") if s.string)
                for tag in soup(["script", "style", "noscript"]):
                    tag.decompose()
                text = " ".join(soup.get_text(separator=" ").split())
                extra = []
                # Fetch same-origin JS/JSON data files if HTML text is minimal (SPA / GitHub Pages)
                base_url = url.rstrip("/") + "/"
                for src in script_srcs[:4]:
                    if src.startswith("http") and urlparse(src).netloc != urlparse(url).netloc:
                        continue
                    full_js = src if src.startswith("http") else base_url + src.lstrip("./")
                    try:
                        jr = await client.get(full_js)
                        if jr.status_code == 200:
                            extra.append(f"[JS:{src}] {jr.text[:2500]}")
                    except Exception:
                        pass
                if inline_scripts.strip() and len(text) < 1200:
                    extra.append(f"[INLINE_JS] {inline_scripts[:2500]}")
                all_js = "\n".join(extra)
                # Agar sayt JS ichida Supabase URL/kalit va jadvallar bo'lsa, avtomatik o'qish
                sb_urls = re.findall(r"https://[a-z0-9-]+\.supabase\.co", all_js)
                sb_keys = re.findall(r"eyJhbGciOi[A-Za-z0-9_.-]+", all_js)
                sb_tables = list(dict.fromkeys(re.findall(r"\.from\(['\"]([a-zA-Z0-9_]+)['\"]\)", all_js)))
                sb_extra = []
                if sb_urls and sb_keys and sb_tables:
                    sb_u, sb_k = sb_urls[0], sb_keys[0]
                    sb_h = {"apikey": sb_k, "Authorization": f"Bearer {sb_k}", "Prefer": "count=exact"}
                    for tbl in sb_tables[:8]:
                        try:
                            sr = await client.get(f"{sb_u}/rest/v1/{tbl}?select=*&limit=200", headers=sb_h)
                            if sr.status_code in (200, 206):
                                cr = sr.headers.get("content-range", "")
                                total = cr.split("/")[-1] if "/" in cr else str(len(sr.json()))
                                sb_extra.append(f"[SAYT_BAZA:{tbl} | JAMI_SONI={total}] {sr.text[:2500]}")
                        except Exception:
                            pass
                combined = text[:max_chars_per_site]
                if all_js:
                    combined += "\n" + all_js[:6000]
                if sb_extra:
                    combined += "\n" + "\n".join(sb_extra)[:8000]
                results.append(f"=== VEB-SAYT ({url}) ===\n{combined}")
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
        "Prefer": "count=exact",
    }
    tables = ["groups", "students", "schedules", "attendance_records"]
    parts = []
    async with httpx.AsyncClient(timeout=15.0) as client:
        for tbl in tables:
            try:
                r = await client.get(f"{base}/rest/v1/{tbl}?select=*&limit=200", headers=headers)
                if r.status_code in (200, 206):
                    data = r.json()
                    cr = r.headers.get("content-range", "")
                    total = cr.split("/")[-1] if "/" in cr else str(len(data))
                    parts.append(f"=== SUPABASE JADVAL ({tbl} | JAMI: {total} ta yozuv) ===\n{str(data)[:2500]}")
            except Exception:
                pass
    return "\n\n".join(parts)


# ===== TAF-TYUTOR-IQTISODIYOT LIVE GOOGLE SHEET INTEGRATSIYASI =====
import json
import time
from collections import Counter

TAF_SHEET_ID = os.getenv("TAF_SHEET_ID", "1zSsaOgZ1_hwO9CVJR-1B00AUCDgxJ0rQkHnPjBmFwNk").strip()
TAF_CACHE_TTL = 60  # soniya
_taf_cache = {"ts": 0.0, "students": [], "headers": [], "groups": [], "group_headers": []}


def _parse_gviz_json(raw_text: str):
    m = re.search(r"google\.visualization\.Query\.setResponse\((.*)\);?\s*$", raw_text, re.S)
    if not m:
        return [], []
    data = json.loads(m.group(1))
    table = data.get("table", {})
    cols = [(c.get("label") or c.get("id") or "").strip() for c in table.get("cols", [])]
    rows = []
    for r in table.get("rows", []):
        cells = r.get("c") or []
        vals = []
        for idx in range(len(cols)):
            cell = cells[idx] if idx < len(cells) else None
            if not cell:
                vals.append("")
            else:
                v = cell.get("f") if cell.get("f") is not None else cell.get("v")
                vals.append("" if v is None else str(v).strip())
        if any(vals):
            rows.append(vals)
    return cols, rows


async def _load_taf_sheets_live(force: bool = False):
    now = time.time()
    if not force and _taf_cache["students"] and (now - _taf_cache["ts"] < TAF_CACHE_TTL):
        return _taf_cache
    if not TAF_SHEET_ID:
        return _taf_cache
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        for sheet_name, h_key, r_key in [
            ("Students", "headers", "students"),
            ("Groups", "group_headers", "groups"),
        ]:
            url = (
                f"https://docs.google.com/spreadsheets/d/{TAF_SHEET_ID}/gviz/tq"
                f"?tqx=out:json&headers=1&sheet={sheet_name}&_={int(now)}"
            )
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    cols, rows = _parse_gviz_json(resp.text)
                    if cols and rows:
                        _taf_cache[h_key] = cols
                        _taf_cache[r_key] = rows
            except Exception as exc:
                print(f"TAF Sheet ({sheet_name}) o'qishda xato: {exc}")
    _taf_cache["ts"] = now
    return _taf_cache


_CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h",
}

def _norm_tok(text: str) -> str:
    s = (text or "").lower()
    s = "".join(_CYR_TO_LAT.get(ch, ch) for ch in s)
    return (
        s.replace("o'", "o")
        .replace("o‘", "o")
        .replace("g'", "g")
        .replace("g‘", "g")
        .replace("'", "")
        .replace("’", "")
        .replace("`", "")
    )

def _stem_uz(tok: str) -> str:
    for suf in ("ning", "dagi", "lari", "lar", "dan", "ga", "ni", "da"):
        if len(tok) > len(suf) + 2 and tok.endswith(suf):
            return tok[: -len(suf)]
    return tok


async def fetch_taf_students_context(query: str = "", max_chars: int = 14000) -> str:
    """TAF-TYUTOR-IQTISODIYOT (Google Sheets) bazasidan jonli talabalar va guruhlar ma'lumotini oladi."""
    cache = await _load_taf_sheets_live()
    headers = cache.get("headers") or []
    rows = cache.get("students") or []
    groups = cache.get("groups") or []
    if not rows:
        return ""

    # Keraksiz/rasm ustunlarni qisqartirish
    keep_idx = []
    for i, h in enumerate(headers):
        hl = h.lower()
        if hl.startswith("столбец") or not h:
            continue
        keep_idx.append(i)

    def row_to_dict(r):
        return {headers[i]: (r[i] if i < len(r) else "") for i in keep_idx if (r[i] if i < len(r) else "").strip()}

    def row_line(r):
        parts = []
        for i in keep_idx:
            val = r[i] if i < len(r) else ""
            if val:
                parts.append(f"{headers[i]}: {val}")
        return " | ".join(parts)

    # Aniq statistikalar
    grp_col = next((i for i, h in enumerate(headers) if "guruh" in h.lower() or "yo'nalish" in h.lower()), None)
    gender_col = next((i for i, h in enumerate(headers) if "jinsi" in h.lower()), None)
    housing_col = next((i for i, h in enumerate(headers) if "uy-joy" in h.lower() or "turar" in h.lower()), None)
    social_col = next((i for i, h in enumerate(headers) if "ijtimoiy" in h.lower()), None)
    orphan_col = next((i for i, h in enumerate(headers) if "yetim" in h.lower()), None)
    family_col = next((i for i, h in enumerate(headers) if "oilaviy" in h.lower()), None)

    summary_lines = [
        "=== TAF-TYUTOR-IQTISODIYOT JONLI BAZA (https://killer000004.github.io/TAF-TYUTOR-IQTISODIYOT/) ===",
        f"JAMI TALABALAR SONI: {len(rows)} nafar",
        f"JAMI GURUHLAR SONI: {len(groups)} ta",
    ]
    if grp_col is not None:
        gc = Counter(r[grp_col] for r in rows if grp_col < len(r) and r[grp_col])
        summary_lines.append("Guruhlar kesimida: " + ", ".join(f"{k}: {v}" for k, v in gc.most_common(40)))
    if gender_col is not None:
        c = Counter(r[gender_col] for r in rows if gender_col < len(r) and r[gender_col])
        summary_lines.append("Jinsi bo'yicha: " + ", ".join(f"{k}: {v}" for k, v in c.most_common(10)))
    if housing_col is not None:
        c = Counter(r[housing_col] for r in rows if housing_col < len(r) and r[housing_col])
        summary_lines.append("Uy-joy bo'yicha: " + ", ".join(f"{k}: {v}" for k, v in c.most_common(15)))
    if social_col is not None:
        c = Counter(r[social_col] for r in rows if social_col < len(r) and r[social_col])
        summary_lines.append("Ijtimoiy toifa: " + ", ".join(f"{k}: {v}" for k, v in c.most_common(15)))
    if orphan_col is not None:
        c = Counter(r[orphan_col] for r in rows if orphan_col < len(r) and r[orphan_col])
        summary_lines.append("Yetimlik toifasi: " + ", ".join(f"{k}: {v}" for k, v in c.most_common(10)))
    if family_col is not None:
        c = Counter(r[family_col] for r in rows if family_col < len(r) and r[family_col])
        summary_lines.append("Oilaviy holati: " + ", ".join(f"{k}: {v}" for k, v in c.most_common(10)))

    # So'rov bo'yicha aqlli qidiruv / filtrlash
    stop_words = {
        "va", "yoki", "bilan", "uchun", "ham", "ber", "bering", "kerak", "menga",
        "talaba", "talabalar", "royxat", "royxati", "royxatini", "haqida", "malumot",
        "nechta", "qancha", "kim", "qaysi", "chiqar", "chiqarib", "tayyorla", "tayyorlab",
        "yubor", "yuboring", "qilib", "qil", "sayt", "saytdan", "bazadan", "baza",
        "jadval", "jadvali", "excel", "word", "pdf", "fayl", "rahbar", "rahbarga",
        "kurs", "bolgan", "bor", "soni", "hamma", "barcha", "umumiy", "ta",
    }
    q_norm = _norm_tok(query or "")
    raw_tokens = [t for t in re.split(r"[^a-z0-9-]+", q_norm) if len(t) >= 2]
    keywords = [t for t in raw_tokens if t not in stop_words]

    def _is_filled(val: str) -> bool:
        v = (val or "").strip().lower()
        return v not in {"", "-", "—", "yo'q", "yoq", "null", "none", "0", "yo‘q"}

    matched = []
    filter_note = ""
    if ("yetim" in q_norm or "boquvchi" in q_norm) and orphan_col is not None:
        matched = [(idx, r) for idx, r in enumerate(rows, 1) if orphan_col < len(r) and _is_filled(r[orphan_col])]
        filter_note = "Yetimlik toifasi mavjud talabalar"
    elif "ijtimoiy" in q_norm and social_col is not None:
        matched = [(idx, r) for idx, r in enumerate(rows, 1) if social_col < len(r) and _is_filled(r[social_col])]
        filter_note = "Ijtimoiy toifa mavjud talabalar"
    elif ("ttj" in q_norm or "yotoqxona" in q_norm) and housing_col is not None:
        matched = [(idx, r) for idx, r in enumerate(rows, 1) if housing_col < len(r) and ("ttj" in _norm_tok(r[housing_col]) or "yotoqxona" in _norm_tok(r[housing_col]))]
        filter_note = "Yotoqxona / TTJ talabalari"
    elif "ijara" in q_norm and housing_col is not None:
        matched = [(idx, r) for idx, r in enumerate(rows, 1) if housing_col < len(r) and "ijara" in _norm_tok(r[housing_col])]
        filter_note = "Ijarada turuvchi talabalar"
    elif any(w in q_norm for w in ["ayol", "qiz", "qizlar"]) and gender_col is not None:
        matched = [(idx, r) for idx, r in enumerate(rows, 1) if gender_col < len(r) and "ayol" in _norm_tok(r[gender_col])]
        filter_note = "Ayol / qiz talabalar"
    elif keywords:
        scored = []
        for idx, r in enumerate(rows, 1):
            hay = _norm_tok(" ".join(r[i] if i < len(r) else "" for i in keep_idx))
            score = sum(1 for kw in keywords if kw in hay)
            if score > 0:
                scored.append((score, idx, r))
        scored.sort(key=lambda x: (-x[0], x[1]))
        matched = [(idx, r) for _, idx, r in scored]
    else:
        matched = [(idx, r) for idx, r in enumerate(rows, 1)]

    if filter_note:
        summary_lines.append(f"Filtr ({filter_note}) bo'yicha mos kelganlar: {len(matched)} nafar")
    elif keywords:
        summary_lines.append(f"Qidiruv so'zlari ({', '.join(keywords)}) bo'yicha mos kelganlar: {len(matched)} nafar")
    else:
        summary_lines.append("Umumiy ro'yxatdan namuna qatorlar:")

    out = ["\n".join(summary_lines)]
    used_len = len(out[0])
    limit = 150 if keywords else 40
    added = 0
    for idx, r in matched[:limit]:
        line = f"{idx}. {row_line(r)}"
        if used_len + len(line) + 2 > max_chars:
            out.append(f"... (yana {len(matched) - added} ta mos yozuv bor — torroq filtr yoki guruh nomi bilan so'rashingiz mumkin)")
            break
        out.append(line)
        used_len += len(line) + 1
        added += 1

    return "\n".join(out)


def _normalize_photo_url(src: str) -> str:
    s = (src or "").strip()
    if not s:
        return ""
    if s.startswith("http") and "lh3.googleusercontent.com" in s:
        return s
    m = re.search(r"drive\.google\.com/.*[?&]id=([\w-]+)", s) or re.search(r"drive\.google\.com/file/d/([\w-]+)", s)
    if m:
        return f"https://lh3.googleusercontent.com/d/{m.group(1)}=w800"
    return s if s.startswith("http") else ""


async def find_taf_student_photos(query: str, max_results: int = 5):
    """So'rov bo'yicha TAF-TYUTOR bazasidan ANIQ mos talaba(lar)ning (ism, guruh, rasm_url) ro'yxatini qaytaradi.
    F.I.SH yozilganda tasodifiy/qisman variantlarni emas, faqat aniq mos talabani qaytaradi."""
    cache = await _load_taf_sheets_live()
    headers = cache.get("headers") or []
    rows = cache.get("students") or []
    if not rows:
        return []
    rasm_col = next((i for i, h in enumerate(headers) if "rasm" in h.lower() or "photo" in h.lower()), None)
    name_col = next((i for i, h in enumerate(headers) if "ism" in h.lower() or "familiya" in h.lower()), 1)
    grp_col = next((i for i, h in enumerate(headers) if "guruh" in h.lower() or "yo'nalish" in h.lower()), None)
    pin_col = next((i for i, h in enumerate(headers) if "jshsh" in h.lower() or "pinfl" in h.lower()), 2)
    if rasm_col is None:
        return []

    stop_words = {
        "rasm", "rasmi", "rasmini", "rasmni", "rasmlar", "rasmlari", "rasmlarini",
        "rasim", "rasimi", "rasimini", "rasimni", "rasimlar", "rasimlari", "rasimlarini",
        "foto", "fotosi", "fotoni", "fotosurat", "surat", "surati", "suratini", "suratni",
        "3x4", "obyektivka", "menga", "manga", "men", "man", "bizga", "ber", "bering", "bergin",
        "yubor", "yuboring", "yuborib", "jonat", "jonating", "jonatib",
        "tashla", "tashlang", "tashlab", "tasha", "tashab", "tashaber", "tashabber", "tashavor",
        "talaba", "talabaning", "talabalar", "talabani", "oquvchi", "o'quvchi",
        "top", "topib", "kerak", "kor", "ko'rsat", "korsat", "chiqar", "chiqarib", "korsatib",
        "guruh", "guruhi", "guruhidagi", "kurs", "yonalish", "yo'nalish",
        "ism", "ismi", "ismini", "ismli", "familiya", "familya", "familiyasi", "familyasi",
        "degan", "odam", "bola", "bolani", "qiz", "qizni", "shu", "shuni", "bu", "buni", "uni",
        "ning", "va", "bilan", "uchun", "ham", "qaysi", "bormi", "iltimos", "tez", "hozir",
        "qilib", "qayta", "faqat", "ozi", "ozini", "o'zi", "o'zini", "aniq", "konkret", "konkretni",
    }
    raw_q = query or ""
    q_norm = _norm_tok(raw_q)

    # 1) Agar 14 xonali JSHSHR berilgan bo'lsa -> to'g'ridan-to'g'ri aniq moslik
    m_pin = re.search(r"\b(\d{14})\b", raw_q)
    if m_pin:
        target_pin = m_pin.group(1)
        for r in rows:
            pin_val = re.sub(r"\D", "", r[pin_col] if pin_col < len(r) else "")
            if pin_val == target_pin:
                purl = _normalize_photo_url(r[rasm_col] if rasm_col < len(r) else "")
                if purl:
                    return [(r[name_col] if name_col < len(r) else "Talaba", r[grp_col] if grp_col is not None and grp_col < len(r) else "", purl)]
        return []

    raw_tokens = [t for t in re.split(r"[^a-z0-9-]+", q_norm) if len(t) >= 2 and t not in stop_words]
    # Guruh kodini alohida ajratib olamiz (masalan: eco23-01, iqt-22)
    group_tokens = [t for t in raw_tokens if re.search(r"[a-z]", t) and re.search(r"\d", t)]
    name_kw_pairs = []
    for t in raw_tokens:
        if t in group_tokens:
            continue
        st = _stem_uz(t)
        if len(st) >= 2 and st not in stop_words:
            name_kw_pairs.append((t, st))

    # Guruh bo'yicha ro'yxat so'ralganda (ism yozilmasdan)
    if group_tokens and not name_kw_pairs:
        grp_matches = []
        for r in rows:
            purl = _normalize_photo_url(r[rasm_col] if rasm_col < len(r) else "")
            if not purl:
                continue
            grp_norm = _norm_tok(r[grp_col] if grp_col is not None and grp_col < len(r) else "")
            if all(gt in grp_norm for gt in group_tokens):
                grp_matches.append((r[name_col] if name_col < len(r) else "Talaba", r[grp_col] if grp_col is not None and grp_col < len(r) else "", purl))
        return grp_matches[:max_results]

    if not name_kw_pairs:
        return []

    # 2) Faqat ISM/FAMILIYA ustuni bo'yicha qat'iy baholash (so'zma-so'z / so'z boshi bo'yicha)
    scored = []
    for r in rows:
        raw_photo = r[rasm_col] if rasm_col < len(r) else ""
        purl = _normalize_photo_url(raw_photo)
        if not purl:
            continue
        name_raw = r[name_col] if name_col < len(r) else "Talaba"
        grp_raw = r[grp_col] if grp_col is not None and grp_col < len(r) else ""
        name_norm = _norm_tok(name_raw)
        name_tokens = [tok for tok in re.split(r"[^a-z0-9]+", name_norm) if tok]
        name_stems = [_stem_uz(tok) for tok in name_tokens]
        grp_norm = _norm_tok(grp_raw)

        # Agar guruh kodi ham yozilgan bo'lsa, uni majburiy tekshiramiz
        if group_tokens and not all(gt in grp_norm for gt in group_tokens):
            continue

        matched_kw = 0
        exact_hits = 0
        prefix_hits = 0
        used_idx = set()

        for orig_t, stem_t in name_kw_pairs:
            best_kind = 0  # 3=exact token, 2=exact stem, 1=prefix
            best_j = -1
            for j, (nt, ns) in enumerate(zip(name_tokens, name_stems)):
                if j in used_idx:
                    continue
                if nt == orig_t:
                    best_kind, best_j = 3, j
                    break
                if (ns == stem_t and len(stem_t) >= 3) or nt == stem_t:
                    if best_kind < 2:
                        best_kind, best_j = 2, j
                elif len(stem_t) >= 3 and (nt.startswith(stem_t) or nt.startswith(orig_t)):
                    if best_kind < 1:
                        best_kind, best_j = 1, j
            if best_kind > 0:
                matched_kw += 1
                used_idx.add(best_j)
                if best_kind >= 2:
                    exact_hits += 1
                else:
                    prefix_hits += 1

        if matched_kw > 0:
            # Ustuvorlik: nechta so'z mos -> nechta aniq so'z -> prefix -> to'liq moslik -> qisqaroq nom (aniqroq)
            all_matched = 1 if matched_kw == len(name_kw_pairs) else 0
            # (all_matched, matched_kw, exact_hits, prefix_hits, -len(name_tokens), name, grp, url)
            scored.append((all_matched, matched_kw, exact_hits, prefix_hits, -len(name_tokens), name_raw, grp_raw, purl))

    if not scored:
        return []

    scored.sort(key=lambda x: (-x[0], -x[1], -x[2], -x[3], -x[4], x[5]))

    # 3) Aniq g'olib bo'lsa, faqat bitta (o'sha aniq talabani) qaytaramiz!
    top = scored[0]
    top_tier = top[:3]  # (all_matched, matched_kw, exact_hits)
    # Agar barcha yozilgan ism/familiya so'zlari mos tushgan bo'lsa -> faqat eng yuqori darajadagi talaba(lar)
    if top[0] == 1:
        exact_ties = [item for item in scored if item[:3] == top_tier]
        if len(exact_ties) == 1:
            return [(exact_ties[0][5], exact_ties[0][6], exact_ties[0][7])]
        # Agar bir nechta bir xil ism-familiyali talaba bo'lsa, faqat o'shalar (max_results gacha)
        return [(it[5], it[6], it[7]) for it in exact_ties[:max_results]]

    # Agar 2+ so'z yozilgan bo'lsa, eng ko'p so'z mos tushgan qatlamni olib qolamiz (tasodifiy 1 so'zli variantlarni chiqarmaymiz)
    best_cnt = top[1]
    tier_matches = [item for item in scored if item[1] == best_cnt and item[2] == top[2]]
    if len(tier_matches) == 1:
        return [(tier_matches[0][5], tier_matches[0][6], tier_matches[0][7])]
    return [(it[5], it[6], it[7]) for it in tier_matches[:max_results]]

# ===== UTAS ADMIN SHARTNOMA (2026-2027) INTEGRATSIYASI =====
UTAS_API_BASE = os.getenv("UTAS_API_BASE", "https://api.admin.utas.uz/admin").rstrip("/")
UTAS_LOGIN = os.getenv("UTAS_LOGIN", "").strip()
UTAS_PASSWORD = os.getenv("UTAS_PASSWORD", "").strip()
_utas_token_cache = {"token": "", "ts": 0.0}


async def find_taf_pinfl_by_query(query: str):
    """TAF-TYUTOR Google Sheet bazasidan F.I.SH yoki JSHSHR bo'yicha (pinfl, full_name, group) topadi."""
    q = (query or "").strip()
    m_pin = re.search(r"\b(\d{14})\b", q)
    if m_pin:
        return [(m_pin.group(1), "", "")]
    cache = await _load_taf_sheets_live()
    headers = cache.get("headers") or []
    rows = cache.get("students") or []
    if not rows:
        return []
    name_col = next((i for i, h in enumerate(headers) if "ism" in h.lower() or "familiya" in h.lower()), 1)
    pin_col = next((i for i, h in enumerate(headers) if "jshsh" in h.lower() or "pinfl" in h.lower()), 2)
    grp_col = next((i for i, h in enumerate(headers) if "guruh" in h.lower() or "yo'nalish" in h.lower()), None)
    stop_words = {
        "shartnoma", "shartnomasi", "shartnomasini", "kontrakt", "kontrakti", "kontraktini",
        "jshshr", "jshr", "pinfl", "oquv", "yili", "yil", "uchun", "oxirgi", "yangi",
        "2026", "2027", "2026-2027", "2025", "2025-2026", "pdf", "menga", "ber", "bering",
        "yubor", "yuboring", "tashla", "tashlang", "olib", "olish", "ol", "top", "topib",
        "talaba", "talabaning", "talabalar", "fish", "f.i.sh", "ismi", "familiya", "bolim",
        "bulim", "bolimidan", "bulimidan", "kerak", "va", "ham", "shu", "bu", "boyicha",
    }
    q_norm = _norm_tok(q)
    keywords = [_stem_uz(t) for t in re.split(r"[^a-z0-9-]+", q_norm) if len(t) >= 2 and t not in stop_words]
    if not keywords:
        return []
    scored = []
    for r in rows:
        name = r[name_col] if name_col < len(r) else ""
        pin = re.sub(r"\D", "", r[pin_col] if pin_col < len(r) else "")
        grp = r[grp_col] if grp_col is not None and grp_col < len(r) else ""
        hay = _norm_tok(name + " " + grp)
        score = sum(1 for kw in keywords if kw in hay)
        if score > 0 and len(pin) == 14:
            scored.append((score, pin, name, grp))
    scored.sort(key=lambda x: (-x[0], x[2]))
    return [(p, n, g) for _, p, n, g in scored[:5]]


async def _utas_get_token(client: httpx.AsyncClient, force: bool = False) -> str:
    now = time.time()
    if not force and _utas_token_cache["token"] and (now - _utas_token_cache["ts"] < 900):
        return _utas_token_cache["token"]
    if not UTAS_LOGIN or not UTAS_PASSWORD:
        raise RuntimeError("Render Environment bo'limida UTAS_LOGIN va UTAS_PASSWORD sozlanmagan.")
    r = await client.post(
        f"{UTAS_API_BASE}/auth/login",
        json={"login": UTAS_LOGIN, "password": UTAS_PASSWORD},
        headers={"Content-Type": "application/json"},
    )
    if r.status_code != 200:
        raise RuntimeError(f"UTAS login xato (HTTP {r.status_code}).")
    data = r.json()
    tok = data.get("access_token") or (data.get("data") or {}).get("access_token") or ""
    if not tok:
        raise RuntimeError("UTAS javobida access_token topilmadi.")
    _utas_token_cache["token"] = tok
    _utas_token_cache["ts"] = now
    return tok


def _contract_sort_key(item: dict):
    cy = str(item.get("contract_year") or "").strip()
    cd = str(item.get("contract_date") or "").strip()
    cr = str(item.get("created_at") or "").strip()
    up = str(item.get("updated_at") or "").strip()
    has_pdf = 1 if str(item.get("contract_url") or "").strip() else 0
    is_2026 = 1 if ("2026" in cy or "2026" in cd or "2027" in cy or "2026-2027" in cy) else 0
    yr_num = int(cy[:4]) if cy[:4].isdigit() else (int(cr[:4]) if cr[:4].isdigit() else 0)
    return (has_pdf, is_2026, yr_num, cr, up)


async def fetch_utas_latest_contract(query: str, prefer_year: str = "2026"):
    """JSHSHR yoki F.I.SH bo'yicha UTAS admin tizimidan eng oxirgi (2026-2027) shartnoma ma'lumotini qaytaradi.
    Returns dict: {"item": ..., "pdf_url": ..., "pdf_bytes": ..., "error": ...}
    """
    candidates = []
    # 1) Agar matnda 14 xonali JSHSHR bo'lsa to'g'ridan-to'g'ri, aks holda TAF-TYUTOR bazasidan JSHSHR topamiz
    taf_hits = await find_taf_pinfl_by_query(query)
    for pin, _, _ in taf_hits:
        if pin and pin not in candidates:
            candidates.append(pin)

    # 2) Agar F.I.SH TAF bazadan topilmasa, to'g'ridan-to'g'ri UTAS search bilan qidiramiz
    if not candidates:
        stop_words = {
            "shartnoma", "shartnomasi", "shartnomasini", "kontrakt", "kontrakti", "kontraktini",
            "jshshr", "jshr", "pinfl", "oquv", "yili", "yil", "uchun", "oxirgi", "yangi",
            "2026", "2027", "2026-2027", "2025", "2025-2026", "pdf", "menga", "ber", "bering",
            "yubor", "yuboring", "tashla", "tashlang", "olib", "olish", "ol", "top", "topib",
            "talaba", "talabaning", "talabalar", "fish", "f.i.sh", "ismi", "familiya", "bolim",
            "bulim", "bolimidan", "bulimidan", "kerak", "va", "ham", "shu", "bu", "boyicha",
        }
        q_clean = " ".join(
            t for t in re.split(r"[^\w-]+", (query or "").strip())
            if len(t) >= 2 and _norm_tok(t) not in stop_words
        )
        if q_clean:
            candidates.append(q_clean)

    if not candidates:
        return {"error": "Iltimos, talabaning 14 xonali JSHSHR raqami yoki F.I.SH sini aniq yozing."}

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        tok = await _utas_get_token(client)
        all_items = []
        for term in candidates[:3]:
            for attempt in range(2):
                r = await client.get(
                    f"{UTAS_API_BASE}/enrolled-students",
                    params={"page": 1, "limit": 25, "search": term},
                    headers={"Authorization": tok},
                )
                if r.status_code == 401 and attempt == 0:
                    tok = await _utas_get_token(client, force=True)
                    continue
                if r.status_code == 200:
                    arr = (r.json() or {}).get("enrolled_students") or []
                    all_items.extend(arr)
                break
            if all_items:
                break

        if not all_items:
            return {"error": f"Shartnoma topilmadi (qidiruv: {', '.join(candidates[:2])})."}

        # Eng oxirgi (2026-2027) va PDF bor yozuvni tanlaymiz
        all_items.sort(key=_contract_sort_key, reverse=True)
        best = all_items[0]
        raw_url = str(best.get("contract_url") or "").strip()
        pdf_url = raw_url if raw_url.startswith("http") else (f"https://{raw_url}" if raw_url else "")
        pdf_bytes = b""
        if pdf_url:
            try:
                pr = await client.get(pdf_url)
                if pr.status_code == 200 and pr.content[:4] == b"%PDF":
                    pdf_bytes = pr.content
            except Exception as exc:
                print(f"Shartnoma PDF yuklashda xato: {exc}")

        return {"item": best, "pdf_url": pdf_url, "pdf_bytes": pdf_bytes, "total_found": len(all_items)}
