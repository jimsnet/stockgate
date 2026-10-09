/** Shapes returned by the commerce service (services/svc-commerce/src/wms_commerce). */

import type { Address } from "../catalog/types";
import type { Problem } from "../ops/types";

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
  billable_qty: string;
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

export const BILL_STATUSES = ["draft", "matched", "exception", "approved", "partially_paid", "paid", "cancelled"] as const;
export type BillStatus = (typeof BILL_STATUSES)[number];
export type MatchIssue = "price_above_order" | "quantity_not_accepted" | "tax_category_differs";

export interface BillLine {
  id: string;
  line_no: number;
  po_line_id: string;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  quantity: string;
  unit_price: string;
  tax_category: string | null;
  hsn_code: string | null;
  net_amount: string;
  tax_rate: string;
  tax_amount: string;
  taxes: TaxPart[];
  match_status: "ok" | "exception" | null;
  issues: MatchIssue[];
  ordered_qty: string | null;
  order_price: string | null;
  accepted_qty: string | null;
  billed_elsewhere_qty: string | null;
}

export interface BillSummary {
  id: string;
  number: string;
  status: BillStatus;
  purchase_order_id: string;
  purchase_order_number: string;
  supplier_id: string;
  supplier_code: string;
  supplier_name: string;
  facility_id: string;
  facility_code: string;
  supplier_invoice_no: string;
  supplier_invoice_date: string;
  bill_date: string;
  due_date: string;
  currency: string;
  total: string;
  paid_amount: string;
  outstanding: string;
  exception_count: number;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface PaymentRef {
  id: string;
  number: string;
  payment_date: string;
  method: string;
  reference: string | null;
  amount: string;
}

export interface Bill extends BillSummary {
  supplier: PartySnapshot;
  facility: PartySnapshot;
  exchange_rate: string;
  place: "intra" | "inter" | null;
  subtotal: string;
  tax_total: string;
  taxes: TaxPart[];
  price_tolerance_pct: string;
  notes: string | null;
  review_note: string | null;
  matched_by: string | null;
  matched_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  override_reason: string | null;
  lines: BillLine[];
  payments: PaymentRef[];
  history: HistoryEntry[];
}

export type PaymentDirection = "out" | "in";
export const PAYMENT_METHODS = ["bank_transfer", "cheque", "cash", "upi", "card", "other"] as const;
export type PaymentMethod = (typeof PAYMENT_METHODS)[number];

export interface PaymentSummary {
  id: string;
  number: string;
  direction: PaymentDirection;
  status: "posted" | "cancelled";
  party_id: string;
  party_code: string;
  party_name: string;
  payment_date: string;
  method: PaymentMethod;
  reference: string | null;
  currency: string;
  amount: string;
  allocated: string;
  unallocated: string;
  version: number;
  created_by: string;
  created_at: string;
}

export interface Payment extends PaymentSummary {
  party: PartySnapshot;
  exchange_rate: string;
  notes: string | null;
  review_note: string | null;
  allocations: { document_type: string; document_id: string; document_number: string; amount: string; created_by: string; created_at: string }[];
  history: HistoryEntry[];
}

export interface AgeingRow {
  party_id: string;
  party_code: string;
  party_name: string;
  currency: string;
  not_due: string;
  days_1_30: string;
  days_31_60: string;
  days_61_90: string;
  over_90: string;
  total: string;
  on_account: string;
}

/** An open document a payment can be allocated to (a bill now, an invoice later). */
export interface OpenDocument {
  id: string;
  number: string;
  reference: string;
  due_date: string;
  currency: string;
  total: string;
  outstanding: string;
}

export const SO_STATUSES = [
  "draft",
  "submitted",
  "confirmed",
  "in_progress",
  "ready",
  "partially_dispatched",
  "dispatched",
  "invoiced",
  "closed",
  "cancelled",
] as const;
export type SoStatus = (typeof SO_STATUSES)[number];
export type FulfilmentMode = "from_stock" | "make";

export interface ProductionRef {
  id: string;
  number: string;
  status: string;
  sku_id: string;
  quantity: string;
  made: string;
}

export interface WorkflowProblem {
  code: string;
  detail?: string | null;
  extras?: Record<string, unknown>;
}

export interface SoLine {
  id: string;
  line_no: number;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  description: string | null;
  mode: FulfilmentMode;
  quantity: string;
  unit_price: string;
  tax_category: string | null;
  hsn_code: string | null;
  net_amount: string;
  tax_rate: string;
  tax_amount: string;
  taxes: TaxPart[];
  due_date: string | null;
  facility_id: string;
  reserved_qty: string;
  made_qty: string;
  dispatched_qty: string;
  invoiced_qty: string;
  available_qty: string;
  production: ProductionRef[];
  problem: WorkflowProblem | null;
}

export interface CustomerOrderSummary {
  id: string;
  number: string;
  status: SoStatus;
  customer_id: string;
  customer_code: string;
  customer_name: string;
  facility_id: string;
  facility_code: string;
  currency: string;
  total: string;
  order_date: string;
  due_date: string | null;
  customer_ref: string | null;
  line_count: number;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface CreditCheck {
  limit: string | null;
  exposure: string;
  order: string;
  over: boolean;
}

export interface CustomerOrder extends CustomerOrderSummary {
  customer: PartySnapshot;
  facility: PartySnapshot;
  exchange_rate: string;
  payment_terms_days: number;
  notes: string | null;
  place: "intra" | "inter" | null;
  subtotal: string;
  tax_total: string;
  taxes: TaxPart[];
  approval_reasons: ("approval_required" | "credit_limit")[];
  credit: CreditCheck | null;
  workflow_error: WorkflowProblem | null;
  submitted_by: string | null;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  confirmed_at: string | null;
  started_at: string | null;
  closed_at: string | null;
  review_note: string | null;
  lines: SoLine[];
  history: HistoryEntry[];
}

/** Workflow's side of a customer order (services/svc-workflow customer_orders). */
export interface OrderStock {
  id: string;
  status: "idle" | "reserving" | "releasing";
  order_status: string;
  last_error: WorkflowProblem | null;
  version: number;
  reservations: { id: string; code: string; sku_id: string; facility_id: string; store_id: string; quantity: string; open_quantity: string; picked_quantity: string; status: string; expiry_date: string | null }[];
}

export interface SubAssembly {
  line_id: string;
  line_no: number;
  for_sku_code: string;
  sku_id: string;
  sku_code: string;
  uom_code: string;
  required: string;
  raised: string;
  made: string;
}

/** Dispatches are workflow documents (services/svc-workflow dispatches). */
export const DISPATCH_STATUSES = ["draft", "reserving", "ready", "dispatching", "dispatched", "releasing", "cancelled"] as const;
export type DispatchStatus = (typeof DISPATCH_STATUSES)[number];

export interface Transport {
  mode: "road" | "rail" | "air" | "ship";
  vehicle_number: string | null;
  transporter_name: string | null;
  transporter_id: string | null;
  document_number: string | null;
  document_date: string | null;
  distance_km: number | null;
}

export interface DispatchSummary {
  id: string;
  number: string;
  status: DispatchStatus;
  customer_order_id: string;
  customer_order_number: string;
  customer_id: string;
  customer_code: string;
  customer_name: string;
  facility_id: string;
  facility_code: string;
  line_count: number;
  dispatched_at: string | null;
  last_error: Problem | null;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface Dispatch extends DispatchSummary {
  transport: Transport | null;
  notes: string | null;
  lines: {
    id: string;
    line_no: number;
    order_line_id: string;
    order_line_no: number;
    sku_id: string;
    sku_code: string;
    sku_name: string;
    uom_code: string;
    mode: FulfilmentMode;
    quantity: string;
    dispatched_quantity: string;
  }[];
  allocations: {
    reservation_id: string;
    source: "order" | "dispatch";
    stock_item_id: string;
    code: string;
    sku_id: string;
    facility_id: string;
    store_id: string;
    quantity: string;
    picked_quantity: string;
    status: "active" | "released" | "consumed";
    expiry_date: string | null;
  }[];
  items: { stock_item_id: string; code: string; item_kind: string; sku_id: string; sku_code: string; quantity: string; expiry_date: string | null }[];
}

export interface DispatchPlan {
  customer_order_id: string;
  number: string;
  order_status: string;
  customer_code: string;
  customer_name: string;
  facility_id: string;
  lines: {
    order_line_id: string;
    line_no: number;
    sku_id: string;
    sku_code: string;
    sku_name: string;
    uom_code: string;
    mode: FulfilmentMode;
    ordered: string;
    dispatched: string;
    on_open_dispatches: string;
    remaining: string;
    held: string;
  }[];
}

export type EwayStatus = "not_applicable" | "not_configured" | "pending" | "generated" | "failed";

/** A portal answer kept on a document: the portal's code and message, and what to fix. */
export interface PortalProblem {
  code: string;
  detail?: string | null;
  problems?: string[];
}

export interface DispatchEway {
  dispatch_id: string;
  number: string;
  value: string | null;
  threshold: string;
  eway_status: EwayStatus;
  eway_bill_no: string | null;
  eway_bill_date: string | null;
  eway_valid_until: string | null;
  eway_error: PortalProblem | null;
  invoice_status: string;
}

export interface EInvoiceSetting {
  gstin: string;
  facilities: { code: string; name: string }[];
  configured: boolean;
  provider: "nic_irp" | "gsp";
  gsp_name: string | null;
  mode: "sandbox" | "production";
  enabled: boolean;
  eway_enabled: boolean;
  eway_threshold: string;
  api_base_url: string | null;
  base_url: string | null;
  credentials: "present" | "missing";
  version: number;
  updated_by: string | null;
  updated_at: string | null;
}

export interface EInvoiceDelivery {
  id: string;
  kind: "irn" | "eway" | "test";
  document_type: string | null;
  document_id: string | null;
  document_number: string | null;
  gstin: string;
  provider: string;
  mode: string;
  status: "sent" | "failed" | "dead_letter";
  result: Record<string, unknown> | null;
  error: PortalProblem | null;
  duration_ms: number | null;
  created_by: string;
  created_at: string;
}

export const INVOICE_STATUSES = ["draft", "issued", "partially_paid", "paid", "cancelled"] as const;
export type InvoiceStatus = (typeof INVOICE_STATUSES)[number];
export type EInvoiceStatus = "not_applicable" | "not_configured" | "pending" | "registered" | "failed" | "cancelled";

export interface SalesInvoiceSummary {
  id: string;
  number: string | null;
  status: InvoiceStatus;
  customer_id: string;
  customer_code: string;
  customer_name: string;
  facility_id: string;
  facility_code: string;
  invoice_date: string;
  due_date: string;
  currency: string;
  total: string;
  paid_amount: string;
  outstanding: string;
  einvoice_status: EInvoiceStatus;
  version: number;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface SalesInvoiceLine {
  id: string;
  line_no: number;
  dispatch_id: string;
  dispatch_number: string;
  customer_order_id: string;
  customer_order_number: string;
  order_line_id: string;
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
}

export interface SalesInvoice extends SalesInvoiceSummary {
  customer: PartySnapshot;
  facility: PartySnapshot;
  orders: { id: string; number: string; customer_ref: string | null }[];
  dispatches: { id: string; number: string; dispatched_at: string; transport: Transport | null }[];
  payment_terms_days: number;
  exchange_rate: string;
  place: "intra" | "inter" | null;
  supply_region: string | null;
  subtotal: string;
  tax_total: string;
  round_off: string;
  taxes: TaxPart[];
  notes: string | null;
  review_note: string | null;
  issued_by: string | null;
  issued_at: string | null;
  cancelled_at: string | null;
  irn: string | null;
  ack_no: string | null;
  ack_date: string | null;
  signed_qr: string | null;
  einvoice_error: PortalProblem | null;
  lines: SalesInvoiceLine[];
  payments: PaymentRef[];
  history: HistoryEntry[];
}

/** A posted dispatch with goods not yet on an invoice (drafts included). */
export interface InvoiceableDispatch {
  id: string;
  number: string;
  dispatched_at: string;
  customer_order_id: string;
  customer_order_number: string;
  customer_ref: string | null;
  customer_id: string;
  customer_code: string;
  customer_name: string;
  facility_id: string;
  facility_code: string;
  currency: string;
  lines: { order_line_id: string; line_no: number; sku_id: string; sku_code: string; sku_name: string; uom_code: string; dispatched: string; claimed: string; remaining: string; unit_price: string }[];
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
