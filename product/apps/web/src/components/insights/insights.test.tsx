// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { niceScale } from "./Charts";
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
