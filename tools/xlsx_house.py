"""House-style ("warm editorial") helpers for the kit workbooks: raw-data table sheets and an About sheet.

Raw data sheets: styled header row only (bold cream on charcoal, terracotta line under it), plain Aptos 11 charcoal body,
an Excel table (with its AutoFilter), frozen header, gridlines off, zoom 90%, landscape 1 page wide.
"""
from __future__ import annotations

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

CHARCOAL, CREAM, TERRACOTTA = "2B2A28", "FAF7F2", "B5532A"
TAUPE_LINE, GREY_BORDER = "E6DED2", "BFBFBF"
TAB_MAIN, TAB_SUMMARY = CHARCOAL, TERRACOTTA
TAB_SOURCES = ("A89F91", "D9B99B", "CFC6B8")
FONT = "Aptos"
COUNT, QUANTITY, DATE = "0", '#,##0;-#,##0;"-"', "dd mmm yyyy"
NAME_WIDTH, NUMBER_WIDTH, NOTE_WIDTH = 50, 15, 80

thin_grey = Side(style="thin", color=GREY_BORDER)
thin_taupe = Side(style="thin", color=TAUPE_LINE)
medium_terracotta = Side(style="medium", color=TERRACOTTA)


def style_header_row(ws, row: int, first_col: int, last_col: int) -> None:
    ws.row_dimensions[row].height = 26
    for col in range(first_col, last_col + 1):
        cell = ws.cell(row=row, column=col)
        cell.font = Font(name=FONT, size=11, bold=True, color=CREAM)
        cell.fill = PatternFill("solid", fgColor=CHARCOAL)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(left=thin_grey, right=thin_grey, top=thin_grey, bottom=medium_terracotta)


def sheet_setup(ws, tab_colour: str, freeze: str | None) -> None:
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 90
    if freeze:
        ws.freeze_panes = freeze
    ws.sheet_properties.tabColor = tab_colour
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def write_table_sheet(wb: Workbook, name: str, headers: list[str], rows: list[list], columns: dict[str, tuple],
                      tab_colour: str) -> None:
    """A raw data sheet holding one Excel table named `name`. columns: {header: (number format or None, width, wrap)}."""
    ws = wb.create_sheet(name)
    ws.append(headers)
    for row in rows:
        ws.append(list(row))
    body_font = Font(name=FONT, size=11, color=CHARCOAL)
    for col_idx, header in enumerate(headers, start=1):
        number_format, width, wrap = columns[header]
        ws.column_dimensions[get_column_letter(col_idx)].width = width
        for row_idx in range(2, len(rows) + 2):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.font = body_font
            cell.alignment = Alignment(vertical="top", wrap_text=wrap)
            if number_format:
                cell.number_format = number_format
    style_header_row(ws, 1, 1, len(headers))
    table = Table(displayName=name, ref=f"A1:{get_column_letter(len(headers))}{max(len(rows), 1) + 1}")
    table.tableStyleInfo = TableStyleInfo(name=None, showFirstColumn=False, showLastColumn=False,
                                          showRowStripes=False, showColumnStripes=False)
    ws.add_table(table)
    sheet_setup(ws, tab_colour, "A2")
    ws.print_title_rows = "1:1"


def write_about_sheet(ws, title: str, blocks: list[tuple[str, list[str], list[list]]], widths: tuple[float, ...]) -> None:
    """Title in A1, then one small table per block (section heading in terracotta, a blank row between blocks)."""
    last_col = max(len(header) for _, header, _ in blocks)
    for row in ws.iter_rows(min_row=1, max_row=3 + sum(len(rows) + 3 for _, _, rows in blocks), min_col=1, max_col=last_col):
        for cell in row:
            cell.font = Font(name=FONT, size=11, color=CHARCOAL)
    ws["A1"] = title
    ws["A1"].font = Font(name=FONT, size=20, bold=True, color=CHARCOAL)
    ws.row_dimensions[1].height = 32
    row = 3
    for heading, header, rows in blocks:
        ws.cell(row=row, column=1, value=heading).font = Font(name=FONT, size=13, bold=True, color=TERRACOTTA)
        for col, text in enumerate(header, start=1):
            ws.cell(row=row + 1, column=col, value=text)
        style_header_row(ws, row + 1, 1, len(header))
        for offset, values in enumerate(rows, start=2):
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row=row + offset, column=col, value=value)
                cell.font = Font(name=FONT, size=11, color=CHARCOAL)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                cell.border = Border(top=thin_taupe, bottom=thin_taupe)
                if isinstance(value, int) and not isinstance(value, bool):
                    cell.number_format = QUANTITY
        row += len(rows) + 3
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    sheet_setup(ws, TAB_MAIN, None)
