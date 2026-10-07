"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";
import type { Option } from "./ui";

const BASE = "/app/inventory";
const QC = ["passed", "pending", "failed"] as const;

/** What the inventory page shows; kept in its address so a drill-down can be linked to and undone with Back. */
export interface InventoryState {
  tab: "balances" | "stock" | "trace";
  facility: Option | null;
  sku: Option | null;
  store_id: string;
  /** stock code search on the batches tab, and the search on the traceability tab */
  code: string;
  /** QC status filter on the batches tab */
  qc: "" | "passed" | "pending" | "failed";
  /** the stock item traced on the traceability tab */
  item: Option | null;
}

function toSearch(s: Partial<InventoryState>): string {
  const p = new URLSearchParams();
  if (s.tab === "stock" || s.tab === "trace") p.set("tab", s.tab);
  if (s.tab === "trace" && s.item) {
    p.set("item", s.item.id);
    p.set("item_code", s.item.label);
  }
  if (s.sku) {
    p.set("sku", s.sku.id);
    p.set("sku_code", s.sku.label);
  }
  if (s.facility) {
    p.set("facility", s.facility.id);
    p.set("facility_code", s.facility.label);
  }
  if (s.store_id) p.set("store", s.store_id);
  if (s.code) p.set("code", s.code);
  if (s.tab === "stock" && s.qc) p.set("qc", s.qc);
  const query = p.toString();
  return query ? `${BASE}?${query}` : BASE;
}

/** The batches and units of a product, a place or a stock code. */
export const stockHref = (s: Partial<Omit<InventoryState, "tab" | "item">>) => toSearch({ ...s, tab: "stock" });

/** Where a batch came from and what it went into (and from). */
export const traceHref = (id: string, code: string) => toSearch({ tab: "trace", item: { id, label: code } });

function option(id: string | null, label: string | null): Option | null {
  return id ? { id, label: label || "…" } : null;
}

export function useInventoryUrl() {
  const search = useSearchParams();
  const router = useRouter();
  const state = useMemo<InventoryState>(
    () => ({
      tab: search.get("tab") === "stock" ? "stock" : search.get("tab") === "trace" ? "trace" : "balances",
      item: option(search.get("item"), search.get("item_code")),
      sku: option(search.get("sku"), search.get("sku_code")),
      facility: option(search.get("facility"), search.get("facility_code")),
      store_id: search.get("store") ?? "",
      code: search.get("code") ?? "",
      qc: QC.find((q) => q === search.get("qc")) ?? "",
    }),
    [search],
  );
  /** ``push`` for a step the user may want to go back from (a tab, a drill-down); ``replace`` for filter edits. */
  const go = useCallback(
    (next: Partial<InventoryState>, mode: "push" | "replace" = "replace") => router[mode](toSearch({ ...state, ...next }), { scroll: false }),
    [router, state],
  );
  return { ...state, go };
}
