import { getTranslations } from "next-intl/server";
import { SupplierInsights } from "@/components/insights/SupplierInsights";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("supplierInsights");

export default async function SupplierInsightsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("supplierInsights"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.supplierInsights")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.supplierInsights")} description={t("modules.supplierInsights.description")} />
      <SupplierInsights />
    </>
  );
}
