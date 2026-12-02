"""Synthetic invoice PDF generator used by the demo, the dataset and the tests.

Everything is deterministic given the spec, so the evaluation dataset is
reproducible. Layouts deliberately vary: the point of the exercise is to see
where the extractor fails, not to produce beautiful invoices.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import pymupdf

PAGE_WIDTH = 595
PAGE_HEIGHT = 842
RIGHT = PAGE_WIDTH - 50
LEFT = 50
BOTTOM = PAGE_HEIGHT - 50


def es(value: Decimal | None) -> str:
    if value is None:
        return ""
    text = f"{value:,.2f}"
    return text.replace(",", "\u0001").replace(".", ",").replace("\u0001", ".")


def es_qty(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    return text.replace(".", ",")


@dataclass(slots=True)
class ItemSpec:
    description: str
    quantity: Decimal
    unit_price: Decimal
    amount: Decimal


@dataclass(slots=True)
class TaxSpec:
    label: str
    rate: Decimal | None
    amount: Decimal


@dataclass(slots=True)
class DiscountSpec:
    label: str
    amount: Decimal


@dataclass(slots=True)
class InvoiceSpec:
    supplier: str
    cuit: str | None
    number: str
    invoice_type: str
    issue_date: date | None
    due_date: date | None
    currency: str
    address: str
    items: list[ItemSpec]
    taxes: list[TaxSpec]
    discounts: list[DiscountSpec]
    net: Decimal
    total: Decimal
    layout: str = "classic"
    total_label: str = "Total a pagar"
    omit_supplier: bool = False
    omit_cuit: bool = False
    omit_total: bool = False
    no_text: bool = False
    notes: list[str] = field(default_factory=list)


class _Writer:
    def __init__(self, document: pymupdf.Document) -> None:
        self.document = document
        self.page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
        self.y = 64.0

    def _ensure(self, needed: float = 20) -> None:
        if self.y > BOTTOM - needed:
            self.page = self.document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            self.y = 64.0

    def text(self, value: str, *, x: float = LEFT, size: float = 10, font: str = "helv") -> None:
        self._ensure(size + 6)
        self.page.insert_text((x, self.y), value, fontsize=size, fontname=font)
        self.y += size + 5

    def right(self, value: str, *, size: float = 10, font: str = "helv") -> None:
        width = pymupdf.get_text_length(value, fontname=font, fontsize=size)
        self.text(value, x=RIGHT - width, size=size, font=font)

    def pair(self, left: str, right: str | None = None, *, size: float = 10) -> None:
        self._ensure(size + 6)
        if left:
            self.page.insert_text((LEFT, self.y), left, fontsize=size, fontname="helv")
        if right:
            width = pymupdf.get_text_length(right, fontname="helv", fontsize=size)
            self.page.insert_text((RIGHT - width, self.y), right, fontsize=size, fontname="helv")
        self.y += size + 5

    def gap(self, height: float = 10) -> None:
        self.y += height


def _header(writer: _Writer, spec: InvoiceSpec) -> None:
    writer.text(spec.invoice_type.upper(), x=LEFT, size=15, font="hebo")
    writer.gap(6)
    if not spec.omit_supplier:
        writer.pair(f"Proveedor: {spec.supplier}", f"Punto de Venta: {spec.number.split('-')[0]}")
        writer.pair(f"Domicilio: {spec.address}", f"Comprobante Nro: {spec.number}")
    else:
        writer.pair("", f"Comprobante Nro: {spec.number}")
    if spec.cuit and not spec.omit_cuit:
        writer.pair(f"CUIT: {spec.cuit}", f"Tipo: {spec.invoice_type}")
    else:
        writer.pair("", f"Tipo: {spec.invoice_type}")
    if spec.issue_date:
        writer.pair("", f"Fecha de Emisión: {spec.issue_date.strftime('%d/%m/%Y')}")
    if spec.due_date:
        writer.pair("", f"Vencimiento: {spec.due_date.strftime('%d/%m/%Y')}")
    writer.pair("", f"Moneda: {spec.currency}")
    writer.gap(10)


def _table(writer: _Writer, spec: InvoiceSpec) -> None:
    if spec.layout == "pipe":
        writer.text("| Descripción                | Cant. |    P. Unit. |      Importe |", font="cour", size=9)
        for item in spec.items:
            writer.text(
                f"| {item.description[:26]:<26} | {es_qty(item.quantity):>5} "
                f"| {es(item.unit_price):>11} | {es(item.amount):>12} |",
                font="cour",
                size=9,
            )
        writer.gap(10)
        return

    writer.text(
        f"{'Descripción':<28} {'Cant.':>5} {'P. Unit.':>14} {'Importe':>14}",
        font="cour",
        size=9,
    )
    for item in spec.items:
        writer.text(
            f"{item.description[:27]:<28} {es_qty(item.quantity):>5} "
            f"{es(item.unit_price):>14} {es(item.amount):>14}",
            font="cour",
            size=9,
        )
    writer.gap(12)


def _totals(writer: _Writer, spec: InvoiceSpec) -> None:
    if spec.layout == "receipt":
        for tax in spec.taxes:
            rate = f" {es_qty(tax.rate)}%" if tax.rate is not None else ""
            writer.right(f"{tax.label}{rate}: {es(tax.amount)}")
        if not spec.omit_total:
            writer.right(f"{spec.total_label.upper()}: {es(spec.total)}", size=12)
        return

    writer.right(f"Neto: {es(spec.net)}")
    for tax in spec.taxes:
        rate = f" {es_qty(tax.rate)}%" if tax.rate is not None else ""
        writer.right(f"{tax.label}{rate}: {es(tax.amount)}")
    for discount in spec.discounts:
        writer.right(f"{discount.label}: {es(discount.amount)}")
    if not spec.omit_total:
        writer.right(f"{spec.total_label}: {es(spec.total)}", size=12)


def render_invoice(spec: InvoiceSpec) -> bytes:
    document = pymupdf.open()
    try:
        if spec.no_text:
            page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
            page.draw_rect(pymupdf.Rect(60, 60, 535, 300), color=(0.2, 0.2, 0.2), width=1)
            for index in range(6):
                page.draw_rect(
                    pymupdf.Rect(80, 110 + index * 28, 500, 128 + index * 28),
                    color=(0.6, 0.6, 0.6),
                    width=0.6,
                )
            page.draw_line(pymupdf.Point(80, 340), pymupdf.Point(500, 340), width=0.8)
            return document.tobytes()

        writer = _Writer(document)
        _header(writer, spec)
        if spec.layout == "noise":
            writer.text("Promoción válida para el próximo vencimiento. Consulte condiciones.", size=9)
        _table(writer, spec)
        for note in spec.notes:
            writer.text(note, size=9)
        writer.gap(6)
        _totals(writer, spec)
        if spec.layout != "receipt":
            writer.gap(14)
            writer.text("CAE: 71234567890123 · Vto. CAE: 30/03/2024", size=8)
        writer.gap(18)
        writer.text("Documento sintético generado para evaluación. Sin validez fiscal.", size=8)
        return document.tobytes()
    finally:
        document.close()
