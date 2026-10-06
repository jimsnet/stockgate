"""Shared building blocks: roles, field types, scanned value parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, PlainSerializer
from wms_common.auth import Principal
from wms_common.context import require_roles

# --- roles (the same sets as workflow, so an offered action is one the caller may perform) -------------

ADMIN_ROLES = ("platform_admin", "tenant_admin")
SERVICE_ROLES = ("service_worker",)
READ_ROLES = (*ADMIN_ROLES, "supervisor", "quality_inspector", "operator", "viewer", *SERVICE_ROLES)
OPERATE_ROLES = (*ADMIN_ROLES, "supervisor", "operator", *SERVICE_ROLES)
QC_ROLES = (*ADMIN_ROLES, "supervisor", "quality_inspector", *SERVICE_ROLES)

Reader = Annotated[Principal, Depends(require_roles(*READ_ROLES))]
Operator = Annotated[Principal, Depends(require_roles(*OPERATE_ROLES))]

_SIX = Decimal("0.000001")
Qty = Annotated[Decimal, PlainSerializer(lambda d: str(Decimal(d).quantize(_SIX)), return_type=str)]


class Body(BaseModel):
    """Request bodies reject unknown fields (a typo must not be silently dropped)."""

    model_config = ConfigDict(extra="forbid")


# --- scanned values ----------------------------------------------------------------------------------

CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$")
_URI_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://(?P<rest>.+)$")
Target = Literal["item", "sku", "facility", "store"]
TARGETS: tuple[Target, ...] = ("item", "sku", "facility", "store")


@dataclass(frozen=True)
class Scanned:
    code: str
    target: Target | None  # None = not stated: try a stock code, then SKU, facility and store codes


def parse(value: str) -> Scanned | None:
    """A label payload ``<scheme>://<target>/<code>`` or a bare code (typed or from a 1D barcode)."""
    value = value.strip()
    match = _URI_RE.match(value)
    if match is not None:
        rest = match.group("rest")
        head, _, tail = rest.partition("/")
        if head in TARGETS and tail:
            return Scanned(tail, head) if CODE_RE.match(tail) else None
        value = rest
    return Scanned(value, None) if CODE_RE.match(value) else None
