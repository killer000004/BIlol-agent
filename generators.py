import os
import pathlib
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Pt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _register_unicode_font() -> str:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                pdfmetrics.registerFont(TTFont("UniFont", path))
                return "UniFont"
            except Exception:
                pass
    return "Helvetica"


def generate_pdf(data: Dict[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    font_name = _register_unicode_font()
    doc = SimpleDocTemplate(str(out_path), pagesize=A4, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("UTitle", parent=styles["Heading1"], fontName=font_name, fontSize=16, spaceAfter=12)
    h2_style = ParagraphStyle("UH2", parent=styles["Heading2"], fontName=font_name, fontSize=12, spaceBefore=10, spaceAfter=6)
    body_style = ParagraphStyle("UBody", parent=styles["Normal"], fontName=font_name, fontSize=10, leading=14, spaceAfter=6)

    story = [Paragraph(str(data.get("title", "Tayyorlangan ma'lumot")), title_style)]
    if data.get("summary"):
        story.append(Paragraph(str(data["summary"]), body_style))
        story.append(Spacer(1, 8))

    for sec in data.get("sections", []):
        if sec.get("heading"):
            story.append(Paragraph(str(sec["heading"]), h2_style))
        if sec.get("content"):
            story.append(Paragraph(str(sec["content"]).replace("\n", "<br/>"), body_style))

    table_rows: List[List[Any]] = data.get("table", [])
    if table_rows and len(table_rows) >= 1:
        story.append(Spacer(1, 10))
        tbl = Table([[str(c) for c in row] for row in table_rows], repeatRows=1)
        tbl.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, -1), font_name),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("PADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(tbl)

    doc.build(story)
    return out_path


def generate_docx(data: Dict[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading(str(data.get("title", "Tayyorlangan hujjat")), level=1)
    if data.get("summary"):
        doc.add_paragraph(str(data["summary"]))

    for sec in data.get("sections", []):
        if sec.get("heading"):
            doc.add_heading(str(sec["heading"]), level=2)
        if sec.get("content"):
            doc.add_paragraph(str(sec["content"]))

    table_rows: List[List[Any]] = data.get("table", [])
    if table_rows and len(table_rows) >= 1:
        cols = len(table_rows[0])
        tbl = doc.add_table(rows=len(table_rows), cols=cols)
        tbl.style = "Table Grid"
        for r_i, row in enumerate(table_rows):
            for c_i, val in enumerate(row):
                tbl.cell(r_i, c_i).text = str(val)

    doc.save(str(out_path))
    return out_path


def generate_xlsx(data: Dict[str, Any], out_path: pathlib.Path) -> pathlib.Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ma'lumotlar"

    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    thin = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    table_rows: List[List[Any]] = data.get("table", [])
    if not table_rows:
        table_rows = [["Bo'lim", "Ma'lumot"]]
        for sec in data.get("sections", []):
            table_rows.append([sec.get("heading", ""), sec.get("content", "")])
        if len(table_rows) == 1:
            table_rows.append(["Xulosa", data.get("summary", "")])

    for r_i, row in enumerate(table_rows, start=1):
        ws.append([str(v) if not isinstance(v, (int, float)) else v for v in row])
        for c_i in range(1, len(row) + 1):
            cell = ws.cell(row=r_i, column=c_i)
            cell.border = thin
            if r_i == 1:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="left", vertical="center")
            else:
                cell.font = Font(name="Calibri", size=11)
                cell.alignment = Alignment(horizontal="left", vertical="center")

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(max_len + 4, 14), 45)

    ws.freeze_panes = "A2"
    wb.save(str(out_path))
    return out_path


# ===== SHARTNOMA TO'LOVI (<=40% VA QARZDORLAR) BAZA BILAN TO'LIQ SOLISHTIRISH + RASM =====
import asyncio
import io
import re
from collections import Counter

import httpx
from docx.shared import Inches
from openpyxl.drawing.image import Image as XLImage

try:
    from PIL import Image as PILImage
except Exception:
    PILImage = None


def _parse_num(val) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s in {"-", "—", "None", "null"}:
        return None
    s = s.replace("\u00a0", "").replace(" ", "").replace("so'm", "").replace("сум", "")
    is_pct = "%" in s
    s = s.replace("%", "")
    # Handle European decimal comma vs thousands comma
    if s.count(",") == 1 and s.count(".") == 0:
        s = s.replace(",", ".")
    elif s.count(",") >= 1 and s.count(".") >= 1:
        s = s.replace(",", "")
    elif s.count(",") > 1:
        s = s.replace(",", "")
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0))
    return num


def _split_group_field(raw: str):
    s = (raw or "").strip()
    if not s:
        return "", "", ""
    parts = [p.strip() for p in re.split(r"\s*/\s*", s) if p.strip()]
    if len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return parts[0], "", parts[1]
    return "", "", s


def _detect_payment_columns(headers: List[str]):
    h_low = [re.sub(r"\s+", " ", (h or "").strip().lower()) for h in headers]

    def find_col(patterns, exclude=()):
        for idx, h in enumerate(h_low):
            if not h:
                continue
            if any(ex in h for ex in exclude):
                continue
            if any(p in h for p in patterns):
                return idx
        return None

    pin_col = find_col(["jshsh", "jshr", "pinfl", "пинфл", "жшшр", "жшшир"])
    name_col = find_col(["f.i.sh", "f.i.o", "fish", "fio", "фио", "ф.и.о", "familiya", "ism familiya", "talaba", "талаба", "студент", "student", "ism"])
    pct_col = find_col(["%", "foiz", "процент", "percent"])
    debt_col = find_col(["qarz", "qarzdor", "долг", "задолж", "qoldiq", "остаток", "недоим"])
    paid_col = find_col(["to'langan", "tolangan", "оплачено", "tushum", "приход", "kirim", "to'lov", "tolov", "оплата", "внесено"], exclude=["%", "foiz", "процент", "sana", "дата", "qarz"])
    total_col = find_col(["shartnoma summ", "kontrakt summ", "summa", "сумма договора", "сумма контракта", "контракт", "договор", "narx", "итого", "jami", "всего", "стоимость"], exclude=["%", "foiz", "оплачено", "to'langan", "tolangan", "qarz", "долг", "рақам", "raqam", "номер", "№", "sana", "дата"])
    grp_col = find_col(["guruh", "группа", "group"])
    course_col = find_col(["kurs", "курс", "bosqich", "course"])
    dir_col = find_col(["yo'nalish", "yonalish", "mutaxassis", "направлени", "специальност"])
    return {
        "pin": pin_col,
        "name": name_col,
        "pct": pct_col,
        "debt": debt_col,
        "paid": paid_col,
        "total": total_col,
        "grp": grp_col,
        "course": course_col,
        "dir": dir_col,
    }


def _read_all_payment_rows(file_path: pathlib.Path):
    ext = file_path.suffix.lower()
    raw_rows = []
    if ext == ".csv":
        import csv
        with file_path.open("r", encoding="utf-8", errors="ignore") as f:
            for r in csv.reader(f):
                raw_rows.append(list(r))
    else:
        wb = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
        # Choose sheet with the most data rows
        best_ws = None
        best_rows = []
        for sname in wb.sheetnames:
            ws = wb[sname]
            cur = [list(r) for r in ws.iter_rows(values_only=True) if any(v is not None and str(v).strip() for v in r)]
            if len(cur) > len(best_rows):
                best_rows = cur
                best_ws = sname
        wb.close()
        raw_rows = best_rows

    if not raw_rows:
        return [], {}, []

    # Auto-detect header row in first 15 rows
    header_idx = 0
    best_score = -1
    for i in range(min(15, len(raw_rows))):
        cand = [str(v or "").strip() for v in raw_rows[i]]
        cols = _detect_payment_columns(cand)
        score = sum(1 for k in ("pin", "name", "pct", "debt", "paid", "total") if cols[k] is not None)
        if cols["pin"] is not None:
            score += 2
        if cols["name"] is not None:
            score += 2
        if score > best_score:
            best_score = score
            header_idx = i

    headers = [str(v or "").strip() for v in raw_rows[header_idx]]
    cols = _detect_payment_columns(headers)
    data_rows = raw_rows[header_idx + 1 :]
    return headers, cols, data_rows


async def _download_thumb_bytes(client: httpx.AsyncClient, sem: asyncio.Semaphore, url: str, size=(64, 84)) -> bytes:
    if not url:
        return b""
    async with sem:
        try:
            r = await client.get(url)
            if r.status_code != 200 or len(r.content) < 400:
                return b""
            if PILImage is None:
                return r.content
            im = PILImage.open(io.BytesIO(r.content)).convert("RGB")
            im.thumbnail(size)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=82)
            return buf.getvalue()
        except Exception:
            return b""


async def build_payment_comparison_report(
    file_path: pathlib.Path,
    out_path: pathlib.Path,
    threshold_pct: float | None = 40.0,
    fmt: str = "xlsx",
    include_photos: bool = True,
    mode: str = "pct",
) -> Dict[str, Any]:
    """Yuklangan Excel/CSV fayldagi BARCHA talabalarni TAF-TYUTOR jonli bazasi bilan to'liq solishtirib,
    threshold_pct (masalan 40%) va undan past to'laganlar hamda qarzdorlar hisobotini
    Yo'nalish, Kurs, Guruh va haqiqiy RASM bilan Excel (.xlsx) yoki Word (.docx) shaklida yaratadi.
    """
    from knowledge import _load_taf_sheets_live, _norm_tok, _normalize_photo_url

    headers, cols, data_rows = _read_all_payment_rows(file_path)
    if not data_rows:
        return {"error": f"Fayl bo'sh yoki o'qib bo'lmadi: {file_path.name}"}

    cache = await _load_taf_sheets_live(force=True)
    taf_headers = cache.get("headers") or []
    taf_rows = cache.get("students") or []
    taf_groups = cache.get("groups") or []
    if not taf_rows:
        return {"error": "TAF-TYUTOR jonli bazasidan talabalarni yuklab bo'lmadi."}

    # Map TAF-TYUTOR group -> (mutaxassislik/yo'nalish, kurs)
    grp_meta = {}
    for g in taf_groups:
        if len(g) >= 1 and g[0].strip():
            gn = _norm_tok(g[0].strip())
            grp_meta[gn] = (
                g[1].strip() if len(g) > 1 else "",
                g[2].strip() if len(g) > 2 else "",
            )

    def tcol(patterns, fallback=None):
        for i, h in enumerate(taf_headers):
            hl = (h or "").lower()
            if any(p in hl for p in patterns):
                return i
        return fallback

    t_rasm = tcol(["rasm", "photo"], 0)
    t_name = tcol(["ism", "familiya"], 1)
    t_pin = tcol(["jshsh", "pinfl"], 2)
    t_grp = tcol(["guruh", "yo'nalish"], 5)
    t_tel = tcol(["telefon", "tel"], 6)

    # Index ALL TAF-TYUTOR students
    taf_list = []
    by_pin = {}
    by_name = {}
    for r in taf_rows:
        pin = re.sub(r"\D", "", r[t_pin] if t_pin < len(r) else "")
        name = (r[t_name] if t_name < len(r) else "").strip()
        raw_grp = (r[t_grp] if t_grp < len(r) else "").strip()
        yonalish, kurs, guruh = _split_group_field(raw_grp)
        if guruh and (not yonalish or not kurs):
            gm = grp_meta.get(_norm_tok(guruh))
            if gm:
                yonalish = yonalish or gm[0]
                kurs = kurs or gm[1]
        tel = (r[t_tel] if t_tel < len(r) else "").strip()
        purl = _normalize_photo_url(r[t_rasm] if t_rasm < len(r) else "")
        rec = {
            "pinfl": pin,
            "name": name,
            "name_norm": _norm_tok(name),
            "name_tokens": set(t for t in re.split(r"[^a-z0-9]+", _norm_tok(name)) if len(t) >= 3),
            "yonalish": yonalish,
            "kurs": kurs,
            "guruh": guruh,
            "tel": tel,
            "photo_url": purl,
        }
        idx = len(taf_list)
        taf_list.append(rec)
        if len(pin) == 14:
            by_pin[pin] = idx
        if rec["name_norm"]:
            by_name.setdefault(rec["name_norm"], idx)

    # Detect if pct_col values are stored as Excel decimals (0.0..1.0)
    pct_is_fraction = False
    if cols["pct"] is not None:
        sample_nums = []
        for r in data_rows[:60]:
            if cols["pct"] < len(r):
                v = r[cols["pct"]]
                if isinstance(v, (int, float)) and 0 <= float(v) <= 1.0:
                    sample_nums.append(float(v))
                elif isinstance(v, str) and "%" in v:
                    pct_is_fraction = False
                    sample_nums = []
                    break
        if sample_nums and len(sample_nums) >= 3 and max(sample_nums) <= 1.0 and any(0 < x < 1 for x in sample_nums):
            pct_is_fraction = True

    def get_cell(r, idx):
        return r[idx] if idx is not None and idx < len(r) else None

    matched_taf_indices = set()
    flagged = []
    paid_ok = 0
    total_file_rows = 0

    for r in data_rows:
        pin_raw = get_cell(r, cols["pin"])
        name_raw = get_cell(r, cols["name"])
        pin = re.sub(r"\D", "", str(pin_raw or ""))
        name_s = str(name_raw or "").strip()
        if not pin and not name_s:
            continue
        total_file_rows += 1

        # Match against TAF-TYUTOR database
        m_idx = None
        if len(pin) == 14 and pin in by_pin:
            m_idx = by_pin[pin]
        elif name_s:
            nn = _norm_tok(name_s)
            if nn in by_name:
                m_idx = by_name[nn]
            else:
                ntoks = set(t for t in re.split(r"[^a-z0-9]+", nn) if len(t) >= 3)
                if len(ntoks) >= 2:
                    best_ov = 0
                    for ti, trec in enumerate(taf_list):
                        ov = len(ntoks & trec["name_tokens"])
                        if ov >= 2 and ov > best_ov:
                            best_ov = ov
                            m_idx = ti

        if m_idx is None:
            # Skip students outside our TAF-TYUTOR database
            continue

        matched_taf_indices.add(m_idx)
        trec = taf_list[m_idx]

        # Extract numeric payment fields
        total_sum = _parse_num(get_cell(r, cols["total"]))
        paid_sum = _parse_num(get_cell(r, cols["paid"]))
        debt_sum = _parse_num(get_cell(r, cols["debt"]))
        pct_val = _parse_num(get_cell(r, cols["pct"]))
        if pct_val is not None and pct_is_fraction:
            pct_val *= 100.0
        if pct_val is None and total_sum and total_sum > 0 and paid_sum is not None:
            pct_val = (paid_sum / total_sum) * 100.0
        if pct_val is None and total_sum and total_sum > 0 and debt_sum is not None:
            pct_val = max(0.0, ((total_sum - debt_sum) / total_sum) * 100.0)
        if debt_sum is None and total_sum is not None and paid_sum is not None:
            debt_sum = max(0.0, total_sum - paid_sum)

        # Determine status & whether to include based on mode ("all" | "pct" | "debtors")
        thr = float(threshold_pct) if threshold_pct is not None else 40.0
        is_low = (pct_val is not None and pct_val <= thr + 1e-6)
        is_debtor = (debt_sum is not None and debt_sum > 0.01)
        if pct_val is not None and pct_val <= 0.01:
            status = "To'lamagan (0%)"
        elif pct_val is not None and pct_val >= 99.9:
            status = "To'liq to'lagan (100%)"
        elif is_low and mode == "pct":
            status = f"{pct_val:.1f}% (<= {int(thr)}%)"
        elif pct_val is not None:
            status = f"To'lagan ({pct_val:.1f}%)"
        elif is_debtor:
            status = "Qarzdor"
        else:
            status = "To'langan"

        include_row = (
            mode == "all"
            or (mode == "debtors" and ((pct_val is not None and pct_val <= 0.01) or is_debtor))
            or (mode == "pct" and (is_low or (pct_val is None and is_debtor)))
        )
        if include_row:
            flagged.append({
                "name": trec["name"] or name_s,
                "pinfl": trec["pinfl"] or pin,
                "yonalish": trec["yonalish"] or str(get_cell(r, cols["dir"]) or ""),
                "kurs": trec["kurs"] or str(get_cell(r, cols["course"]) or ""),
                "guruh": trec["guruh"] or str(get_cell(r, cols["grp"]) or ""),
                "tel": trec["tel"],
                "total": total_sum or 0.0,
                "paid": paid_sum or 0.0,
                "pct": round(pct_val, 1) if pct_val is not None else None,
                "debt": debt_sum or 0.0,
                "status": status,
                "photo_url": trec["photo_url"],
            })
        else:
            paid_ok += 1

    # Missing from uploaded payment file
    missing_taf = [taf_list[i] for i in range(len(taf_list)) if i not in matched_taf_indices]

    # Sort flagged by group then % ascending
    flagged.sort(key=lambda x: (x["guruh"], x["yonalish"], x["name"]) if mode == "all" else (x["guruh"], x["pct"] if x["pct"] is not None else -1, x["name"]))

    # Download thumbnails in parallel for flagged students (and optional missing)
    thumbs = {}
    if include_photos and flagged:
        sem = asyncio.Semaphore(10)
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            tasks = [
                _download_thumb_bytes(client, sem, item["photo_url"])
                for item in flagged[:500]
            ]
            results = await asyncio.gather(*tasks)
            for item, b in zip(flagged[:500], results):
                if b:
                    thumbs[item["pinfl"] or item["name"]] = b

    out_path.parent.mkdir(parents=True, exist_ok=True)
    grp_counts = Counter(x["guruh"] or "Noma'lum" for x in flagged)

    if fmt == "docx":
        doc = Document()
        doc.add_heading("Barcha talabalar (rasm, guruh, yo'nalish)" if mode == "all" else ("Qarzdor talabalar hisoboti" if mode == "debtors" else f"Shartnoma to'lovi: {int(threshold_pct or 40)}% va past / Qarzdorlar"), level=0)
        doc.add_paragraph(
            f"Fayl: {file_path.name} ({total_file_rows} qator) | "
            f"TAF-TYUTOR bazada: {len(taf_list)} nafar | "
            f"Mos kelgan: {len(matched_taf_indices)} nafar | "
            f"Hisobotga kiritildi: {len(flagged)} nafar | "
            f"Faylda topilmagan: {len(missing_taf)} nafar"
        )
        t_cols = ["№", "Rasm", "F.I.SH / JSHSHR", "Yo'nalish / Kurs / Guruh", "To'lov (%)", "Qarzdorlik", "Holati"]
        table = doc.add_table(rows=1, cols=len(t_cols))
        table.style = "Table Grid"
        for ci, h in enumerate(t_cols):
            cell = table.rows[0].cells[ci]
            cell.text = h
            for run in cell.paragraphs[0].runs:
                run.bold = True
                run.font.size = Pt(9)
        for idx, it in enumerate(flagged, 1):
            row_cells = table.add_row().cells
            row_cells[0].text = str(idx)
            tb = thumbs.get(it["pinfl"] or it["name"])
            if tb:
                p = row_cells[1].paragraphs[0]
                p.add_run().add_picture(io.BytesIO(tb), width=Inches(0.55))
            else:
                row_cells[1].text = "-"
            row_cells[2].text = f"{it['name']}\n{it['pinfl']}\n{it['tel']}"
            row_cells[3].text = f"{it['yonalish']}\n{it['kurs']} | {it['guruh']}"
            row_cells[4].text = f"{it['pct']}%" if it["pct"] is not None else "-"
            row_cells[5].text = f"{it['debt']:,.0f}" if it["debt"] else "-"
            row_cells[6].text = it["status"]
        if missing_taf:
            doc.add_heading(f"To'lov faylida topilmagan talabalar ({len(missing_taf)} nafar)", level=1)
            for idx, m in enumerate(missing_taf, 1):
                doc.add_paragraph(f"{idx}. {m['name']} | {m['pinfl']} | {m['yonalish']} | {m['kurs']} | {m['guruh']}")
        doc.save(str(out_path))
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Barcha talabalar" if mode == "all" else ("Qarzdorlar" if mode == "debtors" else f"{int(threshold_pct or 40)}% va past")
        header_fill = PatternFill("solid", fgColor="1E3A8A")
        red_fill = PatternFill("solid", fgColor="FEE2E2")
        amber_fill = PatternFill("solid", fgColor="FEF3C7")
        thin = Side(border_style="thin", color="CBD5E1")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)

        cols_out = [
            "№", "Rasm", "F.I.SH", "JSHSHR", "Yo'nalish", "Kurs", "Guruh",
            "Telefon", "Shartnoma summasi", "To'langan", "To'lov (%)", "Qarzdorlik", "Holati",
        ]
        ws.append(cols_out)
        for ci in range(1, len(cols_out) + 1):
            c = ws.cell(row=1, column=ci)
            c.font = Font(color="FFFFFF", bold=True, size=10)
            c.fill = header_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border
        ws.row_dimensions[1].height = 28

        for idx, it in enumerate(flagged, 1):
            rn = idx + 1
            ws.append([
                idx,
                "",
                it["name"],
                it["pinfl"],
                it["yonalish"],
                it["kurs"],
                it["guruh"],
                it["tel"],
                it["total"] or None,
                it["paid"] or None,
                it["pct"],
                it["debt"] or None,
                it["status"],
            ])
            tb = thumbs.get(it["pinfl"] or it["name"])
            if tb:
                try:
                    xl_img = XLImage(io.BytesIO(tb))
                    xl_img.width = 48
                    xl_img.height = 64
                    ws.add_image(xl_img, f"B{rn}")
                    ws.row_dimensions[rn].height = 52
                except Exception:
                    ws.row_dimensions[rn].height = 22
            else:
                ws.row_dimensions[rn].height = 22

            green_fill = PatternFill("solid", fgColor="DCFCE7")
            _thr = float(threshold_pct) if threshold_pct is not None else 40.0
            row_fill = red_fill if (it["pct"] is not None and it["pct"] <= 0.01) else (green_fill if (it["pct"] is not None and it["pct"] >= 99.9) else (amber_fill if (it["pct"] is not None and it["pct"] <= _thr) else None))
            for ci in range(1, len(cols_out) + 1):
                c = ws.cell(row=rn, column=ci)
                c.border = border
                c.alignment = Alignment(vertical="center", horizontal="center" if ci in (1, 2, 4, 6, 7, 11, 13) else "left", wrap_text=True)
                if row_fill and ci in (11, 13):
                    c.fill = row_fill
            if it["total"]:
                ws.cell(row=rn, column=9).number_format = "#,##0"
            if it["paid"]:
                ws.cell(row=rn, column=10).number_format = "#,##0"
            if it["debt"]:
                ws.cell(row=rn, column=12).number_format = "#,##0"

        widths = [5, 10, 32, 17, 26, 9, 13, 16, 17, 16, 11, 16, 18]
        for ci, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.freeze_panes = "A2"

        # Sheet 2: Missing from uploaded payment file
        ws2 = wb.create_sheet("Faylda topilmaganlar")
        m_cols = ["№", "F.I.SH", "JSHSHR", "Yo'nalish", "Kurs", "Guruh", "Telefon"]
        ws2.append(m_cols)
        for ci in range(1, len(m_cols) + 1):
            c = ws2.cell(row=1, column=ci)
            c.font = Font(color="FFFFFF", bold=True)
            c.fill = PatternFill("solid", fgColor="475569")
            c.border = border
        for idx, m in enumerate(missing_taf, 1):
            ws2.append([idx, m["name"], m["pinfl"], m["yonalish"], m["kurs"], m["guruh"], m["tel"]])
        for ci, w in enumerate([5, 34, 18, 28, 10, 14, 16], 1):
            ws2.column_dimensions[get_column_letter(ci)].width = w

        # Sheet 3: Summary statistics
        ws3 = wb.create_sheet("Xulosa")
        ws3.append(["Ko'rsatkich", "Qiymat"])
        for row_s in [
            ["Yuklangan fayl", file_path.name],
            ["Fayldagi jami qatorlar", total_file_rows],
            ["TAF-TYUTOR bazasidagi jami talabalar", len(taf_list)],
            ["Baza bilan mos kelgan talabalar", len(matched_taf_indices)],
            ["Hisobotga kiritilgan talabalar soni", len(flagged)],
            [f"Me'yordan yuqori to'laganlar", paid_ok],
            ["To'lov faylida topilmagan baza talabalari", len(missing_taf)],
            ["", ""],
            ["Guruh nomi", "Qarzdor / past % soni"],
        ]:
            ws3.append(row_s)
        for gname, gcnt in grp_counts.most_common():
            ws3.append([gname, gcnt])
        ws3.column_dimensions["A"].width = 40
        ws3.column_dimensions["B"].width = 24

        wb.save(str(out_path))

    return {
        "out_path": out_path,
        "total_file_rows": total_file_rows,
        "total_taf": len(taf_list),
        "matched": len(matched_taf_indices),
        "flagged_count": len(flagged),
        "paid_ok": paid_ok,
        "missing_count": len(missing_taf),
        "photos_embedded": len(thumbs),
        "group_counts": grp_counts.most_common(12),
    }
