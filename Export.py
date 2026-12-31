"""Schreibt die berechneten Ergebnisse ausgewählter Varianten nach Excel und PDF."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from html import escape
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from Cost_calculator import CostResult, Position, PositionCost, Status


NAVY = "17334B"
MUTED = "476077"
PALE = "ECF3F8"
AMBER = "FFF1D4"
EDGE = "D9E5EE"
MONEY_FORMAT = '#,##0.00 "CHF"'
PRICE_FORMAT = '#,##0.00######## "CHF"'


@dataclass(frozen=True)
class ExportVariant:
    name: str
    result: CostResult
    materials: Mapping[Position, str]
    special_positions: frozenset[Position] = frozenset()


def _partial_status(variant: ExportVariant) -> str:
    return "Vollständig" if variant.result.status == Status.COMPLETE else "Unvollständige Zwischensumme"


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
    if item.position == Position.LAND:
        return "Pauschal"
    if item.quantity is None:
        return "Offen"
    return format(item.quantity, ".0f" if item.unit == "Stück" else ".2f")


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

    for row, title in ((1, "IFC-Kostenrechner"), (2, f"Modell · {ifc_name}")):
        sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_column)
        _text_cell(sheet.cell(row, 1), title)
    sheet["A1"].font = Font(name="Calibri", size=22, bold=True, color=NAVY)
    sheet["A2"].font = Font(name="Calibri", size=11, color=MUTED)
    sheet.row_dimensions[1].height = 32
    sheet.row_dimensions[2].height = 20
    for col, label in enumerate(("Kostenposition", "Menge", "Einheit"), start=1):
        _text_cell(sheet.cell(5, col), label)
    for col, width in enumerate((25, 12, 12), start=1):
        sheet.column_dimensions[get_column_letter(col)].width = width

    for index, variant in enumerate(variants):
        start = 4 + index * 4
        sheet.merge_cells(start_row=4, start_column=start, end_row=4, end_column=start + 3)
        _text_cell(sheet.cell(4, start), variant.name)
        fields = ("Material / System", "Einheitspreis netto", "Positionskosten netto", "Status")
        for i, (field, width) in enumerate(zip(fields, (26, 20, 21, 26), strict=True)):
            _text_cell(sheet.cell(5, start + i), field)
            sheet.column_dimensions[get_column_letter(start + i)].width = width

        for row, item in enumerate(variant.result.positions, start=6):
            _excel_value(sheet.cell(row, start), variant.materials.get(item.position))
            _excel_value(sheet.cell(row, start + 1), item.unit_price, PRICE_FORMAT)
            _excel_value(sheet.cell(row, start + 2), item.net, MONEY_FORMAT)
            status_cell = sheet.cell(row, start + 3)
            _text_cell(status_cell, _position_status(item, variant))
            if item.status != Status.COMPLETE:
                status_cell.fill = PatternFill("solid", fgColor=AMBER)

        result = variant.result
        for row, value in ((15, result.net), (16, result.vat), (17, result.gross)):
            _excel_value(sheet.cell(row, start + 2), value, MONEY_FORMAT)
        _excel_value(sheet.cell(16, start + 1), result.vat_rate / 100, "0.00######%")
        _text_cell(sheet.cell(18, start + 3), _partial_status(variant))
        if result.status != Status.COMPLETE:
            sheet.cell(18, start + 3).fill = PatternFill("solid", fgColor=AMBER)

    for row, item in enumerate(variants[0].result.positions, start=6):
        _text_cell(sheet.cell(row, 1), item.position.value)
        if item.position == Position.LAND:
            _text_cell(sheet.cell(row, 2), "Pauschal")
            _text_cell(sheet.cell(row, 3), "CHF")
        else:
            _excel_value(sheet.cell(row, 2), item.quantity, "0" if item.unit == "Stück" else "0.00")
            _text_cell(sheet.cell(row, 3), item.unit)
    for row, title in enumerate(("Netto", "Mehrwertsteuer", "Inkl. Mehrwertsteuer", "Status"), start=15):
        _text_cell(sheet.cell(row, 1), title)

    for row in sheet.iter_rows(min_row=4, max_row=18, max_col=last_column):
        for cell in row:
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if cell.row in (4, 5):
                cell.fill = PatternFill("solid", fgColor=NAVY if cell.row == 4 else PALE)
                cell.font = Font(name="Calibri", bold=True, color="FFFFFF" if cell.row == 4 else NAVY)
            elif cell.row >= 15 or cell.column == 1:
                cell.font = Font(name="Calibri", bold=True, color=NAVY)
    sheet.row_dimensions[4].height = 24
    sheet.row_dimensions[5].height = 25
    for row in range(6, 14):
        sheet.row_dimensions[row].height = 31
    sheet.row_dimensions[18].height = 27
    sheet.freeze_panes = "D6"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _pdf_text(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


def export_pdf(variants: Sequence[ExportVariant], ifc_name: str) -> bytes:
    if not variants:
        raise ValueError("Wählt mindestens eine Variante.")
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title="IFC-Kostenrechner", leftMargin=36, rightMargin=36,
                                 topMargin=38, bottomMargin=38)
    available_width = document.width - 12
    available_height = document.height - 12
    navy, muted, pale, edge = (colors.HexColor(f"#{value}") for value in (NAVY, MUTED, PALE, EDGE))
    text = ParagraphStyle("Text", fontName="Helvetica", fontSize=8, leading=10, textColor=navy)
    bold = ParagraphStyle("Betont", parent=text, fontName="Helvetica-Bold")
    number = ParagraphStyle("Zahl", parent=text, alignment=TA_RIGHT)
    subtotal = ParagraphStyle("Betrag", parent=bold, alignment=TA_RIGHT)
    header = ParagraphStyle("Kopf", parent=bold, textColor=colors.white, fontSize=7.5)
    title = ParagraphStyle("Titel", parent=bold, fontSize=23, leading=28)
    variant_title = ParagraphStyle("Variante", parent=bold, fontSize=15, leading=19)
    meta = ParagraphStyle("Modell", parent=text, fontSize=9, leading=12, textColor=muted)
    page = []

    for index, variant in enumerate(variants):
        if index:
            page.append(PageBreak())
        labels = ("Kostenposition", "Menge", "Einheit", "Material / System", "Preis netto (CHF)", "Betrag netto (CHF)", "Status")
        rows = [[_pdf_text(label, header) for label in labels]]
        for item in variant.result.positions:
            rows.append([
                _pdf_text(item.position.value, bold), _pdf_text(_quantity(item), number),
                _pdf_text("CHF" if item.position == Position.LAND else item.unit, text),
                _pdf_text(variant.materials.get(item.position, "-"), text),
                _pdf_text(_money(item.unit_price, unit_price=True), number), _pdf_text(_money(item.net), subtotal),
                _pdf_text(_position_status(item, variant), text),
            ])
        table = Table(rows, colWidths=[available_width * part / 512 for part in (91, 47, 44, 95, 68, 70, 97)])
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, pale]),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, edge),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 8),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        result = variant.result
        totals = [("Netto", result.net), (f"Mehrwertsteuer ({_rate(result.vat_rate)})", result.vat),
                  ("Inkl. Mehrwertsteuer", result.gross)]
        summary = Table([[_pdf_text(label, bold), _pdf_text("CHF " + _money(value) if value is not None else "Offen", subtotal)]
                         for label, value in totals], colWidths=[available_width * 0.65, available_width * 0.35])
        summary.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), pale),
            ("LINEABOVE", (0, -1), (-1, -1), 0.6, edge),
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]))
        body = [
            _pdf_text("IFC-Kostenrechner", title), Spacer(1, 6), _pdf_text(variant.name, variant_title),
            Spacer(1, 6), _pdf_text(f"Modell · {ifc_name}", meta), Spacer(1, 15), table,
            Spacer(1, 14), summary, Spacer(1, 8), _pdf_text(_partial_status(variant), bold),
        ]
        page.append(KeepInFrame(available_width, available_height, body, mode="shrink"))

    document.build(page)
    return buffer.getvalue()
