// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { niceScale } from "./Charts";
import { FacilityInsights } from "./FacilityInsights";
import { InspectorInsights } from "./InspectorInsights";
import { ProductionInsights } from "./ProductionInsights";
import { SkuInsights } from "./SkuInsights";
import { SupplierInsights } from "./SupplierInsights";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), refresh: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));

Element.prototype.scrollIntoView = vi.fn();

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
const page = (items: unknown[]) => ({ items, total: items.length, limit: 50, offset: 0 });
const wrap = (node: React.ReactNode) => (
  <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
    {node}
  </NextIntlClientProvider>
);

function stub(routes: Record<string, (url: URL) => unknown>) {
  const urls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const url = new URL(input, "http://localhost");
      urls.push(url);
      const route = Object.keys(routes)
        .sort((a, b) => b.length - a.length)
        .find((r) => url.pathname.endsWith(r));
      return json(route ? routes[route]!(url) : page([]));
    }),
  );
  return urls;
}

describe("chart scales", () => {
  it("rounds the axis up to an even step and keeps counts whole", () => {
    expect(niceScale(7)).toEqual({ top: 8, step: 2 });
    expect(niceScale(130)).toEqual({ top: 200, step: 50 });
    expect(niceScale(2, true)).toEqual({ top: 4, step: 1 });
    expect(niceScale(0, true)).toEqual({ top: 4, step: 1 });
  });
});

const supplierSummary = (supplier: string | null) => ({
  bucket: "week",
  first: "2026-09-01",
  last: "2026-09-13",
  totals: { suppliers: supplier ? 1 : 2, receipts: supplier ? 2 : 3, lines: 4, skus: 2, inspected: 2, rejected: 1, pass_rate: 50 },
  trend: [
    { period: "2026-08-31", receipts: 1, lines: 2, inspected: 1, rejected: 1, pass_rate: 0 },
    { period: "2026-09-07", receipts: 2, lines: 2, inspected: 1, rejected: 0, pass_rate: 100 },
  ],
  reasons: [{ reason_code: "damaged", lines: 1 }],
  skus: supplier
    ? [{ sku_id: "bolt", sku_code: "BOLT", sku_name: "Bolt", uom: "EA", receipts: 2, received: "15.000000", inspected: "15.000000", failed: "2.000000", reject_rate: 13.33, last_received: "2026-09-10T10:00:00Z" }]
    : null,
});

describe("SupplierInsights", () => {
  it("shows figures, the trend and rejection reasons, and narrows to a supplier picked in the ranking", async () => {
    const urls = stub({
      "/insights/suppliers/summary": (url) => supplierSummary(url.searchParams.get("supplier_id")),
      "/insights/suppliers": () =>
        page([
          { supplier_id: "acme", code: "ACME", name: "Acme Ltd", receipts: 2, lines: 3, skus: 2, share: 66.67, inspected: 2, rejected: 1, pass_rate: 50, delivery_days: 9, first_received: "2026-09-01T10:00:00Z", last_received: "2026-09-10T10:00:00Z", trend: [1, 1] },
        ]),
    });
    render(wrap(<SupplierInsights />));
    expect(await screen.findByText(en.ops.insights.suppliers.suppliers)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: en.ops.insights.suppliers.trendTitle })).toBeInTheDocument();
    expect(screen.getByText(en.ops.qc.reasons.damaged)).toBeInTheDocument();
    const first = urls.find((u) => u.pathname.endsWith("/summary"))!;
    expect(first.searchParams.get("bucket")).toBe("week");
    expect(first.searchParams.get("from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);

    const ranking = await screen.findByRole("table", { name: en.ops.insights.suppliers.rankingTitle });
    expect(within(ranking).getByText("9 days")).toBeInTheDocument();
    await userEvent.click(within(ranking).getByRole("button", { name: "ACME" }));
    expect(await screen.findByRole("table", { name: en.ops.insights.suppliers.skusTitle })).toHaveTextContent("15 EA");
    expect(urls.some((u) => u.searchParams.get("supplier_id") === "acme")).toBe(true);
    expect(screen.queryByText(en.ops.insights.suppliers.suppliers)).toBeNull();

    await userEvent.click(screen.getByRole("radio", { name: en.ops.insights.presets["12m"] }));
    await waitFor(() => expect(urls.at(-1)?.searchParams.get("bucket")).toBe("month"));
    vi.unstubAllGlobals();
  });
});

describe("SkuInsights", () => {
  it("follows one SKU in its unit when it is picked in the table", async () => {
    const trend = (sku: boolean) => [
      { period: "2026-10-07", receipts: 3, consumptions: 1, rejections: 0, transfers: 0, adjustments: 0, received: sku ? "60.000000" : null, consumed: sku ? "20.000000" : null, rejected: sku ? "0.000000" : null, moved_in: null, moved_out: null, adjusted: null, on_hand: sku ? "40.000000" : null },
    ];
    const urls = stub({
      "/insights/skus/summary": (url) => {
        const sku = url.searchParams.has("sku_id");
        return {
          bucket: "week",
          first: "2026-10-01",
          last: "2026-10-08",
          totals: { skus_in_stock: 3, skus_moved: 3, idle_skus: 0, pending_qc_skus: 1, expiring_soon: 1, expired: 0, receipts: 3, consumptions: 1, rejections: 0, transfers: 0, adjustments: 0 },
          trend: trend(sku),
          sku: sku ? { sku_id: "nut", sku_code: "NUT", sku_name: "Nut", uom: "EA" } : null,
        };
      },
      "/insights/skus": () =>
        page([
          { sku_id: "nut", sku_code: "NUT", sku_name: "Nut", uom: "EA", on_hand: "40.000000", available: "40.000000", pending_qc: "0.000000", received: "60.000000", consumed: "20.000000", rejected: "0.000000", reject_rate: null, net_change: "40.000000", daily_use: "6.666667", days_of_cover: 6, last_movement: "2026-10-07T10:00:00Z", trend: ["40.000000"] },
        ]),
    });
    render(wrap(<SkuInsights />));
    const table = await screen.findByRole("table", { name: en.ops.insights.skus.rankingTitle });
    expect(within(table).getByText("6 days")).toHaveClass("badge-danger");
    expect(within(table).getByText("+40 EA")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: en.ops.insights.skus.trendTitle })).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: "NUT" }));
    expect(await screen.findByRole("img", { name: en.ops.insights.skus.oneTitle })).toBeInTheDocument();
    expect(urls.some((u) => u.searchParams.get("sku_id") === "nut")).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: en.ops.insights.skus.close }));
    expect(screen.queryByRole("img", { name: en.ops.insights.skus.oneTitle })).toBeNull();
    vi.unstubAllGlobals();
  });
});

describe("FacilityInsights", () => {
  it("compares the busiest facilities and looks inside one picked in the table, with a way back", async () => {
    const counts = { receipts: 3, consumptions: 1, rejections: 1, transfers_in: 0, transfers_out: 0, adjustments: 0 };
    const held = { skus: 3, items: 4, pending_items: 1, failed_items: 1, expiring_soon: 1, expired: 0 };
    const wh1 = { facility_id: "wh1", code: "WH-01", name: "Main", type: "warehouse" };
    const urls = stub({
      "/insights/facilities/summary": (url) => {
        const inside = url.searchParams.get("focus_id") === "wh1";
        return {
          bucket: "week",
          first: "2026-10-01",
          last: "2026-10-08",
          totals: { ...held, ...counts, movements: 5 },
          trend: [{ period: "2026-10-05", ...counts }],
          busiest: inside
            ? []
            : [
                { facility_id: "wh1", code: "WH-01", name: "Main", movements: [4] },
                { facility_id: "wh2", code: "WH-02", name: "Second", movements: [1] },
              ],
          focus: inside ? wh1 : null,
          trail: [],
        };
      },
      "/insights/facilities": (url) =>
        url.searchParams.get("parent_id") === "wh1"
          ? page([{ facility_id: "a", code: "A", name: "Zone A", type: "zone", children: 0, ...held, ...counts, movements: 0, share: null, last_movement: null, trend: [0] }])
          : page([{ ...wh1, children: 1, ...held, ...counts, movements: 4, share: 80, last_movement: "2026-10-07T10:00:00Z", trend: [4] }]),
    });
    render(wrap(<FacilityInsights />));
    expect(await screen.findByRole("img", { name: en.ops.insights.facilities.busiestTitle })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: en.ops.insights.facilities.rankingTitle });
    expect(within(table).getByText(/Warehouse · 1 facility inside/)).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: "WH-01" }));
    expect(await screen.findByRole("table", { name: "Inside WH-01" })).toHaveTextContent("Zone A");
    expect(urls.some((u) => u.searchParams.get("focus_id") === "wh1")).toBe(true);
    expect(screen.queryByRole("img", { name: en.ops.insights.facilities.busiestTitle })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: en.ops.insights.facilities.all }));
    expect(await screen.findByRole("table", { name: en.ops.insights.facilities.rankingTitle })).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

describe("ProductionInsights", () => {
  it("shows wastage against the recipes and a product's materials when it is picked", async () => {
    const figures = { requests: 1, lines: 2, recorded: 1, over_expected: 1, expected_rate: 6.47, actual_rate: 18.18 };
    const nut = { ...figures, sku_id: "nut", sku_code: "NUT", sku_name: "Nut", uom: "EA", issued: "11.000000", expected: "1.000000", actual: "2.000000", gap: 9.09 };
    const urls = stub({
      "/insights/production/summary": (url) => {
        const one = url.searchParams.get("product_id") === "bread";
        return {
          bucket: "week",
          first: "2026-10-01",
          last: "2026-10-08",
          totals: { ...figures, products: 1, materials: 2 },
          trend: [{ period: "2026-10-05", ...figures }],
          over_plan: [nut],
          materials: one ? [nut] : null,
          product: one ? { sku_id: "bread", sku_code: "BREAD", sku_name: "Bread", uom: "EA", planned: "10.000000", made: "9.000000" } : null,
        };
      },
      "/insights/production": () =>
        page([
          { ...figures, product_id: "bread", sku_code: "BREAD", sku_name: "Bread", uom: "EA", planned: "10.000000", made: "9.000000", materials: 2, gap: 9.09, last_issued: "2026-10-07T10:00:00Z", trend: [1] },
          { ...figures, product_id: null, sku_code: null, sku_name: null, uom: null, planned: null, made: null, materials: 1, gap: null, last_issued: "2026-10-07T10:00:00Z", trend: [1] },
        ]),
    });
    render(wrap(<ProductionInsights />));
    expect(await screen.findByText("+9.09 pts", { exact: false })).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: en.ops.insights.production.rankingTitle });
    expect(within(table).getByRole("button", { name: en.ops.insights.production.noProduct })).toBeInTheDocument();
    expect(within(table).getAllByText("1 of 2")[0]).toHaveClass("text-warning");
    await userEvent.click(within(table).getByRole("button", { name: "BREAD" }));
    expect(await screen.findByRole("table", { name: en.ops.insights.production.materialsTitle })).toHaveTextContent("11 EA");
    expect(screen.getByText(en.ops.insights.production.made, { selector: ".kpi-label" }).closest(".kpi")).toHaveTextContent("9 EA");
    expect(urls.some((u) => u.searchParams.get("product_id") === "bread")).toBe(true);

    await userEvent.click(within(table).getByRole("button", { name: en.ops.insights.production.noProduct }));
    await waitFor(() => expect(urls.at(-1)?.searchParams.get("no_product")).toBe("true"));
    vi.unstubAllGlobals();
  });
});

describe("InspectorInsights", () => {
  it("names inspectors, falls back to a short id, and narrows to one picked in the table", async () => {
    const urls = stub({
      "/insights/inspectors/summary": (url) => ({
        bucket: "week",
        first: "2026-10-01",
        last: "2026-10-08",
        totals: { inspectors: 2, decisions: 2, rejects: 1, reject_rate: 50, corrections: 1, scanned: 0, wait_hours: 3.5, inspections: 1, completed: 1, open_now: 1, waiting_items: 3, oldest_open_hours: 60 },
        trend: [{ period: "2026-10-05", decisions: 2, rejects: 1, corrections: 1, wait_hours: 3.5 }],
        channels: [{ key: "form", decisions: 2 }],
        reasons: [{ key: "damaged", decisions: 1 }],
        inspector: url.searchParams.get("user_id") ? { user_id: "inspector-1", name: "Ira Inspector" } : null,
      }),
      "/insights/inspectors": () =>
        page([
          { user_id: "inspector-1", name: "Ira Inspector", decisions: 1, rejects: 1, reject_rate: 100, corrections: 0, scanned: 0, wait_hours: 3.5, inspections: 1, active_days: 1, last_decision: "2026-10-07T10:00:00Z", trend: [1] },
          { user_id: "88d2055a-4bf6-4454", name: null, decisions: 1, rejects: 0, reject_rate: 0, corrections: 1, scanned: 0, wait_hours: null, inspections: 1, active_days: 1, last_decision: "2026-10-07T10:00:00Z", trend: [1] },
        ]),
    });
    render(wrap(<InspectorInsights />));
    expect((await screen.findByText(en.ops.insights.inspectors.wait, { selector: ".kpi-label" })).closest(".kpi")).toHaveTextContent("3.5 h");
    expect(screen.getByText("2.5 days").closest(".kpi")).toHaveClass("kpi-danger");
    expect(screen.getByText(en.ops.qc.viaKinds.form)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: en.ops.insights.inspectors.rankingTitle });
    expect(within(table).getByRole("button", { name: "User 88d2055a" })).toBeInTheDocument();
    await userEvent.click(within(table).getByRole("button", { name: "Ira Inspector" }));
    await waitFor(() => expect(urls.some((u) => u.searchParams.get("user_id") === "inspector-1")).toBe(true));
    expect(await screen.findByRole("button", { name: en.ops.insights.inspectors.all })).toBeInTheDocument();
    expect(screen.queryByText(en.ops.insights.inspectors.openNow)).toBeNull();
    vi.unstubAllGlobals();
  });
});
