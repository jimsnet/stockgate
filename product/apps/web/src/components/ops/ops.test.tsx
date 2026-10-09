// @vitest-environment jsdom
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { IssueView } from "./Consumption";
import { editableQty, isQuantity } from "./data";
import { ReceiptView } from "./Inbound";
import { InventoryView } from "./Inventory";
import { LineEditor, type LineBase } from "./LineEditor";
import { NumberingView } from "./NumberingView";
import { RecipeView } from "./Recipes";
import { SupplierLabel, type ScanFill, type SupplierFields } from "./SupplierLabel";
import { TransferScan, type ScannedTransferLine } from "./TransferScan";

/** A router whose push/replace change what useSearchParams returns, so address-driven views re-render. */
const nav = vi.hoisted(() => {
  let search = new URLSearchParams();
  const listeners = new Set<() => void>();
  const go = (href: string) => {
    search = new URLSearchParams(href.split("?")[1] ?? "");
    listeners.forEach((l) => l());
  };
  return {
    go,
    get: () => search,
    subscribe: (l: () => void) => {
      listeners.add(l);
      return () => void listeners.delete(l);
    },
    push: vi.fn(go),
    replace: vi.fn(go),
  };
});
vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    useRouter: () => ({ replace: nav.replace, push: nav.push, refresh: vi.fn() }),
    useSearchParams: () => useSyncExternalStore(nav.subscribe, nav.get),
  };
});

function Harness({ initial }: { initial: LineBase[] }) {
  const [lines, setLines] = useState(initial);
  return (
    <NextIntlClientProvider locale="en" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
      <LineEditor lines={lines} blank={() => ({ key: "new", sku: null, info: null, quantity: "" })} onChange={(apply) => setLines(apply)} />
      <output data-testid="state">{JSON.stringify(lines.map((l) => [l.quantity, l.info?.base_uom_code ?? null]))}</output>
    </NextIntlClientProvider>
  );
}

describe("quantities", () => {
  it("edits a stored decimal as typed, without rounding", () => {
    expect(editableQty("23.000000")).toBe("23");
    expect(editableQty("0.500000")).toBe("0.5");
    expect(editableQty("123456789012.000001")).toBe("123456789012.000001");
    expect(editableQty("100")).toBe("100");
    expect(isQuantity("0.000000")).toBe(false);
    expect(isQuantity("1.1234567")).toBe(false);
  });
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" } });

function LabelHarness({ canOverride, supplier = "sup-1" }: { canOverride: boolean; supplier?: string | null }) {
  const [line, setLine] = useState<ScanFill & SupplierFields>({ supplier_code: "", supplier_raw: "", override_reason: "", override_by: null });
  const [supplierId, setSupplierId] = useState(supplier);
  return (
    <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
      <SupplierLabel
        lineKey="a"
        fields={line}
        supplierId={supplierId}
        sameAs={null}
        canOverride={canOverride}
        set={(p) => setLine((l) => ({ ...l, ...p }))}
        onSupplier={(s) => setSupplierId(s.id)}
      />
      <output data-testid="line">{JSON.stringify(line)}</output>
      <output data-testid="supplier">{supplierId ?? ""}</output>
    </NextIntlClientProvider>
  );
}

describe("SupplierLabel", () => {
  const repeat = { id: "c1", supplier_id: "sup-1", code: "P-77", pack_code: "PK-000123", stock_item_code: "SI-1", received_at: "2026-09-01T10:00:00Z" };

  function stub() {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/parse")) return json({ code: "P-77", lot: "L1", expiry_date: "2027-01-31", production_date: "2026-09-15", quantity: "5" });
        return json({ items: [repeat], total: 1, limit: 1, offset: 0 });
      }),
    );
    return urls;
  }

  it("fills the line from a scan and warns an operator that a repeat needs a supervisor", async () => {
    const urls = stub();
    render(<LabelHarness canOverride={false} />);
    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierScan), "https://acme.example/p/P-77{Enter}");

    await waitFor(() => expect(JSON.parse(screen.getByTestId("line").textContent!)).toMatchObject({ supplier_code: "P-77", supplier_raw: "https://acme.example/p/P-77", lot_code: "L1", manufacture_date: "2026-09-15", expiry_date: "2027-01-31", quantity: "5" }));
    expect(urls[0]).toBe("/bff/api/catalog/v1/suppliers/sup-1/parse");
    expect(await screen.findByText(/PK-000123/)).toHaveTextContent(en.ops.inbound.repeatNeedsSupervisor);
    expect(urls).toContain("/bff/api/inventory/v1/supplier-codes?supplier_id=sup-1&code=P-77&limit=1");
    expect(screen.queryByLabelText(en.ops.inbound.overrideReason)).toBeNull();
    vi.unstubAllGlobals();
  });

  it("lets a supervisor give the reason, and typing another code drops it", async () => {
    stub();
    render(<LabelHarness canOverride />);
    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierCode), "P-77");
    await userEvent.type(await screen.findByLabelText(en.ops.inbound.overrideReason), "Label reused");
    expect(JSON.parse(screen.getByTestId("line").textContent!)).toMatchObject({ supplier_code: "P-77", override_reason: "Label reused" });

    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierCode), "8");
    expect(JSON.parse(screen.getByTestId("line").textContent!)).toMatchObject({ supplier_code: "P-778", override_reason: "" });
    vi.unstubAllGlobals();
  });

  const match = (id: string, code: string) => ({ id, code, name: `${code} Ltd`, parser: "gs1", parsed: { code: "(00)1", lot: "L5", expiry_date: null, production_date: null, quantity: null } });

  function identifyReturns(items: unknown[]) {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/identify")) return json({ items });
        return json({ items: [], total: 0, limit: 1, offset: 0 });
      }),
    );
    return urls;
  }

  it("finds the supplier from a scan made before choosing one", async () => {
    const urls = identifyReturns([match("sup-9", "ACME")]);
    render(<LabelHarness canOverride={false} supplier={null} />);
    expect(screen.getByText(en.ops.inbound.supplierFirst)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierScan), "(00)1{Enter}");

    await waitFor(() => expect(screen.getByTestId("supplier").textContent).toBe("sup-9"));
    expect(JSON.parse(screen.getByTestId("line").textContent!)).toMatchObject({ supplier_code: "(00)1", supplier_raw: "(00)1", lot_code: "L5" });
    expect(urls[0]).toBe("/bff/api/catalog/v1/suppliers/identify");
    vi.unstubAllGlobals();
  });

  it("asks which supplier when the label fits several, and says so when it fits none", async () => {
    identifyReturns([match("sup-1", "ACME"), match("sup-2", "POLY")]);
    const several = render(<LabelHarness canOverride={false} supplier={null} />);
    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierScan), "(00)1{Enter}");
    expect(await screen.findByText(en.ops.inbound.pickSupplier)).toBeInTheDocument();
    expect(screen.getByTestId("supplier").textContent).toBe("");

    await userEvent.click(screen.getByRole("button", { name: /POLY/ }));
    expect(screen.getByTestId("supplier").textContent).toBe("sup-2");
    expect(JSON.parse(screen.getByTestId("line").textContent!)).toMatchObject({ supplier_code: "(00)1" });
    expect(screen.queryByText(en.ops.inbound.pickSupplier)).toBeNull();
    vi.unstubAllGlobals();
    several.unmount();

    identifyReturns([]);
    render(<LabelHarness canOverride={false} supplier={null} />);
    await userEvent.type(screen.getByLabelText(en.ops.inbound.supplierScan), "nothing{Enter}");
    expect(await screen.findByText(en.ops.inbound.noSupplierMatch)).toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

describe("TransferScan", () => {
  const lot = {
    value: "wms://item/L-1",
    target: "item",
    kind: "lot",
    code: "L-1",
    id: "item-1",
    name: null,
    sku: { id: "sku-1", code: "BOLT", name: "Bolt", tracking_mode: "lot_quantity", uom: "EA" },
    pack_code: null,
    unit_index: null,
    expiry_date: null,
    contents: [],
    positions: [
      { facility_id: "f1", facility_code: "MUM", store_id: "s1", store_code: "MAIN", qc_status: "passed", quantity: "12.000000", reserved: "2.000000" },
    ],
    documents: [],
    actions: [
      { action: "transfer_add", document_id: null, number: null, stock_item_id: "item-1", sku_id: "sku-1", facility_id: "f1", store_id: "s1", qc_status: "passed", quantity: "10.000000" },
      { action: "print_label", document_id: null, number: null, stock_item_id: null, sku_id: null, facility_id: null, store_id: null, qc_status: null, quantity: null },
    ],
  };

  function ScanHarness({ from = null }: { from?: string | null }) {
    const [lines, setLines] = useState<ScannedTransferLine[]>([]);
    const [place, setPlace] = useState<{ id: string; store: string } | null>(from ? { id: from, store: "" } : null);
    return (
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, scan: en.scan }}>
        <TransferScan
          fromFacilityId={place?.id ?? null}
          fromStoreId={place?.store ?? ""}
          lines={lines}
          onFrom={(f, store) => setPlace({ id: f.id, store })}
          onAdd={(line) => {
            setLines((l) => [...l, line]);
            return lines.length + 1;
          }}
        />
        <output data-testid="lines">{JSON.stringify(lines)}</output>
        <output data-testid="from">{place ? `${place.id}/${place.store}` : ""}</output>
      </NextIntlClientProvider>
    );
  }

  it("adds the scanned batch with its free quantity, sets the from place, and refuses it twice", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(lot)));
    render(<ScanHarness />);
    const box = screen.getByRole("textbox", { name: en.ops.transfers.scanAdd });
    await userEvent.type(box, "wms://item/L-1{Enter}");
    await waitFor(() =>
      expect(JSON.parse(screen.getByTestId("lines").textContent!)).toEqual([
        { sku: { id: "sku-1", label: "BOLT", meta: "Bolt" }, quantity: "10", qc_status: "passed", stock_item_id: "item-1", code: "L-1" },
      ]),
    );
    expect(screen.getByTestId("from").textContent).toBe("f1/s1");
    await userEvent.type(box, "wms://item/L-1{Enter}");
    expect(await screen.findByText("L-1 is already on line 1.")).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("says when the batch has no free stock at the chosen from location", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(lot)));
    render(<ScanHarness from="f2" />);
    await userEvent.type(screen.getByRole("textbox", { name: en.ops.transfers.scanAdd }), "L-1{Enter}");
    expect(await screen.findByText(/L-1 has no free stock in the chosen from location/)).toBeInTheDocument();
    expect(screen.getByTestId("lines").textContent).toBe("[]");
    vi.unstubAllGlobals();
  });
});

describe("ReceiptView", () => {
  it("does not report unsaved changes on a saved draft once the item's tracking mode is known", async () => {
    const receipt = {
      id: "r1",
      number: "RC-000009",
      status: "draft",
      version: 1,
      created_at: "2026-10-06T10:00:00Z",
      facility_id: "f1",
      facility_code: "MUM-DRY",
      store_id: null,
      supplier_id: "sup-1",
      supplier_code: "NORTHSTAR",
      supplier_name: "Northstar Fasteners",
      source_ref: "INV-1",
      line_count: 1,
      created_by: "u1",
      posted_at: null,
      notes: null,
      lines: [
        {
          line_no: 1,
          sku_id: "sku-1",
          sku_code: "BOLT",
          quantity: "500.000000",
          lot_code: "NS-0917C",
          expiry_date: null,
          block_size: null,
          supplier_code: null,
          supplier_raw: null,
          override_reason: null,
          override_by: null,
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.includes("/receipts/r1")) return json(receipt);
        if (url.includes("/skus/sku-1")) return json({ id: "sku-1", sku_code: "BOLT", name: "Bolt", base_uom_code: "EA", tracking_mode: "lot_quantity" });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog, scan: en.scan }}>
        <ReceiptView id="r1" canWrite canOverride={false} />
      </NextIntlClientProvider>,
    );

    await screen.findByLabelText(/\(EA\)/);
    expect(screen.getByDisplayValue("NS-0917C")).toBeInTheDocument();
    expect(screen.queryByText(en.ops.doc.saveFirst)).toBeNull();
    vi.unstubAllGlobals();
  });

  it("shows what each received code is and ties a rejected quantity to its inspection", async () => {
    const receipt = {
      id: "r2",
      number: "RC-000002",
      status: "posted",
      version: 3,
      created_at: "2026-10-06T10:00:00Z",
      facility_id: "f1",
      facility_code: "MUM-DRY",
      store_id: null,
      supplier_id: null,
      supplier_code: null,
      supplier_name: null,
      source_ref: null,
      line_count: 1,
      created_by: "u1",
      posted_at: "2026-10-06T10:05:00Z",
      lines: [],
      result: { packs: [{ id: "pk4", code: "PK-000004" }], stock_items: [] },
      inspection_id: "i2",
    };
    const item = (id: string, code: string, index: number) => ({
      stock_item_id: id,
      kind: "expiry_group",
      code,
      sku_id: "cool",
      sku_code: "COOL-CONC",
      sku_name: "Coolant concentrate",
      uom_code: "L",
      pack_id: "pk4",
      pack_code: "PK-000004",
      unit_index: null,
      expiry_date: "2027-01-01",
      received: index === 1 ? "50.5" : "100",
      on_hand: index === 1 ? "50.5" : "100",
      on_hand_pending: "0",
      on_hand_failed: index === 1 ? "50.5" : "0",
      source_type: "inbound_receipt",
      source_id: "r2",
      source_number: "RC-000002",
    });
    const line = (no: number, id: string, passed: string, failed: string, reason: string | null) => ({
      line_no: no,
      stock_item_id: id,
      code: "",
      sku_id: "cool",
      sku_code: "COOL-CONC",
      quantity: "1",
      passed_quantity: passed,
      failed_quantity: failed,
      reason_code: reason,
    });
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/receipts/r2")) return json(receipt);
        if (url.includes("/inventory/v1/stock-items?") && url.includes("document_id=r2"))
          return json({ items: [item("g1", "PK-000004-G1", 1), item("g2", "PK-000004-G2", 2)], total: 2, limit: 50, offset: 0 });
        if (url.includes("/inspections/i2/lines?"))
          return json({ items: [line(1, "g1", "0", "50.5", "damaged"), line(2, "g2", "100", "0", null)], total: 2, limit: 200, offset: 0 });
        if (url.includes("/inspections/i2")) return json({ id: "i2", number: "QC-000002" });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog, scan: en.scan }}>
        <ReceiptView id="r2" canWrite canOverride={false} />
      </NextIntlClientProvider>,
    );

    const rejected = (await screen.findByRole("link", { name: "PK-000004-G1" })).closest("tr")!;
    expect(rejected).toHaveTextContent("Expiry group G1 of pack PK-000004");
    await waitFor(() => expect(rejected).toHaveTextContent("Rejected 50.5 · Damaged"));
    expect(rejected.querySelector('a[href="/app/qc/i2"]')).toHaveTextContent("QC-000002");
    expect(screen.getByRole("link", { name: "PK-000004-G1" }).getAttribute("href")).toContain("tab=trace&item=g1");
    const released = screen.getByRole("link", { name: "PK-000004-G2" }).closest("tr")!;
    expect(released).toHaveTextContent("Released 100");
    expect(urls.some((u) => u.includes("/inspections/i2/lines?") && u.includes("stock_item_id=g1") && u.includes("stock_item_id=g2"))).toBe(true);
    vi.unstubAllGlobals();
  });
});

describe("NumberingView", () => {
  it("previews codes, blocks a prefix two stages share and saves with the version read", async () => {
    const puts: { url: string; body: unknown; ifMatch: string | null }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "PUT") {
          puts.push({ url, body: JSON.parse(String(init.body)), ifMatch: new Headers(init.headers).get("If-Match") });
          return json({ ...(JSON.parse(String(init.body)) as object), version: 2, updated_at: "2026-10-07T10:00:00Z" });
        }
        if (url.includes("workflow/v1/numbering"))
          return json({ receipt: "RC", inspection: "QC", issue: "IS", production: "PR", transfer: "TR", correction: "SC", dispatch: "DN", version: 1, updated_at: null });
        return json({ pack: "PK", group: "G", unit: "U", lot: "LT", version: 1, updated_at: null });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
        <NumberingView />
      </NextIntlClientProvider>,
    );

    expect(await screen.findByText("PK-000002-G1")).toBeInTheDocument();
    const receipt = await screen.findByLabelText(en.ops.numbering.documents.receipt.label);
    await userEvent.clear(receipt);
    await userEvent.type(receipt, "qc");
    expect(screen.getAllByText(en.ops.numbering.duplicate)).toHaveLength(2);
    const save = screen.getAllByRole("button", { name: en.ops.numbering.save })[0]!;
    expect(save).toBeDisabled();

    await userEvent.clear(receipt);
    await userEvent.type(receipt, "grn");
    expect(screen.getByText("GRN-000001")).toBeInTheDocument();
    await userEvent.click(save);
    await screen.findByText(en.ops.numbering.saved);
    expect(puts).toHaveLength(1);
    const [put] = puts as [(typeof puts)[number]];
    expect(put.url).toContain("workflow/v1/numbering");
    expect(put.body).toMatchObject({ receipt: "GRN", inspection: "QC" });
    expect(put.ifMatch).toContain("1");
    vi.unstubAllGlobals();
  });
});

describe("consumption from a recipe", () => {
  const recipe = {
    id: "rc1",
    code: "BREAD-STD",
    name: "Standard loaf",
    output_sku_id: "bread",
    output_sku_code: "BREAD",
    output_sku_name: "White bread",
    output_uom_code: "EA",
    output_quantity: "10.000000",
    status: "active",
    line_count: 2,
    version: 1,
    updated_by: "u1",
    updated_at: "2026-10-07T10:00:00Z",
    notes: null,
    lines: [
      { line_no: 1, sku_id: "flour", sku_code: "FLOUR", sku_name: "Flour", base_uom_code: "KG", quantity: "2.500000", wastage_quantity: "0.100000" },
      { line_no: 2, sku_id: "salt", sku_code: "SALT", sku_name: "Salt", base_uom_code: "G", quantity: "20.000000", wastage_quantity: "0.000000" },
    ],
  };

  function stub(activeRecipes: number) {
    const urls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/recipes/requirements"))
          return json({
            recipe_id: "rc1",
            recipe_code: "BREAD-STD",
            output_sku_code: "BREAD",
            quantity: "25.000000",
            lines: [{ sku_id: "flour", sku_code: "FLOUR", base_uom_code: "KG", quantity: "6.250000", wastage_quantity: "0.250000", total_quantity: "6.500000" }],
          });
        if (url.includes("/recipes/rc1")) return json(recipe);
        if (url.includes("/recipes")) return json({ items: activeRecipes ? [recipe] : [], total: activeRecipes, limit: 20, offset: 0 });
        if (url.includes("/settings")) return json({ require_issue_approval: true, allow_self_approval: false });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    return urls;
  }

  const wrap = (node: React.ReactNode) => (
    <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
      {node}
    </NextIntlClientProvider>
  );

  it("offers making a product only while a recipe is active", async () => {
    const urls = stub(0);
    render(wrap(<IssueView id="new" userId="u1" canWrite canApprove={false} />));
    await waitFor(() => expect(urls.some((u) => u.includes("/recipes?status=active"))).toBe(true));
    expect(screen.queryByText(en.ops.issues.modeProduct)).toBeNull();
    expect(screen.getByText(en.ops.lines.title)).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("shows what the active recipe will issue for the quantity to make", async () => {
    const urls = stub(1);
    render(wrap(<IssueView id="new" userId="u1" canWrite canApprove={false} />));
    await userEvent.click(await screen.findByLabelText(en.ops.issues.modeProduct));
    expect(screen.queryByText(en.ops.lines.title)).toBeNull();
    await userEvent.click(screen.getByRole("combobox", { name: new RegExp(en.ops.issues.product) }));
    await userEvent.click(await screen.findByRole("option", { name: /BREAD/ }));
    await userEvent.type(screen.getByLabelText(new RegExp(en.ops.issues.produceQuantity)), "25");

    const table = await screen.findByRole("table", { name: "Materials needed (recipe BREAD-STD)" });
    expect(table).toHaveTextContent("6.5 KG");
    expect(table).toHaveTextContent("0.25 KG");
    expect(urls).toContain("/bff/api/workflow/v1/recipes/requirements?sku_id=bread&quantity=25");
    vi.unstubAllGlobals();
  });

  it("shows the warehouse, zone, rack and bin of reserved stock", async () => {
    const location = [
      { id: "wh", code: "WH-MUM", name: "Mumbai warehouse", type: "warehouse" },
      { id: "z", code: "MUM-DRY", name: "Dry goods", type: "zone" },
      { id: "r", code: "MUM-DRY-R1", name: "A-12", type: "rack" },
      { id: "b", code: "MUM-DRY-R1-B1", name: "Bin 1", type: "bin" },
    ];
    const issue = {
      id: "is1",
      number: "IS-000009",
      status: "approved",
      facility_id: "wh",
      facility_code: "WH-MUM",
      store_id: null,
      strategy: "fefo",
      cost_center: null,
      needed_by: null,
      notes: null,
      recipe_id: null,
      recipe_code: null,
      produce_sku_id: null,
      produce_sku_code: null,
      produce_quantity: null,
      line_count: 1,
      last_error: null,
      version: 3,
      created_by: "u2",
      created_at: "2026-10-07T10:00:00Z",
      updated_at: "2026-10-07T10:00:00Z",
      approved_by: "u1",
      approved_at: "2026-10-07T10:00:00Z",
      reserved_until: null,
      lines: [{ line_no: 1, sku_id: "bolt", sku_code: "BOLT", quantity: "4.000000", wastage_quantity: "0.000000", fulfilled_quantity: "0.000000" }],
      reservations: [
        {
          id: "res1",
          stock_item_id: "it1",
          code: "NS-0917",
          sku_id: "bolt",
          facility_id: "b",
          store_id: "main",
          location: location.map(({ id, code, name }) => ({ id, code, name })),
          quantity: "4.000000",
          open_quantity: "4.000000",
          picked_quantity: "0.000000",
          status: "active",
          expiry_date: null,
        },
      ],
      consumed: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.includes("/issues/is1")) return json(issue);
        if (url.includes("/settings")) return json({ require_issue_approval: true, allow_self_approval: false });
        if (url.includes("catalog/v1/facilities")) return json({ items: location.map((f) => ({ ...f, path: f.code })), total: 4, limit: 200, offset: 0 });
        if (url.includes("catalog/v1/stores")) return json({ items: [{ id: "main", code: "MAIN" }], total: 1, limit: 200, offset: 0 });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(wrap(<IssueView id="is1" userId="u1" canWrite canApprove />));
    const table = await screen.findByRole("table", { name: en.ops.issues.reservations });
    await waitFor(() => expect(table).toHaveTextContent("MUM-DRY-R1-B1 / MAIN"));
    const path = screen.getByRole("list", { name: en.ops.issues.placePath });
    await waitFor(() => expect(path).toHaveTextContent("WarehouseMumbai warehouse"));
    expect(path).toHaveTextContent("ZoneDry goods");
    expect(path).toHaveTextContent("RackA-12");
    expect([...path.querySelectorAll("li")].at(-1)?.textContent).toBe("Bin 1");
    vi.unstubAllGlobals();
  });

  it("records actual wastage against what was issued", async () => {
    const line = { sku_id: "flour", sku_code: "FLOUR", quantity: "2.600000", wastage_quantity: "0.100000", fulfilled_quantity: "2.600000" };
    const issue = {
      id: "is2",
      number: "IS-000010",
      status: "fulfilled",
      facility_id: "wh",
      facility_code: "WH-MUM",
      store_id: null,
      strategy: "fefo",
      cost_center: null,
      needed_by: null,
      notes: null,
      recipe_id: "rc1",
      recipe_code: "BREAD-STD",
      produce_sku_id: "bread",
      produce_sku_code: "BREAD",
      produce_quantity: "10.000000",
      line_count: 2,
      last_error: null,
      version: 7,
      created_by: "u2",
      created_at: "2026-10-07T10:00:00Z",
      updated_at: "2026-10-07T10:00:00Z",
      approved_by: "u1",
      approved_at: "2026-10-07T10:00:00Z",
      reserved_until: null,
      lines: [
        { ...line, line_no: 1, wasted_quantity: null, wastage_notes: null, wastage_recorded_by: null, wastage_recorded_at: null },
        { ...line, line_no: 2, sku_id: "salt", sku_code: "SALT", wasted_quantity: "0.000000", wastage_notes: null, wastage_recorded_by: "u1", wastage_recorded_at: "2026-10-07T11:00:00Z" },
      ],
      reservations: [],
      consumed: [],
    };
    const calls: { url: string; init?: RequestInit }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push({ url, init });
        if (url.includes("/issues/is2")) return json(issue);
        if (url.includes("/settings")) return json({ require_issue_approval: true, allow_self_approval: false });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(wrap(<IssueView id="is2" userId="u1" canWrite canApprove />));
    const input = await screen.findByLabelText(en.ops.issues.wastedFor.replace("{sku}", "FLOUR"));
    await userEvent.type(input, "3");
    expect(input).toHaveAttribute("aria-invalid", "true");
    await userEvent.clear(input);
    await userEvent.type(input, "0.25");
    expect(screen.getByText("+0.15")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(en.ops.issues.wastageNotesFor.replace("{sku}", "FLOUR")), "Spilt");
    await userEvent.click(screen.getByRole("button", { name: en.ops.issues.saveWastage }));
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/issues/is2/wastage"))).toBe(true));
    const put = calls.find((c) => c.url.endsWith("/issues/is2/wastage"))!;
    expect(put.init?.method).toBe("PUT");
    expect(new Headers(put.init?.headers).get("If-Match")).toBe('"7"');
    expect(JSON.parse(String(put.init?.body))).toEqual({ lines: [{ line_no: 1, wasted_quantity: "0.25", notes: "Spilt" }] });
    vi.unstubAllGlobals();
  });

  it("shows a recipe's materials and wastage to people who cannot change it", async () => {
    stub(1);
    render(wrap(<RecipeView id="rc1" canEdit={false} />));
    expect(await screen.findByText("BREAD-STD · Standard loaf")).toBeInTheDocument();
    expect(screen.getByText("10 EA")).toBeInTheDocument();
    expect(screen.getByText("0.1 KG")).toBeInTheDocument();
    expect(screen.getByText(en.ops.status.active)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.ops.recipes.deactivate })).toBeNull();
    vi.unstubAllGlobals();
  });
});

describe("inventory items", () => {
  const unit = {
    holding_id: "h1",
    stock_item_id: "i1",
    kind: "serial_item",
    code: "P-000007-2",
    sku_id: "sensor",
    sku_code: "SENSOR",
    pack_id: "p7",
    pack_code: "P-000007",
    unit_index: 2,
    facility_id: "wh1",
    facility_code: "WH-01",
    store_id: "main",
    store_code: "MAIN",
    qc_status: "passed",
    quantity: "1.000000",
    reserved: "0.000000",
    manufacture_date: "2026-01-15",
    expiry_date: "2027-01-15",
    expired: false,
    received_at: "2026-02-01T09:00:00Z",
    supplier_code: "ACME-B42",
  };

  it("shows each unit's batch, dates and its own QR code", async () => {
    nav.go("/app/inventory");
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.open = true;
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.includes("/tenants/me")) return json({ qr_uri_scheme: "wms://" });
        if (url.includes("/inventory/v1/stock")) return json({ items: [unit], total: 1, limit: 50, offset: 0 });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
        <InventoryView canPrint />
      </NextIntlClientProvider>,
    );
    await userEvent.click(screen.getByRole("tab", { name: en.ops.inventory.stock }));
    const row = (await screen.findByRole("link", { name: "P-000007-2" })).closest("tr")!;
    expect(row).toHaveTextContent("Unit 2 of pack P-000007");
    expect(row).toHaveTextContent("Supplier batch ACME-B42");
    expect(row).toHaveTextContent(/Jan 15, 2026/);
    expect(row).toHaveTextContent(/Jan 15, 2027/);

    await userEvent.click(screen.getByRole("button", { name: "Show QR code of P-000007-2" }));
    const dialog = await screen.findByRole("dialog", { name: "Stock item P-000007-2" });
    expect(dialog).toHaveTextContent("It holds wms://item/P-000007-2.");
    expect(dialog).toHaveTextContent("ACME-B42");
    expect(screen.getByRole("link", { name: en.ops.inventory.printOne })).toHaveAttribute("href", "/app/print?codes=P-000007-2");
    vi.unstubAllGlobals();
  });

  it("opens a product's batches from its total, and an item's details from its row", async () => {
    nav.go("/app/inventory");
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.open = true;
    };
    const urls: string[] = [];
    const balance = {
      sku_id: "sensor",
      sku_code: "SENSOR",
      sku_name: "Pressure sensor",
      uom_code: "EA",
      facility_id: "wh1",
      facility_code: "WH-01",
      store_id: "main",
      store_code: "MAIN",
      on_hand: "5.000000",
      pending_qc: "0.000000",
      qc_failed: "0.000000",
      reserved: "0.000000",
      expired: "0.000000",
      available: "5.000000",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        urls.push(url);
        if (url.includes("/tenants/me")) return json({ qr_uri_scheme: "wms://" });
        if (url.includes("/inventory/v1/balances")) return json({ items: [balance], total: 1, limit: 50, offset: 0 });
        if (url.includes("/inventory/v1/stock")) return json({ items: [unit], total: 1, limit: 50, offset: 0 });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
        <InventoryView canPrint />
      </NextIntlClientProvider>,
    );
    await userEvent.click(await screen.findByText("Pressure sensor"));
    expect(nav.push).toHaveBeenLastCalledWith("/app/inventory?tab=stock&sku=sensor&sku_code=SENSOR&facility=wh1&facility_code=WH-01&store=main");
    expect(await screen.findByRole("tab", { name: en.ops.inventory.stock, selected: true })).toBeInTheDocument();
    await waitFor(() => expect(urls.some((u) => u.includes("/inventory/v1/stock?") && u.includes("sku_id=sensor") && u.includes("facility_id=wh1") && u.includes("store_id=main"))).toBe(true));

    await userEvent.click(await screen.findByText("Unit 2 of pack P-000007"));
    const dialog = await screen.findByRole("dialog", { name: "Stock item P-000007-2" });
    expect(dialog.querySelector('a[href="/app/inventory?tab=stock&code=P-000007"]')).toHaveTextContent("P-000007");
    expect(dialog.querySelector('a[href="/app/inventory?tab=stock&sku=sensor&sku_code=SENSOR"]')).toHaveTextContent("SENSOR");
    vi.unstubAllGlobals();
  });

  it("names the receipt and inspection behind a rejected batch, and traces it both ways", async () => {
    nav.go("/app/inventory?tab=stock");
    const rejected = {
      ...unit,
      kind: "lot",
      code: "L-COOL-1",
      pack_id: null,
      pack_code: null,
      unit_index: null,
      qc_status: "failed",
      quantity: "50.500000",
      source_type: "inbound_receipt",
      source_id: "rc1",
      source_number: "RC-000004",
      qc_document_id: "qc1",
      qc_number: "QC-000004",
    };
    const item = (id: string, code: string, sku: string, origin: [string, string, string, string]) => ({
      stock_item_id: id,
      kind: "lot",
      code,
      sku_id: sku,
      sku_code: sku,
      sku_name: sku,
      uom_code: "L",
      pack_id: null,
      pack_code: null,
      manufacture_date: null,
      expiry_date: null,
      origins: [
        { kind: origin[0], document_type: origin[1], document_id: origin[2], document_number: origin[3], quantity: "10.000000", occurred_at: "2026-09-01T09:00:00Z" },
      ],
    });
    const flour = item("i2", "IS-000001", "FLOUR", ["production", "stock_issue", "is1", "IS-000001"]);
    const trace = {
      item: flour,
      on_hand: [],
      events: [],
      inputs: [{ item: item("i1", "L-WHEAT", "WHEAT", ["receipt", "inbound_receipt", "rc1", "RC-000001"]), document: { document_type: "stock_issue", document_id: "is1", document_number: "IS-000001" }, quantity: "12.000000", inputs: [] }],
      used_in: [
        {
          document: { document_type: "stock_issue", document_id: "is2", document_number: "IS-000002" },
          quantity: "4.000000",
          occurred_at: "2026-09-02T09:00:00Z",
          outputs: [{ item: item("i3", "FIN-1", "BREAD", ["production", "stock_issue", "is2", "IS-000002"]), quantity: "8.000000", used_in: [] }],
        },
      ],
      truncated: false,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.includes("/trace")) return json(trace);
        if (url.includes("/inventory/v1/stock?")) return json({ items: [rejected], total: 1, limit: 50, offset: 0 });
        return json({ items: [], total: 0, limit: 200, offset: 0 });
      }),
    );
    render(
      <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ table: en.table, ops: en.ops, catalog: en.catalog }}>
        <InventoryView canPrint />
      </NextIntlClientProvider>,
    );
    const row = (await screen.findByRole("link", { name: "L-COOL-1" })).closest("tr")!;
    expect(row.querySelector('a[href="/app/inbound/rc1"]')).toHaveTextContent("RC-000004");
    expect(row.querySelector('a[href="/app/qc/qc1"]')).toHaveTextContent("QC-000004");

    act(() => nav.go("/app/inventory?tab=trace&item=i2&item_code=IS-000001"));
    expect(await screen.findByRole("heading", { name: "Trace of IS-000001" })).toBeInTheDocument();
    const raw = (await screen.findByRole("table", { name: en.ops.trace.rawMaterials })).querySelector("tbody tr")!;
    expect(raw).toHaveTextContent("L-WHEAT");
    expect(raw.querySelector('a[href="/app/inbound/rc1"]')).toHaveTextContent("RC-000001");
    const made = (await screen.findByRole("table", { name: en.ops.trace.productsMade })).querySelector("tbody tr")!;
    expect(made).toHaveTextContent("FIN-1");
    expect(made.querySelector('a[href="/app/consumption/is2"]')).toHaveTextContent("IS-000002");
    vi.unstubAllGlobals();
  });
});

describe("LineEditor", () => {
  it("keeps a quantity typed while the item's details are still loading", async () => {
    const pending: ((r: Response) => void)[] = [];
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => pending.push(resolve))));
    render(<Harness initial={[{ key: "a", sku: { id: "sku-1", label: "PUMP-100" }, info: null, quantity: "" }]} />);

    await userEvent.type(screen.getByRole("textbox", { name: /Quantity/ }), "2");
    const sku = JSON.stringify({ id: "sku-1", sku_code: "PUMP-100", name: "Pump", base_uom_code: "EA" });
    for (const answer of pending) answer(new Response(sku, { headers: { "content-type": "application/json" } }));

    await waitFor(() => expect(screen.getByTestId("state").textContent).toBe('[["2","EA"]]'));
    vi.unstubAllGlobals();
  });
});
