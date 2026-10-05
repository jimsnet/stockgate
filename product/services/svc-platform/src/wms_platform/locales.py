"""Locales the product ships translations for (docs/design/10-internationalization.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class LocaleInfo(BaseModel):
    code: str
    native_name: str
    dir: Literal["ltr", "rtl"]


SUPPORTED_LOCALES: tuple[LocaleInfo, ...] = (
    LocaleInfo(code="en", native_name="English", dir="ltr"),
    LocaleInfo(code="hi", native_name="हिन्दी", dir="ltr"),
    LocaleInfo(code="ar", native_name="العربية", dir="rtl"),
)

SUPPORTED_CODES = frozenset(locale.code for locale in SUPPORTED_LOCALES)
