"""The e-invoice schema (IRP JSON, version 1.1) of an issued sales invoice, and its e-way bill request.

The same document is sent to the portal when the integration is on and offered as a download for manual
upload when it is not. Amounts are in rupees: foreign-currency invoices are converted at their exchange rate.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from .common import Row, as_json
from .sales_invoices import lines_of
from .tenant_settings import load as load_settings
from .tenant_settings import profile as load_profile

SCHEMA_VERSION = "1.1"
CENT = Decimal("0.01")

# unit codes the portal accepts (UQC); anything else is sent as OTH (others)
UQC = {
    "EA": "NOS", "NOS": "NOS", "NO": "NOS", "PCS": "PCS", "PC": "PCS", "KG": "KGS", "KGS": "KGS",
    "G": "GMS", "GM": "GMS", "GMS": "GMS", "MG": "MGS", "T": "TON", "TON": "TON", "L": "LTR", "LTR": "LTR",
    "ML": "MLT", "KL": "KLR", "M": "MTR", "MTR": "MTR", "CM": "CMS", "KM": "KME", "M2": "SQM", "SQM": "SQM",
    "M3": "CBM", "CBM": "CBM", "BOX": "BOX", "BAG": "BAG", "BTL": "BTL", "CAN": "CAN", "CTN": "CTN",
    "DOZ": "DOZ", "DRM": "DRM", "PAC": "PAC", "PACK": "PAC", "PKT": "PAC", "ROL": "ROL", "ROLL": "ROL",
    "SET": "SET", "TBS": "TBS", "UNT": "UNT", "UNIT": "UNT", "PRS": "PRS", "PAIR": "PRS",
}  # fmt: skip

TRANSPORT_MODES = {"road": "1", "rail": "2", "air": "3", "ship": "4"}


class InvalidForPortal(ValueError):
    """The invoice lacks something the portal requires (HSN, PIN code…); fixing it needs a person."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def uqc(uom_code: str) -> str:
    return UQC.get(uom_code.upper(), "OTH")


def _money(value: Any, rate: Decimal = Decimal(1)) -> float:
    return float((Decimal(str(value)) * rate).quantize(CENT, ROUND_HALF_UP))


def _date(value: Any) -> str:
    return str(value.strftime("%d/%m/%Y"))


def _pin(address: dict[str, Any], who: str, problems: list[str]) -> int:
    digits = "".join(c for c in str(address.get("postal_code") or "") if c.isdigit())
    if len(digits) != 6:
        problems.append(f"{who} PIN code must have 6 digits")
        return 0
    return int(digits)


def _party(
    snapshot: dict[str, Any], who: str, problems: list[str], *, name: str | None = None
) -> dict[str, Any]:
    address = snapshot.get("address") or {}
    if not snapshot.get("tax_id"):
        problems.append(f"{who} GSTIN is missing")
    line1 = str(address.get("line1") or "").strip()
    if len(line1) < 1:
        problems.append(f"{who} address is missing")
    region = str(address.get("region") or "")
    party = {
        "Gstin": snapshot.get("tax_id") or "",
        "LglNm": (name or snapshot.get("name") or "")[:100],
        "Addr1": line1[:100] or "-",
        "Loc": str(address.get("city") or "-")[:100],
        "Pin": _pin(address, who, problems),
        "Stcd": region,
    }
    if address.get("line2"):
        party["Addr2"] = str(address["line2"])[:100]
    return party


def _parts(taxes: list[dict[str, Any]]) -> dict[str, Decimal]:
    found: dict[str, Decimal] = {}
    for part in taxes:
        found[part["code"]] = found.get(part["code"], Decimal(0)) + Decimal(str(part["amount"]))
    return found


async def invoice_document(session: AsyncSession, invoice: Row) -> dict[str, Any]:
    """IRP JSON for an issued B2B invoice; ``InvalidForPortal`` lists what has to be fixed first."""
    problems: list[str] = []
    rate = Decimal(str(invoice["exchange_rate"])) if invoice["currency"] != "INR" else Decimal(1)
    settings = await load_settings(session, invoice["tenant_id"])
    tenant = await load_profile(session, invoice["tenant_id"])
    facility = as_json(invoice["facility"])
    customer = as_json(invoice["customer"])
    seller_name = settings.legal_name or tenant.company_name or facility.get("name")
    seller = _party(facility, "Facility", problems, name=seller_name)
    buyer = _party(customer, "Customer", problems)
    buyer["Pos"] = invoice["supply_region"] or buyer["Stcd"]
    if invoice["number"] is None:
        problems.append("The invoice is not issued")
    items = []
    for line in await lines_of(session, invoice):
        if not line["hsn_code"]:
            problems.append(f"Line {line['line_no']} ({line['sku_code']}) has no HSN code")
        parts = _parts(as_json(line["taxes"]))
        gross = Decimal(str(line["quantity"])) * Decimal(str(line["unit_price"]))
        other = sum((v for k, v in parts.items() if k not in ("IGST", "CGST", "SGST")), Decimal(0))
        items.append(
            {
                "SlNo": str(line["line_no"]),
                "PrdDesc": str(line["sku_name"])[:300],
                "IsServc": "N",
                "HsnCd": line["hsn_code"] or "",
                "Qty": float(Decimal(str(line["quantity"])).quantize(Decimal("0.001"), ROUND_HALF_UP)),
                "Unit": uqc(line["uom_code"]),
                "UnitPrice": float((Decimal(str(line["unit_price"])) * rate).quantize(Decimal("0.001"))),
                "TotAmt": _money(gross, rate),
                "Discount": 0,
                "AssAmt": _money(line["net_amount"], rate),
                "GstRt": float(Decimal(str(line["tax_rate"]))),
                "IgstAmt": _money(parts.get("IGST", 0), rate),
                "CgstAmt": _money(parts.get("CGST", 0), rate),
                "SgstAmt": _money(parts.get("SGST", 0), rate),
                "CesAmt": _money(other, rate),
                "TotItemVal": _money(
                    Decimal(str(line["net_amount"])) + Decimal(str(line["tax_amount"])), rate
                ),
            }
        )
    if problems:
        raise InvalidForPortal(problems)
    totals = _parts(as_json(invoice["taxes"]))
    other_total = sum((v for k, v in totals.items() if k not in ("IGST", "CGST", "SGST")), Decimal(0))
    values: dict[str, Any] = {
        "AssVal": _money(invoice["subtotal"], rate),
        "CgstVal": _money(totals.get("CGST", 0), rate),
        "SgstVal": _money(totals.get("SGST", 0), rate),
        "IgstVal": _money(totals.get("IGST", 0), rate),
        "CesVal": _money(other_total, rate),
        "RndOffAmt": _money(invoice["round_off"], rate),
        "TotInvVal": _money(invoice["total"], rate),
    }
    if rate != 1:
        values["TotInvValFc"] = _money(invoice["total"])
    document: dict[str, Any] = {
        "Version": SCHEMA_VERSION,
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": invoice["number"], "Dt": _date(invoice["invoice_date"])},
        "SellerDtls": seller,
        "BuyerDtls": buyer,
        "ItemList": items,
        "ValDtls": values,
    }
    return document


def eway_request(irn: str, transport: dict[str, Any] | None) -> dict[str, Any]:
    """E-way bill by IRN: the registered invoice plus how the goods travel."""
    t = transport or {}
    problems = []
    # 0 asks the portal to work the distance out from the PIN codes
    if t.get("distance_km") is None:
        problems.append("The dispatch has no distance")
    if not t.get("vehicle_number") and not t.get("transporter_id"):
        problems.append("The dispatch needs a vehicle number or a transporter id")
    if problems:
        raise InvalidForPortal(problems)
    request: dict[str, Any] = {"Irn": irn, "Distance": int(t["distance_km"])}
    if t.get("transporter_id"):
        request["TransId"] = t["transporter_id"]
    if t.get("transporter_name"):
        request["TransName"] = str(t["transporter_name"])[:100]
    if t.get("vehicle_number"):
        request.update(
            TransMode=TRANSPORT_MODES.get(str(t.get("mode") or "road"), "1"),
            VehNo=str(t["vehicle_number"]).replace(" ", "").upper(),
            VehType="R",
        )
    if t.get("document_number"):
        request["TransDocNo"] = t["document_number"]
        if t.get("document_date"):
            request["TransDocDt"] = "/".join(reversed(str(t["document_date"]).split("-")))
    return request
