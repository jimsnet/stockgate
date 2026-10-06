"""Reading supplier codes: opaque, URL templates, GS1 element strings and admin-written patterns."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal

import pytest
from pydantic import TypeAdapter, ValidationError
from wms_common.errors import ProblemError

from wms_catalog.qr_profile import Parsed, QrProfile, parse

PROFILE: TypeAdapter[QrProfile] = TypeAdapter(QrProfile)
GTIN = "09506000134352"
SSCC = "106141411234567897"


def read(profile: dict[str, object], value: str) -> Parsed:
    return parse(PROFILE.validate_python(profile), value)


def reason(profile: dict[str, object], value: str) -> str:
    with pytest.raises(ProblemError) as caught:
        read(profile, value)
    assert caught.value.code == "QR_NOT_MATCHED"
    return str(caught.value.extras["reason"])


def test_opaque_takes_the_whole_scan_without_control_characters() -> None:
    assert read({"parser": "opaque"}, " ABC-123\r\n").code == "ABC-123"
    assert reason({"parser": "opaque"}, "\x1d\x1d") == "code"
    assert reason({"parser": "opaque"}, "x" * 513) == "length"


@pytest.mark.parametrize(
    "value",
    [
        f"(01){GTIN}(17)270331(11)260915(10)LOT-7(21)S1(37)24",
        f"]d201{GTIN}172703311126091510LOT-7\x1d21S1\x1d3724",
        f"01{GTIN}172703311126091510LOT-7<GS>21S1<GS>3724",
        f"https://id.example.com/01/{GTIN}/10/LOT-7/21/S1?17=270331&11=260915&37=24",
    ],
)
def test_gs1_reads_every_notation_alike(value: str) -> None:
    parsed = read({"parser": "gs1"}, value)
    assert parsed.code == f"(01){GTIN}(21)S1"
    assert (parsed.gtin, parsed.lot, parsed.serial) == (GTIN, "LOT-7", "S1")
    assert parsed.expiry_date == date(2027, 3, 31)
    assert parsed.production_date == date(2026, 9, 15)
    assert parsed.quantity == Decimal(24)


def test_gs1_identity_and_quantity_rules() -> None:
    pallet = read({"parser": "gs1"}, f"(00){SSCC}(02){GTIN}(37)40(15)271200")
    assert pallet.code == f"(00){SSCC}" and pallet.sscc == SSCC
    assert pallet.quantity == 40
    assert pallet.expiry_date == date(2027, 12, 31), "day 00 is the last day of the month"

    drum = read({"parser": "gs1"}, f"(01){GTIN}(3102)020050(10)B9")
    assert drum.code == f"(01){GTIN}(3102)020050(10)B9", "no serial: the whole element string identifies it"
    assert drum.quantity == Decimal("200.50")

    assert reason({"parser": "gs1", "identity": "sscc"}, f"(01){GTIN}(21)S1") == "code"
    assert reason({"parser": "gs1", "identity": "gtin_serial"}, f"(01){GTIN}(10)L1") == "code"
    whole = read({"parser": "gs1", "identity": "element_string"}, f"(01){GTIN}(21)S1")
    assert whole.code == f"(01){GTIN}(21)S1"


@pytest.mark.parametrize(
    ("value", "why"),
    [
        ("(01)09506000134353(21)S1", "check_digit"),
        ("(01)0950600013435(21)S1", "gs1_format"),
        (f"(01){GTIN}(17)27133", "gs1_format"),
        (f"(01){GTIN}(17)271331", "date"),
        (f"(01){GTIN}(37)0", "quantity"),
        (f"(01){GTIN}(99)x(98", "gs1_format"),
        ("hello", "gs1_format"),
        ("https://id.example.com/p/123", "gs1_format"),
    ],
)
def test_gs1_rejects_what_it_cannot_trust(value: str, why: str) -> None:
    assert reason({"parser": "gs1"}, value) == why


def test_url_template_fills_named_values() -> None:
    profile = {
        "parser": "url_template",
        "template": "https://acme.example/p/{code}?lot={lot}&exp={expiry}&qty={quantity}",
        "date_format": "YYYY-MM-DD",
    }
    parsed = read(profile, "https://acme.example/p/AC%2D99?lot=L1&exp=2027-01-31&qty=2.5")
    assert (parsed.code, parsed.lot, parsed.expiry_date, parsed.quantity) == (
        "AC-99",
        "L1",
        date(2027, 1, 31),
        Decimal("2.5"),
    )
    assert reason(profile, "https://other.example/p/AC99?lot=L1&exp=2027-01-31&qty=1") == "pattern"
    assert reason(profile, "https://acme.example/p/AC99?lot=L1&exp=31.01.2027&qty=1") == "date"


def test_regex_profile_uses_named_groups() -> None:
    profile = {
        "parser": "regex",
        "pattern": r"^SUP\|(?P<code>[A-Z0-9]+)\|(?P<production_date>[\d.]{10})\|(?P<quantity>[\d,]+)$",
        "date_format": "DD.MM.YYYY",
    }
    parsed = read(profile, "SUP|DRUM42|05.09.2026|180,5")
    assert (parsed.code, parsed.production_date, parsed.quantity) == (
        "DRUM42",
        date(2026, 9, 5),
        Decimal("180.5"),
    )
    assert reason(profile, "SUP|drum42|05.09.2026|1") == "pattern"


@pytest.mark.parametrize(
    "profile",
    [
        {"parser": "url_template", "template": "https://acme.example/p/{lot}"},
        {"parser": "url_template", "template": "https://acme.example/{code}/{code}"},
        {"parser": "url_template", "template": "https://acme.example/{code}?b={batch}"},
        {"parser": "regex", "pattern": r"(?P<lot>\w+)"},
        {"parser": "regex", "pattern": r"(?P<code>\w+)(?P<colour>\w)"},
        {"parser": "regex", "pattern": r"(?P<code>(\w+)\1)"},
        {"parser": "regex", "pattern": "(?P<code>[a-"},
        {"parser": "magic"},
    ],
)
def test_bad_profiles_are_refused_when_saved(profile: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PROFILE.validate_python(profile)


def test_patterns_cannot_hang_the_service() -> None:
    started = time.perf_counter()
    assert reason({"parser": "regex", "pattern": r"^(?P<code>(a+)+)$"}, "a" * 500 + "!") == "pattern"
    assert time.perf_counter() - started < 0.5
