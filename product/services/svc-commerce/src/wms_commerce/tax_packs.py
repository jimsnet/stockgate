"""Built-in tax packs: what a tenant's regime starts with when its country has one.

India (GST): CGST + SGST at half the rate each within a state, IGST at the full rate between states (and on
exports). Slabs after the September 2025 rationalisation: 0, 0.25, 3, 5, 18 and 40 %; the former 12 and 28 %
slabs are kept as inactive rates ending 2025-09-21 so older documents can still be read. SGST stands for
UTGST in Union Territories without a legislature (same amount, same e-invoice field). Compensation cess is
not modelled. Regions are the GST state codes (the first two characters of a GSTIN).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class RatePack:
    rate: Decimal
    valid_from: date
    valid_to: date | None = None
    active: bool = True


@dataclass(frozen=True)
class CategoryPack:
    code: str
    name: str
    rates: tuple[RatePack, ...]
    description: str | None = None
    active: bool = True


@dataclass(frozen=True)
class ComponentPack:
    code: str
    name: str
    rule: str
    share: Decimal


@dataclass(frozen=True)
class Pack:
    country: str
    name: str
    total_rounding: Decimal
    regions: tuple[tuple[str, str], ...]
    components: tuple[ComponentPack, ...]
    categories: tuple[CategoryPack, ...] = field(default_factory=tuple)


_GST_START = date(2017, 7, 1)
_GST2_START = date(2025, 9, 22)
_GST2_END = date(2025, 9, 21)


def _slab(code: str, rate: str, name: str, start: date = _GST_START) -> CategoryPack:
    return CategoryPack(code, name, (RatePack(Decimal(rate), start),))


INDIA = Pack(
    country="IN",
    name="India GST",
    total_rounding=Decimal("1.00"),
    regions=(
        ("01", "Jammu and Kashmir"),
        ("02", "Himachal Pradesh"),
        ("03", "Punjab"),
        ("04", "Chandigarh"),
        ("05", "Uttarakhand"),
        ("06", "Haryana"),
        ("07", "Delhi"),
        ("08", "Rajasthan"),
        ("09", "Uttar Pradesh"),
        ("10", "Bihar"),
        ("11", "Sikkim"),
        ("12", "Arunachal Pradesh"),
        ("13", "Nagaland"),
        ("14", "Manipur"),
        ("15", "Mizoram"),
        ("16", "Tripura"),
        ("17", "Meghalaya"),
        ("18", "Assam"),
        ("19", "West Bengal"),
        ("20", "Jharkhand"),
        ("21", "Odisha"),
        ("22", "Chhattisgarh"),
        ("23", "Madhya Pradesh"),
        ("24", "Gujarat"),
        ("26", "Dadra and Nagar Haveli and Daman and Diu"),
        ("27", "Maharashtra"),
        ("29", "Karnataka"),
        ("30", "Goa"),
        ("31", "Lakshadweep"),
        ("32", "Kerala"),
        ("33", "Tamil Nadu"),
        ("34", "Puducherry"),
        ("35", "Andaman and Nicobar Islands"),
        ("36", "Telangana"),
        ("37", "Andhra Pradesh"),
        ("38", "Ladakh"),
        ("96", "Other country"),
        ("97", "Other territory"),
    ),
    components=(
        ComponentPack("CGST", "Central GST", "intra_region", Decimal("0.5")),
        ComponentPack("SGST", "State / UT GST", "intra_region", Decimal("0.5")),
        ComponentPack("IGST", "Integrated GST", "inter_region", Decimal("1")),
    ),
    categories=(
        _slab("GST0", "0", "Nil rated (0 %)"),
        CategoryPack(
            "EXEMPT", "Exempt", (RatePack(Decimal(0), _GST_START),), "Exempt supplies (no GST charged)"
        ),
        _slab("GST0_25", "0.25", "GST 0.25 % (rough diamonds and precious stones)"),
        _slab("GST3", "3", "GST 3 % (gold, silver, jewellery)"),
        _slab("GST5", "5", "GST 5 %"),
        _slab("GST18", "18", "GST 18 %"),
        _slab("GST40", "40", "GST 40 % (demerit goods)", _GST2_START),
        CategoryPack(
            "GST12",
            "GST 12 % (withdrawn)",
            (RatePack(Decimal(12), _GST_START, _GST2_END, active=False),),
            "Merged into 5 % and 18 % from 22 September 2025",
            active=False,
        ),
        CategoryPack(
            "GST28",
            "GST 28 % (withdrawn)",
            (RatePack(Decimal(28), _GST_START, _GST2_END, active=False),),
            "Merged into 18 % and 40 % from 22 September 2025",
            active=False,
        ),
    ),
)

PACKS: dict[str, Pack] = {INDIA.country: INDIA}


def generic(country: str) -> Pack:
    """Countries without a pack start empty: no tax until an administrator adds categories and components."""
    return Pack(
        country=country, name=f"{country} tax", total_rounding=Decimal("0.01"), regions=(), components=()
    )
