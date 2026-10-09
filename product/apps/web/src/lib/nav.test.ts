import { describe, expect, it } from "vitest";
import { MODULES, canAccess, canApprove, canBill, canPay, canEditCustomers, canEditItems, canEditSuppliers, canInspect, canOperate, canPurchase, canSell, hasUiRole, isAdmin, moduleById, visibleModules } from "./nav";

const ids = (roles: string[]) => visibleModules(roles).map((m) => m.id);

describe("navigation", () => {
  it("lists modules in business workflow order, each section in one block", () => {
    expect(MODULES.map((m) => m.id)).toEqual([
      "overview", "inbound", "qc", "inventory", "transfers", "dispatches", "consumption", "corrections", "scan", "print", "items", "suppliers", "customers",
      "facilities", "purchaseOrders", "supplierBills", "customerOrders", "salesInvoices", "payments", "supplierInsights", "skuInsights", "facilityInsights", "productionInsights", "inspectorInsights", "operations", "tax", "integrations", "settings",
    ]);
    const groups = MODULES.map((m) => m.group).filter((g, i, all) => g !== all[i - 1]);
    expect(groups).toEqual(["home", "stock", "tools", "masters", "orders", "insights", "admin"]);
  });

  it("shows admins everything", () => {
    expect(ids(["tenant_admin"])).toHaveLength(MODULES.length);
    expect(ids(["platform_admin"])).toHaveLength(MODULES.length);
  });

  it("gives a quality inspector the QC and scan workspaces but not settings or inbound", () => {
    const visible = ids(["quality_inspector"]);
    expect(visible).toEqual(expect.arrayContaining(["overview", "inventory", "qc", "scan"]));
    expect(visible).not.toContain("settings");
    expect(visible).not.toContain("inbound");
  });

  it("keeps operators out of QC decisions and settings", () => {
    const visible = ids(["operator"]);
    expect(visible).toEqual(expect.arrayContaining(["inbound", "scan", "transfers", "consumption", "corrections"]));
    expect(visible).not.toContain("qc");
    expect(visible).not.toContain("settings");
    expect(visible).not.toContain("operations");
  });

  it("gives a viewer read-only pages only", () => {
    expect(ids(["viewer"])).toEqual([
      "overview", "inventory", "dispatches", "items", "suppliers", "customers", "facilities", "purchaseOrders", "supplierBills", "customerOrders", "salesInvoices", "payments",
      "supplierInsights", "skuInsights", "facilityInsights", "productionInsights",
    ]);
    expect(new Set(visibleModules(["viewer"]).map((m) => m.group))).toEqual(new Set(["home", "stock", "masters", "orders", "insights"]));
  });

  it("lets purchasing, sales and accounts keep their own masters", () => {
    expect(canEditSuppliers(["purchasing"])).toBe(true);
    expect(canEditSuppliers(["sales"])).toBe(false);
    expect(canEditCustomers(["sales"])).toBe(true);
    expect(canEditCustomers(["accounts"])).toBe(true);
    expect(canEditCustomers(["purchasing"])).toBe(false);
    expect(canAccess(moduleById("tax")!, ["accounts"])).toBe(true);
    expect(canAccess(moduleById("tax")!, ["sales"])).toBe(false);
    expect(canAccess(moduleById("integrations")!, ["accounts"])).toBe(true);
    expect(canAccess(moduleById("integrations")!, ["sales"])).toBe(false);
    expect(canPurchase(["purchasing"])).toBe(true);
    expect(canPurchase(["accounts"])).toBe(false);
    expect(canAccess(moduleById("purchaseOrders")!, ["accounts"])).toBe(true);
    expect(canAccess(moduleById("purchaseOrders")!, ["sales"])).toBe(false);
    expect(canBill(["purchasing"])).toBe(true);
    expect(canBill(["accounts"])).toBe(true);
    expect(canBill(["sales"])).toBe(false);
    expect(canPay(["accounts"])).toBe(true);
    expect(canPay(["purchasing"])).toBe(false);
    expect(canAccess(moduleById("payments")!, ["purchasing"])).toBe(false);
    expect(canAccess(moduleById("supplierBills")!, ["purchasing"])).toBe(true);
    expect(canSell(["sales"])).toBe(true);
    expect(canSell(["purchasing"])).toBe(false);
    expect(canAccess(moduleById("customerOrders")!, ["sales"])).toBe(true);
    expect(canAccess(moduleById("customerOrders")!, ["purchasing"])).toBe(false);
    expect(canAccess(moduleById("salesInvoices")!, ["sales"])).toBe(true);
    expect(canAccess(moduleById("salesInvoices")!, ["operator"])).toBe(false);
    expect(canAccess(moduleById("dispatches")!, ["sales"])).toBe(true);
    expect(canAccess(moduleById("dispatches")!, ["operator"])).toBe(true);
    expect(canAccess(moduleById("dispatches")!, ["purchasing"])).toBe(false);
  });

  it("offers insights to those who plan, and supplier quality to inspectors", () => {
    expect(ids(["supervisor"])).toEqual(expect.arrayContaining(["supplierInsights", "skuInsights"]));
    expect(ids(["quality_inspector"])).toContain("supplierInsights");
    expect(ids(["quality_inspector"])).not.toContain("skuInsights");
    expect(ids(["operator"])).not.toContain("supplierInsights");
  });

  it("keeps the inspector comparison to supervisors and administrators", () => {
    expect(ids(["supervisor"])).toContain("inspectorInsights");
    expect(ids(["tenant_admin"])).toContain("inspectorInsights");
    for (const role of ["viewer", "quality_inspector", "operator"]) expect(ids([role])).not.toContain("inspectorInsights");
  });

  it("shows nothing to a service account or a user without any known role", () => {
    expect(ids(["service_worker"])).toEqual([]);
    expect(ids([])).toEqual([]);
    expect(hasUiRole(["service_worker"])).toBe(false);
  });

  it("combines roles", () => {
    expect(ids(["viewer", "quality_inspector"])).toEqual(
      expect.arrayContaining(["facilities", "qc", "scan"]),
    );
  });

  it("checks direct access the same way", () => {
    expect(canAccess(moduleById("settings")!, ["operator"])).toBe(false);
    expect(canAccess(moduleById("settings")!, ["tenant_admin"])).toBe(true);
    expect(canAccess(moduleById("operations")!, ["supervisor"])).toBe(false);
    expect(canAccess(moduleById("operations")!, ["tenant_admin"])).toBe(true);
    expect(moduleById("nope")).toBeUndefined();
  });

  it("lets administrators configure and supervisors maintain items", () => {
    expect(isAdmin(["tenant_admin"])).toBe(true);
    expect(isAdmin(["supervisor"])).toBe(false);
    expect(canEditItems(["supervisor"])).toBe(true);
    expect(canEditItems(["operator", "viewer"])).toBe(false);
  });

  it("separates who operates, approves and inspects", () => {
    expect(canOperate(["operator"])).toBe(true);
    expect(canOperate(["quality_inspector"])).toBe(false);
    expect(canApprove(["supervisor"])).toBe(true);
    expect(canApprove(["operator"])).toBe(false);
    expect(canInspect(["quality_inspector"])).toBe(true);
    expect(canInspect(["operator"])).toBe(false);
    for (const check of [canOperate, canApprove, canInspect]) {
      expect(check(["tenant_admin"])).toBe(true);
      expect(check(["viewer"])).toBe(false);
    }
  });
});
