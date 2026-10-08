import { getTranslations } from "next-intl/server";
import { InspectorInsights } from "@/components/insights/InspectorInsights";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("inspectorInsights");

export default async function InspectorInsightsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("inspectorInsights"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.inspectorInsights")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.inspectorInsights")} description={t("modules.inspectorInsights.description")} />
      <InspectorInsights />
    </>
  );
}
