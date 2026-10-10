"""E-mail templates, per locale (en, hi, ar). Unknown locales fall back to English.

The HTML part is the same text, escaped, with the right direction for Arabic; the link becomes a link.
Placeholders: ``{product}``, ``{link}``, ``{document}`` (the translated name of ``document_type``) plus
whatever the caller passes in ``params``. A paragraph whose placeholders are all empty is left out (an
optional note).
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from string import Formatter

DEFAULT_LOCALE = "en"
RTL = {"ar"}


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


_DOCUMENTS: dict[str, dict[str, str]] = {
    "en": {
        "stock_issue": "stock issue",
        "transfer": "transfer",
        "stock_correction": "stock correction",
        "quality_inspection": "QC inspection",
        "inbound_receipt": "receipt",
    },
    "hi": {
        "stock_issue": "स्टॉक निर्गम",
        "transfer": "स्थानांतरण",
        "stock_correction": "स्टॉक सुधार",
        "quality_inspection": "गुणवत्ता जाँच",
        "inbound_receipt": "आवक रसीद",
    },
    "ar": {
        "stock_issue": "صرف المخزون",
        "transfer": "التحويل",
        "stock_correction": "تصحيح المخزون",
        "quality_inspection": "فحص الجودة",
        "inbound_receipt": "إيصال الاستلام",
    },
}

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
    "approval_needed": {
        "en": (
            "{product}: {document} {number} waits for your approval",
            "{author} sent {document} {number} at {facility} for approval.\n\nOpen it: {link}",
        ),
        "hi": (
            "{product}: {document} {number} आपकी स्वीकृति की प्रतीक्षा में है",
            "{author} ने {facility} पर {document} {number} स्वीकृति के लिए भेजा है।\n\nइसे खोलें: {link}",
        ),
        "ar": (
            "{product}: {document} {number} بانتظار موافقتك",
            "أرسل {author} {document} {number} في {facility} للموافقة.\n\nافتحه: {link}",
        ),
    },
    "qc_waiting": {
        "en": (
            "{product}: stock from {source_number} waits for QC ({number})",
            "{lines} item(s) from {source_number} at {facility} need a quality check.\n\n"
            "Open {number}: {link}",
        ),
        "hi": (
            "{product}: {source_number} का स्टॉक गुणवत्ता जाँच की प्रतीक्षा में है ({number})",
            "{facility} पर {source_number} की {lines} वस्तु(ओं) की गुणवत्ता जाँच होनी है।\n\n{number} खोलें: {link}",
        ),
        "ar": (
            "{product}: مخزون {source_number} بانتظار فحص الجودة ({number})",
            "يحتاج {lines} من أصناف {source_number} في {facility} إلى فحص الجودة.\n\nافتح {number}: {link}",
        ),
    },
    "outcome_approved": {
        "en": (
            "{product}: {document} {number} was approved",
            "{actor} approved your {document} {number} at {facility}.\n\nOpen it: {link}",
        ),
        "hi": (
            "{product}: {document} {number} स्वीकृत हुआ",
            "{actor} ने {facility} पर आपका {document} {number} स्वीकृत किया।\n\nइसे खोलें: {link}",
        ),
        "ar": (
            "{product}: تمت الموافقة على {document} {number}",
            "وافق {actor} على {document} {number} الخاص بك في {facility}.\n\nافتحه: {link}",
        ),
    },
    "outcome_rejected": {
        "en": (
            "{product}: {document} {number} was rejected",
            "{actor} rejected your {document} {number} at {facility}.\n\nNote: {note}\n\nOpen it: {link}",
        ),
        "hi": (
            "{product}: {document} {number} अस्वीकृत हुआ",
            "{actor} ने {facility} पर आपका {document} {number} अस्वीकृत किया।\n\nटिप्पणी: {note}\n\n"
            "इसे खोलें: {link}",
        ),
        "ar": (
            "{product}: تم رفض {document} {number}",
            "رفض {actor} {document} {number} الخاص بك في {facility}.\n\nملاحظة: {note}\n\nافتحه: {link}",
        ),
    },
    "outcome_cancelled": {
        "en": (
            "{product}: {document} {number} was cancelled",
            "{actor} cancelled your {document} {number} at {facility} before it was approved.\n\n"
            "Open it: {link}",
        ),
        "hi": (
            "{product}: {document} {number} रद्द हुआ",
            "{actor} ने {facility} पर आपका {document} {number} स्वीकृति से पहले रद्द कर दिया।\n\nइसे खोलें: {link}",
        ),
        "ar": (
            "{product}: تم إلغاء {document} {number}",
            "ألغى {actor} {document} {number} الخاص بك في {facility} قبل الموافقة عليه.\n\nافتحه: {link}",
        ),
    },
    "qc_failed": {
        "en": (
            "{product}: QC rejected stock from {source_number}",
            "QC inspection {number} at {facility} rejected {failed} of {inspected} item(s) you received "
            "with {source_number}.\n\nOpen it: {link}",
        ),
        "hi": (
            "{product}: {source_number} का स्टॉक गुणवत्ता जाँच में अस्वीकृत",
            "{facility} पर गुणवत्ता जाँच {number} ने आपके द्वारा {source_number} से प्राप्त {inspected} में से "
            "{failed} वस्तु(एँ) अस्वीकृत कीं।\n\nइसे खोलें: {link}",
        ),
        "ar": (
            "{product}: رفض فحص الجودة مخزونًا من {source_number}",
            "رفض فحص الجودة {number} في {facility} عدد {failed} من أصل {inspected} من الأصناف التي استلمتها "
            "مع {source_number}.\n\nافتحه: {link}",
        ),
    },
}

TEMPLATE_NAMES = tuple(_TEMPLATES)


class _Params(dict[str, str]):
    def __missing__(self, key: str) -> str:  # a missing placeholder must not break delivery
        return ""


def _fields(text: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(text) if name}


def _paragraphs(body: str, values: _Params) -> list[str]:
    kept = []
    for paragraph in body.split("\n\n"):
        names = _fields(paragraph)
        if names and not any(values[n] for n in names):
            continue
        kept.append(paragraph.format_map(values))
    return kept


def render(template: str, locale: str, params: dict[str, str]) -> Rendered:
    variants = _TEMPLATES[template]
    if locale not in variants:
        locale = DEFAULT_LOCALE
    subject, body = variants[locale]
    values = _Params(params)
    if "document_type" in params:
        labels = _DOCUMENTS[locale]
        values["document"] = labels.get(params["document_type"], params["document_type"])
    subject = subject.format_map(values).replace("\r", " ").replace("\n", " ")
    paragraphs = _paragraphs(body, values)
    direction = "rtl" if locale in RTL else "ltr"
    link = values["link"]
    html = []
    for p in paragraphs:
        escaped = escape(p)
        if link and link.startswith(("http://", "https://")):
            escaped = escaped.replace(escape(link), f'<a href="{escape(link)}">{escape(link)}</a>')
        html.append(f"<p>{escaped}</p>")
    return Rendered(
        subject=subject,
        text="\n\n".join(paragraphs),
        html=f'<div dir="{direction}" lang="{escape(locale)}">{"".join(html)}</div>',
    )
