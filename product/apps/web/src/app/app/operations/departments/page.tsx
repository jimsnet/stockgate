import { getTranslations } from "next-intl/server";
import { DepartmentsView } from "@/components/catalog/MasterDataViews";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { OperationsTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("operations", "catalog.tabs.departments");

export default async function DepartmentsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("operations"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.operations")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.operations")} description={t("modules.operations.description")} />
      <OperationsTabs current="departments" />
      <DepartmentsView canWrite />
    </>
  );
}
