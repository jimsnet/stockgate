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

export interface Address {
  line1: string | null;
  line2: string | null;
  city: string | null;
  /** state or province code; decides intra- or inter-region tax */
  region: string | null;
  postal_code: string | null;
  country: string | null;
}

export interface Facility extends Audited {
  code: string;
  name: string;
  type: FacilityType;
  parent_id: string | null;
  path: string;
  timezone: string | null;
  /** tax registration (GSTIN in India) of the site that sells or buys */
  tax_id: string | null;
  address: Address | null;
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
export const ITEM_TYPES = ["raw_material", "semi_finished", "finished"] as const;
export type ItemType = (typeof ITEM_TYPES)[number];
/** product types a recipe can make */
export const MADE_TYPES: readonly ItemType[] = ["semi_finished", "finished"];

export interface Sku extends Audited {
  sku_code: string;
  name: string;
  description: string | null;
  category: string | null;
  /** 14 digits (shorter GTINs are zero-padded) */
  gtin: string | null;
  item_type: ItemType;
  tracking_mode: TrackingMode;
  serialize_on: "receive" | "demand" | null;
  base_uom_id: string;
  base_uom_code: string;
  shelf_life_days: number | null;
  default_block_size: number | null;
  requires_qc: boolean;
  re_qc_on_transfer: boolean;
  tax_category: string | null;
  hsn_code: string | null;
  purchase_price: string | null;
  sale_price: string | null;
}

export const QR_PARSERS = ["opaque", "gs1", "url_template", "regex"] as const;
export type QrParser = (typeof QR_PARSERS)[number];
export const DATE_FORMATS = ["YYMMDD", "YYYYMMDD", "YYYY-MM-DD", "DD/MM/YYYY", "DD.MM.YYYY"] as const;
export const GS1_IDENTITIES = ["auto", "sscc", "gtin_serial", "element_string"] as const;

export type QrProfile =
  | { parser: "opaque" }
  | { parser: "gs1"; identity: (typeof GS1_IDENTITIES)[number] }
  | { parser: "url_template"; template: string; date_format: string }
  | { parser: "regex"; pattern: string; date_format: string };

export interface Supplier extends Audited {
  code: string;
  name: string;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  notes: string | null;
  qr_profile: QrProfile;
  tax_id: string | null;
  address: Address | null;
  currency: string | null;
  payment_terms_days: number | null;
}

export interface Customer extends Audited {
  code: string;
  name: string;
  contact_name: string | null;
  email: string | null;
  phone: string | null;
  notes: string | null;
  tax_id: string | null;
  billing_address: Address | null;
  /** where goods go (decides the place of supply); the billing address when not given */
  shipping_address: Address | null;
  currency: string | null;
  payment_terms_days: number | null;
  credit_limit: string | null;
}

/** What a supplier's QR profile read from a scan (catalog: POST /suppliers/{id}/parse). */
export interface ParsedScan {
  code: string;
  lot: string | null;
  expiry_date: string | null;
  production_date: string | null;
  quantity: string | null;
  gtin: string | null;
  serial: string | null;
  sscc: string | null;
}

/** HTML patterns mirroring the service's code rules (input is upper-cased before sending) */
export const CODE_PATTERN = "[A-Za-z0-9][A-Za-z0-9_\\-]{0,31}";
export const SKU_PATTERN = "[A-Za-z0-9][A-Za-z0-9._/\\-]{0,63}";
export const UOM_PATTERN = "[A-Za-z0-9][A-Za-z0-9_./\\-]{0,15}";
export const KIND_PATTERN = "[a-z][a-z0-9_]{0,31}";
