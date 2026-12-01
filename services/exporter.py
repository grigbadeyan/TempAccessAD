"""Export records to CSV and Excel"""

from __future__ import annotations
import csv
from datetime import datetime
from pathlib import Path
from typing import List

from core.models import AccessRecord

HEADERS = [
    "Display Name",
    "Username",
    "Jira Ticket",
    "Group",
    "Start Date",
    "End Date",
    "Duration (days)",
    "Status",
    "Created At",
    "Removed At",
    "Notes",
]


def _record_to_row(r: AccessRecord) -> list:
    return [
        r.display_name,
        r.username,
        r.jira_ticket,
        r.group_name,
        r.start_date,
        r.end_date,
        r.duration_days,
        r.status,
        r.created_at,
        r.removed_at,
        r.notes,
    ]


def export_csv(records: List[AccessRecord], path: str) -> str:
    path = Path(path)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(HEADERS)
        for r in records:
            writer.writerow(_record_to_row(r))
    return str(path)


def export_excel(records: List[AccessRecord], path: str) -> str:
    try:
        import openpyxl
        from openpyxl.styles import (
            Font, PatternFill, Alignment, Border, Side
        )
        from openpyxl.utils import get_column_letter
    except ImportError:
        raise RuntimeError("openpyxl not installed. Run: pip install openpyxl")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "AD Access Records"

    # ── Header styling ──────────────────────────────────────────────────
    header_font = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
    header_fill = PatternFill("solid", fgColor="1E3A5F")
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    thin = Side(style="thin", color="BBBBBB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    for col_idx, header in enumerate(HEADERS, 1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = border

    ws.row_dimensions[1].height = 30

    # ── Data rows ───────────────────────────────────────────────────────
    active_fill = PatternFill("solid", fgColor="E8F5E9")
    removed_fill = PatternFill("solid", fgColor="FFEBEE")
    expired_fill = PatternFill("solid", fgColor="FFF3E0")
    alt_fill = PatternFill("solid", fgColor="F5F5F5")
    data_align = Alignment(vertical="center")
    center_align = Alignment(horizontal="center", vertical="center")

    for row_idx, r in enumerate(records, 2):
        row_data = _record_to_row(r)
        fill = (
            active_fill if r.status == "active"
            else removed_fill if r.status == "removed"
            else expired_fill if r.status == "expired"
            else alt_fill
        )
        for col_idx, val in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.fill = fill
            cell.border = border
            cell.alignment = center_align if col_idx in (7, 8) else data_align
        ws.row_dimensions[row_idx].height = 20

    # ── Column widths ───────────────────────────────────────────────────
    col_widths = [22, 18, 16, 28, 13, 13, 14, 10, 22, 22, 30]
    for i, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ── Freeze header, auto-filter ──────────────────────────────────────
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    # ── Summary sheet ───────────────────────────────────────────────────
    ws2 = wb.create_sheet("Summary")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    total = len(records)
    active_cnt = sum(1 for r in records if r.status == "active")
    removed_cnt = sum(1 for r in records if r.status == "removed")
    expired_cnt = sum(1 for r in records if r.status == "expired")

    summary_data = [
        ("Export Date", now),
        ("Total Records", total),
        ("Active", active_cnt),
        ("Removed", removed_cnt),
        ("Expired", expired_cnt),
    ]
    title_font = Font(bold=True, name="Calibri", size=13, color="1E3A5F")
    label_font = Font(bold=True, name="Calibri", size=11)

    ws2.cell(1, 1, "TempAccess AD — Export Summary").font = title_font
    ws2.merge_cells("A1:B1")
    for i, (label, val) in enumerate(summary_data, 3):
        ws2.cell(i, 1, label).font = label_font
        ws2.cell(i, 2, val)
    ws2.column_dimensions["A"].width = 20
    ws2.column_dimensions["B"].width = 25

    wb.save(path)
    return str(path)
