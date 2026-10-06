"""Local copy of catalog master data, fed by ``wms.catalog.events`` (see ``wms_common.replica``)."""

from __future__ import annotations

from wms_common.consumer import Handler
from wms_common.replica import CATALOG_TOPIC, ReplicaRecord
from wms_common.replica import catalog_handlers as _catalog_handlers

__all__ = ["CATALOG_TOPIC", "catalog_handlers"]


class UomEvent(ReplicaRecord):
    code: str
    decimal_places: int
    status: str


class SkuEvent(ReplicaRecord):
    sku_code: str
    name: str
    tracking_mode: str
    serialize_on: str | None
    base_uom_code: str
    shelf_life_days: int | None
    default_block_size: int | None
    requires_qc: bool
    re_qc_on_transfer: bool
    status: str


class FacilityEvent(ReplicaRecord):
    code: str
    name: str
    type: str
    path: str
    status: str


class StoreEvent(ReplicaRecord):
    code: str
    name: str
    kind_code: str
    allocatable: bool
    is_default: bool
    status: str


def catalog_handlers() -> dict[str, Handler]:
    return _catalog_handlers(
        "inventory",
        (
            ("uom", "uoms", UomEvent),
            ("sku", "skus", SkuEvent),
            ("facility", "facilities", FacilityEvent),
            ("store", "stores", StoreEvent),
        ),
    )
