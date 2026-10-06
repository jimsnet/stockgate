"""E-mail templates, per locale (en, hi, ar). Unknown locales fall back to English.

Text only for now; the HTML part is the same text, escaped, with the right direction for Arabic.
Placeholders: ``{product}`` plus whatever the template's caller passes in ``params``.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

DEFAULT_LOCALE = "en"
RTL = {"ar"}


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


_TEMPLATES: dict[str, dict[str, tuple[str, str]]] = {
    "test_email": {
        "en": (
            "{product}: test e-mail",
            "This is a test e-mail from {product}.\n\nIf you can read it, e-mail delivery is working.",
        ),
        "hi": (
            "{product}: परीक्षण ईमेल",
            "यह {product} की ओर से एक परीक्षण ईमेल है।\n\n"
            "यदि आप इसे पढ़ पा रहे हैं, तो ईमेल डिलीवरी ठीक से काम कर रही है।",
        ),
        "ar": (
            "{product}: رسالة بريد إلكتروني تجريبية",
            "هذه رسالة بريد إلكتروني تجريبية من {product}.\n\n"
            "إذا تمكنت من قراءتها فإن إرسال البريد يعمل بشكل صحيح.",
        ),
    },
}

TEMPLATE_NAMES = tuple(_TEMPLATES)


class _Params(dict[str, str]):
    def __missing__(self, key: str) -> str:  # a missing placeholder must not break delivery
        return ""


def render(template: str, locale: str, params: dict[str, str]) -> Rendered:
    variants = _TEMPLATES[template]
    subject, body = variants.get(locale) or variants[DEFAULT_LOCALE]
    values = _Params(params)
    subject = subject.format_map(values).replace("\r", " ").replace("\n", " ")
    body = body.format_map(values)
    direction = "rtl" if locale in RTL else "ltr"
    paragraphs = "".join(f"<p>{escape(p)}</p>" for p in body.split("\n\n"))
    return Rendered(
        subject=subject,
        text=body,
        html=f'<div dir="{direction}" lang="{escape(locale)}">{paragraphs}</div>',
    )
