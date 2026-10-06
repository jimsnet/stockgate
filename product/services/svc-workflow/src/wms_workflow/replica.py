"""Local copy of the catalog master data workflow needs, fed by ``wms.catalog.events``."""

from __future__ import annotations

from wms_common.consumer import Handler
from wms_common.replica import CATALOG_TOPIC, ReplicaRecord
from wms_common.replica import catalog_handlers as _catalog_handlers

__all__ = ["CATALOG_TOPIC", "catalog_handlers"]


class UomRecord(ReplicaRecord):
    code: str
    decimal_places: int
    status: str


class SkuRecord(ReplicaRecord):
    sku_code: str
    name: str
    item_type: str = "raw_material"  # absent from events published before product types existed
    tracking_mode: str
    serialize_on: str | None
    base_uom_code: str
    requires_qc: bool
    re_qc_on_transfer: bool
    status: str


class FacilityRecord(ReplicaRecord):
    code: str
    name: str
    path: str
    status: str


class StoreRecord(ReplicaRecord):
    code: str
    name: str
    kind_code: str
    allocatable: bool
    is_default: bool
    status: str


class SupplierRecord(ReplicaRecord):
    code: str
    name: str
    status: str


def catalog_handlers() -> dict[str, Handler]:
    return _catalog_handlers(
        "workflow",
        (
            ("uom", "uoms", UomRecord),
            ("sku", "skus", SkuRecord),
            ("facility", "facilities", FacilityRecord),
            ("store", "stores", StoreRecord),
            ("supplier", "suppliers", SupplierRecord),
        ),
    )
