export type Bucket = "day" | "week" | "month";

export interface SupplierSummary {
  bucket: Bucket;
  first: string;
  last: string;
  totals: {
    suppliers: number;
    receipts: number;
    lines: number;
    skus: number;
    inspected: number;
    rejected: number;
    pass_rate: number | null;
  };
  trend: { period: string; receipts: number; lines: number; inspected: number; rejected: number; pass_rate: number | null }[];
  reasons: { reason_code: string | null; lines: number }[];
  skus: SupplierSku[] | null;
}

export interface SupplierSku {
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom: string;
  receipts: number;
  received: string;
  inspected: string;
  failed: string;
  reject_rate: number | null;
  last_received: string;
}

export interface SupplierInsightRow {
  supplier_id: string;
  code: string;
  name: string;
  receipts: number;
  lines: number;
  skus: number;
  share: number;
  inspected: number;
  rejected: number;
  pass_rate: number | null;
  delivery_days: number | null;
  first_received: string;
  last_received: string;
  trend: number[];
}

export interface SkuPeriod {
  period: string;
  receipts: number;
  consumptions: number;
  rejections: number;
  transfers: number;
  adjustments: number;
  received: string | null;
  consumed: string | null;
  rejected: string | null;
  moved_in: string | null;
  moved_out: string | null;
  adjusted: string | null;
  on_hand: string | null;
}

export interface SkuSummary {
  bucket: Bucket;
  first: string;
  last: string;
  totals: {
    skus_in_stock: number;
    skus_moved: number;
    idle_skus: number;
    pending_qc_skus: number;
    expiring_soon: number;
    expired: number;
    receipts: number;
    consumptions: number;
    rejections: number;
    transfers: number;
    adjustments: number;
  };
  trend: SkuPeriod[];
  sku: { sku_id: string; sku_code: string; sku_name: string; uom: string } | null;
}

export interface FacilityRef {
  facility_id: string;
  code: string;
  name: string;
  type: string;
}

export interface FacilityCounts {
  receipts: number;
  consumptions: number;
  rejections: number;
  transfers_in: number;
  transfers_out: number;
  adjustments: number;
}

export interface FacilityHeld {
  skus: number;
  items: number;
  pending_items: number;
  failed_items: number;
  expiring_soon: number;
  expired: number;
}

export interface FacilitySummary {
  bucket: Bucket;
  first: string;
  last: string;
  totals: FacilityHeld & FacilityCounts & { movements: number };
  trend: (FacilityCounts & { period: string })[];
  busiest: { facility_id: string; code: string; name: string; movements: number[] }[];
  focus: FacilityRef | null;
  trail: FacilityRef[];
}

export interface FacilityInsightRow extends FacilityRef, FacilityHeld, FacilityCounts {
  children: number;
  movements: number;
  share: number | null;
  last_movement: string | null;
  trend: number[];
}

export interface ProductionFigures {
  requests: number;
  lines: number;
  recorded: number;
  over_expected: number;
  expected_rate: number | null;
  actual_rate: number | null;
}

export interface MaterialWaste extends ProductionFigures {
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom: string;
  issued: string;
  expected: string;
  actual: string | null;
  gap: number | null;
}

export interface ProductionSummary {
  bucket: Bucket;
  first: string;
  last: string;
  totals: ProductionFigures & { products: number; materials: number };
  trend: (ProductionFigures & { period: string })[];
  over_plan: MaterialWaste[];
  materials: MaterialWaste[] | null;
  product: { sku_id: string | null; sku_code: string | null; sku_name: string | null; uom: string | null; planned: string | null; made: string | null } | null;
}

export interface ProductInsightRow extends ProductionFigures {
  product_id: string | null;
  sku_code: string | null;
  sku_name: string | null;
  uom: string | null;
  planned: string | null;
  made: string | null;
  materials: number;
  gap: number | null;
  last_issued: string;
  trend: number[];
}

export interface InspectorSummary {
  bucket: Bucket;
  first: string;
  last: string;
  totals: {
    inspectors: number;
    decisions: number;
    rejects: number;
    reject_rate: number | null;
    corrections: number;
    scanned: number | null;
    wait_hours: number | null;
    inspections: number;
    completed: number;
    open_now: number;
    waiting_items: number;
    oldest_open_hours: number | null;
  };
  trend: { period: string; decisions: number; rejects: number; corrections: number; wait_hours: number | null }[];
  channels: { key: string | null; decisions: number }[];
  reasons: { key: string | null; decisions: number }[];
  inspector: { user_id: string; name: string | null } | null;
}

export interface InspectorInsightRow {
  user_id: string;
  name: string | null;
  decisions: number;
  rejects: number;
  reject_rate: number | null;
  corrections: number;
  scanned: number | null;
  wait_hours: number | null;
  inspections: number;
  active_days: number;
  last_decision: string;
  trend: number[];
}

export interface SkuInsightRow {
  sku_id: string;
  sku_code: string;
  sku_name: string;
  uom: string;
  on_hand: string;
  available: string;
  pending_qc: string;
  received: string;
  consumed: string;
  rejected: string;
  reject_rate: number | null;
  net_change: string;
  daily_use: string;
  days_of_cover: number | null;
  last_movement: string | null;
  trend: string[];
}
