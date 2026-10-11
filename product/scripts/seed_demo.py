"""Loads demo data into a dev stack through the public APIs. NON-PROD ONLY.

Run by scripts/demo-data.ps1 in the tools container (Python standard library only). It signs in as the dev
users (infra/keycloak/seed-dev-users.sh) with the dev-only client ``wms-dev-cli`` and uses the APIs like the
web app does, so every service builds its copies from the events as usual:

* master data (admin): locations, departments, stores, items of every tracking mode (liquids in litres and
  millilitres, bulk in kilograms, cable in metres, packs of different sizes), suppliers with every label
  format (plain, GS1 element string, GS1 Digital Link, SSCC pallet label, web address template, pattern);
* goods receipts (operator) with supplier codes read from sample labels, QC decisions (inspector), one
  supplier code received again with a supervisor's reason, stock issues and transfers in several states.

Environment: SEED_PASSWORD (the demo users' password), SEED_BASE (default http://gateway), SEED_HOST (the
public host the token issuer must name, default localhost), SEED_CA (trust this certificate when SEED_BASE
is https and the dial host is the internal gateway name).
"""

from __future__ import annotations

import http.client
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

BASE = os.environ.get("SEED_BASE", "http://gateway").rstrip("/")
HOST = os.environ.get("SEED_HOST", "localhost")
PASSWORD = os.environ.get("SEED_PASSWORD", "")
CA = os.environ.get("SEED_CA", "")
CLIENT_ID = "wms-dev-cli"
TODAY = date.today()
# The services build their copies of master data from Kafka; a document may arrive before its SKU does.
NOT_REPLICATED = {
    "SKU_NOT_FOUND",
    "FACILITY_NOT_FOUND",
    "STORE_NOT_FOUND",
    "SUPPLIER_NOT_FOUND",
    "UOM_NOT_FOUND",
    "DEFAULT_STORE_UNKNOWN",
    "REFERENCE_NOT_FOUND",
}

Json = dict[str, Any]


def log(message: str) -> None:
    print(f"[seed] {message}", flush=True)


class _PinnedConnection(http.client.HTTPSConnection):
    """Trusts exactly the certificate in SEED_CA. SNI is the public host: the dial host is "gateway",
    and Traefik serves its own default certificate for that name."""

    expected_der = b""
    sni = ""

    def connect(self) -> None:
        http.client.HTTPConnection.connect(self)
        if self.sock is None:
            raise ssl.SSLError("could not connect to the gateway")
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.sni or self.host)
        peer = self.sock.getpeercert(binary_form=True)
        if peer != self.expected_der:
            raise ssl.SSLError("gateway certificate does not match SEED_CA")


class _PinnedHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request):
        return self.do_open(_PinnedConnection, req, context=self._context)


def open_url(request: urllib.request.Request, timeout: int):
    # The production gateway redirects plain HTTP to HTTPS. The tools container dials it as "gateway",
    # while the certificate names the public host.
    if not CA:
        return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (fixed internal URL)
    _PinnedConnection.expected_der = ssl.PEM_cert_to_DER_cert(open(CA, encoding="ascii").read())
    _PinnedConnection.sni = HOST
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    opener = urllib.request.build_opener(_PinnedHandler(context=context, check_hostname=False))
    opener.handle_open["https"] = [handler for handler in opener.handle_open["https"] if isinstance(handler, _PinnedHandler)]
    return opener.open(request, timeout=timeout)


def days(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def yymmdd(n: int) -> str:
    return (TODAY + timedelta(days=n)).strftime("%y%m%d")


def gs1_check(digits: str) -> str:
    """Appends the GS1 mod-10 check digit (GTIN, SSCC)."""
    total = sum(int(d) * (3 if n % 2 == 0 else 1) for n, d in enumerate(reversed(digits)))
    return digits + str((10 - total % 10) % 10)


class ApiError(Exception):
    def __init__(self, method: str, path: str, status: int, body: Json) -> None:
        super().__init__(f"{method} {path} -> {status}: {json.dumps(body)[:600]}")
        self.status = status
        self.code = str(body.get("code", "")).upper()
        self.body = body


class Client:
    def __init__(self, username: str) -> None:
        self.username = username
        self.token = ""
        self.login()

    def login(self) -> None:
        form = urllib.parse.urlencode(
            {"grant_type": "password", "client_id": CLIENT_ID, "username": self.username, "password": PASSWORD}
        ).encode()
        request = urllib.request.Request(
            f"{BASE}/auth/realms/wms/protocol/openid-connect/token",
            data=form,
            headers={"Host": HOST, "Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with open_url(request, 30) as response:
                self.token = json.load(response)["access_token"]
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")
            location = error.headers.get("Location", "") if error.headers else ""
            hint = (
                "The gateway redirected HTTP to HTTPS. Use SEED_BASE=https://gateway, SEED_HOST set to the public "
                "host, and SEED_CA pointing at the gateway certificate."
                if error.code in (301, 302, 307, 308)
                else "Is the dev client wms-dev-cli there (keycloak-seed) and is SEED_PASSWORD the demo users' "
                "password (DEV_USER_PASSWORD)?"
            )
            sys.exit(
                f"[seed] cannot sign in as {self.username}: {error.code} {detail} {location}\n       {hint}"
            )
        except urllib.error.URLError as error:
            sys.exit(f"[seed] cannot sign in as {self.username}: {error.reason}")

    def call(self, method: str, path: str, body: Json | None = None, **query: Any) -> Json:
        params = {k: v for k, v in query.items() if v is not None}
        url = f"{BASE}/api/{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        for attempt in (1, 2):
            request = urllib.request.Request(
                url,
                method=method,
                data=None if body is None else json.dumps(body).encode(),
                headers={
                    "Host": HOST,
                    "Authorization": f"Bearer {self.token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            try:
                with open_url(request, 60) as response:
                    raw = response.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as error:
                raw = error.read()
                try:
                    problem = json.loads(raw) if raw else {}
                except ValueError:
                    problem = {"detail": raw.decode(errors="replace")[:300]}
                if error.code == 401 and attempt == 1:
                    self.login()  # the access token expired during a long run
                    continue
                raise ApiError(method, path, error.code, problem) from None
        raise AssertionError("unreachable")

    def get(self, path: str, **query: Any) -> Json:
        return self.call("GET", path, **query)

    def post(self, path: str, body: Json | None = None) -> Json:
        return self.call("POST", path, body if body is not None else {})

    def put(self, path: str, body: Json) -> Json:
        return self.call("PUT", path, body)

    def patch(self, path: str, body: Json) -> Json:
        return self.call("PATCH", path, body)


def patiently(action: Callable[[], Json], what: str, timeout: float = 120) -> Json:
    """Repeats an action while the services are still copying master data from Kafka."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return action()
        except ApiError as error:
            if error.code not in NOT_REPLICATED or time.monotonic() > deadline:
                raise
            time.sleep(2)


def wait(client: Client, path: str, done: Callable[[Json], bool], what: str, timeout: float = 120) -> Json:
    deadline = time.monotonic() + timeout
    while True:
        doc = client.get(path)
        if done(doc):
            return doc
        if time.monotonic() > deadline:
            sys.exit(f"[seed] timed out waiting for {what}: status {doc.get('status')} {doc.get('last_error')}")
        time.sleep(1)


def act(client: Client, path: str, action: str, settled: set[str], what: str, body: Json | None = None) -> Json:
    """Runs an asynchronous document step and waits for its outcome; retried while inventory catches up."""
    deadline = time.monotonic() + 120
    while True:
        patiently(lambda: client.post(f"{path}/{action}", body), what)
        doc = wait(client, path, lambda d: d["status"] in settled or bool(d.get("last_error")), what)
        error = doc.get("last_error") or {}
        if doc["status"] in settled and not error:
            return doc
        code = str(error.get("code", "")).upper()
        if code in NOT_REPLICATED and time.monotonic() < deadline:
            time.sleep(2)
            continue
        if doc["status"] in settled:
            return doc
        sys.exit(f"[seed] {what} failed: {json.dumps(error)}")


# --- master data -------------------------------------------------------------------------------------------


def seed_catalog(admin: Client) -> dict[str, dict[str, str]]:
    ids: dict[str, dict[str, str]] = {"facility": {}, "store": {}, "department": {}, "sku": {}, "supplier": {}}
    log("locations")
    tree = [
        ("WH-MUM", "Mumbai central warehouse", "warehouse", None),
        ("MUM-DRY", "Dry goods", "zone", "WH-MUM"),
        ("MUM-DRY-R1", "Rack 1", "rack", "MUM-DRY"),
        ("MUM-DRY-R1-B1", "Bin 1", "bin", "MUM-DRY-R1"),
        ("MUM-DRY-R1-B2", "Bin 2", "bin", "MUM-DRY-R1"),
        ("MUM-CHEM", "Chemicals and liquids", "zone", "WH-MUM"),
        ("MUM-COLD", "Cold room (2-8 °C)", "zone", "WH-MUM"),
        ("WH-DEL", "Delhi regional warehouse", "warehouse", None),
        ("DEL-A", "Zone A", "zone", "WH-DEL"),
        ("SITE-PUN", "Pune plant", "site", None),
        ("PUN-WH", "Plant warehouse", "warehouse", "SITE-PUN"),
    ]
    for code, name, kind, parent in tree:
        body: Json = {"code": code, "name": name, "type": kind, "timezone": "Asia/Kolkata" if parent is None else None}
        if parent:
            body["parent_id"] = ids["facility"][parent]
        ids["facility"][code] = admin.post("catalog/v1/facilities", body)["id"]

    log("departments and stores")
    for code, name in (("PROD", "Production"), ("MAINT", "Maintenance"), ("QA", "Quality lab")):
        ids["department"][code] = admin.post("catalog/v1/departments", {"code": code, "name": name})["id"]
    for store in admin.get("catalog/v1/stores")["items"]:  # MAIN, created with the tenant's defaults
        ids["store"][store["code"]] = store["id"]
    for code, name, kind, dept, allocatable in (
        ("PROD", "Production store", "production_store", "PROD", None),
        ("MAINT", "Maintenance store", "storehouse", "MAINT", None),
        ("LAB", "Quality lab store", "storehouse", "QA", None),
        ("ARCHIVE", "Archive", "archive", None, False),
    ):
        body = {"code": code, "name": name, "kind_code": kind, "department_id": ids["department"].get(dept or "")}
        if allocatable is not None:
            body["allocatable"] = allocatable
        ids["store"][code] = admin.post("catalog/v1/stores", body)["id"]

    log("items")
    # code, name, category, tracking, unit, usual pack size, shelf life, QC, extra
    items: list[tuple[str, str, str, str, str, int | None, int | None, bool, Json]] = [
        # bulk and loose stock, by lot
        ("ETH-96", "Ethanol 96% (bulk)", "Solvents", "lot_quantity", "L", None, 730, True, {}),
        ("IPA-99", "Isopropyl alcohol 99%", "Solvents", "lot_quantity", "L", None, 730, True, {}),
        ("GLY-USP", "Glycerine USP", "Chemicals", "lot_quantity", "KG", None, 1095, True, {"re_qc_on_transfer": True}),
        ("NACL-IND", "Sodium chloride, industrial", "Chemicals", "lot_quantity", "KG", None, None, False, {}),
        ("WTR-DM", "Demineralised water", "Utilities", "lot_quantity", "L", None, 30, False, {}),
        ("HYD-OIL-46", "Hydraulic oil ISO VG 46", "Lubricants", "lot_quantity", "L", None, 1825, False, {}),
        ("BOLT-M8X30", "Hex bolt M8 x 30, zinc plated", "Fasteners", "lot_quantity", "EA", None, None, False, {}),
        ("TAPE-48", "Packing tape 48 mm x 66 m", "Packaging", "lot_quantity", "ROLL", None, None, False, {}),
        ("CABLE-2C15", "Cable 2-core 1.5 mm2", "Electrical", "lot_quantity", "M", None, None, False, {}),
        # packs with expiry groups
        ("COOL-CONC", "Coolant concentrate (200 L drum)", "Lubricants", "expiry_group", "L", 200, 540, True, {}),
        ("PAINT-WHT", "White enamel paint (20 L pail)", "Paints and adhesives", "expiry_group", "L", 20, 730, False, {}),
        ("ADH-EPX", "Epoxy adhesive 400 ml cartridge", "Paints and adhesives", "expiry_group", "EA", 12, 365, True, {}),
        ("SANIT-5L", "Hand sanitiser 5 L can", "Safety", "expiry_group", "EA", 4, 720, True, {}),
        ("RESIN-PE", "Polyethylene resin pellets (25 kg bag)", "Raw materials", "expiry_group", "KG", 25, 365, True, {}),
        ("ACE-AR", "Acetone AR grade (case of 5 x 500 ml)", "Lab reagents", "expiry_group", "ML", 2500, 1095, True, {}),
        # one label per unit
        ("PUMP-DOS10", "Dosing pump 10 L/h", "Equipment", "serialized_item", "EA", None, None, True, {"re_qc_on_transfer": True}),
        ("SENS-PH", "pH sensor probe", "Lab equipment", "serialized_item", "EA", 5, 365, True, {}),
        ("CYL-N2-47", "Nitrogen cylinder 47 L", "Gases", "serialized_item", "EA", None, None, False, {}),
        ("GLOVE-NIT", "Nitrile gloves, box of 100", "Safety", "serialized_item", "BOX", 10, 1095, False, {"serialize_on": "demand"}),
        ("FILTER-H13", "HEPA filter H13", "Equipment", "serialized_item", "EA", 4, None, True, {"serialize_on": "demand"}),
        # made in the Pune plant from the materials above (recipes)
        ("CLEAN-SOL", "Cleaning solution 70% (bulk)", "Own products", "lot_quantity", "L", None, 365, False, {"item_type": "semi_finished"}),
        ("GEL-500", "Hand sanitiser gel 500 ml bottle", "Own products", "lot_quantity", "EA", None, 720, True, {"item_type": "finished"}),
    ]
    for code, name, category, mode, unit, block, shelf, qc, extra in items:
        body = {
            "sku_code": code,
            "name": name,
            "category": category,
            "tracking_mode": mode,
            "base_uom_code": unit,
            "default_block_size": block,
            "shelf_life_days": shelf,
            "requires_qc": qc,
            **extra,
        }
        ids["sku"][code] = admin.post("catalog/v1/skus", body)["id"]

    log("suppliers")
    suppliers: list[tuple[str, str, str, str, Json]] = [
        ("ACME", "Acme Chemicals Pvt Ltd", "R. Mehta", "orders@acme.example", {"parser": "gs1", "identity": "auto"}),
        (
            "BLUEOCEAN",
            "Blue Ocean Coatings and Lubricants",
            "S. Fernandes",
            "dispatch@blueocean.example",
            {"parser": "url_template", "template": "https://blueocean.example/t/{code}?lot={lot}&exp={expiry}", "date_format": "YYYY-MM-DD"},
        ),
        ("NORTHSTAR", "Northstar Fasteners", "A. Khan", "sales@northstar.example", {"parser": "opaque"}),
        (
            "LABCHEM",
            "LabChem Reagents",
            "P. Iyer",
            "support@labchem.example",
            {
                "parser": "regex",
                "pattern": r"^LC\|(?P<code>[A-Z0-9]+-[0-9]+)\|(?P<lot>[A-Z0-9-]+)\|(?P<expiry>[0-9]{2}\.[0-9]{2}\.[0-9]{4})\|(?P<quantity>[0-9]+)$",
                "date_format": "DD.MM.YYYY",
            },
        ),
        ("SAFEGUARD", "Safeguard Safety Supplies", "N. Rao", "orders@safeguard.example", {"parser": "gs1", "identity": "gtin_serial"}),
        ("POLYMERX", "PolymerX Resins", "D. Singh", "logistics@polymerx.example", {"parser": "gs1", "identity": "sscc"}),
        ("LEGACY", "Legacy Traders (no longer used)", "", "", {"parser": "opaque"}),
    ]
    for code, name, contact, email, profile in suppliers:
        body = {"code": code, "name": name, "qr_profile": profile, "phone": "+91 22 4000 0000" if contact else None}
        if contact:
            body |= {"contact_name": contact, "email": email}
        ids["supplier"][code] = admin.post("catalog/v1/suppliers", body)["id"]
    admin.patch(f"catalog/v1/suppliers/{ids['supplier']['LEGACY']}", {"status": "inactive"})
    return ids


def seed_recipes(ids: dict[str, dict[str, str]], supervisor: Client) -> None:
    log("recipes")
    sku = ids["sku"]

    def line(code: str, quantity: str, wastage: str = "0") -> Json:
        return {"sku_id": sku[code], "quantity": quantity, "wastage_quantity": wastage}

    recipes: list[Json] = [
        {
            "code": "CLEAN-SOL-STD",
            "name": "Cleaning solution 70%, standard batch",
            "output_sku_id": sku["CLEAN-SOL"],
            "output_quantity": "100",
            "lines": [line("ETH-96", "73", "1.5"), line("WTR-DM", "26", "0.5"), line("GLY-USP", "1", "0.05")],
        },
        {
            "code": "GEL-500-V1",
            "name": "Sanitiser gel, first formulation",
            "output_sku_id": sku["GEL-500"],
            "output_quantity": "100",
            "status": "inactive",
            "notes": "Replaced by V2 (less glycerine).",
            "lines": [line("CLEAN-SOL", "50", "1"), line("GLY-USP", "3", "0.1")],
        },
        {
            "code": "GEL-500-V2",
            "name": "Sanitiser gel",
            "output_sku_id": sku["GEL-500"],
            "output_quantity": "100",
            "lines": [line("CLEAN-SOL", "50", "1"), line("GLY-USP", "2", "0.1"), line("TAPE-48", "1")],
        },
    ]
    for body in recipes:
        patiently(lambda body=body: supervisor.post("workflow/v1/recipes", body), f"recipe {body['code']}")


# --- documents ---------------------------------------------------------------------------------------------


class Receiving:
    def __init__(self, operator: Client, ids: dict[str, dict[str, str]]) -> None:
        self.operator = operator
        self.ids = ids

    def scanned(self, supplier: str, raw: str) -> Json:
        """Reads a sample label with the supplier's format, like the receipt screen's scan field."""
        parsed = self.operator.post(f"catalog/v1/suppliers/{self.ids['supplier'][supplier]}/parse", {"value": raw})
        return {"supplier_code": parsed["code"], "supplier_raw": raw, "_parsed": parsed}

    def line(self, sku: str, quantity: str | None, label: Json | None = None, *, lot: bool = False, **fields: Any) -> Json:
        """A receipt line; with a label, its code fills in (and its lot when ``lot``: lot-tracked items only)."""
        out: Json = {"sku_id": self.ids["sku"][sku], "quantity": quantity, **fields}
        if label:
            parsed = label["_parsed"]
            out |= {"supplier_code": label["supplier_code"], "supplier_raw": label["supplier_raw"]}
            if lot and parsed.get("lot"):
                out["lot_code"] = parsed["lot"]
            if parsed.get("production_date"):
                out.setdefault("manufacture_date", parsed["production_date"])
            if parsed.get("expiry_date"):
                out.setdefault("expiry_date", parsed["expiry_date"])
            if parsed.get("quantity"):
                out["quantity"] = parsed["quantity"]
        return out

    def draft(self, supplier: str, facility: str, ref: str, lines: list[Json], store: str | None = None, notes: str | None = None) -> Json:
        body = {
            "facility_id": self.ids["facility"][facility],
            "store_id": self.ids["store"][store] if store else None,
            "supplier_id": self.ids["supplier"][supplier],
            "source_ref": ref,
            "notes": notes,
            "lines": lines,
        }
        return patiently(lambda: self.operator.post("workflow/v1/receipts", body), f"receipt {ref}")

    def post(self, receipt: Json, needs_qc: bool) -> Json:
        path = f"workflow/v1/receipts/{receipt['id']}"
        done = act(self.operator, path, "post", {"posted"}, f"posting {receipt['number']}")
        if needs_qc:
            done = wait(self.operator, path, lambda d: bool(d.get("inspection_id")), f"inspection of {receipt['number']}")
        log(f"  {done['number']} posted: {len(done['result']['packs'])} packs, {len(done['result']['stock_items'])} stock codes")
        return done


def inspect(qc: Client, inspection_id: str, fail: Callable[[Json], Json | None] | None = None) -> None:
    path = f"workflow/v1/inspections/{inspection_id}"
    inspection = qc.get(path)
    lines = inspection["lines"]
    decisions = [d for d in (fail(line) for line in lines) if d] if fail else []
    if decisions:
        qc.put(f"{path}/decisions", {"lines": decisions})
    undecided = inspection["line_count"] - inspection["decided_count"] - len(decisions)
    if undecided:
        qc.post(f"{path}/decide-remaining", {"decision": "pass", "expected_count": undecided})
    done = act(qc, path, "complete", {"completed"}, f"completing {inspection['number']}")
    log(f"  {done['number']} completed ({len(decisions)} line(s) failed)")


def produce(operator: Client, supervisor: Client, qc: Client, facility: str, product: str, quantity: str, lot: str, cost_center: str) -> Json:
    """A production run: issue the recipe's materials, then receive what was made against the issue."""
    issue = operator.post("workflow/v1/issues", {"facility_id": facility, "cost_center": cost_center, "produce": {"sku_id": product, "quantity": quantity}})
    path = f"workflow/v1/issues/{issue['id']}"
    operator.post(f"{path}/submit")
    act(supervisor, path, "approve", {"approved"}, f"approving {issue['number']}")
    act(operator, path, "fulfill", {"fulfilled"}, f"fulfilling {issue['number']}", {"only_picked": False})
    operator.post(f"{path}/output", {"quantity": quantity, "lot_code": lot, "manufacture_date": days(0)})
    done = wait(operator, path, lambda d: bool(d.get("outputs")) or bool(d.get("last_error")), f"output of {issue['number']}")
    if not done.get("outputs"):
        raise SystemExit(f"[seed] output of {issue['number']} refused: {done.get('last_error')}")
    inspections = qc.get("workflow/v1/inspections", source_id=issue["id"], limit=5)["items"]
    for inspection in inspections:
        inspect(qc, inspection["id"])
    return done


def seed_documents(ids: dict[str, dict[str, str]], operator: Client, qc: Client, supervisor: Client) -> None:
    receiving = Receiving(operator, ids)
    fac, store, sku = ids["facility"], ids["store"], ids["sku"]

    log("goods receipts")
    # GS1 element strings: (01) GTIN, (10) lot, (11) production date, (17) expiry, (30) count, (3102) kg with 2
    # decimals, (21) serial
    gtin = [gs1_check(f"0890123400{n:03d}") for n in (101, 102, 103, 104)]
    ethanol = f"(01){gtin[0]}(10)ETH-2609A(11){yymmdd(-20)}(17){yymmdd(700)}"
    alcohol = f"(01){gtin[1]}(10)IPA-2609(17){yymmdd(540)}(30)200"
    glycerine = f"(01){gtin[2]}(10)GLY-0917(11){yymmdd(-35)}(17){yymmdd(1000)}(3102)012075"
    pump = f"(01){gtin[3]}(21)DP10-000417"
    r1 = receiving.draft(
        "ACME",
        "MUM-CHEM",
        "PO-2026-0412",
        [
            receiving.line("ETH-96", "500.5", receiving.scanned("ACME", ethanol), lot=True),
            receiving.line("IPA-99", None, receiving.scanned("ACME", alcohol), lot=True),
            receiving.line("GLY-USP", None, receiving.scanned("ACME", glycerine), lot=True),
            receiving.line("PUMP-DOS10", "1", receiving.scanned("ACME", pump)),
            receiving.line("WTR-DM", "300", lot_code="DM-0930", expiry_date=days(25)),
        ],
        notes="Tanker delivery; seals checked at the gate.",
    )
    inspect(qc, receiving.post(r1, True)["inspection_id"])

    blue = receiving.draft(
        "BLUEOCEAN",
        "MUM-CHEM",
        "DN-BO-77812",
        [
            receiving.line("HYD-OIL-46", "1000", lot_code="HO46-2608", manufacture_date=days(-45)),
            receiving.line("COOL-CONC", "450.5", manufacture_date=days(-12), expiry_date=days(400)),
            receiving.line("PAINT-WHT", "20", receiving.scanned("BLUEOCEAN", f"https://blueocean.example/t/PW20-55810?lot=PW-2609&exp={days(600)}")),
        ],
    )
    posted = receiving.post(blue, True)

    def damaged_drum(line: Json) -> Json | None:
        if line["sku_code"] == "COOL-CONC" and float(line["quantity"]) < 100:
            return {
                "line_no": line["line_no"],
                "passed_quantity": "0",
                "failed_quantity": line["quantity"],
                "reason_code": "damaged",
                "notes": "Drum dented at the rim and leaking.",
            }
        return None

    inspect(qc, posted["inspection_id"], damaged_drum)

    north = [receiving.scanned("NORTHSTAR", code) for code in ("NS-240917-M8X30", "NS-240917-TAPE48", "NS-240917-C2C15")]
    r3 = receiving.draft(
        "NORTHSTAR",
        "MUM-DRY-R1-B1",
        "INV-NS-5531",
        [
            receiving.line("BOLT-M8X30", "5000", north[0], lot_code="NS-0917"),
            receiving.line("TAPE-48", "240", north[1], lot_code="NS-0917"),
            receiving.line("CABLE-2C15", "305.50", north[2], lot_code="DRUM-12"),
            receiving.line("NACL-IND", "1000", lot_code="SALT-2609", manufacture_date=days(-60)),
        ],
    )
    receiving.post(r3, False)

    acetone = f"LC|ACE500-17|LC-2609-17|{(TODAY + timedelta(days=900)).strftime('%d.%m.%Y')}|2500"
    labchem = receiving.draft(
        "LABCHEM",
        "MUM-COLD",
        "LC-ORD-3391",
        [
            receiving.line("ACE-AR", None, receiving.scanned("LABCHEM", acetone)),
            receiving.line("SENS-PH", "10", unit_expiry=[days(365)] * 10),
        ],
        store="LAB",
    )
    receiving.post(labchem, True)  # left in the QC queue

    safeguard_gtin = gs1_check("0890555500210")
    safeguard = receiving.draft(
        "SAFEGUARD",
        "DEL-A",
        "SG-DEL-0098",
        [
            receiving.line("GLOVE-NIT", "50"),
            receiving.line("SANIT-5L", "4", receiving.scanned("SAFEGUARD", f"https://id.safeguard.example/01/{safeguard_gtin}/21/SG4-88120?17={yymmdd(25)}")),
            receiving.line("CYL-N2-47", "3"),
        ],
    )
    inspect(qc, receiving.post(safeguard, True)["inspection_id"])

    # (00) SSCC of the pallet, (02) GTIN of the bags on it, (3100) net weight in kg
    sscc = gs1_check("38901234" + "000004512")
    pallet_label = f"(00){sscc}(02){gs1_check('0890987600311')}(3100)001000(10)PX-2609(17){yymmdd(330)}"
    pallet = receiving.draft(
        "POLYMERX",
        "DEL-A",
        "PX-ASN-20931",
        [receiving.line("RESIN-PE", None, receiving.scanned("POLYMERX", pallet_label), block_size=1000)],
        notes="One pallet received as a single pack (SSCC label).",
    )
    inspect(qc, receiving.post(pallet, True)["inspection_id"])
    bags = receiving.draft("POLYMERX", "DEL-A", "PX-ASN-20944", [receiving.line("RESIN-PE", "500", expiry_date=days(340))])
    inspect(qc, receiving.post(bags, True)["inspection_id"])

    log("a supplier code received again (supervisor's reason)")
    again = receiving.scanned("NORTHSTAR", "NS-240917-M8X30")
    repeat_lines = [receiving.line("BOLT-M8X30", "2000", again, lot_code="NS-0917B")]
    note = "Replacement delivery, supplier reused the carton labels."
    repeat = receiving.draft("NORTHSTAR", "MUM-DRY-R1-B2", "INV-NS-5560", repeat_lines, notes=note)
    header = {k: repeat[k] for k in ("facility_id", "store_id", "supplier_id", "source_ref", "notes")}
    repeat_lines[0]["override_reason"] = "Supplier reused the label on a replacement delivery (call ref NS-CR-118)."
    repeat = supervisor.put(f"workflow/v1/receipts/{repeat['id']}", {**header, "lines": repeat_lines})
    receiving.post(repeat, False)
    receiving.draft("NORTHSTAR", "MUM-DRY-R1-B2", "INV-NS-5571", [receiving.line("BOLT-M8X30", "500", again, lot_code="NS-0917C")])

    log("draft receipts")
    receiving.draft("ACME", "MUM-DRY", "PO-2026-0440", [receiving.line("ADH-EPX", "24", expiry_date=days(330)), receiving.line("FILTER-H13", "8")])
    receiving.draft("BLUEOCEAN", "PUN-WH", "DN-BO-77901", [receiving.line("WTR-DM", "750.250", lot_code="DM-1006", expiry_date=days(28))])

    log("stock issues")
    issue = operator.post(
        "workflow/v1/issues",
        {
            "facility_id": fac["WH-MUM"],
            "cost_center": "PROD-LINE-2",
            "needed_by": days(1),
            "notes": "Weekly cleaning and assembly material.",
            "lines": [
                {"sku_id": sku["ETH-96"], "quantity": "50.5"},
                {"sku_id": sku["BOLT-M8X30"], "quantity": "200"},
                {"sku_id": sku["TAPE-48"], "quantity": "12"},
            ],
        },
    )
    path = f"workflow/v1/issues/{issue['id']}"
    operator.post(f"{path}/submit")
    act(supervisor, path, "approve", {"approved"}, f"approving {issue['number']}")
    done = act(operator, path, "fulfill", {"fulfilled"}, f"fulfilling {issue['number']}", {"only_picked": False})
    log(f"  {done['number']} fulfilled")

    held = operator.post(
        "workflow/v1/issues",
        {
            "facility_id": fac["WH-DEL"],
            "cost_center": "MAINT-DEL",
            "needed_by": days(3),
            "lines": [{"sku_id": sku["GLOVE-NIT"], "quantity": "5"}, {"sku_id": sku["SANIT-5L"], "quantity": "2"}],
        },
    )
    path = f"workflow/v1/issues/{held['id']}"
    operator.post(f"{path}/submit")
    done = act(supervisor, path, "approve", {"approved"}, f"approving {held['number']}")
    log(f"  {done['number']} approved, stock reserved")
    waiting = operator.post(
        "workflow/v1/issues",
        {"facility_id": fac["WH-MUM"], "cost_center": "QA-LAB", "lines": [{"sku_id": sku["IPA-99"], "quantity": "5.25"}]},
    )
    operator.post(f"workflow/v1/issues/{waiting['id']}/submit")
    log(f"  {waiting['number']} waiting for approval")
    log("production (each batch made traces back to the supplier batches it was made from)")
    solution = produce(operator, supervisor, qc, fac["WH-MUM"], sku["CLEAN-SOL"], "250", "CS-2610", "PROD-LINE-1")
    log(f"  {solution['number']} made 250 L of cleaning solution, batch CS-2610")
    gel = produce(operator, supervisor, qc, fac["WH-MUM"], sku["GEL-500"], "100", "GEL-2610", "PROD-LINE-3")
    log(f"  {gel['number']} made 100 bottles of sanitiser gel from it, batch GEL-2610 (inspected)")
    batch = operator.post(
        "workflow/v1/issues",
        {
            "facility_id": fac["WH-MUM"],
            "cost_center": "PROD-LINE-1",
            "needed_by": days(2),
            "produce": {"sku_id": sku["CLEAN-SOL"], "quantity": "100"},
        },
    )
    log(f"  {batch['number']} draft for 100 L more cleaning solution (from its recipe)")

    log("transfers")
    move = operator.post(
        "workflow/v1/transfers",
        {
            "from_facility_id": fac["MUM-CHEM"],
            "from_store_id": store["MAIN"],
            "to_facility_id": fac["DEL-A"],
            "to_store_id": store["MAIN"],
            "reason": "Replenish Delhi maintenance stock",
            "lines": [{"sku_id": sku["HYD-OIL-46"], "quantity": "100"}],
        },
    )
    path = f"workflow/v1/transfers/{move['id']}"
    act(operator, path, "ship", {"in_transit"}, f"shipping {move['number']}")
    done = act(operator, path, "receive", {"received"}, f"receiving {move['number']}", {"only_confirmed": False})
    log(f"  {done['number']} received in Delhi")

    to_production = operator.post(
        "workflow/v1/transfers",
        {
            "from_facility_id": fac["MUM-CHEM"],
            "from_store_id": store["MAIN"],
            "to_facility_id": fac["MUM-CHEM"],
            "to_store_id": store["PROD"],
            "reason": "Batch 2610 formulation",
            "lines": [{"sku_id": sku["GLY-USP"], "quantity": "20"}],
        },
    )
    done = act(operator, f"workflow/v1/transfers/{to_production['id']}", "ship", {"in_transit"}, f"shipping {to_production['number']}")
    log(f"  {done['number']} in transit to the production store")


def main() -> None:
    if not PASSWORD:
        sys.exit("[seed] SEED_PASSWORD is not set")
    admin, operator, qc, supervisor = (
        Client(f"{name}@example.com") for name in ("admin", "operator", "qc", "supervisor")
    )
    for service in ("catalog", "inventory", "workflow", "qr"):
        deadline = time.monotonic() + 180
        while True:
            try:
                admin.get(f"{service}/v1/info")
                break
            except (ApiError, urllib.error.URLError):
                if time.monotonic() > deadline:
                    raise
                time.sleep(2)
    if admin.get("catalog/v1/suppliers", limit=1)["total"] or admin.get("catalog/v1/skus", limit=1)["total"]:
        sys.exit("[seed] the tenant already has items or suppliers; run scripts/demo-data.ps1 -Reset for a fresh start")
    ids = seed_catalog(admin)
    seed_recipes(ids, supervisor)
    seed_documents(ids, operator, qc, supervisor)
    log("done")


if __name__ == "__main__":
    try:
        main()
    except ApiError as failure:
        sys.exit(f"[seed] {failure}")
