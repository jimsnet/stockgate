/** Shapes returned by the catalog service (see services/svc-catalog/src/wms_catalog/models.py). */

export interface Audited {
  id: string;
  version: number;
  status: "active" | "inactive";
  created_at: string;
  updated_at: string;
}

export const FACILITY_TYPES = ["site", "warehouse", "zone", "rack", "bin"] as const;
export type FacilityType = (typeof FACILITY_TYPES)[number];

export interface Facility extends Audited {
  code: string;
  name: string;
  type: FacilityType;
  parent_id: string | null;
  path: string;
  timezone: string | null;
}

export interface FacilityNode extends Facility {
  children: FacilityNode[];
}

export interface Department extends Audited {
  code: string;
  name: string;
}

export interface StoreKind extends Audited {
  code: string;
  name: string;
  default_allocatable: boolean;
}

export interface Store extends Audited {
  code: string;
  name: string;
  kind_code: string;
  department_id: string | null;
  allocatable: boolean;
  is_default: boolean;
}

export interface Uom extends Audited {
  code: string;
  name: string;
  decimal_places: number;
}

export const TRACKING_MODES = ["lot_quantity", "serialized_item", "expiry_group"] as const;
export type TrackingMode = (typeof TRACKING_MODES)[number];

export interface Sku extends Audited {
  sku_code: string;
  name: string;
  description: string | null;
  category: string | null;
  tracking_mode: TrackingMode;
  serialize_on: "receive" | "demand" | null;
  base_uom_id: string;
  base_uom_code: string;
  shelf_life_days: number | null;
  default_block_size: number | null;
  requires_qc: boolean;
  re_qc_on_transfer: boolean;
}

/** HTML patterns mirroring the service's code rules (input is upper-cased before sending) */
export const CODE_PATTERN = "[A-Za-z0-9][A-Za-z0-9_\\-]{0,31}";
export const SKU_PATTERN = "[A-Za-z0-9][A-Za-z0-9._/\\-]{0,63}";
export const UOM_PATTERN = "[A-Za-z0-9][A-Za-z0-9_./\\-]{0,15}";
export const KIND_PATTERN = "[a-z][a-z0-9_]{0,31}";
