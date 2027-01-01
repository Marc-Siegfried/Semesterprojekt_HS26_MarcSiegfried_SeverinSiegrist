"""Schreibt die berechneten Ergebnisse ausgewählter Varianten nach Excel und PDF."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from io import BytesIO
import re
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from Cost_calculator import LUMP_SUMS, CostResult, Position, PositionCost, Status


# Gleiche Farben wie die Oberfläche.
INK = "262A1E"
OLIVE = "6B7445"
OLIVE_DARK = "545C35"
MUTED = "686255"
PALE = "F2F4EA"
ACTIVE = "DCE2C8"
EDGE = "D3D9C1"
GREEN = "5E8C3A"
ORANGE = "E08A1E"
MONEY_FORMAT = '#,##0.00 "CHF"'
PRICE_FORMAT = '#,##0.00######## "CHF"'


@dataclass(frozen=True)
class ExportVariant:
    name: str
    result: CostResult
    materials: Mapping[Position, str]
    special_positions: frozenset[Position] = frozenset()


def _partial_status(variant: ExportVariant) -> str:
    return "Vollständig" if variant.result.status == Status.COMPLETE else "Zwischensumme, unvollständig"


def _position_status(item: PositionCost, variant: ExportVariant) -> str:
    status = item.status.value
    if item.quantity_incomplete and item.status == Status.OPEN:
        status += " / Menge unvollständig"
    if item.position in variant.special_positions:
        status += " / Sonderpreis"
    return status


def _money(value: Decimal | None, *, unit_price: bool = False) -> str:
    if value is None:
        return "-"
    if not unit_price:
        return f"{value:,.2f}".replace(",", "’")
    whole, _, fraction = format(value, ",f").partition(".")
    return whole.replace(",", "’") + "." + fraction.rstrip("0").ljust(2, "0")


def _rate(value: Decimal) -> str:
    return f"{value.normalize():f} %"


def _quantity(item: PositionCost) -> str:
    if item.position in LUMP_SUMS:
        return "Pauschalpreis"
    if item.quantity is None:
        return "Offen"
    return format(item.quantity, ".0f" if item.unit == "Stück" else ".2f")


def _status_color(status: Status) -> str:
    return GREEN if status == Status.COMPLETE else ORANGE


def _text_cell(cell, value: str):
    cell.value = value
    cell.data_type = "s"


def _excel_value(cell, value, number_format: str | None = None):
    if isinstance(value, str):
        _text_cell(cell, value)
    else:
        cell.value = value
    if number_format:
        cell.number_format = number_format


def export_excel(variants: Sequence[ExportVariant], ifc_name: str) -> bytes:
    if not variants:
        raise ValueError("Wählt mindestens eine Variante.")
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Kostenvergleich"
    sheet.sheet_view.showGridLines = False
    last_column = 3 + 4 * len(variants)

    for row, title in ((1, "IFC-Baukostenrechner"), (2, f"Modell · {ifc_name}")):
        _text_cell(sheet.cell(row, 1), title)
    sheet["A1"].font = Font(name="Calibri", size=15, bold=True, color=OLIVE_DARK)
    sheet["A2"].font = Font(name="Calibri", size=10, color=MUTED)
    for col, (label, width) in enumerate((("Kostenposition", 22), ("Menge", 12), ("Einheit", 9)), start=1):
        _text_cell(sheet.cell(5, col), label)
        sheet.column_dimensions[get_column_letter(col)].width = width

    for row in sheet.iter_rows(min_row=4, max_row=17, max_col=last_column):
        for cell in row:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            cell.font = Font(name="Calibri", size=10, color=INK, bold=cell.row in (4, 5, 17))
            if cell.row == 4:
                cell.fill = PatternFill("solid", fgColor=PALE)
                cell.font = Font(name="Calibri", size=11, bold=True, color=OLIVE_DARK)
            elif cell.row == 5:
                cell.border = Border(bottom=Side("medium", color=OLIVE))
            elif cell.row == 17:
                cell.fill = PatternFill("solid", fgColor=ACTIVE)
                cell.border = Border(top=Side("medium", color=OLIVE))
            elif cell.row != 14:
                cell.border = Border(bottom=Side("thin", color=EDGE))

    for index, variant in enumerate(variants):
        start = 4 + index * 4
        sheet.merge_cells(start_row=4, start_column=start, end_row=4, end_column=start + 3)
        _text_cell(sheet.cell(4, start), variant.name)
        fields = (("Material / System", 20), ("Preis exkl. MwSt.", 15), ("Betrag exkl. MwSt.", 17), ("Status", 32))
        for i, (field, width) in enumerate(fields):
            _text_cell(sheet.cell(5, start + i), field)
            sheet.column_dimensions[get_column_letter(start + i)].width = width

        def status(row: int, state: Status, label: str):
            cell = sheet.cell(row, start + 3)
            _text_cell(cell, f"■ {label}")
            cell.font = Font(name="Calibri", size=10, color=_status_color(state), bold=row == 17)
            cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)

        for row, item in enumerate(variant.result.positions, start=6):
            _excel_value(sheet.cell(row, start), variant.materials.get(item.position))
            _excel_value(sheet.cell(row, start + 1), item.unit_price, PRICE_FORMAT)
            _excel_value(sheet.cell(row, start + 2), item.net, MONEY_FORMAT)
            status(row, item.status, _position_status(item, variant))

        result = variant.result
        for row, value in ((15, result.net), (16, result.vat), (17, result.gross)):
            _excel_value(sheet.cell(row, start + 2), value, MONEY_FORMAT)
        _excel_value(sheet.cell(16, start + 1), result.vat_rate / 100, "0.0#######%")
        status(17, result.status, _partial_status(variant))
        sheet.cell(5, start + 3).alignment = Alignment(vertical="center", indent=1)
        for row in range(5, 18):
            for col in (start + 1, start + 2):
                sheet.cell(row, col).alignment = Alignment(horizontal="right", vertical="center", wrap_text=row == 5)

    for row, item in enumerate(variants[0].result.positions, start=6):
        _text_cell(sheet.cell(row, 1), item.position.value)
        if item.position in LUMP_SUMS:
            _text_cell(sheet.cell(row, 2), _quantity(item))
            _text_cell(sheet.cell(row, 3), "CHF")
        else:
            _excel_value(sheet.cell(row, 2), item.quantity, "0" if item.unit == "Stück" else "0.00")
            _text_cell(sheet.cell(row, 3), item.unit)
    for row in range(5, 14):
        sheet.cell(row, 2).alignment = Alignment(horizontal="right", vertical="center")
        sheet.cell(row, 3).alignment = Alignment(vertical="center", indent=1)
    for row, title in enumerate(("Total exkl. MwSt.", "MwSt.", "Total inkl. MwSt."), start=15):
        _text_cell(sheet.cell(row, 1), title)

    sheet.row_dimensions[3].height = 6
    sheet.row_dimensions[14].height = 10
    sheet.freeze_panes = "D6"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _pdf_text(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


def _pdf_status(status: Status, label: str, style: ParagraphStyle) -> Paragraph:
    mark = f'<font name="ZapfDingbats" color="#{_status_color(status)}">n</font>'
    return Paragraph(f"{mark} {escape(label)}", style)


def export_pdf(variants: Sequence[ExportVariant], ifc_name: str) -> bytes:
    if not variants:
        raise ValueError("Wählt mindestens eine Variante.")
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title="IFC-Baukostenrechner", leftMargin=36, rightMargin=36,
                                 topMargin=38, bottomMargin=38)
    available_width = document.width - 12
    available_height = document.height - 12
    ink, olive, olive_dark, muted, pale, active, edge = (
        colors.HexColor(f"#{value}") for value in (INK, OLIVE, OLIVE_DARK, MUTED, PALE, ACTIVE, EDGE))
    text = ParagraphStyle("Text", fontName="Helvetica", fontSize=7.5, leading=9, textColor=ink)
    bold = ParagraphStyle("Betont", parent=text, fontName="Helvetica-Bold")
    number = ParagraphStyle("Zahl", parent=text, alignment=TA_RIGHT)
    subtotal = ParagraphStyle("Betrag", parent=bold, alignment=TA_RIGHT)
    header = ParagraphStyle("Kopf", parent=bold, textColor=olive_dark)
    header_right = ParagraphStyle("KopfRechts", parent=header, alignment=TA_RIGHT)
    title = ParagraphStyle("Titel", parent=bold, fontSize=14, leading=17, textColor=olive_dark)
    variant_title = ParagraphStyle("Variante", parent=bold, fontSize=11, leading=14)
    meta = ParagraphStyle("Modell", parent=text, fontSize=8, leading=10, textColor=muted)
    page = []

    for index, variant in enumerate(variants):
        if index:
            page.append(PageBreak())
        labels = ("Kostenposition", "Menge", "Einheit", "Material / System", "Preis exkl. MwSt. (CHF)", "Betrag exkl. MwSt. (CHF)", "Status")
        rows = [[_pdf_text(label, header_right if col in (1, 4, 5) else header) for col, label in enumerate(labels)]]
        for item in variant.result.positions:
            rows.append([
                _pdf_text(item.position.value, text), _pdf_text(_quantity(item), number),
                _pdf_text("CHF" if item.position in LUMP_SUMS else item.unit, text),
                _pdf_text(variant.materials.get(item.position, "-"), text),
                _pdf_text(_money(item.unit_price, unit_price=True), number), _pdf_text(_money(item.net), subtotal),
                _pdf_status(item.status, _position_status(item, variant), text),
            ])
        table = Table(rows, colWidths=[available_width * part / 512 for part in (88, 64, 42, 88, 68, 68, 94)])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), pale),
            ("LINEBELOW", (0, 0), (-1, 0), 1, olive),
            ("LINEBELOW", (0, 1), (-1, -1), 0.4, edge),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        result = variant.result
        totals = [("Total exkl. MwSt.", result.net), (f"MwSt. {_rate(result.vat_rate)}", result.vat),
                  ("Total inkl. MwSt.", result.gross)]
        summary = Table([[_pdf_text(label, bold), _pdf_text("CHF " + _money(value) if value is not None else "Offen", subtotal)]
                         for label, value in totals], colWidths=[available_width * 0.65, available_width * 0.35])
        summary.setStyle(TableStyle([
            ("BACKGROUND", (0, -1), (-1, -1), active),
            ("LINEABOVE", (0, -1), (-1, -1), 1, olive),
            ("LINEBELOW", (0, 0), (-1, 0), 0.4, edge),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ]))
        body = [
            _pdf_text("IFC-Baukostenrechner", title), Spacer(1, 2), _pdf_text(f"Modell · {ifc_name}", meta),
            Spacer(1, 8), _pdf_text(variant.name, variant_title), Spacer(1, 5), table,
            Spacer(1, 12), summary, Spacer(1, 5), _pdf_status(result.status, _partial_status(variant), bold),
        ]
        page.append(KeepInFrame(available_width, available_height, body, mode="shrink"))

    document.build(page)
    return buffer.getvalue()


def export_pdf_zip(variants: Sequence[ExportVariant], ifc_name: str) -> bytes:
    """Ein PDF pro Variante. Die Nummer hält gleich lautende Dateinamen auseinander."""
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for index, variant in enumerate(variants, start=1):
            name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", variant.name)[:80].rstrip(" .")
            archive.writestr(f"{index:02d} {name}.pdf", export_pdf([variant], ifc_name))
    return buffer.getvalue()
