import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { WorkflowSettingsView } from "@/components/ops/WorkflowSettingsView";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { OperationsTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("operations", "catalog.tabs.workflow");

export default async function WorkflowSettingsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("operations"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.operations")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.operations")} description={t("modules.operations.description")} />
      <OperationsTabs current="workflow" />
      <WorkflowSettingsView />
    </>
  );
}
