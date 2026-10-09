"""Line amounts and document totals: net = quantity × unit price (to the cent), tax per line and component.

Every priced document (purchase order, bill, customer order, invoice) stores the result per line, so a
later rate change never alters a document already written.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from wms_common.errors import ProblemError

from .common import money
from .tax import LineTax, Place, Regime, line_tax, summarize
from .tenant_settings import Profile


@dataclass(frozen=True)
class Priced:
    net: Decimal
    tax: LineTax

    def columns(self) -> dict[str, Any]:
        return {
            "net_amount": self.net,
            "tax_rate": self.tax.rate,
            "tax_amount": self.tax.amount,
            "taxes": self.tax.dump(),
        }


def price(
    regime: Regime,
    place: Place | None,
    on: date,
    quantity: Decimal,
    unit_price: Decimal,
    category: str | None,
) -> Priced:
    net = money(quantity * unit_price)
    return Priced(net, line_tax(regime, category, net, on, place))


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    tax_total: Decimal
    taxes: list[dict[str, str]]

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax_total

    def columns(self) -> dict[str, Any]:
        return {
            "subtotal": self.subtotal,
            "tax_total": self.tax_total,
            "total": self.total,
            "taxes": self.taxes,
        }


def totals(lines: list[Priced]) -> Totals:
    return Totals(
        subtotal=sum((p.net for p in lines), Decimal(0)),
        tax_total=sum((p.tax.amount for p in lines), Decimal(0)),
        taxes=summarize([p.tax.dump() for p in lines]),
    )


def currency_and_rate(
    profile: Profile, currency: str | None, rate: Decimal | None, party_currency: str | None
) -> tuple[str, Decimal]:
    """The document currency (given, else the party's, else the base) and its rate to the base currency."""
    chosen = currency or party_currency or profile.base_currency
    if chosen == profile.base_currency:
        return chosen, Decimal(1)
    if rate is None:
        raise ProblemError(
            f"Give the exchange rate from {chosen} to {profile.base_currency}",
            status=422,
            code="EXCHANGE_RATE_REQUIRED",
            extras={"currency": chosen, "base_currency": profile.base_currency},
        )
    return chosen, rate
