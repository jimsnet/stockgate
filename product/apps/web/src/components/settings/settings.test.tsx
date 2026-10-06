// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { NextIntlClientProvider } from "next-intl";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "../../../messages/en.json";
import { FALLBACK_THEME } from "@/lib/theme";
import { BrandingView } from "./BrandingView";
import { RegionalView } from "./RegionalView";
import type { BrandingRecord } from "./useBranding";

const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh }) }));

beforeEach(() => {
  vi.unstubAllGlobals();
  refresh.mockClear();
});

const RECORD: BrandingRecord = {
  tenant_code: "acme",
  product_name: "Widget Hub",
  company_name: "Acme Corp",
  logo_url: null,
  favicon_url: null,
  support_url: "https://help.example.com",
  qr_uri_scheme: "wms://",
  theme: FALLBACK_THEME,
  default_locale: "en",
  default_timezone: "Asia/Kolkata",
  updated_at: "2026-10-06T00:00:00Z",
  version: 4,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": status < 400 ? "application/json" : "application/problem+json" },
  });
}

type Call = { url: string; method: string; headers: Record<string, string>; body: unknown };

/** A fake platform service: GET returns the record, writes apply the change and bump the version. */
function fakeService(initial: BrandingRecord = RECORD, fail?: { status: number; code: string }) {
  let record = { ...initial };
  const calls: Call[] = [];
  const fetchMock = vi.fn(async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const headers = (init.headers ?? {}) as Record<string, string>;
    calls.push({ url, method, headers, body: init.body });
    if (method === "GET") return json(record);
    if (fail) return json({ code: fail.code }, fail.status);
    if (url.endsWith("/assets/logo")) {
      record = { ...record, logo_url: method === "PUT" ? `/api/platform/v1/assets/logo-${"a".repeat(32)}.png` : null };
    } else {
      record = { ...record, ...(JSON.parse(String(init.body)) as Partial<BrandingRecord>) };
    }
    record = { ...record, version: record.version + 1 };
    return json(record);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, writes: () => calls.filter((c) => c.method !== "GET") };
}

function withIntl(ui: React.ReactNode) {
  return render(
    <NextIntlClientProvider locale="en" timeZone="UTC" messages={{ catalog: en.catalog, settings: en.settings }}>
      {ui}
    </NextIntlClientProvider>,
  );
}

describe("BrandingView", () => {
  it("shows the record with the QR prefix read-only", async () => {
    fakeService();
    withIntl(<BrandingView />);
    expect(await screen.findByLabelText(/Product name/)).toHaveValue("Widget Hub");
    const scheme = screen.getByLabelText("QR code prefix");
    expect(scheme).toHaveValue("wms://");
    expect(scheme).toHaveAttribute("readonly");
    expect(screen.getAllByText(en.settings.branding.noImage)).toHaveLength(2);
  });

  it("saves only changed names with the edited version and refreshes the shell", async () => {
    const service = fakeService();
    withIntl(<BrandingView />);
    const user = userEvent.setup();
    const product = await screen.findByLabelText(/Product name/);
    await user.clear(product);
    await user.type(product, "  Depot One ");
    await user.clear(screen.getByLabelText("Help address"));
    const names = product.closest("form")!;
    await user.click(within(names).getByRole("button", { name: "Save" }));

    expect(await within(names).findByText("Saved.")).toBeInTheDocument();
    const [write] = service.writes();
    expect(write!.method).toBe("PATCH");
    expect(write!.url).toBe("/bff/api/platform/v1/branding");
    expect(write!.headers["if-match"]).toBe('"4"');
    expect(JSON.parse(String(write!.body))).toEqual({ product_name: "Depot One", support_url: null });
    expect(refresh).toHaveBeenCalled();
    expect(product).toHaveValue("Depot One");
  });

  it("uploads a logo as the raw file and keeps unsaved name edits", async () => {
    const service = fakeService();
    withIntl(<BrandingView />);
    const user = userEvent.setup();
    const product = await screen.findByLabelText(/Product name/);
    await user.type(product, " (draft)");

    const input = document.querySelector<HTMLInputElement>('input[type="file"][accept^="image/png,image/jpeg"]')!;
    const file = new File([new Uint8Array([137, 80, 78, 71])], "logo.png", { type: "image/png" });
    await user.upload(input, file);

    expect(await screen.findByRole("img", { name: "Current logo" })).toHaveAttribute(
      "src",
      `/api/platform/v1/assets/logo-${"a".repeat(32)}.png`,
    );
    const [write] = service.writes();
    expect(write!.method).toBe("PUT");
    expect(write!.url).toBe("/bff/api/platform/v1/branding/assets/logo");
    expect(write!.headers["content-type"]).toBe("image/png");
    expect(write!.headers["if-match"]).toBe('"4"');
    expect(write!.body).toBe(file);
    expect(product).toHaveValue("Widget Hub (draft)");

    await user.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByRole("img", { name: "Current logo" })).not.toBeInTheDocument());
    expect(service.writes()[1]!.headers["if-match"]).toBe('"5"');
  });

  it("refuses an oversized file before sending it", async () => {
    const service = fakeService();
    withIntl(<BrandingView />);
    await screen.findByLabelText(/Product name/);
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    const big = new File([new Uint8Array(2 * 1024 * 1024 + 1)], "big.png", { type: "image/png" });
    await userEvent.setup().upload(input, big);
    expect(await screen.findByText(en.catalog.errors.IMAGE_TOO_LARGE)).toBeInTheDocument();
    expect(service.writes()).toHaveLength(0);
  });

  it("translates upload errors from the service", async () => {
    fakeService(RECORD, { status: 415, code: "UNSUPPORTED_IMAGE_TYPE" });
    withIntl(<BrandingView />);
    await screen.findByLabelText(/Product name/);
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    await userEvent.setup().upload(input, new File(["x"], "x.png", { type: "image/png" }));
    expect(await screen.findByText(en.catalog.errors.UNSUPPORTED_IMAGE_TYPE)).toBeInTheDocument();
  });

  it("previews theme edits, blocks invalid values and saves the whole theme", async () => {
    const service = fakeService();
    withIntl(<BrandingView />);
    const primary = await screen.findByRole("textbox", { name: "Main colour" });
    const preview = screen.getByRole("figure", { name: "Preview" });
    const themeForm = primary.closest("form")!;
    const save = within(themeForm).getByRole("button", { name: "Save" });

    fireEvent.change(primary, { target: { value: "red; background: url(x)" } });
    expect(primary).toHaveAttribute("aria-invalid", "true");
    expect(within(themeForm).getByText(en.settings.branding.themeInvalid)).toBeInTheDocument();
    expect(save).toBeDisabled();
    expect(preview.style.getPropertyValue("--color-primary")).toBe(FALLBACK_THEME.color.primary);

    fireEvent.change(primary, { target: { value: "#123456" } });
    expect(preview.style.getPropertyValue("--color-primary")).toBe("#123456");
    await userEvent.setup().click(save);
    await within(themeForm).findByText("Saved.");
    const body = JSON.parse(String(service.writes()[0]!.body)) as { theme: { color: Record<string, string> } };
    expect(Object.keys(body)).toEqual(["theme"]);
    expect(body.theme.color.primary).toBe("#123456");
    expect(body.theme.color.background).toBe(FALLBACK_THEME.color.background);

    const user = userEvent.setup();
    await user.clear(primary);
    await user.type(primary, FALLBACK_THEME.color.primary);
    await user.click(save);
    await waitFor(() => expect(service.writes()).toHaveLength(2));
    const second = service.writes()[1]!;
    expect(second.headers["if-match"]).toBe('"5"');
    expect((JSON.parse(String(second.body)) as typeof body).theme.color.primary).toBe(FALLBACK_THEME.color.primary);
    await waitFor(() => expect(within(themeForm).getByRole("button", { name: "Discard changes" })).toBeDisabled());
  });

  it("offers a retry when the record cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ code: "TENANT_NOT_PROVISIONED" }, 404)));
    withIntl(<BrandingView />);
    expect(await screen.findByText(en.catalog.errors.TENANT_NOT_PROVISIONED)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("RegionalView", () => {
  it("changes the default language and time zone", async () => {
    const service = fakeService();
    withIntl(<RegionalView />);
    const user = userEvent.setup();
    const language = await screen.findByLabelText("Default language");
    expect(within(language).getByRole("option", { name: "العربية" })).toBeInTheDocument();
    await user.selectOptions(language, "ar");
    const zone = screen.getByLabelText("Time zone");
    await user.clear(zone);
    await user.type(zone, "Asia/Dubai");
    expect(screen.getByText(/Now in this time zone:/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved.");
    expect(JSON.parse(String(service.writes()[0]!.body))).toEqual({ default_locale: "ar", default_timezone: "Asia/Dubai" });
  });

  it("does not save an unknown time zone", async () => {
    const service = fakeService();
    withIntl(<RegionalView />);
    const user = userEvent.setup();
    const zone = await screen.findByLabelText("Time zone");
    await user.clear(zone);
    await user.type(zone, "Mars/Olympus");
    expect(screen.getByText(en.settings.regional.timezoneInvalid)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    expect(service.writes()).toHaveLength(0);
  });
});
