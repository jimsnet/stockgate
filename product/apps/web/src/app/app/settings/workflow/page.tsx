import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { WorkflowSettingsView } from "@/components/ops/WorkflowSettingsView";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { SettingsTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("settings", "catalog.tabs.workflow");

export default async function WorkflowSettingsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("settings"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.settings")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.settings")} description={t("modules.settings.description")} />
      <SettingsTabs current="workflow" />
      <WorkflowSettingsView />
    </>
  );
}
