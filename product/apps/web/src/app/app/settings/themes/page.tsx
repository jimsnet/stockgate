import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { ThemesView } from "@/components/settings/ThemesView";
import { loadModule, moduleMetadata } from "@/lib/module";
import { getBootstrap } from "@/lib/server";
import { SettingsTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("settings", "catalog.tabs.themes");

export default async function ThemesPage() {
  const [{ user, allowed }, t, { data }] = await Promise.all([loadModule("settings"), getTranslations(), getBootstrap()]);
  if (!allowed) return <NoAccess title={t("nav.settings")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.settings")} description={t("modules.settings.description")} />
      <SettingsTabs current="themes" />
      <ThemesView productName={data.branding.productName} logoUrl={data.branding.logoUrl} />
    </>
  );
}
