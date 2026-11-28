"""Printable GST tax invoice as PDF bytes (ReportLab)."""

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import config
from database.models import Invoice
from services.gst import amount_in_words

# ReportLab's built-in fonts have no ₹ glyph, so PDFs use "Rs."
_CURRENCY = "Rs."


def _amount(value) -> str:
    return f"{_CURRENCY} {float(value or 0):,.2f}"


def _pct(rate) -> str:
    return f"{float(rate) * 100:g}%"


def build_invoice_pdf(invoice: Invoice) -> bytes:
    cfg = config.app_config
    styles = getSampleStyleSheet()
    order = invoice.service_order
    customer = invoice.customer

    story = [
        Paragraph(cfg.COMPANY_NAME, styles["Title"]),
        Paragraph(
            f"{cfg.COMPANY_ADDRESS} · {cfg.COMPANY_PHONE} · {cfg.COMPANY_EMAIL}<br/>"
            f"<b>GSTIN:</b> {cfg.COMPANY_GSTIN}",
            styles["Normal"],
        ),
        Spacer(1, 6 * mm),
        Paragraph(f"<b>TAX INVOICE {invoice.invoice_number}</b>", styles["Heading2"]),
        Paragraph(
            f"Date: {invoice.created_at:%d %b %Y} &nbsp;&nbsp; Due: {invoice.due_date or '-'}"
            f" &nbsp;&nbsp; Place of supply: {invoice.place_of_supply or cfg.COMPANY_STATE_CODE}"
            f" &nbsp;&nbsp; Status: {invoice.status.upper()}",
            styles["Normal"],
        ),
        Spacer(1, 4 * mm),
        Paragraph(f"<b>Bill to:</b> {customer.name if customer else '-'}", styles["Normal"]),
    ]
    if invoice.customer_gstin:
        story.append(Paragraph(f"<b>GSTIN:</b> {invoice.customer_gstin}", styles["Normal"]))
    if customer and (customer.phone or customer.address):
        story.append(
            Paragraph(f"{customer.phone or ''} {customer.address or ''}", styles["Normal"])
        )
    if order and order.vehicle:
        v = order.vehicle
        story.append(
            Paragraph(
                f"<b>Vehicle:</b> {v.display_name} ({v.license_plate or 'no plate'}) · "
                f"Work order {order.order_number}",
                styles["Normal"],
            )
        )
    story.append(Spacer(1, 6 * mm))

    rows = [["Description", "HSN/SAC", "Qty", "Rate", "GST", "Amount"]]
    if order:
        rows += [
            [
                i.description or "Labour",
                (i.service_type.sac_code if i.service_type else None) or "9987",
                f"{float(i.labor_hours or 0):g} h",
                _amount(i.labor_rate),
                _pct(i.gst_rate),
                _amount(i.labor_cost),
            ]
            for i in order.service_items
        ]
        rows += [
            [
                f"{p.part.name} ({p.part.sku})",
                p.part.hsn_code or "-",
                str(p.quantity),
                _amount(p.unit_price),
                _pct(p.gst_rate),
                _amount(p.total_price),
            ]
            for p in order.order_parts
        ]
    totals = [
        ("Subtotal", _amount(invoice.subtotal)),
        ("Discount", f"- {_amount(invoice.discount_amount)}"),
        ("Taxable value", _amount((invoice.subtotal or 0) - (invoice.discount_amount or 0))),
    ]
    if invoice.igst_amount:
        totals.append(("IGST", _amount(invoice.igst_amount)))
    else:
        totals += [("CGST", _amount(invoice.cgst_amount)), ("SGST", _amount(invoice.sgst_amount))]
    totals += [
        ("TOTAL", _amount(invoice.total_amount)),
        ("Paid", _amount(invoice.amount_paid)),
        ("Balance due", _amount(invoice.balance_due)),
    ]
    rows += [["", "", "", "", label, value] for label, value in totals]
    total_row = len(rows) - 3

    table = Table(rows, colWidths=[62 * mm, 20 * mm, 14 * mm, 28 * mm, 26 * mm, 30 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d97757")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -len(totals) - 1), 0.25, colors.grey),
                ("FONTNAME", (4, total_row), (-1, total_row), "Helvetica-Bold"),
            ]
        )
    )
    story += [
        table,
        Spacer(1, 4 * mm),
        Paragraph(
            f"<b>Amount in words:</b> {amount_in_words(invoice.total_amount)}", styles["Normal"]
        ),
        Spacer(1, 8 * mm),
        Paragraph(
            "This is a computer-generated invoice. Thank you for your business!", styles["Italic"]
        ),
    ]

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, title=invoice.invoice_number).build(story)
    return buffer.getvalue()
