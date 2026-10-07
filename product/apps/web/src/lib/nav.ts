export const ROLES = [
  "platform_admin",
  "tenant_admin",
  "supervisor",
  "quality_inspector",
  "operator",
  "viewer",
] as const;
export type Role = (typeof ROLES)[number];

export type ModuleId =
  | "overview"
  | "inventory"
  | "items"
  | "suppliers"
  | "inbound"
  | "qc"
  | "consumption"
  | "transfers"
  | "facilities"
  | "scan"
  | "print"
  | "operations"
  | "settings";

export interface ModuleDef {
  id: ModuleId;
  href: string;
  icon: string;
  /** null = every signed-in user with a UI role */
  roles: readonly Role[] | null;
  /** module offered from this module's empty state */
  next?: ModuleId;
}

const ADMINS: readonly Role[] = ["platform_admin", "tenant_admin"];

/**
 * Order follows docs/mySpecs/UI_Specs.md section 2.2. Visibility here is a convenience: every service
 * enforces roles itself. Direct URLs are also checked (see canAccess) so a hidden page is not reachable
 * by typing it in.
 */
export const MODULES: readonly ModuleDef[] = [
  { id: "overview", href: "/app/overview", icon: "overview", roles: null, next: "inbound" },
  { id: "inventory", href: "/app/inventory", icon: "inventory", roles: null, next: "inbound" },
  { id: "items", href: "/app/items", icon: "items", roles: null },
  { id: "suppliers", href: "/app/suppliers", icon: "suppliers", roles: null },
  { id: "inbound", href: "/app/inbound", icon: "inbound", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "qc", href: "/app/qc", icon: "qc", roles: [...ADMINS, "supervisor", "quality_inspector"], next: "inventory" },
  { id: "consumption", href: "/app/consumption", icon: "consumption", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "transfers", href: "/app/transfers", icon: "transfers", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "facilities", href: "/app/facilities", icon: "facilities", roles: [...ADMINS, "supervisor", "viewer"] },
  { id: "scan", href: "/app/scan", icon: "scan", roles: [...ADMINS, "supervisor", "quality_inspector", "operator"] },
  { id: "print", href: "/app/print", icon: "print", roles: [...ADMINS, "supervisor", "operator"] },
  { id: "operations", href: "/app/operations", icon: "sliders", roles: ADMINS },
  { id: "settings", href: "/app/settings", icon: "settings", roles: ADMINS },
];

/** Tenant configuration (facilities, stores, units, departments) is an administrator task. */
export function isAdmin(userRoles: readonly string[]): boolean {
  return ADMINS.some((r) => userRoles.includes(r));
}

/** Supervisors also maintain the product (SKU) and supplier masters. */
export function canEditItems(userRoles: readonly string[]): boolean {
  return isAdmin(userRoles) || userRoles.includes("supervisor");
}

/** Same role sets as the workflow and QR services (they decide; these only shape the screens). */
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
