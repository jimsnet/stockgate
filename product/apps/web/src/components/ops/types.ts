/** Shapes returned by the workflow, inventory and QR services (see their pydantic models). */

export interface Problem {
  code: string;
  detail: string | null;
  status: number | null;
  extras: Record<string, unknown>;
  at: string | null;
}

interface DocBase {
  id: string;
  number: string;
  status: string;
  last_error: Problem | null;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface ReceiptLine {
  line_no: number;
  sku_id: string;
  sku_code: string;
  quantity: string;
  lot_code: string | null;
  manufacture_date?: string | null;
  expiry_date: string | null;
  block_size: number | null;
  /** one pack split by expiry */
  groups?: { quantity: string; expiry_date: string | null }[] | null;
  /** one entry per serialized unit; null = the line's expiry */
  unit_expiry?: (string | null)[] | null;
  supplier_code: string | null;
  supplier_raw: string | null;
  override_reason: string | null;
  override_by: string | null;
  /** the purchase order line this delivers */
  po_line_id?: string | null;
  accepted_quantity?: string | null;
  rejected_quantity?: string | null;
}

/** A purchase order that can still be received (workflow's copy), with what is still open per line. */
export interface OpenOrder {
  id: string;
  number: string;
  status: string;
  supplier_id: string;
  facility_id: string;
  over_receipt_tolerance_pct: string;
  lines: {
    id: string;
    line_no: number;
    sku_id: string;
    sku_code: string;
    quantity: string;
    received: string;
    open: string;
    facility_id: string;
    expected_date: string | null;
  }[];
}

/** Where a supplier's code was received before (inventory). */
export interface SupplierCodeRecord {
  id: string;
  supplier_id: string;
  code: string;
  raw: string | null;
  sku_id: string;
  pack_id: string | null;
  pack_code: string | null;
  stock_item_id: string;
  stock_item_code: string;
  transaction_id: string;
  received_at: string;
  override_reason: string | null;
  override_by: string | null;
}

export interface Receipt extends DocBase {
  facility_id: string;
  facility_code: string;
  store_id: string | null;
  /** null only on receipts from before suppliers were required */
  supplier_id: string | null;
  supplier_code: string | null;
  supplier_name: string | null;
  purchase_order_id?: string | null;
  purchase_order_number?: string | null;
  source_ref: string | null;
  line_count: number;
  created_by: string;
  posted_at: string | null;
  notes?: string | null;
  lines?: ReceiptLine[];
  result?: {
    packs: { id: string; code: string }[];
    stock_items: { id: string; kind: string; code: string; pack_id: string | null }[];
    supplier_codes?: { code: string; pack_code: string | null; stock_item_code: string; override_by: string | null }[];
  } | null;
  inspection_id?: string | null;
}

export interface InspectionLine {
  line_no: number;
  stock_item_id: string;
  code: string;
  sku_id: string;
  sku_code: string;
  quantity: string;
  passed_quantity: string | null;
  failed_quantity: string | null;
  reason_code: string | null;
  notes: string | null;
  decided_by: string | null;
  decided_at: string | null;
}

export interface Inspection extends DocBase {
  facility_id: string;
  facility_code: string;
  source_type: string;
  source_id: string;
  source_number: string;
  source_actor: string | null;
  line_count: number;
  decided_count: number;
  completed_at: string | null;
  completed_by: string | null;
  lines?: InspectionLine[];
}

export interface Decision {
  line_no: number;
  passed_quantity: string;
  failed_quantity: string;
  reason_code: string | null;
  notes: string | null;
  via: "form" | "bulk" | "scan";
  decided_by: string;
  decided_at: string;
}

export const QC_REASONS = ["damaged", "expired", "wrong_item", "contaminated", "quantity_mismatch", "documentation", "other"] as const;

export interface IssueLine {
  line_no: number;
  sku_id: string;
  sku_code: string;
  /** wastage included */
  quantity: string;
  /** the part of quantity expected to be wasted (from the recipe) */
  wastage_quantity: string;
  fulfilled_quantity: string;
  /** really wasted, recorded after issuing; null = not recorded yet */
  wasted_quantity: string | null;
  wastage_notes: string | null;
  wastage_recorded_by: string | null;
  wastage_recorded_at: string | null;
}

/** A row of the wastage report: one material, one product and material, or one issue line. */
export interface WastageRow {
  material_sku_id: string;
  material: string;
  material_name: string;
  uom: string;
  product_sku_id: string | null;
  product: string | null;
  issue_id: string | null;
  number: string | null;
  line_no: number | null;
  facility: string | null;
  issued_at: string | null;
  notes: string | null;
  recorded_by: string | null;
  recorded_at: string | null;
  requests: number;
  issued: string;
  /** recipe wastage in proportion to what was issued */
  expected: string;
  actual: string | null;
  variance: string | null;
  expected_rate: number | null;
  rate: number | null;
  unrecorded: number;
}

/** One level of where stock sits (warehouse, zone, rack, bin ...). */
export interface PlaceStep {
  id: string;
  code: string;
  name: string;
}

export interface Reservation {
  id: string;
  stock_item_id: string;
  code: string;
  sku_id: string;
  facility_id: string;
  store_id: string;
  /** the facility and the ones containing it, outermost first */
  location?: PlaceStep[];
  quantity: string;
  open_quantity: string;
  picked_quantity: string;
  status: string;
  expiry_date: string | null;
}

export interface Issue extends DocBase {
  facility_id: string;
  facility_code: string;
  store_id: string | null;
  strategy: "fefo" | "fifo";
  cost_center: string | null;
  needed_by: string | null;
  /** set when the lines came from a product's recipe */
  recipe_id: string | null;
  recipe_code: string | null;
  /** set when production was raised for a customer order */
  customer_order_id?: string | null;
  customer_order_line_id?: string | null;
  customer_order_number?: string | null;
  produce_sku_id: string | null;
  produce_sku_code: string | null;
  produce_quantity: string | null;
  line_count: number;
  created_by: string;
  approved_by: string | null;
  approved_at: string | null;
  reserved_until: string | null;
  fulfilled_at: string | null;
  closed_at: string | null;
  notes?: string | null;
  lines?: IssueLine[];
  reservations?: Reservation[];
  consumed?: Consumed[];
  /** the product batches a production issue made */
  outputs?: IssueOutput[];
  /** an output was sent to inventory and its answer is awaited */
  recording_output?: boolean;
}

export interface IssueOutput {
  stock_item_id: string;
  code: string;
  item_kind: "lot" | "expiry_group" | "serial_item";
  sku_id: string;
  sku_code: string;
  facility_id: string;
  store_id: string;
  location?: PlaceStep[];
  qc_status: "pending" | "passed" | "failed";
  quantity: string;
  expiry_date: string | null;
  recorded_at: string;
  recorded_by: string;
}

export interface RecipeLine {
  line_no: number;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  base_uom_code: string;
  quantity: string;
  wastage_quantity: string;
}

/** What a semi-finished or finished product is made of (workflow: /recipes). */
export interface Recipe {
  id: string;
  code: string;
  name: string;
  output_sku_id: string;
  output_sku_code: string;
  output_sku_name: string;
  output_uom_code: string;
  /** how much one batch makes */
  output_quantity: string;
  status: "active" | "inactive";
  line_count: number;
  version: number;
  updated_by: string;
  updated_at: string;
  notes?: string | null;
  lines?: RecipeLine[];
}

/** The active recipe scaled to a quantity to make (workflow: /recipes/requirements). */
export interface Requirements {
  recipe_id: string;
  recipe_code: string;
  output_sku_code: string;
  quantity: string;
  lines: { sku_id: string; sku_code: string; base_uom_code: string; quantity: string; wastage_quantity: string; total_quantity: string }[];
}

/** What an issue took from one stock item; the code is the lot, unit or pack that went out. */
export interface Consumed {
  stock_item_id: string;
  code: string;
  item_kind: "lot" | "expiry_group" | "serial_item";
  sku_id: string;
  sku_code: string;
  facility_id: string;
  store_id: string;
  location?: PlaceStep[];
  quantity: string;
  expiry_date: string | null;
  last_issued_at: string;
}

export interface TransferLine {
  line_no: number;
  sku_id: string;
  sku_code: string;
  stock_item_id: string | null;
  code: string | null;
  qc_status: "pending" | "passed" | "failed";
  quantity: string;
}

export interface Transit {
  id: string;
  stock_item_id: string;
  code: string;
  sku_id: string;
  qc_status: string;
  quantity: string;
  status: "in_transit" | "received";
  expiry_date: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
}

export interface Transfer extends DocBase {
  kind: "relocation" | "custody" | "relocation_custody";
  route_id: string;
  route_code: string;
  from_facility_id: string;
  from_store_id: string;
  to_facility_id: string;
  to_store_id: string;
  reason: string | null;
  re_qc: boolean;
  requires_approval_role: string | null;
  created_by: string;
  approved_by: string | null;
  shipped_at: string | null;
  received_at: string | null;
  lines?: TransferLine[];
  transit?: Transit[];
  inspection_id?: string | null;
}

export const CORRECTION_REASONS = ["count_difference", "damaged", "expired", "lost", "found", "data_entry", "other"] as const;
export type CorrectionReason = (typeof CORRECTION_REASONS)[number];

export interface CorrectionLine {
  line_no: number;
  stock_item_id: string;
  code: string;
  sku_id: string;
  sku_code: string;
  uom_code: string | null;
  facility_id: string;
  store_id: string;
  qc_status: "pending" | "passed" | "failed";
  /** what the system showed when the line was added */
  expected: string;
  counted: string;
  delta: string;
}

export interface Correction extends DocBase {
  facility_id: string;
  facility_code: string;
  reason_code: CorrectionReason;
  line_count: number;
  increase_lines: number;
  decrease_lines: number;
  created_by: string;
  submitted_at: string | null;
  approved_by: string | null;
  approved_at: string | null;
  rejected_by: string | null;
  rejected_at: string | null;
  posted_at: string | null;
  notes?: string | null;
  review_note?: string | null;
  lines?: CorrectionLine[];
}

export interface Route {
  id: string;
  version: number;
  code: string;
  name: string;
  src_store_kind: string | null;
  src_store_id: string | null;
  src_facility_id: string | null;
  dst_store_kind: string | null;
  dst_store_id: string | null;
  dst_facility_id: string | null;
  requires_approval_role: "supervisor" | "tenant_admin" | null;
  re_qc: boolean;
  allow_reverse: boolean;
  enabled: boolean;
}

export interface WorkflowSettings {
  require_issue_approval: boolean;
  allow_self_approval: boolean;
  qc_by_other_user: boolean;
  reservation_hold_days: number;
  email_approvals: boolean;
  email_qc: boolean;
  email_outcomes: boolean;
  email_qc_failures: boolean;
  version: number;
  updated_by: string | null;
  updated_at: string | null;
}

export interface Balance {
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  facility_id: string;
  facility_code: string;
  store_id: string;
  store_code: string;
  on_hand: string;
  pending_qc: string;
  qc_failed: string;
  reserved: string;
  expired: string;
  available: string;
}

export interface StockRow {
  holding_id: string;
  stock_item_id: string;
  kind: "lot" | "expiry_group" | "serial_item";
  code: string;
  sku_id: string;
  sku_code: string;
  pack_id: string | null;
  pack_code: string | null;
  unit_index: number | null;
  facility_id: string;
  facility_code: string;
  store_id: string;
  store_code: string;
  qc_status: "pending" | "passed" | "failed";
  quantity: string;
  reserved: string;
  manufacture_date?: string | null;
  expiry_date: string | null;
  expired: boolean;
  received_at: string;
  /** The batch code on the supplier's label. */
  supplier_code?: string | null;
  /** the receipt (or production issue) that brought the stock in */
  source_type?: string | null;
  source_id?: string | null;
  source_number?: string | null;
  /** the inspection that passed or failed this quantity */
  qc_document_id?: string | null;
  qc_number?: string | null;
}

/** A document as inventory records it (number from workflow; null on stock posted before numbers were kept). */
export interface DocRef {
  document_type: string | null;
  document_id: string | null;
  document_number: string | null;
}

export interface TraceItem {
  stock_item_id: string;
  kind: "lot" | "expiry_group" | "serial_item";
  code: string;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  pack_id: string | null;
  pack_code: string | null;
  manufacture_date: string | null;
  expiry_date: string | null;
  origins: (DocRef & { kind: "receipt" | "production"; quantity: string; occurred_at: string })[];
}

/** A batch that went into the one above it, through ``document`` (the production issue). */
export interface TraceInput {
  item: TraceItem;
  document: DocRef;
  quantity: string;
  inputs: TraceInput[];
}

/** An issue that consumed the batch above it, and the product batches it made (none for plain use). */
export interface TraceUse {
  document: DocRef;
  quantity: string;
  occurred_at: string;
  outputs: { item: TraceItem; quantity: string; used_in: TraceUse[] }[];
}

export interface TraceEvent extends DocRef {
  occurred_at: string;
  kind: string;
  direction: "in" | "out";
  quantity: string;
  qc_status: "pending" | "passed" | "failed";
  facility_id: string;
  facility_code: string;
  store_code: string;
  actor: string;
}

export interface Trace {
  item: TraceItem;
  on_hand: { facility_id: string; facility_code: string; store_code: string; qc_status: "pending" | "passed" | "failed"; quantity: string }[];
  events: TraceEvent[];
  inputs: TraceInput[];
  used_in: TraceUse[];
  truncated: boolean;
}

/** A batch, unit or pack content found by code, whether or not any is left (inventory: /stock-items). */
export interface StockItemHit {
  stock_item_id: string;
  kind: "lot" | "expiry_group" | "serial_item";
  code: string;
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom_code: string;
  pack_id: string | null;
  pack_code: string | null;
  unit_index: number | null;
  expiry_date: string | null;
  /** brought in by the document filtered on, else by all receipts and production */
  received: string;
  on_hand: string;
  on_hand_pending: string;
  on_hand_failed: string;
  source_type: string | null;
  source_id: string | null;
  source_number: string | null;
}

export type ScanAction = "qc" | "pick" | "dispatch_pick" | "transfer_add" | "transfer_confirm";

export interface ResolvedAction {
  action: ScanAction | "print_label";
  document_id: string | null;
  number: string | null;
  stock_item_id: string | null;
  sku_id: string | null;
  facility_id: string | null;
  store_id: string | null;
  qc_status: string | null;
  quantity: string | null;
}

export interface Resolved {
  value: string;
  target: "item" | "sku" | "facility" | "store";
  kind: string;
  code: string;
  id: string;
  name: string | null;
  sku: { id: string; code: string; name: string; tracking_mode: string; uom: string } | null;
  pack_code: string | null;
  unit_index: number | null;
  expiry_date: string | null;
  contents: { code: string; kind: string; unit_index: number | null; expiry_date: string | null; quantity: string }[];
  positions: { facility_id: string; facility_code: string; store_id: string; store_code: string; qc_status: string; quantity: string; reserved: string }[];
  documents: { relation: string; document_type: string; document_id: string; number: string | null; status: string | null; quantity: string }[];
  actions: ResolvedAction[];
}

export interface ScanResult {
  action: ScanAction;
  code: string;
  document_type: string;
  document_id: string;
  number: string;
  status: string;
  version: number;
  detail: Record<string, unknown>;
}

export interface Label {
  target: string;
  kind: string;
  code: string;
  title: string;
  subtitle: string | null;
  uom: string | null;
  pack_code: string | null;
  unit_index: number | null;
  expiry_date: string | null;
}

export interface LabelBatch {
  print_id: string;
  reprint: boolean;
  layout: "small" | "medium" | "large" | "sheet";
  copies: number;
  labels: Label[];
}

/** Statuses in which a document waits for inventory's answer over Kafka */
export const WAITING = new Set(["posting", "reserving", "fulfilling", "releasing", "shipping", "receiving", "dispatching"]);
