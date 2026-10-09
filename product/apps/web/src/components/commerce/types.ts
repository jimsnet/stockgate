/** Shapes returned by the commerce service (services/svc-commerce/src/wms_commerce). */

import type { Address } from "../catalog/types";

export interface TaxPart {
  code: string;
  name: string;
  rate: string;
  amount: string;
}

export interface HistoryEntry {
  action: string;
  from_status: string | null;
  to_status: string;
  note: string | null;
  actor: string;
  at: string;
}

export interface PartySnapshot {
  id: string;
  code: string;
  name: string;
  tax_id: string | null;
  address: Address;
  shipping_address?: Address;
}

export const PO_STATUSES = [
  "draft",
  "submitted",
  "approved",
  "sent",
  "partially_received",
  "received",
  "closed",
  "short_closed",
  "cancelled",
] as const;
export type PoStatus = (typeof PO_STATUSES)[number];

export interface PoLine {
  id: string;
  line_no: number;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  description: string | null;
  quantity: string;
  unit_price: string;
  tax_category: string | null;
  hsn_code: string | null;
  net_amount: string;
  tax_rate: string;
  tax_amount: string;
  taxes: TaxPart[];
  expected_date: string | null;
  facility_id: string;
  received_qty: string;
  accepted_qty: string;
  rejected_qty: string;
  billed_qty: string;
  open_qty: string;
}

export interface PurchaseOrderSummary {
  id: string;
  number: string;
  status: PoStatus;
  supplier_id: string;
  supplier_code: string;
  supplier_name: string;
  facility_id: string;
  facility_code: string;
  currency: string;
  total: string;
  order_date: string;
  expected_date: string | null;
  approval_required: boolean;
  line_count: number;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface PurchaseOrder extends PurchaseOrderSummary {
  supplier: PartySnapshot;
  facility: PartySnapshot;
  exchange_rate: string;
  payment_terms_days: number;
  supplier_ref: string | null;
  notes: string | null;
  place: "intra" | "inter" | null;
  subtotal: string;
  tax_total: string;
  taxes: TaxPart[];
  over_receipt_tolerance_pct: string;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  sent_at: string | null;
  closed_at: string | null;
  review_note: string | null;
  lines: PoLine[];
  history: HistoryEntry[];
}

export interface CommerceSettings {
  po_approval_threshold: string;
  over_receipt_tolerance_pct: string;
  price_tolerance_pct: string;
  order_approval_required: boolean;
  allow_self_approval: boolean;
  default_payment_terms_days: number;
  legal_name: string | null;
  version: number;
}

export interface CommerceProfile {
  company_name: string | null;
  legal_name: string | null;
  country: string;
  base_currency: string;
  timezone: string;
}
