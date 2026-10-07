import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { WastageReport } from "@/components/ops/Wastage";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { ConsumptionTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("consumption", "ops.issues.tabWastage");

export default async function WastagePage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("consumption"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.consumption")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.consumption")} description={t("modules.consumption.description")} />
      <ConsumptionTabs current="wastage" />
      <WastageReport />
    </>
  );
}
