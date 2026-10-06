import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { IssuesList } from "@/components/ops/Consumption";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";
import { ConsumptionTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("consumption");

export default async function ConsumptionPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("consumption"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.consumption")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.consumption")} description={t("modules.consumption.description")} />
      <ConsumptionTabs current="issues" />
      <IssuesList canWrite={canOperate(user.roles)} />
    </>
  );
}
