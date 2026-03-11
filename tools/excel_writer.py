"""
ExcelWriter — exports QA test cases to a formatted Excel file.
"""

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
}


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
        wb = openpyxl.Workbook()
        ws_all = wb.active
        ws_all.title = "All Test Cases"

        self._write_sheet(ws_all, test_cases)

        # One extra sheet per feature
        features: Dict[str, List[dict]] = {}
        for tc in test_cases:
            feat = tc.get("feature", "General")
            features.setdefault(feat, []).append(tc)

        for feat_name, feat_cases in features.items():
            safe_name = feat_name[:30].replace("/", "-").replace("\\", "-")
            ws = wb.create_sheet(title=safe_name)
            self._write_sheet(ws, feat_cases, sheet_title=feat_name)

        # Summary sheet
        self._write_summary(wb, test_cases, features)

        wb.save(self.output_path)
        console.print(f"  [green]✓[/] Excel saved: [bold]{self.output_path}[/]")
        return str(self.output_path)

    def output_exists(self) -> bool:
        return self.output_path.exists()

    # ------------------------------------------------------------------
    # Sheet builders
    # ------------------------------------------------------------------

    def _write_sheet(
        self,
        ws,
        test_cases: List[dict],
        sheet_title: Optional[str] = None,
    ) -> None:
        # ── Title row ────────────────────────────────────────────────
        title_text = sheet_title or f"{self.release_name} — QA Test Cases"
        ws.merge_cells("A1:G1")
        title_cell = ws["A1"]
        title_cell.value = title_text
        title_cell.font = Font(name="Calibri", bold=True, size=14, color=HEADER_FG)
        title_cell.fill = PatternFill("solid", fgColor=HEADER_BG)
        title_cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # ── Metadata row ─────────────────────────────────────────────
        ws["A2"] = f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}   |   " \
                   f"Total: {len(test_cases)} test cases   |   " \
                   f"Release: {self.release_name}"
        ws["A2"].font = Font(name="Calibri", italic=True, size=10, color="595959")
        ws.merge_cells("A2:G2")
        ws.row_dimensions[2].height = 18

        # ── Header row (row 3) ────────────────────────────────────────
        headers = ["#", "Title", "Precondition", "Steps", "Expected Result", "Type", "Priority"]
        col_widths = [5, 40, 30, 50, 40, 14, 12]

        for col_idx, (header, width) in enumerate(zip(headers, col_widths), start=1):
            cell = ws.cell(row=3, column=col_idx, value=header)
            cell.font = Font(name="Calibri", bold=True, color=HEADER_FG, size=11)
            cell.fill = PatternFill("solid", fgColor=HEADER_BG)
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = _thin_border()
            ws.column_dimensions[get_column_letter(col_idx)].width = width
        ws.row_dimensions[3].height = 22

        # ── Data rows ────────────────────────────────────────────────
        for row_idx, tc in enumerate(test_cases, start=1):
            excel_row = row_idx + 3
            tc_type = tc.get("type", "Positive").lower()
            priority = tc.get("priority", "Medium").lower()

            row_bg = TYPE_COLOURS.get(tc_type, "FFFFFF")

            values = [
                row_idx,
                tc.get("title", ""),
                tc.get("precondition", ""),
                tc.get("steps", ""),
                tc.get("expected_result", ""),
                tc.get("type", ""),
                tc.get("priority", ""),
            ]

            for col_idx, value in enumerate(values, start=1):
                cell = ws.cell(row=excel_row, column=col_idx, value=value)
                cell.font = Font(name="Calibri", size=10)
                cell.alignment = Alignment(
                    horizontal="left" if col_idx > 1 else "center",
                    vertical="top",
                    wrap_text=True,
                )
                cell.border = _thin_border()

                # Row background
                if col_idx < 7:
                    cell.fill = PatternFill("solid", fgColor=row_bg)

                # Priority cell colour
                if col_idx == 7:
                    p_colour = PRIORITY_COLOURS.get(priority, "FFFFFF")
                    cell.fill = PatternFill("solid", fgColor=p_colour)
                    cell.font = Font(name="Calibri", size=10, bold=True)
                    cell.alignment = Alignment(horizontal="center", vertical="top")

            ws.row_dimensions[excel_row].height = max(
                30, min(120, 15 * max(1, str(tc.get("steps", "")).count("\n") + 1))
            )

        # Freeze panes below header
        ws.freeze_panes = "A4"

        # Auto-filter on header row
        if test_cases:
            ws.auto_filter.ref = f"A3:G{len(test_cases) + 3}"

    def _write_summary(
        self,
        wb: openpyxl.Workbook,
        all_cases: List[dict],
        features: Dict[str, list],
    ) -> None:
        ws = wb.create_sheet(title="Summary", index=1)

        ws.merge_cells("A1:D1")
        ws["A1"] = "QA Test Case Summary"
        ws["A1"].font = Font(name="Calibri", bold=True, size=14, color=HEADER_FG)
        ws["A1"].fill = PatternFill("solid", fgColor=HEADER_BG)
        ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # Overall stats
        stats = [
            ("Release", self.release_name),
            ("Generated At", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ("Features Processed", len(features)),
            ("Total Test Cases", len(all_cases)),
        ]

        for row_idx, (label, value) in enumerate(stats, start=2):
            ws.cell(row=row_idx, column=1, value=label).font = Font(bold=True)
            ws.cell(row=row_idx, column=2, value=value)

        # Per-feature breakdown
        ws.cell(row=7, column=1, value="Feature Breakdown").font = Font(bold=True, size=12)
        headers = ["Feature", "Test Cases", "Critical", "High", "Medium", "Low"]
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=8, column=col_idx, value=h)
            cell.font = Font(bold=True, color=HEADER_FG)
            cell.fill = PatternFill("solid", fgColor=HEADER_BG)

        for row_idx, (feat_name, cases) in enumerate(features.items(), start=9):
            by_priority = {p: 0 for p in ("Critical", "High", "Medium", "Low")}
            for tc in cases:
                p = tc.get("priority", "Medium")
                if p in by_priority:
                    by_priority[p] += 1
            ws.cell(row=row_idx, column=1, value=feat_name)
            ws.cell(row=row_idx, column=2, value=len(cases))
            for col_idx, p in enumerate(("Critical", "High", "Medium", "Low"), 3):
                ws.cell(row=row_idx, column=col_idx, value=by_priority[p])

        for col in range(1, 7):
            ws.column_dimensions[get_column_letter(col)].width = 22


# ── Helpers ──────────────────────────────────────────────────────────

def _thin_border() -> Border:
    side = Side(style="thin", color="BFBFBF")
    return Border(left=side, right=side, top=side, bottom=side)
