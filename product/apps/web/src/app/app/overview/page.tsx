import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { OverviewView } from "@/components/ops/Overview";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canInspect, canOperate } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("overview");

export default async function OverviewPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("overview"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.overview")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.overview")} description={t("modules.overview.description")} />
      <OverviewView canQc={canInspect(user.roles)} canApprove={canApprove(user.roles)} canOperate={canOperate(user.roles)} />
    </>
  );
}
