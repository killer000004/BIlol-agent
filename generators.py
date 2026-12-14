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
