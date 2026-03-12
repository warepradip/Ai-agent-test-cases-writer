"""
ExcelWriter — exports QA test cases to a formatted Excel file.
"""

import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import openpyxl
from openpyxl.styles import (
    Alignment,
    Font,
    PatternFill,
    Border,
    Side,
)
from openpyxl.utils import get_column_letter

from config import OUTPUT_DIR
from rich.console import Console

console = Console()

# ── Colour palette ────────────────────────────────────────────────────
HEADER_BG = "1F3864"   # dark navy
HEADER_FG = "FFFFFF"   # white

PRIORITY_COLOURS = {
    "critical": "FF0000",
    "high":     "FF6600",
    "medium":   "FFC000",
    "low":      "92D050",
}

TYPE_COLOURS = {
    "positive":   "E2EFDA",
    "negative":   "FCE4D6",
    "edge case":  "FFF2CC",
    "validation": "DAEEF3",
    "ui behavior":"F2F2F2",
    "navigation": "EBF1DE",
    "boundary":   "E4DFEC",
    "ui":         "D9E1F2",   # soft blue for UI validation
}

# Section header colours
SECTION_FUNCTIONAL_BG = "2E4057"   # dark slate — Functional section
SECTION_UI_BG         = "1B6CA8"   # blue — UI Validation section

# Types that belong to UI Validation
UI_TYPES = {"ui", "ui behavior", "ui / functional", "ui/functional"}


class ExcelWriter:
    def __init__(self, release_name: str):
        self.release_name = release_name
        Path(OUTPUT_DIR).mkdir(exist_ok=True)
        self.output_path = Path(OUTPUT_DIR) / f"{release_name}_test_cases.xlsx"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def write(self, test_cases: List[Dict[str, Any]]) -> str:
        """Write test cases to Excel and return the file path."""
        # Split into functional vs UI validation
        functional = [tc for tc in test_cases if tc.get("type", "").lower() not in UI_TYPES]
        ui_cases   = [tc for tc in test_cases if tc.get("type", "").lower() in UI_TYPES]

        wb = openpyxl.Workbook()

        # ── Sheet 1: All Test Cases (two sections) ────────────────────
        ws_all = wb.active
        ws_all.title = "All Test Cases"
        self._write_sheet_with_sections(ws_all, functional, ui_cases)

        # ── Sheet 2: Functional Tests ─────────────────────────────────
        ws_func = wb.create_sheet(title="Functional Tests")
        self._write_sheet(ws_func, functional,
                          sheet_title=f"{self.release_name} — Functional Test Cases")

        # ── Sheet 3: UI Validation ────────────────────────────────────
        ws_ui = wb.create_sheet(title="UI Validation")
        self._write_sheet(ws_ui, ui_cases,
                          sheet_title=f"{self.release_name} — UI Validation Test Cases",
                          section_colour=SECTION_UI_BG)

        # ── Per-feature sheets (with two-section split) ───────────────
        features: Dict[str, List[dict]] = {}
        for tc in test_cases:
            feat = tc.get("feature", "General")
            features.setdefault(feat, []).append(tc)

        for feat_name, feat_cases in features.items():
            safe_name  = feat_name[:28].replace("/", "-").replace("\\", "-")
            feat_func  = [tc for tc in feat_cases if tc.get("type", "").lower() not in UI_TYPES]
            feat_ui    = [tc for tc in feat_cases if tc.get("type", "").lower() in UI_TYPES]
            ws = wb.create_sheet(title=safe_name)
            self._write_sheet_with_sections(ws, feat_func, feat_ui, sheet_title=feat_name)

        # ── Summary sheet ─────────────────────────────────────────────
        self._write_summary(wb, test_cases, features, len(functional), len(ui_cases))

        wb.save(self.output_path)
        console.print(f"  [green]✓[/] Excel saved: [bold]{self.output_path}[/]")
        return str(self.output_path)

    def output_exists(self) -> bool:
        return self.output_path.exists()

    # ------------------------------------------------------------------
    # Sheet builders
    # ------------------------------------------------------------------

    def _write_sheet_with_sections(
        self,
        ws,
        functional: List[dict],
        ui_cases: List[dict],
        sheet_title: Optional[str] = None,
    ) -> None:
        """
        Write a sheet with two clearly separated sections:
          🔷 FUNCTIONAL & BEHAVIORAL TEST CASES
          🔷 UI VALIDATION TEST CASES
        Each section has its own coloured header and sequential numbering.
        """
        title_text = sheet_title or f"{self.release_name} — QA Test Cases"
        total = len(functional) + len(ui_cases)

        # ── Title ─────────────────────────────────────────────────────
        ws.merge_cells("A1:G1")
        c = ws["A1"]
        c.value = title_text
        c.font      = Font(name="Calibri", bold=True, size=14, color=HEADER_FG)
        c.fill      = PatternFill("solid", fgColor=HEADER_BG)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # ── Metadata ──────────────────────────────────────────────────
        ws.merge_cells("A2:G2")
        ws["A2"] = (
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}   |   "
            f"Total: {total} test cases "
            f"({len(functional)} Functional  +  {len(ui_cases)} UI Validation)   |   "
            f"Release: {self.release_name}"
        )
        ws["A2"].font      = Font(name="Calibri", italic=True, size=10, color="595959")
        ws.row_dimensions[2].height = 18

        col_widths = [5, 40, 30, 50, 40, 14, 12]
        for col_idx, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = width

        current_row = 3

        # ── Section 1: Functional ─────────────────────────────────────
        current_row = self._write_section_header(
            ws, current_row,
            f"🔷  FUNCTIONAL & BEHAVIORAL TEST CASES  ({len(functional)})",
            SECTION_FUNCTIONAL_BG,
        )
        current_row = self._write_column_headers(ws, current_row)
        current_row = self._write_rows(ws, functional, current_row, start_num=1)

        # ── Gap row between sections ──────────────────────────────────
        ws.row_dimensions[current_row].height = 10
        current_row += 1

        # ── Section 2: UI Validation ──────────────────────────────────
        current_row = self._write_section_header(
            ws, current_row,
            f"🎨  UI VALIDATION TEST CASES  ({len(ui_cases)})",
            SECTION_UI_BG,
        )
        current_row = self._write_column_headers(ws, current_row)
        self._write_rows(ws, ui_cases, current_row, start_num=1)

        ws.freeze_panes = "A4"

    def _write_section_header(self, ws, row: int, label: str, bg_colour: str) -> int:
        ws.merge_cells(f"A{row}:G{row}")
        cell = ws[f"A{row}"]
        cell.value     = label
        cell.font      = Font(name="Calibri", bold=True, size=12, color="FFFFFF")
        cell.fill      = PatternFill("solid", fgColor=bg_colour)
        cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[row].height = 24
        return row + 1

    def _write_column_headers(self, ws, row: int) -> int:
        headers    = ["#", "Title", "Precondition", "Steps", "Expected Result", "Type", "Priority"]
        for col_idx, header in enumerate(headers, start=1):
            cell            = ws.cell(row=row, column=col_idx, value=header)
            cell.font       = Font(name="Calibri", bold=True, color=HEADER_FG, size=11)
            cell.fill       = PatternFill("solid", fgColor=HEADER_BG)
            cell.alignment  = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border     = _thin_border()
        ws.row_dimensions[row].height = 22
        return row + 1

    def _write_rows(self, ws, test_cases: List[dict], start_row: int, start_num: int = 1) -> int:
        """Write data rows starting at start_row. Returns the next free row."""
        for offset, tc in enumerate(test_cases):
            excel_row = start_row + offset
            tc_type   = tc.get("type", "Positive").lower()
            priority  = tc.get("priority", "Medium").lower()
            row_bg    = TYPE_COLOURS.get(tc_type, "FFFFFF")

            values = [
                start_num + offset,
                tc.get("title", ""),
                tc.get("precondition", ""),
                tc.get("steps", ""),
                tc.get("expected_result", ""),
                tc.get("type", ""),
                tc.get("priority", ""),
            ]

            for col_idx, value in enumerate(values, start=1):
                cell            = ws.cell(row=excel_row, column=col_idx, value=value)
                cell.font       = Font(name="Calibri", size=10)
                cell.alignment  = Alignment(
                    horizontal="left" if col_idx > 1 else "center",
                    vertical="top",
                    wrap_text=True,
                )
                cell.border = _thin_border()
                if col_idx < 7:
                    cell.fill = PatternFill("solid", fgColor=row_bg)
                if col_idx == 7:
                    p_colour        = PRIORITY_COLOURS.get(priority, "FFFFFF")
                    cell.fill       = PatternFill("solid", fgColor=p_colour)
                    cell.font       = Font(name="Calibri", size=10, bold=True)
                    cell.alignment  = Alignment(horizontal="center", vertical="top")

            ws.row_dimensions[excel_row].height = _estimate_row_height(tc)

        return start_row + len(test_cases)

    def _write_sheet(
        self,
        ws,
        test_cases: List[dict],
        sheet_title: Optional[str] = None,
        section_colour: str = HEADER_BG,
    ) -> None:
        """Single-section sheet — used for the dedicated Functional / UI Validation tabs."""
        title_text = sheet_title or f"{self.release_name} — QA Test Cases"

        ws.merge_cells("A1:G1")
        c = ws["A1"]
        c.value     = title_text
        c.font      = Font(name="Calibri", bold=True, size=14, color=HEADER_FG)
        c.fill      = PatternFill("solid", fgColor=section_colour)
        c.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        ws.merge_cells("A2:G2")
        ws["A2"] = (
            f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}   |   "
            f"Total: {len(test_cases)} test cases   |   "
            f"Release: {self.release_name}"
        )
        ws["A2"].font      = Font(name="Calibri", italic=True, size=10, color="595959")
        ws.row_dimensions[2].height = 18

        col_widths = [5, 40, 30, 50, 40, 14, 12]
        for col_idx, width in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = width

        next_row = self._write_column_headers(ws, row=3)
        self._write_rows(ws, test_cases, next_row, start_num=1)

        ws.freeze_panes = "A4"
        if test_cases:
            ws.auto_filter.ref = f"A3:G{len(test_cases) + 3}"

    def _write_summary(
        self,
        wb: openpyxl.Workbook,
        all_cases: List[dict],
        features: Dict[str, list],
        functional_count: int = 0,
        ui_count: int = 0,
    ) -> None:
        ws = wb.create_sheet(title="Summary", index=1)

        ws.merge_cells("A1:D1")
        ws["A1"] = "QA Test Case Summary"
        ws["A1"].font      = Font(name="Calibri", bold=True, size=14, color=HEADER_FG)
        ws["A1"].fill      = PatternFill("solid", fgColor=HEADER_BG)
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # ── Overall stats ─────────────────────────────────────────────
        stats = [
            ("Release",                      self.release_name),
            ("Generated At",                 datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ("Features / Screens",           len(features)),
            ("Total Test Cases",             len(all_cases)),
            ("Functional & Behavioral",      functional_count),
            ("UI Validation",                ui_count),
        ]
        for row_idx, (label, value) in enumerate(stats, start=2):
            lbl_cell       = ws.cell(row=row_idx, column=1, value=label)
            lbl_cell.font  = Font(bold=True)
            val_cell       = ws.cell(row=row_idx, column=2, value=value)
            # Highlight the split rows
            if label == "Functional & Behavioral":
                lbl_cell.fill = PatternFill("solid", fgColor="D6E4F0")
                val_cell.fill = PatternFill("solid", fgColor="D6E4F0")
            elif label == "UI Validation":
                lbl_cell.fill = PatternFill("solid", fgColor="D9E1F2")
                val_cell.fill = PatternFill("solid", fgColor="D9E1F2")

        # ── Per-feature breakdown ─────────────────────────────────────
        hdr_row = len(stats) + 3
        ws.cell(row=hdr_row - 1, column=1,
                value="Feature Breakdown").font = Font(bold=True, size=12)
        headers = ["Feature", "Total", "Functional", "UI Validation",
                   "High", "Medium", "Low"]
        for col_idx, h in enumerate(headers, 1):
            cell      = ws.cell(row=hdr_row, column=col_idx, value=h)
            cell.font = Font(bold=True, color=HEADER_FG)
            cell.fill = PatternFill("solid", fgColor=HEADER_BG)

        for row_idx, (feat_name, cases) in enumerate(features.items(), start=hdr_row + 1):
            feat_func = sum(1 for tc in cases if tc.get("type", "").lower() not in UI_TYPES)
            feat_ui   = sum(1 for tc in cases if tc.get("type", "").lower() in UI_TYPES)
            by_p      = {"High": 0, "Medium": 0, "Low": 0}
            for tc in cases:
                p = tc.get("priority", "Medium")
                if p in by_p:
                    by_p[p] += 1
            ws.cell(row=row_idx, column=1, value=feat_name)
            ws.cell(row=row_idx, column=2, value=len(cases))
            ws.cell(row=row_idx, column=3, value=feat_func)
            ws.cell(row=row_idx, column=4, value=feat_ui)
            ws.cell(row=row_idx, column=5, value=by_p["High"])
            ws.cell(row=row_idx, column=6, value=by_p["Medium"])
            ws.cell(row=row_idx, column=7, value=by_p["Low"])

        for col in range(1, 8):
            ws.column_dimensions[get_column_letter(col)].width = 22


# ── Helpers ──────────────────────────────────────────────────────────

# (column index → usable character width for wrapping estimation)
_COL_CHAR_WIDTHS = {
    2: 40,   # Title
    3: 30,   # Precondition
    4: 50,   # Steps
    5: 40,   # Expected Result
}
_PTS_PER_LINE = 15   # height in Excel pts per line of 10pt Calibri


def _estimate_row_height(tc: dict) -> float:
    """
    Calculate row height by estimating how many lines each text column
    needs when wrapped, then returning max_lines * pts_per_line.

    Replaces the old fixed/steps-only calculation which caused text to
    be hidden in Precondition, Expected Result and Title columns.
    """
    field_map = {
        2: tc.get("title", ""),
        3: tc.get("precondition", ""),
        4: tc.get("steps", ""),
        5: tc.get("expected_result", ""),
    }
    max_lines = 1
    for col_idx, text in field_map.items():
        if not text:
            continue
        char_width = _COL_CHAR_WIDTHS[col_idx]
        lines = 0
        for segment in str(text).split("\n"):
            # Each segment wraps based on character width
            lines += max(1, math.ceil(len(segment) / char_width))
        max_lines = max(max_lines, lines)

    # Min 30pts (2 lines), no upper cap — let content breathe
    return max(30, max_lines * _PTS_PER_LINE)


def _thin_border() -> Border:
    side = Side(style="thin", color="BFBFBF")
    return Border(left=side, right=side, top=side, bottom=side)
