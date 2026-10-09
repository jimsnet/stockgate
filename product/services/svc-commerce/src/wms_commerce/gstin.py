"""GSTIN (Indian GST registration number) checks: format, state code and check character."""

from __future__ import annotations

import re

_FORMAT = re.compile(r"^[0-9]{2}[A-Z0-9]{10}[1-9A-Z]Z[0-9A-Z]$")
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def check_character(first14: str) -> str:
    total = 0
    for position, char in enumerate(first14):
        product = _CHARS.index(char) * (2 if position % 2 else 1)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def valid_gstin(value: str | None) -> bool:
    if not value or not _FORMAT.match(value):
        return False
    return check_character(value[:14]) == value[14]


def state_of(gstin: str) -> str:
    return gstin[:2]
