from __future__ import annotations

import pytest

from wms_notification.templates import render


@pytest.mark.parametrize("locale", ["en", "hi", "ar"])
def test_every_locale_renders_with_the_product_name(locale: str) -> None:
    rendered = render("test_email", locale, {"product": "Stockgate"})
    assert "Stockgate" in rendered.subject and "Stockgate" in rendered.text
    assert f'lang="{locale}"' in rendered.html


def test_arabic_is_right_to_left_and_unknown_locales_fall_back_to_english() -> None:
    assert 'dir="rtl"' in render("test_email", "ar", {}).html
    fallback = render("test_email", "xx", {"product": "P"})
    assert fallback.subject == render("test_email", "en", {"product": "P"}).subject


def test_html_is_escaped_and_subjects_cannot_carry_line_breaks() -> None:
    rendered = render("test_email", "en", {"product": "<b>x</b>\r\nBcc: evil@example.com"})
    assert "<b>" not in rendered.html and "&lt;b&gt;" in rendered.html
    assert "\n" not in rendered.subject and "\r" not in rendered.subject


def test_a_missing_placeholder_does_not_break_delivery() -> None:
    assert render("test_email", "en", {}).subject.startswith(":")
