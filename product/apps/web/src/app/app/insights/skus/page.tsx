import { getTranslations } from "next-intl/server";
import { SkuInsights } from "@/components/insights/SkuInsights";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("skuInsights");

export default async function SkuInsightsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("skuInsights"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.skuInsights")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.skuInsights")} description={t("modules.skuInsights.description")} />
      <SkuInsights />
    </>
  );
}
