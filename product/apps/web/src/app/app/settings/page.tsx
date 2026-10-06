import { getTranslations } from "next-intl/server";
import { UnitsView } from "@/components/catalog/MasterDataViews";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { SettingsTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("settings", "catalog.tabs.units");

export default async function UnitsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("settings"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.settings")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.settings")} description={t("modules.settings.description")} />
      <SettingsTabs current="units" />
      <UnitsView canWrite />
    </>
  );
}
