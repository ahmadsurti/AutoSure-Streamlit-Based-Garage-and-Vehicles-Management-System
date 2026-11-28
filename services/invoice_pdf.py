"""Printable GST invoice as PDF bytes (ReportLab)."""

from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

import config
from database.models import Invoice

# ReportLab's built-in fonts have no ₹ glyph, so PDFs use "Rs."
_CURRENCY = "Rs."


def _amount(value) -> str:
    return f"{_CURRENCY} {float(value or 0):,.2f}"


def build_invoice_pdf(invoice: Invoice) -> bytes:
    cfg = config.app_config
    styles = getSampleStyleSheet()
    order = invoice.service_order
    customer = invoice.customer

    story = [
        Paragraph(cfg.COMPANY_NAME, styles["Title"]),
        Paragraph(
            f"{cfg.COMPANY_ADDRESS} · {cfg.COMPANY_PHONE} · {cfg.COMPANY_EMAIL}", styles["Normal"]
        ),
        Spacer(1, 8 * mm),
        Paragraph(f"<b>TAX INVOICE {invoice.invoice_number}</b>", styles["Heading2"]),
        Paragraph(
            f"Date: {invoice.created_at:%d %b %Y} &nbsp;&nbsp; Due: {invoice.due_date or '-'}"
            f" &nbsp;&nbsp; Status: {invoice.status.upper()}",
            styles["Normal"],
        ),
        Spacer(1, 4 * mm),
        Paragraph(f"<b>Bill to:</b> {customer.name if customer else '-'}", styles["Normal"]),
    ]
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

    rows = [["Description", "Qty", "Rate", "Amount"]]
    if order:
        rows += [
            [
                i.description or "Labour",
                f"{float(i.labor_hours or 0):g} h",
                _amount(i.labor_rate),
                _amount(i.labor_cost),
            ]
            for i in order.service_items
        ]
        rows += [
            [
                f"{p.part.name} ({p.part.sku})",
                str(p.quantity),
                _amount(p.unit_price),
                _amount(p.total_price),
            ]
            for p in order.order_parts
        ]
    rows += [
        ["", "", "Subtotal", _amount(invoice.subtotal)],
        ["", "", f"{cfg.TAX_NAME} {float(invoice.tax_rate) * 100:g}%", _amount(invoice.tax_amount)],
        ["", "", "Discount", f"- {_amount(invoice.discount_amount)}"],
        ["", "", "TOTAL", _amount(invoice.total_amount)],
        ["", "", "Paid", _amount(invoice.amount_paid)],
        ["", "", "Balance due", _amount(invoice.balance_due)],
    ]
    table = Table(rows, colWidths=[90 * mm, 20 * mm, 35 * mm, 35 * mm])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#d97757")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("LINEBELOW", (0, 0), (-1, -7), 0.25, colors.grey),
                ("FONTNAME", (2, -3), (-1, -3), "Helvetica-Bold"),
            ]
        )
    )
    story += [
        table,
        Spacer(1, 10 * mm),
        Paragraph("Thank you for your business!", styles["Italic"]),
    ]

    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, title=invoice.invoice_number).build(story)
    return buffer.getvalue()
