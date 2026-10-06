import json
from pathlib import Path

from wms_catalog.defaults import DEFAULT_STORE_CODE, DEFAULT_STORE_NAME, STORE_KINDS, UOMS

WEB_MESSAGES = Path(__file__).resolve().parents[3] / "apps" / "web" / "messages" / "en.json"


def test_web_translates_exactly_the_seeded_names() -> None:
    builtin = json.loads(WEB_MESSAGES.read_text(encoding="utf-8"))["catalog"]["builtin"]
    assert builtin["storeKinds"] == {code: name for code, name, _ in STORE_KINDS}
    assert builtin["units"] == {code: name for code, name, _ in UOMS}
    assert builtin["stores"] == {DEFAULT_STORE_CODE: DEFAULT_STORE_NAME}
