import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { NumberingView } from "@/components/ops/NumberingView";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { OperationsTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("operations", "catalog.tabs.numbering");

export default async function NumberingPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("operations"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.operations")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.operations")} description={t("modules.operations.description")} />
      <OperationsTabs current="numbering" />
      <NumberingView />
    </>
  );
}
