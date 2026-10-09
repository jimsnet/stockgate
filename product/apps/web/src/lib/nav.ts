export const ROLES = [
  "platform_admin",
  "tenant_admin",
  "supervisor",
  "quality_inspector",
  "operator",
  "viewer",
  "purchasing",
  "sales",
  "accounts",
] as const;
export type Role = (typeof ROLES)[number];

export type ModuleId =
  | "overview"
  | "inventory"
  | "items"
  | "suppliers"
  | "customers"
  | "inbound"
  | "qc"
  | "consumption"
  | "transfers"
  | "dispatches"
  | "corrections"
  | "facilities"
  | "purchaseOrders"
  | "supplierBills"
  | "customerOrders"
  | "salesInvoices"
  | "payments"
  | "scan"
  | "print"
  | "supplierInsights"
  | "skuInsights"
  | "facilityInsights"
  | "productionInsights"
  | "inspectorInsights"
  | "operations"
  | "tax"
  | "integrations"
  | "settings";

/** Sidebar sections; labels are `nav.groups.<id>`, except "home", which has no heading. */
export type NavGroup = "home" | "stock" | "tools" | "masters" | "orders" | "insights" | "admin";

export interface ModuleDef {
  id: ModuleId;
  href: string;
  icon: string;
  group: NavGroup;
  /** null = every signed-in user with a UI role */
  roles: readonly Role[] | null;
  /** module offered from this module's empty state */
  next?: ModuleId;
}

const ADMINS: readonly Role[] = ["platform_admin", "tenant_admin"];
const ANALYSTS: readonly Role[] = [...ADMINS, "supervisor", "viewer"];

/**
 * Order follows docs/mySpecs/UI_Specs.md section 2.2: the stock flow (receive, inspect, hold, move,
 * consume), then the scan and label tools, the master data, insights and administration. Visibility here is a
 * convenience: every service enforces roles itself. Direct URLs are also checked (see canAccess) so a
 * hidden page is not reachable by typing it in.
 */
export const MODULES: readonly ModuleDef[] = [
  { id: "overview", href: "/app/overview", icon: "overview", group: "home", roles: null, next: "inbound" },
  { id: "inbound", href: "/app/inbound", icon: "inbound", group: "stock", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "qc", href: "/app/qc", icon: "qc", group: "stock", roles: [...ADMINS, "supervisor", "quality_inspector"], next: "inventory" },
  { id: "inventory", href: "/app/inventory", icon: "inventory", group: "stock", roles: null, next: "inbound" },
  { id: "transfers", href: "/app/transfers", icon: "transfers", group: "stock", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "dispatches", href: "/app/dispatches", icon: "dispatch", group: "stock", roles: [...ANALYSTS, "operator", "sales", "accounts"] },
  { id: "consumption", href: "/app/consumption", icon: "consumption", group: "stock", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "corrections", href: "/app/corrections", icon: "correction", group: "stock", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "scan", href: "/app/scan", icon: "scan", group: "tools", roles: [...ADMINS, "supervisor", "quality_inspector", "operator"] },
  { id: "print", href: "/app/print", icon: "print", group: "tools", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "items", href: "/app/items", icon: "items", group: "masters", roles: null },
  { id: "suppliers", href: "/app/suppliers", icon: "suppliers", group: "masters", roles: null },
  { id: "customers", href: "/app/customers", icon: "customers", group: "masters", roles: [...ANALYSTS, "purchasing", "sales", "accounts"] },
  { id: "facilities", href: "/app/facilities", icon: "facilities", group: "masters", roles: [...ADMINS, "supervisor", "viewer"] },
  { id: "purchaseOrders", href: "/app/purchase-orders", icon: "purchase-orders", group: "orders", roles: [...ANALYSTS, "purchasing", "accounts"] },
  { id: "supplierBills", href: "/app/supplier-bills", icon: "bills", group: "orders", roles: [...ANALYSTS, "purchasing", "accounts"] },
  { id: "customerOrders", href: "/app/customer-orders", icon: "customer-orders", group: "orders", roles: [...ANALYSTS, "sales", "accounts"] },
  { id: "salesInvoices", href: "/app/sales-invoices", icon: "invoice", group: "orders", roles: [...ANALYSTS, "sales", "accounts"] },
  { id: "payments", href: "/app/payments", icon: "payments", group: "orders", roles: [...ANALYSTS, "accounts"] },
  { id: "supplierInsights", href: "/app/insights/suppliers", icon: "insight-suppliers", group: "insights", roles: [...ANALYSTS, "quality_inspector"] },
  { id: "skuInsights", href: "/app/insights/skus", icon: "insight-skus", group: "insights", roles: ANALYSTS },
  { id: "facilityInsights", href: "/app/insights/facilities", icon: "insight-facilities", group: "insights", roles: ANALYSTS },
  { id: "productionInsights", href: "/app/insights/production", icon: "insight-production", group: "insights", roles: ANALYSTS },
  // compares people: supervisors and administrators only (the service enforces the same)
  { id: "inspectorInsights", href: "/app/insights/inspectors", icon: "insight-inspectors", group: "insights", roles: [...ADMINS, "supervisor"] },
  { id: "operations", href: "/app/operations", icon: "sliders", group: "admin", roles: ADMINS },
  { id: "tax", href: "/app/tax", icon: "tax", group: "admin", roles: [...ADMINS, "accounts"] },
  { id: "integrations", href: "/app/integrations", icon: "plug", group: "admin", roles: [...ADMINS, "supervisor", "accounts"] },
  { id: "settings", href: "/app/settings", icon: "settings", group: "admin", roles: ADMINS },
];

/** Tenant configuration (facilities, stores, units, departments) is an administrator task. */
export function isAdmin(userRoles: readonly string[]): boolean {
  return ADMINS.some((r) => userRoles.includes(r));
}

/** Supervisors also maintain the product (SKU) and supplier masters. */
export function canEditItems(userRoles: readonly string[]): boolean {
  return isAdmin(userRoles) || userRoles.includes("supervisor");
}

/** Purchasing also maintains suppliers (terms, tax registration, address). */
export function canEditSuppliers(userRoles: readonly string[]): boolean {
  return canEditItems(userRoles) || userRoles.includes("purchasing");
}

/** Sales and accounts maintain customers (credit limits, billing and shipping addresses). */
export function canEditCustomers(userRoles: readonly string[]): boolean {
  return canEditItems(userRoles) || userRoles.includes("sales") || userRoles.includes("accounts");
}

/** Same role sets as the workflow and QR services (they decide; these only shape the screens). */
/** Raise and send purchase orders (approval stays with supervisors and administrators). */
export function canPurchase(userRoles: readonly string[]): boolean {
  return canApprove(userRoles) || userRoles.includes("purchasing");
}

/** Enter and match supplier bills (purchasing or accounts). */
export function canBill(userRoles: readonly string[]): boolean {
  return canPurchase(userRoles) || userRoles.includes("accounts");
}

/** Take customer orders and start their fulfilment (approval stays with supervisors and administrators). */
export function canSell(userRoles: readonly string[]): boolean {
  return canApprove(userRoles) || userRoles.includes("sales");
}

/** Approve matched bills for payment and record payments. */
export function canPay(userRoles: readonly string[]): boolean {
  return canApprove(userRoles) || userRoles.includes("accounts");
}

export function canOperate(userRoles: readonly string[]): boolean {
  return isAdmin(userRoles) || userRoles.includes("supervisor") || userRoles.includes("operator");
}

export function canApprove(userRoles: readonly string[]): boolean {
  return isAdmin(userRoles) || userRoles.includes("supervisor");
}

export function canInspect(userRoles: readonly string[]): boolean {
  return isAdmin(userRoles) || userRoles.includes("supervisor") || userRoles.includes("quality_inspector");
}

export function hasUiRole(userRoles: readonly string[]): boolean {
  return userRoles.some((r) => (ROLES as readonly string[]).includes(r));
}

export function canAccess(module: ModuleDef, userRoles: readonly string[]): boolean {
  if (module.roles === null) return hasUiRole(userRoles);
  return module.roles.some((r) => userRoles.includes(r));
}

export function visibleModules(userRoles: readonly string[]): ModuleDef[] {
  return MODULES.filter((m) => canAccess(m, userRoles));
}

export function moduleById(id: string): ModuleDef | undefined {
  return MODULES.find((m) => m.id === id);
}
