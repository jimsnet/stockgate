// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import hi from "../../../messages/hi.json";
import { ApiError, api, apiUrl } from "@/lib/api";
import { SEEDED_NAMES } from "./builtin";
import { addressValues, formatAddress, nestAddress } from "./commercial";
import { filterTree } from "./FacilitiesView";
import { toBody, type FieldDef } from "./FormDialog";
import { UnitsView } from "./MasterDataViews";
import { nestProfile, profileToValues } from "./qrProfile";
import { SkuQrPreview } from "./SkuQr";
import { SuppliersView } from "./SuppliersView";
import type { FacilityNode } from "./types";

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

beforeEach(() => vi.unstubAllGlobals());

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" },
  });
}

function withIntl(ui: React.ReactNode) {
  return render(
    <NextIntlClientProvider locale="en" messages={{ table: en.table, catalog: en.catalog }}>
      {ui}
    </NextIntlClientProvider>,
  );
}

const fields: FieldDef[] = [
  { name: "code", label: "Code", kind: "text", createOnly: true, upper: true, required: true },
  { name: "name", label: "Name", kind: "text", required: true },
  { name: "category", label: "Category", kind: "text", nullable: true },
  { name: "size", label: "Size", kind: "number", nullable: true },
  { name: "qc", label: "QC", kind: "checkbox" },
  { name: "serial", label: "Serial", kind: "select", visible: (v) => v.mode === "serial" },
];

describe("SkuQrPreview", () => {
  const wrap = (node: React.ReactNode) => <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ catalog: en.catalog }}>{node}</NextIntlClientProvider>;

  it("draws the product's QR from the SKU as typed and links to printing it", () => {
    render(wrap(<SkuQrPreview scheme="wms://" code="pump-100" name="Pump" />));
    expect(screen.getByRole("img", { name: "QR code for PUMP-100" })).toBeInTheDocument();
    expect(screen.getByText(/It holds wms:\/\/sku\/PUMP-100\./)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: en.catalog.items.qrPrint })).toHaveAttribute("href", "/app/print?codes=wms%3A%2F%2Fsku%2FPUMP-100");
  });

  it("asks for a SKU until a valid one is typed", () => {
    render(wrap(<SkuQrPreview scheme="wms://" code=" " />));
    expect(screen.getByText(en.catalog.items.qrEmpty)).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });
});

describe("toBody", () => {
  it("creates with filled-in fields only, upper-cases codes and converts numbers", () => {
    const body = toBody(fields, { code: " wh-01 ", name: "Main", category: "", size: "12", qc: true, mode: "lot", serial: "x" }, "create", {});
    expect(body).toEqual({ code: "WH-01", name: "Main", size: 12, qc: true });
  });

  it("edits with changed fields only, clears nullable ones and never sends immutable ones", () => {
    const initial = { code: "WH-01", name: "Main", category: "Tools", size: "12", qc: true };
    const body = toBody(fields, { ...initial, code: "OTHER", category: "", qc: false }, "edit", initial);
    expect(body).toEqual({ category: null, qc: false });
  });
});

describe("filterTree", () => {
  const node = (code: string, children: FacilityNode[] = []): FacilityNode =>
    ({ id: code, code, name: `${code} name`, path: code, children }) as unknown as FacilityNode;
  const tree = [node("WH-01", [node("A", [node("R3")]), node("B")]), node("WH-02")];

  it("keeps the ancestors of each match", () => {
    const result = filterTree(tree, "r3");
    expect(result.map((n) => n.code)).toEqual(["WH-01"]);
    expect(result[0]!.children.map((n) => n.code)).toEqual(["A"]);
    expect(result[0]!.children[0]!.children.map((n) => n.code)).toEqual(["R3"]);
  });

  it("returns everything for an empty search", () => {
    expect(filterTree(tree, "  ")).toBe(tree);
  });
});

describe("api", () => {
  it("goes through the BFF with the CSRF header and the edited version", async () => {
    const fetchMock = vi.fn(async () => json({ ok: true }));
    vi.stubGlobal("fetch", fetchMock);
    await api("catalog/v1/stores/1", { method: "PATCH", body: { name: "x" }, version: 3 });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/bff/api/catalog/v1/stores/1");
    const headers = init.headers as Record<string, string>;
    expect(headers["x-wms-csrf"]).toBe("1");
    expect(headers["if-match"]).toBe('"3"');
  });

  it("drops empty query values", () => {
    expect(apiUrl("catalog/v1/skus", { q: "", status: "active", offset: 0, x: undefined })).toBe(
      "/bff/api/catalog/v1/skus?status=active&offset=0",
    );
  });

  it("turns problem+json into an error with the stable code", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ code: "STORE_CODE_TAKEN" }, 409)));
    await expect(api("catalog/v1/stores", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 409,
      code: "STORE_CODE_TAKEN",
    });
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    await expect(api("catalog/v1/stores")).rejects.toBeInstanceOf(ApiError);
  });
});

const EA = { id: "u1", version: 1, status: "active", code: "EA", name: "Each", decimal_places: 0 };

describe("ResourceManager (units)", () => {
  it("lists records and offers editing to administrators", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ items: [EA], total: 1, limit: 50, offset: 0 })));
    withIntl(<UnitsView canWrite />);
    const row = (await screen.findByText("EA")).closest("tr")!;
    expect(within(row).getByText("Each")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: "Edit" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add unit" })).toBeInTheDocument();
  });

  it("is read-only for other roles", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ items: [EA], total: 1, limit: 50, offset: 0 })));
    withIntl(<UnitsView canWrite={false} />);
    await screen.findByText("EA");
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Add unit" })).toBeNull();
  });

  it("explains an empty list and what to do next", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ items: [], total: 0, limit: 50, offset: 0 })));
    withIntl(<UnitsView canWrite />);
    expect(await screen.findByRole("heading", { name: en.catalog.units.emptyTitle })).toBeInTheDocument();
  });

  it("creates a record and shows a translated error when the service refuses", async () => {
    const calls: [string, RequestInit][] = [];
    const responses = [
      json({ items: [], total: 0, limit: 50, offset: 0 }),
      json({ code: "UOM_CODE_TAKEN" }, 409),
      json({ ...EA, id: "u2", code: "DOZEN", name: "Dozen" }, 201),
      json({ items: [EA], total: 1, limit: 50, offset: 0 }),
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        calls.push([url, init]);
        return responses.shift() ?? json({ items: [], total: 0, limit: 50, offset: 0 });
      }),
    );
    withIntl(<UnitsView canWrite />);
    await userEvent.click((await screen.findAllByRole("button", { name: "Add unit" }))[0]!);
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/^Code/), "dozen");
    await userEvent.type(within(dialog).getByLabelText(/^Name/), "Dozen");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en.catalog.errors.UOM_CODE_TAKEN);
    const [url, init] = calls[1]!;
    expect(url).toBe("/bff/api/catalog/v1/uoms");
    expect(JSON.parse(init.body as string)).toEqual({ code: "DOZEN", name: "Dozen", decimal_places: 0 });

    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(en.catalog.common.saved));
  });
});

describe("supplier label formats", () => {
  it("sends one qr_profile, and only when its fields were touched", () => {
    const values = { name: "Acme", ...profileToValues({ parser: "url_template", template: "https://a.example/{code}", date_format: "YYMMDD" }) };
    expect(nestProfile({ name: "Acme" }, values, false)).toEqual({ name: "Acme" });
    expect(nestProfile({ qr_template: "https://a.example/p/{code}" }, { ...values, qr_template: " https://a.example/p/{code} " }, false)).toEqual({
      qr_profile: { parser: "url_template", template: "https://a.example/p/{code}", date_format: "YYMMDD" },
    });
    expect(nestProfile({ code: "ACME", name: "Acme" }, { ...values, qr_parser: "gs1" }, true)).toEqual({
      code: "ACME",
      name: "Acme",
      qr_profile: { parser: "gs1", identity: "auto" },
    });
  });

  it("tries a scan with the format being edited and explains a mismatch", async () => {
    const calls: [string, RequestInit][] = [];
    const responses = [
      json({ items: [], total: 0, limit: 50, offset: 0 }),
      json({ code: "QR_NOT_MATCHED", extras: { reason: "check_digit" } }, 422),
      json({ code: "(01)09506000134352(21)A1", lot: "L7", expiry_date: "2027-01-31", production_date: null, quantity: "12", gtin: "09506000134352", serial: "A1", sscc: null }),
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        // the form's region and tax lists; without them regions are typed in
        if (url.includes("/commerce/")) return json({ code: "ROLE_NOT_ALLOWED" }, 403);
        calls.push([url, init]);
        return responses.shift() ?? json({ items: [], total: 0, limit: 50, offset: 0 });
      }),
    );
    withIntl(<SuppliersView canWrite />);
    await userEvent.click((await screen.findAllByRole("button", { name: en.catalog.suppliers.add }))[0]!);
    const dialog = screen.getByRole("dialog");
    await userEvent.selectOptions(within(dialog).getByLabelText(/^Label format/), "gs1");
    const sample = within(dialog).getByLabelText(en.catalog.suppliers.sample);

    await userEvent.type(sample, "(01)09506000134353{Enter}");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(en.catalog.suppliers.reasons.check_digit);
    expect(calls[1]![0]).toBe("/bff/api/catalog/v1/suppliers/qr-profile/test");
    expect(JSON.parse(calls[1]![1].body as string)).toEqual({ qr_profile: { parser: "gs1", identity: "auto" }, value: "(01)09506000134353" });

    await userEvent.click(within(dialog).getByRole("button", { name: en.catalog.suppliers.test }));
    const facts = await within(dialog).findByText(en.catalog.suppliers.parsed.lot);
    expect(facts.nextElementSibling).toHaveTextContent("L7");
    expect(within(dialog).queryByText(en.catalog.suppliers.parsed.sscc)).toBeNull();
    expect(within(dialog).queryByRole("alert")).toBeNull();
  });
});

describe("commercial fields", () => {
  const values = { name: "Acme", ...addressValues("addr", { line1: "Plot 4", line2: null, city: "Pune", region: "27", postal_code: "411001", country: "IN" }) };

  it("sends the whole address when any part changed, and null when every part was cleared", () => {
    expect(nestAddress({ name: "Acme" }, values, "addr", "address", "edit")).toEqual({ name: "Acme" });
    expect(nestAddress({ addr_city: "Mumbai" }, { ...values, addr_city: "Mumbai", addr_region: "27" }, "addr", "address", "edit")).toEqual({
      address: { line1: "Plot 4", line2: null, city: "Mumbai", region: "27", postal_code: "411001", country: "IN" },
    });
    const cleared = Object.fromEntries(Object.keys(values).filter((k) => k.startsWith("addr_")).map((k) => [k, ""]));
    expect(nestAddress({ addr_line1: null }, { ...values, ...cleared }, "addr", "address", "edit")).toEqual({ address: null });
    expect(nestAddress({}, { ...values, ...cleared }, "addr", "address", "create")).toEqual({});
  });

  it("sends decimal fields as text so prices keep their precision", () => {
    const price: FieldDef[] = [{ name: "sale_price", label: "Price", kind: "number", decimal: true, nullable: true }];
    expect(toBody(price, { sale_price: "10.10" }, "create", {})).toEqual({ sale_price: "10.10" });
    expect(toBody(price, { sale_price: "" }, "edit", { sale_price: "10.1000" })).toEqual({ sale_price: null });
  });

  it("formats an address on one line", () => {
    expect(formatAddress({ line1: "Plot 4", line2: null, city: "Pune", region: "27", postal_code: null, country: "IN" })).toBe("Plot 4, Pune, 27, IN");
    expect(formatAddress(null)).toBe("");
  });
});

describe("built-in names", () => {
  it("English messages are exactly the names the service seeds", () => {
    expect(en.catalog.builtin).toEqual(SEEDED_NAMES);
  });

  it("translates a seeded name but keeps one the tenant renamed", async () => {
    const renamed = { ...EA, id: "u2", code: "KG", name: "Kilo (bulk)" };
    vi.stubGlobal("fetch", vi.fn(async () => json({ items: [EA, renamed], total: 2, limit: 50, offset: 0 })));
    render(
      <NextIntlClientProvider locale="hi" messages={{ table: hi.table, catalog: hi.catalog }}>
        <UnitsView canWrite={false} />
      </NextIntlClientProvider>,
    );
    const each = (await screen.findByText("EA")).closest("tr")!;
    expect(within(each).getByText(hi.catalog.builtin.units.EA)).toBeInTheDocument();
    const kilo = screen.getByText("KG").closest("tr")!;
    expect(within(kilo).getByText("Kilo (bulk)")).toBeInTheDocument();
  });
});
