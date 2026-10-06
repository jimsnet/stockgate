"""Label data and the print audit (P-Q03).

The browser draws the labels (QR code, tenant logo and colours, any script incl. Hindi and Arabic) and
prints them with print CSS; "Save as PDF" in the print dialog gives a PDF. This service says what goes on
each label and records every print: who printed which codes, when, and why when it was a reprint.

A stock label (pack, lot, group, unit) is a physical identity: printing one again creates a second label
for the same stock, so a reprint needs a reason. SKU and location labels can be printed freely.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import text
from wms_common.context import Session
from wms_common.errors import Conflict, ProblemError

from .common import Body, Operator, Reader, Target, parse
from .resolve import Kind, lookup

router = APIRouter(tags=["labels"])

Layout = Literal["small", "medium", "large", "sheet"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
MAX_LABELS = 500


class LabelsIn(Body):
    values: list[Annotated[str, StringConstraints(min_length=1, max_length=512)]] = Field(
        min_length=1, max_length=MAX_LABELS
    )
    layout: Layout = "medium"
    copies: int = Field(default=1, ge=1, le=20)
    reason: Reason | None = None  # required when a stock label was printed before


class Label(BaseModel):
    target: Target  # the QR payload is <tenant scheme><target>/<code>
    kind: Kind
    code: str
    title: str  # SKU name, or facility / store name
    subtitle: str | None  # SKU code
    uom: str | None
    pack_code: str | None
    unit_index: int | None
    expiry_date: date | None


class PrintOut(BaseModel):
    print_id: UUID
    reprint: bool
    layout: Layout
    copies: int
    labels: list[Label]


class PrintRecord(BaseModel):
    id: UUID
    layout: str
    copies: int
    codes: list[str]
    reprint: bool
    reason: str | None
    printed_by: str
    printed_at: datetime


@router.post("/labels", summary="What to print on each label; records the print (reprints need a reason)")
async def print_labels(body: LabelsIn, principal: Operator, session: Session) -> PrintOut:
    labels: list[Label] = []
    unknown: list[str] = []
    for value in dict.fromkeys(body.values):  # once each, in the order given
        scanned = parse(value)
        found = await lookup(session, principal, value, scanned, light=True) if scanned else None
        if found is None:
            unknown.append(value)
            continue
        if found.sku is not None:
            title, subtitle, uom = found.sku.name, found.sku.code, found.sku.uom
        else:
            title, subtitle, uom = found.name or found.code, None, None
        labels.append(
            Label(
                target=found.target,
                kind=found.kind,
                code=found.code,
                title=title,
                subtitle=subtitle,
                uom=uom,
                pack_code=found.pack_code,
                unit_index=found.unit_index,
                expiry_date=found.expiry_date,
            )
        )
    if unknown:
        raise ProblemError(
            "Some values are not known codes",
            status=422,
            code="CODE_NOT_FOUND",
            extras={"values": unknown[:50]},
        )
    stock = [label.code for label in labels if label.target == "item"]
    printed: list[str] = []
    if stock:
        printed = sorted(
            {
                code
                for (codes,) in await session.execute(
                    text(
                        "SELECT codes FROM qr.label_prints "
                        "WHERE tenant_id = :t AND codes && CAST(:c AS text[])"
                    ),
                    {"t": principal.tenant_id, "c": stock},
                )
                for code in codes
                if code in stock
            }
        )
    if (printed or (body.copies > 1 and stock)) and body.reason is None:
        raise Conflict(
            "These stock labels were printed before; give a reason to print them again",
            code="REPRINT_REASON_REQUIRED",
            extras={"codes": printed[:50] or stock[:50]},
        )
    print_id = uuid4()
    await session.execute(
        text(
            "INSERT INTO qr.label_prints (tenant_id, id, template, copies, codes, reprint, reason, "
            "printed_by) VALUES (:t, :id, :layout, :copies, :codes, :reprint, :reason, :by)"
        ),
        {
            "t": principal.tenant_id,
            "id": print_id,
            "layout": body.layout,
            "copies": body.copies,
            "codes": [label.code for label in labels],
            "reprint": bool(printed),
            "reason": body.reason,
            "by": principal.user_id,
        },
    )
    return PrintOut(
        print_id=print_id, reprint=bool(printed), layout=body.layout, copies=body.copies, labels=labels
    )


@router.get("/labels/prints", summary="Label print history, newest first (audit)")
async def list_prints(
    principal: Reader,
    session: Session,
    code: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[PrintRecord]:
    where, params = "tenant_id = :t", {"t": principal.tenant_id, "l": limit, "o": offset}
    if code:
        where += " AND :code = ANY(codes)"
        params["code"] = code
    rows = await session.execute(
        text(
            "SELECT id, template AS layout, copies, codes, reprint, reason, printed_by, printed_at "  # noqa: S608
            f"FROM qr.label_prints WHERE {where} ORDER BY printed_at DESC LIMIT :l OFFSET :o"
        ),
        params,
    )
    return [PrintRecord.model_validate(dict(r)) for r in rows.mappings()]
