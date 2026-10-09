"""Validated field types and request/response base classes shared by the catalog resources."""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


def _upper(value: str) -> str:
    return value.strip().upper()


def gs1_check_digit_ok(digits: str) -> bool:
    """GS1 mod-10 check digit (GTIN, SSCC): the last digit checks the others."""
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if n % 2 == 0 else 1) for n, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _gtin(value: str) -> str:
    """GTIN-8, -12 (UPC), -13 (EAN) or -14, stored as 14 digits so every form of the same number matches."""
    digits = value.strip()
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        raise ValueError("A GTIN has 8, 12, 13 or 14 digits")
    if not gs1_check_digit_ok(digits):
        raise ValueError("The GTIN check digit is wrong")
    return digits.zfill(14)


# Facility, store and department codes. No dots: facility paths are dotted lists of codes.
Code = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,31}$")]
SkuCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")]
UomCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_./-]{0,15}$")]
# Store kinds are a vocabulary used in routing rules, so they are lower_snake identifiers.
KindCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
Gtin = Annotated[str, StringConstraints(max_length=14), AfterValidator(_gtin)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Status = Annotated[str, StringConstraints(pattern=r"^(active|inactive)$")]

# --- commercial fields (orders, invoices and tax are computed by svc-commerce from these) ------------

# GSTIN, VAT number, EIN...: letters and digits as registered
TaxId = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9/-]{1,19}$")]
Currency = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z]{3}$")]
Country = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z]{2}$")]
# The tax regime's category code (e.g. GST18); the regimes and their rates live in svc-commerce.
TaxCategory = Annotated[
    str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_.-]{0,19}$")
]
# HSN (goods) or SAC (services) code: 4 to 8 digits
HsnCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{4,8}$")]
PaymentTerms = Annotated[int, Field(ge=0, le=365)]
Price = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=4)]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
AddressLine = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
# State or province code; for India the two-digit GST state code (27 = Maharashtra)
Region = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9]{1,10}$")]
PostalCode = Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)]


class Address(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line1: AddressLine | None = None
    line2: AddressLine | None = None
    city: AddressLine | None = None
    region: Region | None = None
    postal_code: PostalCode | None = None
    country: Country | None = None


# List endpoints share the same paging and filter parameters.
StatusQuery = Annotated[Literal["active", "inactive"] | None, Query(description="Filter by status")]
TextQuery = Annotated[str | None, Query(max_length=100, description="Contains-match on code and name")]
IdsQuery = Annotated[
    list[UUID] | None,
    Query(alias="id", max_length=200, description="Only these records (repeat the parameter)"),
]
LimitQuery = Annotated[int, Query(ge=1, le=200)]
OffsetQuery = Annotated[int, Query(ge=0)]


class Body(BaseModel):
    """Request bodies reject unknown fields (a typo or an immutable field must not be silently dropped)."""

    model_config = ConfigDict(extra="forbid")


T = TypeVar("T", bound=BaseModel)


# Classic Generic on purpose: the Nuitka-compiled image (ADR-017) breaks on PEP 695 class type parameters.
class Page(BaseModel, Generic[T]):  # noqa: UP046
    items: list[T]
    total: int
    limit: int
    offset: int
