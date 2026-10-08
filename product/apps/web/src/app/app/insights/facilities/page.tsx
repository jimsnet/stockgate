import { getTranslations } from "next-intl/server";
import { FacilityInsights } from "@/components/insights/FacilityInsights";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("facilityInsights");

export default async function FacilityInsightsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("facilityInsights"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.facilityInsights")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.facilityInsights")} description={t("modules.facilityInsights.description")} />
      <FacilityInsights />
    </>
  );
}
