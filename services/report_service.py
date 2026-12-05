"""یک مجموعه داده مشترک برای پیش‌نمایش چاپ، PDF و Excel."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime
from html import escape
from io import BytesIO
from pathlib import Path

import jdatetime
from openpyxl import Workbook
from openpyxl.drawing.image import Image
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PyQt6.QtCore import QMarginsF, Qt
from PyQt6.QtGui import QPageLayout, QPageSize, QTextDocument, QTextOption, QTextTable
from PyQt6.QtPrintSupport import QPrinter

from services.organization import FIELDS, Organization
from core.fonts import app_font, font_family
from core.presentation import DECIMAL_FORMAT, INTEGER_FORMAT, MONEY_FORMAT, fa_number, fa_text


@dataclass
class Report:
    title: str
    fiscal_year: int
    headers: list[str]
    kinds: list[str]
    rows: list[list]
    organization: Organization | None = None
    context: str = ""
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = jdatetime.datetime.fromgregorian(datetime=datetime.now()).strftime("%Y/%m/%d %H:%M")

    def totals(self) -> list:
        return [sum(row[i] or 0 for row in self.rows)
                if kind == "money" and any(row[i] is not None for row in self.rows) else None
                for i, kind in enumerate(self.kinds)]


def format_value(value, kind: str) -> str:
    if value is None:
        return ""
    if kind == "money":
        return fa_number(value, decimals=0, grouped=True)
    if kind in ("rate", "int"):
        return fa_number(value)
    return fa_text(value)


def _text(value) -> str:
    return escape(fa_text(value)).replace("\n", "<br>")


def report_html(report: Report) -> str:
    parts = ['<html><head><meta charset="utf-8"></head><body dir="rtl">']
    org = report.organization
    if org:
        if org.logo:
            encoded = base64.b64encode(org.logo).decode("ascii")
            parts.append(f'<p align="right"><img src="data:image/png;base64,{encoded}" width="80" height="80"></p>')
        if org.name:
            parts.append(f'<h2 align="center">{_text(org.name)}</h2>')
        details = [f"{label}: \u200e{_text(getattr(org, key))}\u200e" for key, label in FIELDS
                   if key not in ("name", "report_note") and getattr(org, key)]
        if details:
            parts.append('<p align="right">' + ' &nbsp; | &nbsp; '.join(details) + '</p>')
    parts.append(f'<h3 align="center">{_text(report.title)}</h3>')
    parts.append(f'<p align="right">سال مالی: {fa_number(report.fiscal_year)} | تاریخ تهیه: {fa_text(report.created_at)} '
                 f'| تعداد ردیف: {fa_number(len(report.rows))}<br>{_text(report.context)} | مبالغ به ریال</p>')
    parts.append('<table dir="rtl" width="100%" border="1" cellspacing="0" cellpadding="4">'
                 '<thead><tr bgcolor="#dce6f1">')
    # QTextDocument سلول‌های HTML را از چپ می‌چیند؛ ترتیب بصری را معکوس می‌کنیم.
    parts.extend(f'<th>{_text(h)}</th>' for h in reversed(report.headers))
    parts.append('</tr></thead><tbody>')
    for index, row in enumerate(report.rows):
        color = '#f3f6fa' if index % 2 else '#ffffff'
        parts.append(f'<tr bgcolor="{color}">')
        for value, kind in reversed(list(zip(row, report.kinds))):
            parts.append(f'<td align="center">{_text(format_value(value, kind))}</td>')
        parts.append('</tr>')
    totals = report.totals()
    if report.rows and any(kind == "money" for kind in report.kinds):
        # عنوان جمع در ردیف جداست تا جمع نخستین ستون عددی هم حفظ شود.
        parts.append(f'<tr bgcolor="#dce6f1"><td colspan="{len(report.headers)}"><b>جمع مبالغ</b></td></tr><tr>')
        parts.extend(f'<td align="center"><b>{_text(format_value(v, k))}</b></td>'
                     for v, k in reversed(list(zip(totals, report.kinds))))
        parts.append('</tr>')
    parts.append('</tbody></table>')
    if org and org.report_note:
        parts.append(f'<p align="right">{_text(org.report_note)}</p>')
    parts.append('</body></html>')
    return ''.join(parts)


def configure_printer(printer: QPrinter, columns: int) -> None:
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A3 if columns > 10 else QPageSize.PageSizeId.A4))
    printer.setPageOrientation(QPageLayout.Orientation.Landscape if columns > 5 else QPageLayout.Orientation.Portrait)
    printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)


def create_document(report: Report) -> QTextDocument:
    doc = QTextDocument()
    doc.setDefaultFont(app_font(10 if len(report.headers) > 10 else 12))
    option = QTextOption()
    option.setTextDirection(Qt.LayoutDirection.RightToLeft)
    doc.setDefaultTextOption(option)
    doc.setHtml(report_html(report))
    for frame in doc.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            table_format = frame.format()
            table_format.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            frame.setFormat(table_format)
    return doc


def print_report(report: Report, printer: QPrinter) -> None:
    doc = create_document(report)
    doc.print(printer)


def export_pdf(path: str | Path, report: Report) -> None:
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    configure_printer(printer, len(report.headers))
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(path))
    printer.setDocName(report.title)
    print_report(report, printer)
    if not Path(path).is_file() or Path(path).stat().st_size == 0:
        raise OSError("فایل پی‌دی‌اف ساخته نشد؛ مسیر ذخیره را بررسی کنید.")


def _literal(cell, value) -> None:
    cell.value = fa_text(value) if isinstance(value, str) else value
    if isinstance(value, str):
        cell.data_type = "s"  # متن کاربر نباید به فرمول Excel تبدیل شود.


def export_excel(path: str | Path, report: Report) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "گزارش"
    ws.sheet_view.rightToLeft = True
    count = len(report.headers)
    row_index = 1

    def banner(text, bold=False):
        nonlocal row_index
        if count > 1:
            ws.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=count)
        cell = ws.cell(row_index, 1)
        _literal(cell, text)
        cell.font = Font(name=font_family(), bold=bold, size=16 if bold else 13)
        cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        ws.row_dimensions[row_index].height = max(28, 22 * (str(text).count('\n') + 1))
        row_index += 1

    org = report.organization
    if org:
        if org.logo:
            logo = Image(BytesIO(org.logo))
            logo.width = logo.height = 80
            ws.add_image(logo, "A1")
            ws.row_dimensions[1].height = 65
            row_index = 2
        for key, label in FIELDS:
            if key != "report_note" and getattr(org, key):
                banner(f"{label}: {getattr(org, key)}", key == "name")
    banner(report.title, True)
    banner(f"سال مالی: {report.fiscal_year} | تاریخ تهیه: {report.created_at} | تعداد ردیف: {len(report.rows)}")
    banner(report.context + " | مبالغ به ریال")
    header_row = row_index
    for i, header in enumerate(report.headers, 1):
        _literal(ws.cell(header_row, i), header)
    ws.row_dimensions[header_row].height = 48
    first_data = header_row + 1
    for r, values in enumerate(report.rows, first_data):
        for c, value in enumerate(values, 1):
            _literal(ws.cell(r, c), value)
    last_data = header_row + len(report.rows)
    last_row = last_data
    if report.rows and "money" in report.kinds:
        last_row += 1
        ws.merge_cells(start_row=last_row, start_column=1, end_row=last_row, end_column=count)
        ws.cell(last_row, 1, "جمع مبالغ")
        last_row += 1
        for c, value in enumerate(report.totals(), 1):
            ws.cell(last_row, c, value)
    thin = Side(style="thin", color="B7B7B7")
    for r in range(header_row, last_row + 1):
        for c, kind in enumerate(report.kinds, 1):
            cell = ws.cell(r, c)
            cell.font = Font(name=font_family(), size=13, bold=r == header_row or r > last_data,
                             color="FFFFFF" if r == header_row else "000000")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
            if r == header_row or r > last_data:
                cell.fill = PatternFill("solid", fgColor="1F4E78" if r == header_row else "DDEBF7")
            if r > header_row:
                cell.number_format = MONEY_FORMAT if kind == "money" else DECIMAL_FORMAT if kind == "rate" else INTEGER_FORMAT if kind == "int" else "General"
        if r != header_row:
            ws.row_dimensions[r].height = 28
    for c, header in enumerate(report.headers, 1):
        width = max([len(header)] + [len(format_value(row[c - 1], report.kinds[c - 1])) for row in report.rows])
        ws.column_dimensions[get_column_letter(c)].width = min(42, max(14, width + 3))
    ws.freeze_panes = f"A{first_data}"
    ws.auto_filter.ref = f"A{header_row}:{get_column_letter(count)}{last_data}"
    ws.print_title_rows = f"{header_row}:{header_row}"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape" if count > 5 else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3 if count > 10 else ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.oddFooter.center.text = "صفحه &P از &N"
    if org and org.report_note:
        row_index = last_row + 2
        banner(org.report_note)
        last_row = row_index - 1
    ws.print_area = f"A1:{get_column_letter(count)}{last_row}"
    wb.save(path)
