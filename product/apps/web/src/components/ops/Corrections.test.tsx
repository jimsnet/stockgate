// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeAll, describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { CorrectionView } from "./Corrections";

beforeAll(() => {
  // jsdom has <dialog> but not its modal API
  HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
    this.open = false;
    this.dispatchEvent(new Event("close"));
  };
});

const router = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ ...router, refresh: vi.fn() }) }));

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" } });

const t = en.ops.corrections;

const stockRow = {
  holding_id: "h1",
  stock_item_id: "item-1",
  kind: "lot",
  code: "LT-20261006-001",
  sku_id: "nut",
  sku_code: "NUT",
  pack_id: null,
  pack_code: null,
  unit_index: null,
  facility_id: "wh1",
  facility_code: "WH-01",
  store_id: "main",
  store_code: "MAIN",
  qc_status: "passed",
  quantity: "5.000000",
  reserved: "0.000000",
  expiry_date: null,
  expired: false,
  received_at: "2026-10-06T10:00:00Z",
};

const submitted = {
  id: "c1",
  number: "SC-000004",
  status: "submitted",
  facility_id: "wh1",
  facility_code: "WH-01",
  reason_code: "damaged",
  line_count: 1,
  increase_lines: 0,
  decrease_lines: 1,
  last_error: null,
  version: 3,
  created_by: "sup-1",
  created_at: "2026-10-08T10:00:00Z",
  updated_at: "2026-10-08T10:00:00Z",
  submitted_at: "2026-10-08T10:05:00Z",
  approved_by: null,
  approved_at: null,
  rejected_by: null,
  rejected_at: null,
  posted_at: null,
  notes: "Crushed pallet",
  review_note: null,
  lines: [
    { line_no: 1, stock_item_id: "item-1", code: "LT-20261006-001", sku_id: "nut", sku_code: "NUT", uom_code: "EA", facility_id: "wh1", store_id: "main", qc_status: "passed", expected: "5.000000", counted: "2.000000", delta: "-3.000000" },
  ],
};

type Sent = { url: string; method: string; body: unknown; ifMatch: string | null };

function stub(document: unknown = submitted) {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      if (method !== "GET") {
        const body = init?.body ? JSON.parse(String(init.body)) : null;
        sent.push({ url, method, body, ifMatch: new Headers(init?.headers).get("If-Match") });
        if (url.endsWith("/reject")) return json({ ...submitted, status: "rejected", review_note: (body as { note: string }).note, version: 4 });
        return json({ ...submitted, id: "new-1", status: "draft" }, 201);
      }
      if (url.includes("inventory/v1/stock")) return json({ items: [stockRow], total: 1, limit: 20, offset: 0 });
      if (url.includes("workflow/v1/settings")) return json({ allow_self_approval: false });
      if (url.includes("workflow/v1/corrections/")) return json(document);
      if (url.includes("catalog/v1/facilities/wh1")) return json({ id: "wh1", code: "WH-01", name: "Main warehouse" });
      if (url.includes("catalog/v1/facilities")) return json({ items: [{ id: "wh1", code: "WH-01", name: "Main warehouse", path: "WH-01" }], total: 1, limit: 200, offset: 0 });
      if (url.includes("catalog/v1/stores")) return json({ items: [{ id: "main", code: "MAIN", name: "Main", is_default: true }], total: 1, limit: 200, offset: 0 });
      return json({ items: [], total: 0, limit: 200, offset: 0 });
    }),
  );
  return sent;
}

const wrap = (node: React.ReactNode) => (
  <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
    {node}
  </NextIntlClientProvider>
);

describe("stock corrections", () => {
  it("opens from an inventory row with that stock listed, and saves the counted quantity", async () => {
    const sent = stub();
    render(wrap(<CorrectionView id="new" userId="op-1" canWrite canApprove={false} prefill={{ facility: "wh1", code: "LT-20261006-001", holding: "h1" }} />));

    const counted = await screen.findByLabelText(t.countedOf.replace("{code}", "LT-20261006-001"));
    expect(counted).toHaveValue("5");
    const table = screen.getByRole("table", { name: t.toCount });
    expect(within(table).getByText("0")).toBeInTheDocument();
    await userEvent.clear(counted);
    await userEvent.type(counted, "3");
    expect(within(table).getByText("-2")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: t.added })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: en.ops.doc.saveDraft }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({
      method: "POST",
      body: {
        facility_id: "wh1",
        reason_code: "count_difference",
        lines: [{ stock_item_id: "item-1", code: "LT-20261006-001", facility_id: "wh1", store_id: "main", qc_status: "passed", expected: "5", counted: "3" }],
      },
    });
    expect(router.replace).toHaveBeenCalledWith("/app/corrections/new-1");
    vi.unstubAllGlobals();
  });

  it("does not let supervisors approve their own correction, but lets another reject it with a note", async () => {
    stub();
    const { unmount } = render(wrap(<CorrectionView id="c1" userId="sup-1" canWrite canApprove />));
    expect(await screen.findByRole("button", { name: t.approve })).toBeDisabled();
    expect(screen.getByRole("button", { name: t.withdraw })).toBeEnabled();
    expect(screen.getByText("-3 EA")).toBeInTheDocument();
    unmount();

    const sent = stub();
    render(wrap(<CorrectionView id="c1" userId="sup-2" canWrite canApprove />));
    expect(await screen.findByRole("button", { name: t.approve })).toBeEnabled();
    expect(screen.queryByRole("button", { name: t.withdraw })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: t.reject }));
    await userEvent.type(screen.getByLabelText(new RegExp(t.rejectNote.replace(/[()]/g, "."))), "Count again");
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: t.reject }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toMatchObject({ url: "/bff/api/workflow/v1/corrections/c1/reject", body: { note: "Count again" } });
    expect(sent[0]!.ifMatch).toContain("3");
    expect(await screen.findByText("Count again")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});
