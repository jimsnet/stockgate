import { getTranslations } from "next-intl/server";
import { ProductionInsights } from "@/components/insights/ProductionInsights";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("productionInsights");

export default async function ProductionInsightsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("productionInsights"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.productionInsights")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.productionInsights")} description={t("modules.productionInsights.description")} />
      <ProductionInsights />
    </>
  );
}
