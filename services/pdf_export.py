"""PDF report export (Armenian-capable fonts)."""

from __future__ import annotations
from datetime import datetime


# ══════════════════════════════════════════════════════════════════════════════
#  5. PDF Report
# ══════════════════════════════════════════════════════════════════════════════

def _find_armenian_font() -> tuple[str, str]:
    """
    Find a TTF font file with Armenian coverage.
    Returns (font_path, font_name) or raises RuntimeError.
    """
    import os
    from pathlib import Path

    # Candidate font files in order of preference
    candidates = [
        # Windows Fonts folder
        (r"C:\Windows\Fonts\sylfaen.ttf",   "Sylfaen"),
        (r"C:\Windows\Fonts\arial.ttf",      "ArialARM"),
        (r"C:\Windows\Fonts\arialuni.ttf",   "ArialUnicodeMS"),
        # Linux / WSL
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",  "DejaVuSans"),
        ("/usr/share/fonts/truetype/freefont/FreeSans.ttf",  "FreeSans"),
    ]
    # Also scan Windows Fonts dynamically
    win_fonts = Path(r"C:\Windows\Fonts")
    if win_fonts.exists():
        for name in ("sylfaen.ttf", "arial.ttf", "arialuni.ttf",
                     "calibri.ttf", "tahoma.ttf"):
            p = win_fonts / name
            if p.exists():
                candidates.insert(0, (str(p), name.replace(".ttf","").capitalize()))

    for path, name in candidates:
        if os.path.exists(path):
            return path, name

    raise RuntimeError(
        "No Armenian-capable font found.\n"
        "Ensure Sylfaen or DejaVu Sans is installed.\n"
        "On Windows it ships with the OS in C:\\Windows\\Fonts\\sylfaen.ttf")


def export_pdf(records: list, path: str) -> str:
    """Generate a professional PDF report with Armenian text support."""
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib import colors
        from reportlab.lib.units import cm, mm
        from reportlab.platypus import (SimpleDocTemplate, Table, TableStyle,
                                        Paragraph, Spacer, HRFlowable,
                                        KeepTogether)
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        raise RuntimeError("reportlab not installed.\nRun: pip install reportlab")

    # ── Font registration ────────────────────────────────────────────────
    font_path, font_name = _find_armenian_font()
    pdfmetrics.registerFont(TTFont(font_name, font_path))
    font_bold = font_name
    import os
    for bold_candidate in [
        font_path.replace(".ttf", "b.ttf"),
        font_path.replace(".ttf", "-Bold.ttf"),
        font_path.replace(".ttf", "bd.ttf"),
    ]:
        if os.path.exists(bold_candidate):
            try:
                pdfmetrics.registerFont(TTFont(f"{font_name}B", bold_candidate))
                font_bold = f"{font_name}B"
            except Exception:
                pass
            break

    # ── Colour palette ───────────────────────────────────────────────────
    C_NAVY     = colors.HexColor("#0F2D5B")
    C_BLUE     = colors.HexColor("#1E4FA0")
    C_ACCENT   = colors.HexColor("#3B82F6")
    C_WHITE    = colors.white
    C_LIGHT    = colors.HexColor("#F8FAFC")
    C_BORDER   = colors.HexColor("#CBD5E1")
    C_TEXT     = colors.HexColor("#1E293B")
    C_MUTED    = colors.HexColor("#64748B")

    STATUS_BG = {
        "active":      colors.HexColor("#D1FAE5"),
        "starts_today":colors.HexColor("#D1FAE5"),
        "pending":     colors.HexColor("#DBEAFE"),
        "pending_today":colors.HexColor("#DBEAFE"),
        "last_day":    colors.HexColor("#FEF3C7"),
        "expired":     colors.HexColor("#FEE2E2"),
        "removed":     colors.HexColor("#F1F5F9"),
    }
    STATUS_FG = {
        "active":       colors.HexColor("#065F46"),
        "starts_today": colors.HexColor("#065F46"),
        "pending":      colors.HexColor("#1E40AF"),
        "pending_today":colors.HexColor("#1E40AF"),
        "last_day":     colors.HexColor("#92400E"),
        "expired":      colors.HexColor("#991B1B"),
        "removed":      colors.HexColor("#475569"),
    }

    # ── Page setup ───────────────────────────────────────────────────────
    PAGE = landscape(A4)
    doc = SimpleDocTemplate(
        path, pagesize=PAGE,
        leftMargin=1.5*cm, rightMargin=1.5*cm,
        topMargin=1.8*cm, bottomMargin=1.8*cm,
        title="TempAccess AD — Access Report",
        author="TempAccess AD",
    )

    story = []
    now_str = datetime.now().strftime("%d %B %Y  %H:%M")
    from collections import Counter
    status_counts = Counter(r.row_color_tag() for r in records)

    # ── Header banner ────────────────────────────────────────────────────
    PAGE_W = PAGE[0] - 3*cm  # usable width
    header_data = [[
        Paragraph(
            f'<font name="{font_bold}" size="18" color="#FFFFFF">'
            f'TempAccess AD — Access Report</font>',
            ParagraphStyle("h", fontName=font_bold, fontSize=18,
                           textColor=C_WHITE, leading=22)),
        Paragraph(
            f'<font name="{font_name}" size="9" color="#93C5FD">'
            f'Generated: {now_str}</font><br/>'
            f'<font name="{font_name}" size="9" color="#93C5FD">'
            f'Total records: {len(records)}</font>',
            ParagraphStyle("hr", fontName=font_name, fontSize=9,
                           textColor=colors.HexColor("#93C5FD"),
                           leading=14, alignment=TA_RIGHT)),
    ]]
    header_tbl = Table(header_data, colWidths=[PAGE_W * 0.6, PAGE_W * 0.4])
    header_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), C_NAVY),
        ("VALIGN",     (0,0), (-1,-1), "MIDDLE"),
        ("TOPPADDING", (0,0), (-1,-1), 14),
        ("BOTTOMPADDING", (0,0), (-1,-1), 14),
        ("LEFTPADDING",   (0,0), (0,-1), 16),
        ("RIGHTPADDING",  (-1,0), (-1,-1), 16),
        ("ROUNDEDCORNERS", [6, 6, 6, 6]),
    ]))
    story.append(header_tbl)
    story.append(Spacer(1, 0.4*cm))

    # ── Summary cards ────────────────────────────────────────────────────
    card_labels = [
        ("active",  "Active",   "#065F46", "#D1FAE5"),
        ("pending", "Pending",  "#1E40AF", "#DBEAFE"),
        ("last_day","Last Day ‼","#92400E","#FEF3C7"),
        ("expired", "Expired",  "#991B1B", "#FEE2E2"),
        ("removed", "Removed",  "#475569", "#F1F5F9"),
    ]
    card_w = PAGE_W / len(card_labels) - 0.15*cm
    cards_data = [[]]
    for key, label, fg, bg in card_labels:
        count = status_counts.get(key, 0)
        cell = Paragraph(
            f'<font name="{font_bold}" size="20" color="{fg}">{count}</font><br/>'
            f'<font name="{font_name}" size="8" color="{fg}">{label}</font>',
            ParagraphStyle("card", fontName=font_name, alignment=TA_CENTER,
                           leading=24))
        cards_data[0].append(cell)

    cards_tbl = Table(cards_data, colWidths=[card_w]*len(card_labels))
    cards_tbl.setStyle(TableStyle([
        ("BACKGROUND",    (i,0), (i,0), colors.HexColor(card_labels[i][3]))
        for i in range(len(card_labels))
    ] + [
        ("TOPPADDING",    (0,0), (-1,-1), 10),
        ("BOTTOMPADDING", (0,0), (-1,-1), 10),
        ("LEFTPADDING",   (0,0), (-1,-1), 8),
        ("RIGHTPADDING",  (0,0), (-1,-1), 8),
        ("ROUNDEDCORNERS", [4]*4),
        ("GRID",          (0,0), (-1,-1), 0.5, C_BORDER),
    ]))
    story.append(cards_tbl)
    story.append(Spacer(1, 0.5*cm))

    # ── Main records table ───────────────────────────────────────────────
    headers = ["#", "Display Name", "Username", "Group",
               "Start", "End", "Duration", "Status", "Notes"]
    col_w   = [0.8*cm, 4.2*cm, 3.2*cm, 4*cm,
               2.3*cm, 2.3*cm, 1.8*cm, 3.2*cm, 4.5*cm]

    ps_hdr = ParagraphStyle("hdr", fontName=font_bold, fontSize=8,
                             textColor=C_WHITE, leading=11)
    ps_cell = ParagraphStyle("cell", fontName=font_name, fontSize=8,
                              textColor=C_TEXT, leading=11)
    ps_note = ParagraphStyle("note", fontName=font_name, fontSize=7,
                              textColor=C_MUTED, leading=10)
    ps_status = ParagraphStyle("st", fontName=font_bold, fontSize=7,
                                leading=10, alignment=TA_CENTER)

    data = [[Paragraph(h, ps_hdr) for h in headers]]
    row_bgs = []

    for idx, r in enumerate(records, start=1):
        tag = r.row_color_tag()
        bg  = STATUS_BG.get(tag, C_LIGHT)
        fg_st = STATUS_FG.get(tag, C_TEXT)
        row_bgs.append(bg)

        dur  = f"{r.duration_days}d" if r.end_date else "∞"
        note = r.notes[:55] + ("…" if len(r.notes) > 55 else "")

        status_para = Paragraph(
            f'<font color="{fg_st.hexval()}">{r.display_status()}</font>',
            ps_status)

        data.append([
            Paragraph(str(idx), ParagraphStyle("num", fontName=font_name,
                      fontSize=7, textColor=C_MUTED, alignment=TA_CENTER)),
            Paragraph(r.display_name, ps_cell),
            Paragraph(r.username, ps_cell),
            Paragraph(r.group_name, ps_cell),
            Paragraph(r.start_date, ps_cell),
            Paragraph(r.end_date or "All Time", ps_cell),
            Paragraph(dur, ParagraphStyle("dur", fontName=font_name,
                      fontSize=8, textColor=C_TEXT, alignment=TA_CENTER)),
            status_para,
            Paragraph(note, ps_note),
        ])

    tbl = Table(data, colWidths=col_w, repeatRows=1)
    tbl_style = [
        # Header row
        ("BACKGROUND",    (0,0), (-1,0), C_NAVY),
        ("TEXTCOLOR",     (0,0), (-1,0), C_WHITE),
        ("TOPPADDING",    (0,0), (-1,0), 8),
        ("BOTTOMPADDING", (0,0), (-1,0), 8),
        ("ALIGN",         (0,0), (-1,0), "CENTER"),
        # Data rows
        ("FONTNAME",      (0,1), (-1,-1), font_name),
        ("FONTSIZE",      (0,1), (-1,-1), 8),
        ("TOPPADDING",    (0,1), (-1,-1), 5),
        ("BOTTOMPADDING", (0,1), (-1,-1), 5),
        ("LEFTPADDING",   (0,0), (-1,-1), 5),
        ("RIGHTPADDING",  (0,0), (-1,-1), 5),
        ("VALIGN",        (0,0), (-1,-1), "MIDDLE"),
        # Grid
        ("LINEBELOW",     (0,0), (-1,-1), 0.25, C_BORDER),
        ("LINEAFTER",     (0,0), (-1,-1), 0.25, C_BORDER),
        ("BOX",           (0,0), (-1,-1), 0.5, C_BORDER),
    ]
    # Alternate row backgrounds
    for i, bg in enumerate(row_bgs, start=1):
        if i % 2 == 0:
            tbl_style.append(("BACKGROUND", (0,i), (-1,i), bg))
        else:
            tbl_style.append(("BACKGROUND", (0,i), (-1,i),
                              colors.HexColor("#FFFFFF")))

    tbl.setStyle(TableStyle(tbl_style))
    story.append(tbl)
    story.append(Spacer(1, 0.4*cm))

    # ── Footer ───────────────────────────────────────────────────────────
    footer = Paragraph(
        f'<font name="{font_name}" size="7" color="#94A3B8">'
        f'TempAccess AD  ·  Exported {now_str}  ·  {len(records)} records</font>',
        ParagraphStyle("foot", fontName=font_name, fontSize=7,
                       textColor=colors.HexColor("#94A3B8"),
                       alignment=TA_CENTER))
    story.append(HRFlowable(width="100%", thickness=0.5,
                             color=C_BORDER, spaceAfter=4))
    story.append(footer)

    doc.build(story)
    return path

