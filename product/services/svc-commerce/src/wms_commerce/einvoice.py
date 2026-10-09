"""GST e-invoice and e-way bill integration: settings, manual fallbacks, the portal consumer and its log.

Off by default. While a GSTIN is not switched on, issued B2B invoices are ``not_configured``: their IRP JSON
can be downloaded for upload on the portal and the IRN typed in afterwards. Once an administrator saves the
GSTIN's settings with credentials in OpenBao and switches it on, issuing a B2B invoice puts
``commerce.einvoice_requested`` in the outbox; the consumer (``einvoice_consumer_enabled``) registers it and
stores the IRN, acknowledgement and signed QR. Dispatches worth more than the e-way bill threshold then get
their e-way bill by IRN (``commerce.ewaybill_requested``). Every portal call is logged in
``einvoice_deliveries``; calls that keep failing are dead-lettered and the document is marked ``failed``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.consumer import Envelope, Handler
from wms_common.context import AppContext, Session
from wms_common.db import Database
from wms_common.errors import Conflict, NotFound, ProblemError
from wms_common.patching import IfMatch, check_version, set_etag

from . import documents as docs
from . import irp
from .common import (
    Accountant,
    Admin,
    Body,
    Catalog,
    LimitQuery,
    Money,
    OffsetQuery,
    Page,
    Reader,
    Row,
    as_json,
    require_facility,
)
from .einvoice_portal import (
    Credentials,
    OpenBaoSecrets,
    Portal,
    PortalError,
    PortalFactory,
    Registration,
    Secrets,
    nic_portal,
    portal_time,
)
from .einvoice_state import (
    DEFAULT_EWAY_THRESHOLD,
    EWAY_REQUESTED,
    IRN_REQUESTED,
    eway_threshold,
    registration,
    request_eway,
    request_irn,
)
from .sales_invoices import DOC as INVOICE
from .sales_invoices import FINAL, InvoiceOut, out, visible

router = APIRouter(tags=["e-invoice"])
ACTOR = "einvoice"
CANCEL_WINDOW = timedelta(hours=24)

Gstin = Annotated[str, StringConstraints(pattern=r"^[0-9]{2}[A-Z0-9]{13}$")]
Url = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^https://\S+$", max_length=300)]


@dataclass
class EInvoiceKit:
    """How commerce reaches the portal; tests swap in fake secrets and a fake portal. ``bind`` at startup."""

    env: str = "dev"
    timeout_s: float = 20.0
    factory: PortalFactory = nic_portal
    secrets: Secrets | None = None
    db: Database | None = None

    def bind(self, ctx: AppContext) -> None:
        self.db = ctx.db
        if self.secrets is None:
            self.secrets = OpenBaoSecrets(ctx.openbao, self.env)

    @property
    def vault(self) -> Secrets:
        return self.secrets or OpenBaoSecrets(None, self.env)


def _kit(request: Request) -> tuple[EInvoiceKit, Secrets]:
    kit: EInvoiceKit = request.app.state.einvoice
    return kit, kit.vault


async def _portal(kit: EInvoiceKit, secrets: Secrets, reg: Registration, tenant_id: UUID) -> Portal:
    data = await secrets.read(tenant_id)
    if data is None:
        raise PortalError("EINVOICE_NO_CREDENTIALS", "No portal credentials in OpenBao for this tenant")
    return kit.factory(reg, Credentials.from_secret(data, reg.gstin), kit.timeout_s)


async def _deliver(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    kind: str,
    gstin: str,
    reg: Registration | None,
    status: str,
    actor: str,
    document: tuple[str, UUID, str | None] | None = None,
    event_id: UUID | None = None,
    result: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    started: float | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO commerce.einvoice_deliveries (tenant_id, id, kind, document_type, document_id, "
            "document_number, gstin, provider, mode, status, event_id, result, error, duration_ms, "
            "created_by) VALUES (:t, :id, :kind, :dt, :di, :dn, :g, :p, :m, :s, :e, CAST(:r AS jsonb), "
            "CAST(:err AS jsonb), :ms, :a)"
        ),
        {
            "t": tenant_id,
            "id": uuid4(),
            "kind": kind,
            "dt": document[0] if document else None,
            "di": document[1] if document else None,
            "dn": document[2] if document else None,
            "g": gstin,
            "p": reg.provider if reg else "-",
            "m": reg.mode if reg else "-",
            "s": status,
            "e": event_id,
            "r": docs.jsonable(result) if result is not None else None,
            "err": docs.jsonable(error) if error is not None else None,
            "ms": int((time.monotonic() - started) * 1000) if started is not None else None,
            "a": actor,
        },
    )


# --- settings ------------------------------------------------------------------------------------------


class SettingIn(Body):
    provider: Literal["nic_irp", "gsp"] = "nic_irp"
    gsp_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    mode: Literal["sandbox", "production"] = "sandbox"
    enabled: bool = False
    eway_enabled: bool = False
    eway_threshold: Decimal = Field(default=DEFAULT_EWAY_THRESHOLD, ge=0, max_digits=18, decimal_places=2)
    api_base_url: Url | None = Field(
        default=None, description="Portal address; required for production and for a GSP"
    )


class SettingOut(BaseModel):
    gstin: str
    facilities: list[dict[str, str]]
    configured: bool
    provider: Literal["nic_irp", "gsp"]
    gsp_name: str | None
    mode: Literal["sandbox", "production"]
    enabled: bool
    eway_enabled: bool
    eway_threshold: Money
    api_base_url: str | None
    base_url: str | None
    credentials: Literal["present", "missing"]
    version: int
    updated_by: str | None
    updated_at: datetime | None


async def _facility_gstins(session: AsyncSession, tenant_id: UUID) -> dict[str, list[dict[str, str]]]:
    rows = await session.execute(
        text(
            "SELECT code, name, tax_id FROM commerce.facilities WHERE tenant_id = :t AND tax_id IS NOT NULL "
            "AND tax_id <> '' ORDER BY code"
        ),
        {"t": tenant_id},
    )
    found: dict[str, list[dict[str, str]]] = {}
    for r in rows.mappings():
        found.setdefault(r["tax_id"], []).append({"code": r["code"], "name": r["name"]})
    return found


async def _settings(session: AsyncSession, tenant_id: UUID, secrets: Secrets) -> list[SettingOut]:
    gstins = await _facility_gstins(session, tenant_id)
    rows = {
        r["gstin"]: r
        for r in (
            await session.execute(
                text("SELECT * FROM commerce.einvoice_settings WHERE tenant_id = :t"), {"t": tenant_id}
            )
        ).mappings()
    }
    credentials: Literal["present", "missing"] = (
        "present" if await secrets.read(tenant_id) is not None else "missing"
    )
    found = []
    for gstin in sorted(set(gstins) | set(rows)):
        row = rows.get(gstin)
        reg = await registration(session, tenant_id, gstin) if row else None
        defaults = SettingIn()
        found.append(
            SettingOut(
                gstin=gstin,
                facilities=gstins.get(gstin, []),
                configured=row is not None,
                provider=row["provider"] if row else defaults.provider,
                gsp_name=row["gsp_name"] if row else None,
                mode=row["mode"] if row else defaults.mode,
                enabled=bool(row and row["enabled"]),
                eway_enabled=bool(row and row["eway_enabled"]),
                eway_threshold=row["eway_threshold"] if row else defaults.eway_threshold,
                api_base_url=row["api_base_url"] if row else None,
                base_url=reg.base_url if reg else None,
                credentials=credentials,
                version=row["version"] if row else 0,
                updated_by=row["updated_by"] if row else None,
                updated_at=row["updated_at"] if row else None,
            )
        )
    return found


@router.get("/einvoice/settings", summary="E-invoice settings per GSTIN (facility registration)")
async def list_settings(principal: Accountant, session: Session, request: Request) -> list[SettingOut]:
    _, secrets = _kit(request)
    return await _settings(session, principal.tenant_id, secrets)


@router.put("/einvoice/settings/{gstin}", summary="Configure (and switch on or off) one GSTIN")
async def put_setting(
    gstin: Gstin,
    body: SettingIn,
    principal: Admin,
    session: Session,
    request: Request,
    response: Response,
    if_match: IfMatch = None,
) -> SettingOut:
    _, secrets = _kit(request)
    tenant_id = principal.tenant_id
    if gstin not in await _facility_gstins(session, tenant_id):
        raise ProblemError("No facility has this GSTIN", status=422, code="UNKNOWN_GSTIN")
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext('commerce.einvoice:' || CAST(:t AS text) || :g))"),
        {"t": tenant_id, "g": gstin},
    )
    current = (
        await session.execute(
            text("SELECT version FROM commerce.einvoice_settings WHERE tenant_id = :t AND gstin = :g"),
            {"t": tenant_id, "g": gstin},
        )
    ).scalar_one_or_none()
    check_version(if_match, current or 0)
    wanted = Registration(gstin, body.provider, body.gsp_name, body.mode, body.enabled, body.eway_enabled,
                          body.eway_threshold, body.api_base_url)  # fmt: skip
    if body.enabled or body.eway_enabled:
        if wanted.base_url is None:
            raise ProblemError(
                "Set the portal address: production and GSPs have no default",
                status=422,
                code="EINVOICE_NO_URL",
            )
        if await secrets.read(tenant_id) is None:
            raise Conflict(
                "Store the portal credentials in OpenBao before switching e-invoicing on",
                code="EINVOICE_NO_CREDENTIALS",
            )
    if body.eway_enabled and not body.enabled:
        raise ProblemError(
            "E-way bills are generated by IRN: switch e-invoicing on as well",
            status=422,
            code="EWAY_NEEDS_IRN",
        )
    await session.execute(
        text(
            "INSERT INTO commerce.einvoice_settings (tenant_id, gstin, provider, gsp_name, mode, enabled, "
            "eway_enabled, eway_threshold, api_base_url, created_by, updated_by) "
            "VALUES (:t, :g, :p, :gn, :m, :en, :ew, :th, :url, :a, :a) "
            "ON CONFLICT (tenant_id, gstin) DO UPDATE SET provider = EXCLUDED.provider, "
            "gsp_name = EXCLUDED.gsp_name, mode = EXCLUDED.mode, enabled = EXCLUDED.enabled, "
            "eway_enabled = EXCLUDED.eway_enabled, eway_threshold = EXCLUDED.eway_threshold, "
            "api_base_url = EXCLUDED.api_base_url, updated_by = EXCLUDED.updated_by, updated_at = now(), "
            "version = commerce.einvoice_settings.version + 1"
        ),
        {
            "t": tenant_id,
            "g": gstin,
            "p": body.provider,
            "gn": body.gsp_name,
            "m": body.mode,
            "en": body.enabled,
            "ew": body.eway_enabled,
            "th": body.eway_threshold,
            "url": body.api_base_url,
            "a": principal.user_id,
        },
    )
    saved = next(s for s in await _settings(session, tenant_id, secrets) if s.gstin == gstin)
    set_etag(response, saved.version)
    return saved


class TestOut(BaseModel):
    ok: bool
    error: dict[str, Any] | None
    duration_ms: int


@router.post(
    "/einvoice/settings/{gstin}/test", summary="Authenticate with the portal using the saved settings"
)
async def test_connection(gstin: Gstin, principal: Admin, session: Session, request: Request) -> TestOut:
    kit, secrets = _kit(request)
    reg = await registration(session, principal.tenant_id, gstin)
    if reg is None:
        raise NotFound("Save this GSTIN's settings first", code="EINVOICE_NOT_CONFIGURED")
    started = time.monotonic()
    error: dict[str, Any] | None = None
    try:
        portal = await _portal(kit, secrets, reg, principal.tenant_id)
        try:
            await portal.ping()
        finally:
            await portal.aclose()
    except PortalError as exc:
        error = exc.problem()
    await _deliver(session, principal.tenant_id, kind="test", gstin=gstin, reg=reg,
                   status="failed" if error else "sent", actor=principal.user_id, error=error,
                   started=started)  # fmt: skip
    return TestOut(ok=error is None, error=error, duration_ms=int((time.monotonic() - started) * 1000))


class DeliveryOut(BaseModel):
    id: UUID
    kind: Literal["irn", "eway", "test"]
    document_type: str | None
    document_id: UUID | None
    document_number: str | None
    gstin: str
    provider: str
    mode: str
    status: Literal["sent", "failed", "dead_letter"]
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    duration_ms: int | None
    created_by: str
    created_at: datetime


@router.get("/einvoice/deliveries", summary="Every call to the portal, newest first")
async def list_deliveries(
    principal: Accountant,
    session: Session,
    kind: Literal["irn", "eway", "test"] | None = None,
    status: Literal["sent", "failed", "dead_letter"] | None = None,
    document_id: UUID | None = None,
    limit: LimitQuery = 50,
    offset: OffsetQuery = 0,
) -> Page[DeliveryOut]:
    params: dict[str, Any] = {"t": principal.tenant_id, "k": kind, "s": status, "d": document_id}
    total = (
        await session.execute(
            text(
                "SELECT count(*) FROM commerce.einvoice_deliveries WHERE tenant_id = :t "
                "AND (CAST(:k AS text) IS NULL OR kind = :k) AND (CAST(:s AS text) IS NULL OR status = :s) "
                "AND (CAST(:d AS uuid) IS NULL OR document_id = :d)"
            ),
            params,
        )
    ).scalar_one()
    rows = await session.execute(
        text(
            "SELECT * FROM commerce.einvoice_deliveries WHERE tenant_id = :t "
            "AND (CAST(:k AS text) IS NULL OR kind = :k) AND (CAST(:s AS text) IS NULL OR status = :s) "
            "AND (CAST(:d AS uuid) IS NULL OR document_id = :d) "
            "ORDER BY created_at DESC, id LIMIT :_l OFFSET :_o"
        ),
        {**params, "_l": limit, "_o": offset},
    )
    items = [
        DeliveryOut.model_validate({**dict(r), "result": as_json(r["result"]), "error": as_json(r["error"])})
        for r in rows.mappings()
    ]
    return Page[DeliveryOut](items=items, total=int(total), limit=limit, offset=offset)


# --- invoices: JSON download, manual IRN, retry, IRN cancelled on the portal ---------------------------


def _filename(number: str | None) -> str:
    return (number or "draft").replace("/", "-") + ".json"


@router.get("/sales-invoices/{invoice_id}/irp-json", summary="The invoice in the e-invoice (IRP) JSON schema")
async def irp_json(invoice_id: UUID, principal: Accountant, session: Session) -> JSONResponse:
    row = await visible(session, principal, invoice_id)
    docs.require_status(row, *FINAL)
    try:
        document = await irp.invoice_document(session, row)
    except irp.InvalidForPortal as exc:
        raise ProblemError(
            "The invoice is not ready for the portal", status=422, code="EINVOICE_INVALID",
            extras={"problems": exc.problems},
        ) from exc  # fmt: skip
    headers = {"Content-Disposition": f'attachment; filename="{_filename(row["number"])}"'}
    return JSONResponse(document, headers=headers)


class IrnIn(Body):
    irn: Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[0-9a-fA-F]{64}$")]
    ack_no: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{1,20}$")]
    ack_date: datetime
    signed_qr: Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)] | None = None


async def request_eways(session: AsyncSession, invoice: Row, actor: str) -> None:
    """Once an invoice has its IRN, its dispatches above the threshold ask for their e-way bills."""
    reg = await registration(session, invoice["tenant_id"], as_json(invoice["facility"]).get("tax_id"))
    if reg is None or not (reg.enabled and reg.eway_enabled) or not invoice["irn"]:
        return
    ids = [UUID(d["id"]) for d in as_json(invoice["dispatches"])]
    rows = await session.execute(
        text(
            "UPDATE commerce.dispatches SET eway_status = 'pending', eway_error = NULL WHERE tenant_id = :t "
            "AND id = ANY(CAST(:d AS uuid[])) AND eway_status IN ('not_configured', 'failed') RETURNING id"
        ),
        {"t": invoice["tenant_id"], "d": ids},
    )
    for dispatch_id in rows.scalars().all():
        await request_eway(session, invoice["tenant_id"], dispatch_id, invoice["id"], actor)


@router.post(
    "/sales-invoices/{invoice_id}/irn", summary="Enter the IRN of an invoice registered on the portal"
)
async def enter_irn(
    invoice_id: UUID, body: IrnIn, principal: Accountant, session: Session, response: Response,
    if_match: IfMatch = None,
) -> InvoiceOut:  # fmt: skip
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *FINAL)
    if row["einvoice_status"] not in ("not_configured", "failed"):
        raise Conflict("This invoice's e-invoice is not waiting for an IRN", code="EINVOICE_NOT_EXPECTED")
    taken = (
        await session.execute(
            text(
                "SELECT number FROM commerce.sales_invoices WHERE tenant_id = :t AND irn = :i AND id <> :id"
            ),
            {"t": principal.tenant_id, "i": body.irn, "id": invoice_id},
        )
    ).scalar_one_or_none()
    if taken is not None:
        raise Conflict(f"This IRN belongs to {taken}", code="IRN_IN_USE")
    values = {
        "einvoice_status": "registered",
        "irn": body.irn,
        "ack_no": body.ack_no,
        "ack_date": body.ack_date,
        "signed_qr": body.signed_qr,
        "einvoice_error": None,
    }
    row = await docs.update(session, INVOICE, row, principal.user_id, values)
    await docs.record(session, INVOICE, row, principal.user_id, action="irn_entered", note=body.irn)
    await request_eways(session, row, principal.user_id)
    set_etag(response, row["version"])
    return await out(session, row)


@router.post("/sales-invoices/{invoice_id}/einvoice/retry", summary="Send the invoice to the portal again")
async def retry_irn(
    invoice_id: UUID, principal: Accountant, session: Session, response: Response, if_match: IfMatch = None
) -> InvoiceOut:
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    docs.require_status(row, *FINAL)
    reg = await registration(session, principal.tenant_id, as_json(row["facility"]).get("tax_id"))
    if row["einvoice_status"] not in ("not_configured", "failed") or reg is None or not reg.enabled:
        raise Conflict(
            "E-invoicing is off for this GSTIN, or the invoice is not waiting", code="EINVOICE_OFF"
        )
    row = await docs.update(session, INVOICE, row, principal.user_id,
                            {"einvoice_status": "pending", "einvoice_error": None})  # fmt: skip
    await docs.record(session, INVOICE, row, principal.user_id, action="einvoice_retry")
    await request_irn(session, principal.tenant_id, invoice_id, principal.user_id)
    set_etag(response, row["version"])
    return await out(session, row)


class ReasonIn(Body):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


@router.post(
    "/sales-invoices/{invoice_id}/irn-cancelled",
    summary="Record that the IRN was cancelled on the portal (within 24 hours), so the invoice can go",
)
async def irn_cancelled(
    invoice_id: UUID, body: ReasonIn, principal: Accountant, session: Session, response: Response,
    if_match: IfMatch = None,
) -> InvoiceOut:  # fmt: skip
    row = await visible(session, principal, invoice_id, lock=True)
    check_version(if_match, row["version"])
    if row["einvoice_status"] != "registered":
        raise Conflict("The invoice has no registered IRN", code="EINVOICE_NOT_REGISTERED")
    registered_at = row["ack_date"] or row["issued_at"]
    if registered_at is not None and datetime.now(UTC) - registered_at > CANCEL_WINDOW:
        raise Conflict(
            "IRNs can only be cancelled within 24 hours: issue a credit note instead",
            code="IRN_CANCEL_WINDOW",
        )
    row = await docs.update(session, INVOICE, row, principal.user_id, {"einvoice_status": "cancelled"})
    await docs.record(session, INVOICE, row, principal.user_id, action="irn_cancelled", note=body.reason)
    set_etag(response, row["version"])
    return await out(session, row)


# --- dispatches: e-way bill -------------------------------------------------------------------------------


class EwayOut(BaseModel):
    dispatch_id: UUID
    number: str
    value: Money | None
    threshold: Money
    eway_status: Literal["not_applicable", "not_configured", "pending", "generated", "failed"]
    eway_bill_no: str | None
    eway_bill_date: datetime | None
    eway_valid_until: datetime | None
    eway_error: dict[str, Any] | None
    invoice_status: str


async def _dispatch(
    session: AsyncSession, principal: Principal, dispatch_id: UUID, *, lock: bool = False
) -> Row:
    row = await _find_dispatch(session, principal.tenant_id, dispatch_id, lock=lock)
    if row is None:
        raise NotFound(
            "This dispatch is not posted (or not known to commerce yet)", code="DISPATCH_NOT_FOUND"
        )
    require_facility(principal, await Catalog(session, principal.tenant_id).facility(row["facility_id"]))
    return row


async def _find_dispatch(
    session: AsyncSession, tenant_id: UUID, dispatch_id: UUID, *, lock: bool = False
) -> Row | None:
    statement = (
        "SELECT * FROM commerce.dispatches WHERE tenant_id = :t AND id = :d FOR UPDATE"
        if lock
        else "SELECT * FROM commerce.dispatches WHERE tenant_id = :t AND id = :d"
    )
    result = await session.execute(text(statement), {"t": tenant_id, "d": dispatch_id})
    return result.mappings().one_or_none()


async def _eway_out(session: AsyncSession, row: Row) -> EwayOut:
    facility = await Catalog(session, row["tenant_id"]).facility(row["facility_id"])
    reg = await registration(session, row["tenant_id"], facility.tax_id)
    return EwayOut(
        dispatch_id=row["id"],
        number=row["number"],
        value=row["value"],
        threshold=eway_threshold(reg),
        eway_status=row["eway_status"],
        eway_bill_no=row["eway_bill_no"],
        eway_bill_date=row["eway_bill_date"],
        eway_valid_until=row["eway_valid_until"],
        eway_error=as_json(row["eway_error"]),
        invoice_status=row["invoice_status"],
    )


@router.get("/dispatches/{dispatch_id}/eway", summary="A posted dispatch's value and e-way bill")
async def get_eway(dispatch_id: UUID, principal: Reader, session: Session) -> EwayOut:
    return await _eway_out(session, await _dispatch(session, principal, dispatch_id))


class EwayIn(Body):
    eway_bill_no: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[0-9]{12}$")]
    eway_bill_date: datetime
    valid_until: datetime | None = None


@router.post("/dispatches/{dispatch_id}/eway-bill", summary="Enter an e-way bill made on the portal")
async def enter_eway(dispatch_id: UUID, body: EwayIn, principal: Accountant, session: Session) -> EwayOut:
    row = await _dispatch(session, principal, dispatch_id, lock=True)
    if row["eway_status"] in ("pending", "generated"):
        raise Conflict("This dispatch already has (or is getting) an e-way bill", code="EWAY_EXISTS")
    await _set_eway(session, row, "generated", number=body.eway_bill_no, at=body.eway_bill_date,
                    until=body.valid_until)  # fmt: skip
    return await _eway_out(session, await _dispatch(session, principal, dispatch_id))


@router.post("/dispatches/{dispatch_id}/eway-bill/retry", summary="Ask the portal for the e-way bill again")
async def retry_eway(dispatch_id: UUID, principal: Accountant, session: Session) -> EwayOut:
    row = await _dispatch(session, principal, dispatch_id, lock=True)
    invoice = await _registered_invoice(session, row)
    facility = await Catalog(session, principal.tenant_id).facility(row["facility_id"])
    reg = await registration(session, principal.tenant_id, facility.tax_id)
    ready = reg is not None and reg.enabled and reg.eway_enabled and invoice is not None
    if row["eway_status"] not in ("not_configured", "failed") or not ready or invoice is None:
        raise Conflict(
            "E-way bills are generated by IRN: switch them on and register the dispatch's invoice first",
            code="EWAY_NOT_READY",
        )
    await _set_eway(session, row, "pending")
    await request_eway(session, principal.tenant_id, dispatch_id, invoice["id"], principal.user_id)
    return await _eway_out(session, await _dispatch(session, principal, dispatch_id))


async def _registered_invoice(session: AsyncSession, dispatch: Row) -> Row | None:
    return (
        (
            await session.execute(
                text(
                    "SELECT i.* FROM commerce.sales_invoices i WHERE i.tenant_id = :t "
                    "AND i.status <> 'cancelled' AND i.einvoice_status = 'registered' "
                    "AND EXISTS (SELECT 1 FROM commerce.sales_invoice_lines l "
                    "WHERE l.tenant_id = i.tenant_id AND l.invoice_id = i.id AND l.dispatch_id = :d) "
                    "ORDER BY i.issued_at LIMIT 1"
                ),
                {"t": dispatch["tenant_id"], "d": dispatch["id"]},
            )
        )
        .mappings()
        .one_or_none()
    )


async def _set_eway(
    session: AsyncSession,
    row: Row,
    status: str,
    *,
    number: str | None = None,
    at: datetime | None = None,
    until: datetime | None = None,
    error: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            "UPDATE commerce.dispatches SET eway_status = :s, eway_error = CAST(:e AS jsonb), "
            "eway_bill_no = CASE WHEN :s = 'generated' THEN :n ELSE eway_bill_no END, "
            "eway_bill_date = CASE WHEN :s = 'generated' THEN :at ELSE eway_bill_date END, "
            "eway_valid_until = CASE WHEN :s = 'generated' THEN :u ELSE eway_valid_until END "
            "WHERE tenant_id = :t AND id = :d"
        ),
        {
            "s": status,
            "e": docs.jsonable(error) if error else None,
            "n": number,
            "at": at,
            "u": until,
            "t": row["tenant_id"],
            "d": row["id"],
        },
    )


# --- the consumer ------------------------------------------------------------------------------------------


async def _locked_invoice(session: AsyncSession, tenant_id: UUID, invoice_id: UUID) -> Row | None:
    try:
        return await docs.load(session, INVOICE, tenant_id, invoice_id, lock=True)
    except ProblemError:
        return None


async def _invoice_failed(session: AsyncSession, row: Row, error: dict[str, Any]) -> None:
    row = await docs.update(
        session, INVOICE, row, ACTOR, {"einvoice_status": "failed", "einvoice_error": error}
    )
    await docs.record(
        session, INVOICE, row, ACTOR, action="einvoice_failed", note=str(error.get("detail"))[:500]
    )


def _attempt(
    kind: str, gstin: str, reg: Registration, envelope: Envelope, document: tuple[str, UUID, str | None]
) -> dict[str, Any]:
    return {
        "kind": kind,
        "gstin": gstin,
        "reg": reg,
        "actor": ACTOR,
        "event_id": envelope.event_id,
        "document": document,
        "started": time.monotonic(),
    }


def command_handlers(kit: EInvoiceKit) -> dict[str, Handler]:
    """``commerce.einvoice_requested`` and ``commerce.ewaybill_requested``. A portal outage raises (the
    event is retried, then dead-lettered); anything a person must fix marks the document ``failed``."""

    async def apart(tenant_id: UUID, **values: Any) -> None:
        # the handler's transaction is rolled back before a retry; the attempt still belongs in the log
        assert kit.db is not None
        async with kit.db.session() as other:
            await _deliver(other, tenant_id, **values)

    async def on_irn(session: AsyncSession, envelope: Envelope) -> None:
        tenant_id = envelope.tenant_id
        try:
            invoice_id = UUID(str(envelope.payload["invoice_id"]))
        except (KeyError, ValueError):
            return
        row = await _locked_invoice(session, tenant_id, invoice_id)
        if row is None or row["einvoice_status"] != "pending":
            return
        gstin = as_json(row["facility"]).get("tax_id") or ""
        reg = await registration(session, tenant_id, gstin)
        if reg is None or not reg.enabled:
            await docs.update(session, INVOICE, row, ACTOR, {"einvoice_status": "not_configured"})
            return
        log = _attempt("irn", gstin, reg, envelope, (INVOICE, invoice_id, row["number"]))
        try:
            document = await irp.invoice_document(session, row)
            portal = await _portal(kit, kit.vault, reg, tenant_id)
            try:
                result = await portal.register_invoice(document)
            finally:
                await portal.aclose()
        except irp.InvalidForPortal as exc:
            error = {"code": "EINVOICE_INVALID", "detail": str(exc), "problems": exc.problems}
        except PortalError as exc:
            if exc.retryable:
                await apart(tenant_id, status="failed", error=exc.problem(), **log)
                raise
            error = exc.problem()
        else:
            irn = str(result.get("Irn") or "")
            if not irn:
                error = {"code": "EINVOICE_BAD_ANSWER", "detail": "The portal returned no IRN"}
            else:
                values = {
                    "einvoice_status": "registered",
                    "irn": irn,
                    "ack_no": str(result.get("AckNo") or ""),
                    "ack_date": portal_time(str(result.get("AckDt") or "")),
                    "signed_qr": result.get("SignedQRCode"),
                    "einvoice_error": None,
                }
                row = await docs.update(session, INVOICE, row, ACTOR, values)
                await docs.record(session, INVOICE, row, ACTOR, action="einvoice_registered", note=irn)
                kept = {"irn": irn, "ack_no": values["ack_no"], "duplicate": bool(result.get("Duplicate"))}
                await _deliver(session, tenant_id, status="sent", result=kept, **log)
                await request_eways(session, row, ACTOR)
                return
        await _deliver(session, tenant_id, status="failed", error=error, **log)
        await _invoice_failed(session, row, error)

    async def on_eway(session: AsyncSession, envelope: Envelope) -> None:
        tenant_id = envelope.tenant_id
        try:
            dispatch_id = UUID(str(envelope.payload["dispatch_id"]))
            invoice_id = UUID(str(envelope.payload["invoice_id"]))
        except (KeyError, ValueError):
            return
        row = await _find_dispatch(session, tenant_id, dispatch_id, lock=True)
        if row is None or row["eway_status"] != "pending":
            return
        facility = await Catalog(session, tenant_id).facility(row["facility_id"])
        gstin = facility.tax_id or ""
        reg = await registration(session, tenant_id, gstin)
        invoice = await _locked_invoice(session, tenant_id, invoice_id)
        if reg is None or not (reg.enabled and reg.eway_enabled):
            await _set_eway(session, row, "not_configured")
            return
        log = _attempt("eway", gstin, reg, envelope, ("dispatch", dispatch_id, row["number"]))
        error: dict[str, Any]
        if invoice is None or not invoice["irn"]:
            error = {"code": "EWAY_NEEDS_IRN", "detail": "The dispatch's invoice has no IRN"}
        else:
            try:
                request = irp.eway_request(invoice["irn"], as_json(row["transport"]))
                portal = await _portal(kit, kit.vault, reg, tenant_id)
                try:
                    result = await portal.eway_by_irn(request)
                finally:
                    await portal.aclose()
            except irp.InvalidForPortal as exc:
                error = {"code": "EWAY_INVALID", "detail": str(exc), "problems": exc.problems}
            except PortalError as exc:
                if exc.retryable:
                    await apart(tenant_id, status="failed", error=exc.problem(), **log)
                    raise
                error = exc.problem()
            else:
                number = str(result.get("EwbNo") or "")
                if number:
                    await _set_eway(session, row, "generated", number=number,
                                    at=portal_time(str(result.get("EwbDt") or "")),
                                    until=portal_time(str(result.get("EwbValidTill") or "")))  # fmt: skip
                    await _deliver(session, tenant_id, status="sent", result={"eway_bill_no": number}, **log)
                    return
                error = {"code": "EINVOICE_BAD_ANSWER", "detail": "The portal returned no e-way bill number"}
        await _deliver(session, tenant_id, status="failed", error=error, **log)
        await _set_eway(session, row, "failed", error=error)

    return {IRN_REQUESTED: on_irn, EWAY_REQUESTED: on_eway}


async def on_dead_letter(session: AsyncSession, envelope: Envelope, error: str) -> None:
    """Retries are used up: mark the document failed (a person can retry it) and log it for admins."""
    problem = {"code": "EINVOICE_UNAVAILABLE", "detail": error[:1000]}
    tenant_id = envelope.tenant_id
    payload = envelope.payload
    if envelope.event_type == IRN_REQUESTED:
        row = await _locked_invoice(session, tenant_id, UUID(str(payload.get("invoice_id"))))
        if row is None:
            return
        gstin = as_json(row["facility"]).get("tax_id") or "-"
        if row["einvoice_status"] == "pending":
            await _invoice_failed(session, row, problem)
        document: tuple[str, UUID, str | None] = (INVOICE, row["id"], row["number"])
        kind = "irn"
    elif envelope.event_type == EWAY_REQUESTED:
        dispatch_id = UUID(str(payload.get("dispatch_id")))
        found = await _find_dispatch(session, tenant_id, dispatch_id, lock=True)
        if found is None:
            return
        gstin = (await Catalog(session, tenant_id).facility(found["facility_id"])).tax_id or "-"
        if found["eway_status"] == "pending":
            await _set_eway(session, found, "failed", error=problem)
        document = ("dispatch", found["id"], found["number"])
        kind = "eway"
    else:
        return
    reg = await registration(session, tenant_id, gstin)
    await _deliver(session, tenant_id, kind=kind, gstin=gstin, reg=reg, status="dead_letter", actor=ACTOR,
                   document=document, event_id=envelope.event_id, error=problem)  # fmt: skip
