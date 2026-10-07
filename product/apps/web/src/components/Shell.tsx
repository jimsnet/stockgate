import { getLocale as getIntlLocale, getTranslations } from "next-intl/server";
import { LOCALE_INFO, type Locale } from "@/lib/locales";
import { visibleModules } from "@/lib/nav";
import { getBootstrap, getFacilitySelection, getFoldedNavGroups, getNavCollapsed } from "@/lib/server";
import type { SessionUser } from "@/lib/session";
import { Brand } from "./Brand";
import { FacilityScopeProvider, FacilitySwitcher } from "./FacilityScope";
import { Icon } from "./Icon";
import { LocaleSwitcher } from "./LocaleSwitcher";
import { MobileNav } from "./MobileNav";
import { NavList, type NavItem } from "./NavList";
import { SidebarToggle } from "./SidebarToggle";
import { UserMenu } from "./UserMenu";

const ADMIN_ROLES = ["platform_admin", "tenant_admin"];

export async function Shell({ user, children }: { user: SessionUser; children: React.ReactNode }) {
  const t = await getTranslations();
  const locale = (await getIntlLocale()) as Locale;
  const [{ data, degraded }, collapsed, folded, facilities] = await Promise.all([
    getBootstrap(),
    getNavCollapsed(),
    getFoldedNavGroups(),
    getFacilitySelection(),
  ]);

  const items: NavItem[] = visibleModules(user.roles).map((m) => ({
    id: m.id,
    href: m.href,
    icon: m.icon,
    label: t(`nav.${m.id}`),
    group: m.group,
    groupLabel: m.group === "home" ? undefined : t(`nav.groups.${m.group}`),
  }));
  const isAdmin = user.roles.some((r) => ADMIN_ROLES.includes(r));

  return (
    <FacilityScopeProvider initial={facilities}>
      <div className="shell" data-shell data-nav-collapsed={collapsed}>
        <a className="skip-link" href="#main">
          {t("common.skipToContent")}
        </a>

        <header className="topbar">
          <MobileNav
            items={items}
            folded={folded}
            navLabel={t("nav.label")}
            openLabel={t("common.openMenu")}
            closeLabel={t("common.closeMenu")}
            brand={<Brand />}
          />
          <div className="topbar-brand">
            <Brand />
          </div>
          <div className="topbar-spacer" />
          <FacilitySwitcher />
          <LocaleSwitcher
            current={locale}
            label={t("common.language")}
            failedLabel={t("common.languageFailed")}
            options={data.enabledLocales.map((code) => ({
              code,
              name: LOCALE_INFO[code].nativeName,
              dir: LOCALE_INFO[code].dir,
            }))}
          />
          <UserMenu user={user} />
        </header>

        <aside className="sidebar">
          <NavList items={items} label={t("nav.label")} folded={folded} />
          <SidebarToggle
            initialCollapsed={collapsed}
            collapseLabel={t("common.collapseNav")}
            expandLabel={t("common.expandNav")}
          />
        </aside>

        <main id="main" className="main" tabIndex={-1}>
          {degraded && isAdmin ? (
            <p className="banner banner-warning" role="status">
              <Icon name="warning" size={20} />
              <span>{t("brand.degraded")}</span>
            </p>
          ) : null}
          <div className="container">{children}</div>
        </main>
      </div>
    </FacilityScopeProvider>
  );
}
