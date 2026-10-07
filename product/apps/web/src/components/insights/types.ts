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
