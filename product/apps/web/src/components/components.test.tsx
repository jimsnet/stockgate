// @vitest-environment jsdom
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
let pathname = "/app/inventory";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ refresh }),
  usePathname: () => pathname,
}));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

import { EmptyState } from "./EmptyState";
import { LocaleSwitcher } from "./LocaleSwitcher";
import { NavList } from "./NavList";
import { SidebarToggle } from "./SidebarToggle";

const items = [
  { id: "overview", href: "/app/overview", icon: "overview", label: "Overview" },
  { id: "inventory", href: "/app/inventory", icon: "inventory", label: "Inventory" },
];

beforeEach(() => {
  refresh.mockReset();
  pathname = "/app/inventory";
});

describe("NavList", () => {
  it("marks only the current module as the current page", () => {
    render(<NavList items={items} label="Main navigation" />);
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Inventory" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
  });

  it("keeps a module current on its sub-pages", () => {
    pathname = "/app/inventory/items/42";
    render(<NavList items={items} label="Main navigation" />);
    expect(screen.getByRole("link", { name: "Inventory" })).toHaveAttribute("aria-current", "page");
  });

  it("lists sections under their headings and keeps a section without a heading flat", () => {
    render(
      <NavList
        label="Main navigation"
        items={[
          { id: "overview", href: "/app/overview", icon: "overview", label: "Overview", group: "home" },
          { id: "inbound", href: "/app/inbound", icon: "inbound", label: "Inbound", group: "stock", groupLabel: "Stock movement" },
          { id: "inventory", href: "/app/inventory", icon: "inventory", label: "Inventory", group: "stock", groupLabel: "Stock movement" },
          { id: "settings", href: "/app/settings", icon: "settings", label: "Settings", group: "admin", groupLabel: "Administration" },
        ]}
      />,
    );
    const stock = screen.getByRole("list", { name: "Stock movement" });
    expect(within(stock).getAllByRole("link").map((a) => a.textContent)).toEqual(["Inbound", "Inventory"]);
    expect(within(screen.getByRole("list", { name: "Administration" })).getByRole("link", { name: "Settings" })).toBeInTheDocument();
    expect(screen.getByText("Stock movement")).toBeInTheDocument();
    expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["Overview", "Inbound", "Inventory", "Settings"]);
  });

  const grouped = [
    { id: "inbound", href: "/app/inbound", icon: "inbound", label: "Inbound", group: "stock", groupLabel: "Stock movement" },
    { id: "inventory", href: "/app/inventory", icon: "inventory", label: "Inventory", group: "stock", groupLabel: "Stock movement" },
    { id: "items", href: "/app/items", icon: "items", label: "Products", group: "masters", groupLabel: "Master data" },
    { id: "settings", href: "/app/settings", icon: "settings", label: "Settings", group: "admin", groupLabel: "Administration" },
  ];

  it("folds and unfolds a section, remembers it in a cookie and keeps the drawer's list in step", async () => {
    document.cookie = "wms_nav_groups=; Max-Age=0; Path=/";
    render(
      <>
        <NavList items={grouped} label="Sidebar" folded={["admin"]} />
        <NavList items={grouped} label="Drawer" folded={["admin"]} />
      </>,
    );
    const [sidebar, drawer] = [screen.getByRole("navigation", { name: "Sidebar" }), screen.getByRole("navigation", { name: "Drawer" })];
    const admin = within(sidebar).getByRole("button", { name: "Administration" });
    expect(admin).toHaveAttribute("aria-expanded", "false");
    expect(admin.closest("li")).toHaveAttribute("data-open", "false");
    expect(admin).toHaveAttribute("aria-controls", within(sidebar).getByRole("list", { name: "Administration" }).id);

    const masters = within(sidebar).getByRole("button", { name: "Master data" });
    expect(masters).toHaveAttribute("aria-expanded", "true");
    await userEvent.click(masters);
    expect(masters).toHaveAttribute("aria-expanded", "false");
    expect(document.cookie).toContain("wms_nav_groups=admin,masters");
    expect(within(drawer).getByRole("button", { name: "Master data" })).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(admin);
    expect(admin).toHaveAttribute("aria-expanded", "true");
    expect(document.cookie).toContain("wms_nav_groups=masters");
  });

  it("unfolds the section holding the current page", () => {
    pathname = "/app/settings/branding";
    render(<NavList items={grouped} label="Main navigation" folded={["admin", "masters"]} />);
    expect(screen.getByRole("button", { name: "Administration" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Master data" })).toHaveAttribute("aria-expanded", "false");
    expect(document.cookie).toMatch(/wms_nav_groups=masters(;|$)/);
  });

  it("gives icon-only (rail) links an accessible name", () => {
    render(<NavList items={items} label="Main navigation" />);
    for (const link of screen.getAllByRole("link")) expect(link).toHaveAccessibleName();
  });
});

describe("LocaleSwitcher", () => {
  const options = [
    { code: "en", name: "English", dir: "ltr" as const },
    { code: "ar", name: "العربية", dir: "rtl" as const },
  ];

  it("saves the choice with the CSRF header, then refreshes the page", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<LocaleSwitcher current="en" label="Language" failedLabel="Not saved" options={options} />);
    expect(screen.getByRole("button", { name: "Language: English" })).toHaveTextContent("EN");

    await userEvent.click(screen.getByRole("button", { name: /العربية/ }));

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/bff/locale");
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["x-wms-csrf"]).toBe("1");
    expect(JSON.parse(init.body as string)).toEqual({ locale: "ar" });
    await waitFor(() => expect(refresh).toHaveBeenCalled());
  });

  it("does not refresh when saving fails, and says so to assistive technology", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 500 })));
    render(<LocaleSwitcher current="en" label="Language" failedLabel="Not saved" options={options} />);
    await userEvent.click(screen.getByRole("button", { name: /العربية/ }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Not saved"));
    expect(refresh).not.toHaveBeenCalled();
  });

  it("labels each option in its own language and direction and marks the current one", () => {
    render(<LocaleSwitcher current="en" label="Language" failedLabel="Not saved" options={options} />);
    const arabic = screen.getByRole("button", { name: /العربية/ });
    expect(arabic).toHaveAttribute("lang", "ar");
    expect(arabic).toHaveAttribute("dir", "rtl");
    expect(screen.getByRole("button", { name: /English/, pressed: true })).toBeInTheDocument();
  });
});

describe("SidebarToggle", () => {
  it("remembers the choice in a cookie and updates the shell", async () => {
    document.body.innerHTML = '<div data-shell data-nav-collapsed="false"></div>';
    const host = document.body.appendChild(document.createElement("div"));
    render(<SidebarToggle initialCollapsed={false} collapseLabel="Collapse" expandLabel="Expand" />, { container: host });

    await userEvent.click(screen.getByRole("button", { name: "Collapse" }));

    expect(document.cookie).toContain("wms_nav=collapsed");
    expect(document.querySelector<HTMLElement>("[data-shell]")?.dataset.navCollapsed).toBe("true");
    expect(screen.getByRole("button", { name: "Expand" })).toHaveAttribute("aria-expanded", "false");
  });
});

describe("EmptyState", () => {
  it("explains what is missing and offers the next step", () => {
    render(<EmptyState title="No stock yet" body="Receive goods first." action={{ href: "/app/inbound", label: "Go to Inbound" }} />);
    expect(screen.getByRole("heading", { name: "No stock yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Inbound" })).toHaveAttribute("href", "/app/inbound");
  });

  it("works without an action", () => {
    render(<EmptyState title="Nothing here" body="Later." />);
    expect(screen.queryByRole("link")).toBeNull();
  });
});
