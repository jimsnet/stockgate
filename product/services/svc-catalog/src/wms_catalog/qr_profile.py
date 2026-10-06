"""How to read the code a supplier prints on its packs (ADR-012; planning decisions Q8b and Q8c).

``code`` is the pack's identity at that supplier: receiving the same code twice is refused unless a
supervisor overrides it. Lot, dates and quantity only pre-fill receiving; the operator confirms them.
Admin-written patterns run on RE2 (linear time), so no pattern can make a scan hang the service.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, unquote, urlsplit

import re2
from pydantic import BaseModel, Field, StringConstraints, field_validator
from wms_common.errors import ProblemError

from .fields import Body

MAX_SCAN = 512
MAX_CODE = 200
DateFormat = Literal["YYMMDD", "YYYYMMDD", "YYYY-MM-DD", "DD/MM/YYYY", "DD.MM.YYYY"]
FIELDS = ("code", "lot", "expiry", "production_date", "quantity")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class OpaqueProfile(Body):
    """The whole scanned text is the code."""

    parser: Literal["opaque"]


class UrlTemplateProfile(Body):
    """A web address with the values in it, e.g. ``https://acme.example/p/{code}?lot={lot}&exp={expiry}``."""

    parser: Literal["url_template"]
    template: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=300)]
    date_format: DateFormat = "YYMMDD"

    @field_validator("template")
    @classmethod
    def _placeholders(cls, value: str) -> str:
        names = _PLACEHOLDER.findall(value)
        unknown = sorted(set(names) - set(FIELDS))
        if unknown:
            raise ValueError(f"unknown placeholder(s): {', '.join(unknown)}")
        if "code" not in names:
            raise ValueError("the template needs a {code} placeholder")
        if len(names) != len(set(names)):
            raise ValueError("each placeholder may appear once")
        _template_regex(value)
        return value


class Gs1Profile(Body):
    """GS1 element strings: human readable ``(01)…(17)…``, raw with FNC1 separators, or a Digital Link URL."""

    parser: Literal["gs1"]
    # which elements identify one pack: auto = SSCC, else GTIN + serial, else every element
    identity: Literal["auto", "sscc", "gtin_serial", "element_string"] = "auto"


class RegexProfile(Body):
    """A pattern with named groups: ``code`` (required) and optionally any other of ``FIELDS``."""

    parser: Literal["regex"]
    pattern: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    date_format: DateFormat = "YYMMDD"

    @field_validator("pattern")
    @classmethod
    def _groups(cls, value: str) -> str:
        try:
            names = set(_compile(value).groupindex)
        except re2.error as exc:
            raise ValueError(f"not a valid pattern: {exc}") from None
        if "code" not in names:
            raise ValueError("the pattern needs a group named code: (?P<code>...)")
        unknown = sorted(names - set(FIELDS))
        if unknown:
            raise ValueError(f"unknown group name(s): {', '.join(unknown)}")
        return value


QrProfile = Annotated[
    OpaqueProfile | UrlTemplateProfile | Gs1Profile | RegexProfile, Field(discriminator="parser")
]


class Parsed(BaseModel):
    """What a scan says. Only ``code`` is always there."""

    code: str
    lot: str | None = None
    expiry_date: date | None = None
    production_date: date | None = None
    quantity: Decimal | None = None
    gtin: str | None = None
    serial: str | None = None
    sscc: str | None = None


def not_matched(reason: str) -> ProblemError:
    return ProblemError(
        "The scanned text does not fit this supplier's QR profile",
        status=422,
        code="QR_NOT_MATCHED",
        extras={"reason": reason},
    )


def parse(profile: OpaqueProfile | UrlTemplateProfile | Gs1Profile | RegexProfile, value: str) -> Parsed:
    if len(value) > MAX_SCAN:
        raise not_matched("length")
    if isinstance(profile, OpaqueProfile):
        return Parsed(code=_code(value))
    if isinstance(profile, Gs1Profile):
        return _gs1(profile, value)
    if isinstance(profile, UrlTemplateProfile):
        match = _template_regex(profile.template).match(value.strip())
        if match is None:
            raise not_matched("pattern")
        groups = {k: unquote(v) for k, v in match.groupdict().items() if v}
        return _from_groups(groups, profile.date_format)
    match = _compile(profile.pattern).search(value)
    if match is None:
        raise not_matched("pattern")
    return _from_groups({k: v for k, v in match.groupdict().items() if v}, profile.date_format)


# --- shared --------------------------------------------------------------------------------------------


@lru_cache(maxsize=256)
def _compile(pattern: str) -> Any:
    return re2.compile(pattern)


@lru_cache(maxsize=256)
def _template_regex(template: str) -> Any:
    parts: list[str] = []
    last = 0
    for match in _PLACEHOLDER.finditer(template):
        parts.append(re.escape(template[last : match.start()]))
        parts.append(f"(?P<{match.group(1)}>[^/?&#]+)")
        last = match.end()
    parts.append(re.escape(template[last:]))
    return _compile("^" + "".join(parts) + "$")


def _code(value: str) -> str:
    code = _CONTROL.sub("", value).strip()
    if not code or len(code) > MAX_CODE:
        raise not_matched("code")
    return code


def _from_groups(groups: dict[str, str], date_format: DateFormat) -> Parsed:
    return Parsed(
        code=_code(groups.get("code", "")),
        lot=_text(groups.get("lot")),
        expiry_date=_date(groups["expiry"], date_format) if "expiry" in groups else None,
        production_date=_date(groups["production_date"], date_format)
        if "production_date" in groups
        else None,
        quantity=_quantity(groups["quantity"]) if "quantity" in groups else None,
    )


def _text(value: str | None, limit: int = 64) -> str | None:
    if value is None:
        return None
    cleaned = _CONTROL.sub("", value).strip()
    return cleaned[:limit] or None


def _century(two_digits: int) -> int:
    """GS1 rule: the year is the one within 49 years back and 50 years ahead of this year."""
    this_year = date.today().year
    year = this_year // 100 * 100 + two_digits
    if year - this_year > 50:
        year -= 100
    elif year - this_year < -49:
        year += 100
    return year


def _date(value: str, date_format: DateFormat) -> date:
    text = value.strip()
    try:
        if date_format == "YYMMDD":
            if not re.fullmatch(r"\d{6}", text):
                raise ValueError(text)
            year, month, day = _century(int(text[:2])), int(text[2:4]), int(text[4:])
            # GS1: day 00 means the last day of the month
            return date(year, month, day or calendar.monthrange(year, month)[1])
        python = {
            "YYYYMMDD": "%Y%m%d",
            "YYYY-MM-DD": "%Y-%m-%d",
            "DD/MM/YYYY": "%d/%m/%Y",
            "DD.MM.YYYY": "%d.%m.%Y",
        }
        return datetime.strptime(text, python[date_format]).date()
    except ValueError:
        raise not_matched("date") from None


def _quantity(value: str) -> Decimal:
    try:
        quantity = Decimal(value.strip().replace(",", "."))
    except InvalidOperation:
        raise not_matched("quantity") from None
    if not quantity.is_finite() or quantity <= 0 or quantity >= Decimal("1e12"):
        raise not_matched("quantity")
    return quantity


# --- GS1 -----------------------------------------------------------------------------------------------

# AI -> (fixed length, or None for variable length up to the maximum)
_AIS: dict[str, tuple[int | None, int]] = {
    "00": (18, 18),  # SSCC (one logistic unit)
    "01": (14, 14),  # GTIN of the trade item
    "02": (14, 14),  # GTIN of the contained items
    "10": (None, 20),  # batch / lot
    "11": (6, 6),  # production date
    "12": (6, 6),  # due date
    "13": (6, 6),  # packaging date
    "15": (6, 6),  # best before
    "16": (6, 6),  # sell by
    "17": (6, 6),  # expiry
    "20": (2, 2),  # variant
    "21": (None, 20),  # serial
    "22": (None, 20),  # consumer product variant
    "30": (None, 8),  # variable count
    "37": (None, 8),  # count of contained trade items
    "240": (None, 30),
    "241": (None, 30),
    "250": (None, 30),
    "400": (None, 30),
    **{f"310{n}": (6, 6) for n in range(6)},  # net weight in kg, n decimals
    **{str(n): (None, 90) for n in range(90, 100)},  # company internal
}
_NUMERIC = {"00", "01", "02", "11", "12", "13", "15", "16", "17", "20", "30", "37"} | {
    f"310{n}" for n in range(6)
}
_SYMBOLOGY = ("]C1", "]e0", "]d2", "]Q3", "]J1")
_GS = "\x1d"


def _ai_at(text: str, i: int) -> str | None:
    for size in (2, 3, 4):
        if text[i : i + size] in _AIS:
            return text[i : i + size]
    return None


def _elements(value: str) -> list[tuple[str, str]]:
    text = value.strip().replace("<GS>", _GS)
    for prefix in _SYMBOLOGY:
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if text.lower().startswith(("http://", "https://")):
        return _digital_link(text)
    if text.startswith("("):
        found = re.findall(r"\((\d{2,4})\)([^()]+)", text)
        if not found or "".join(f"({a}){v}" for a, v in found) != text:
            raise not_matched("gs1_format")
        return [(ai, v.strip()) for ai, v in found]
    elements: list[tuple[str, str]] = []
    i = 0
    while i < len(text):
        if text[i] == _GS:
            i += 1
            continue
        ai = _ai_at(text, i)
        if ai is None:
            raise not_matched("gs1_format")
        i += len(ai)
        fixed, _ = _AIS[ai]
        if fixed is not None:
            element, i = text[i : i + fixed], i + fixed
        else:
            end = text.find(_GS, i)
            end = len(text) if end < 0 else end
            element, i = text[i:end], end
        elements.append((ai, element))
    return elements


def _digital_link(url: str) -> list[tuple[str, str]]:
    parts = urlsplit(url)
    segments = [unquote(s) for s in parts.path.split("/") if s]
    start = next((n for n, s in enumerate(segments) if s in ("00", "01")), None)
    if start is None or (len(segments) - start) % 2:
        raise not_matched("gs1_format")
    elements = [(segments[n], segments[n + 1]) for n in range(start, len(segments), 2)]
    elements += [(k, v) for k, v in parse_qsl(parts.query) if k in _AIS]
    return elements


def _check_digit_ok(digits: str) -> bool:
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if n % 2 == 0 else 1) for n, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def _gs1(profile: Gs1Profile, value: str) -> Parsed:
    elements = _elements(value)
    data: dict[str, str] = {}
    for ai, element in elements:
        if ai not in _AIS:
            raise not_matched("gs1_format")
        fixed, maximum = _AIS[ai]
        if not element or len(element) > maximum or (fixed is not None and len(element) != fixed):
            raise not_matched("gs1_format")
        if ai in _NUMERIC and not element.isdigit():
            raise not_matched("gs1_format")
        if ai in ("00", "01", "02") and not _check_digit_ok(element):
            raise not_matched("check_digit")
        data.setdefault(ai, element)

    quantity: Decimal | None = None
    for ai in ("37", "30"):
        if ai in data:
            quantity = _quantity(data[ai])
            break
    else:
        weight = next((ai for ai in data if ai.startswith("310")), None)
        if weight is not None:
            quantity = _quantity(data[weight]) / (Decimal(10) ** int(weight[3]))
    expiry = data.get("17") or data.get("15")
    gtin = data.get("01") or data.get("02")
    canonical = "".join(f"({ai}){element}" for ai, element in elements)

    if profile.identity == "sscc" or (profile.identity == "auto" and "00" in data):
        if "00" not in data:
            raise not_matched("code")
        code = f"(00){data['00']}"
    elif profile.identity == "gtin_serial" or (profile.identity == "auto" and gtin and "21" in data):
        if not gtin or "21" not in data:
            raise not_matched("code")
        code = f"(01){gtin}(21){data['21']}"
    else:
        code = canonical
    return Parsed(
        code=_code(code),
        lot=_text(data.get("10")),
        expiry_date=_date(expiry, "YYMMDD") if expiry else None,
        production_date=_date(data["11"], "YYMMDD") if "11" in data else None,
        quantity=quantity,
        gtin=gtin,
        serial=_text(data.get("21")),
        sscc=data.get("00"),
    )
