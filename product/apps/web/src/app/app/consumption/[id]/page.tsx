import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { IssueView } from "@/components/ops/Consumption";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canOperate } from "@/lib/nav";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("consumption");

export default async function IssuePage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("consumption"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.consumption")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.consumption")} />
      <IssueView key={id} id={id} userId={user.sub} canWrite={canOperate(user.roles)} canApprove={canApprove(user.roles)} />
    </>
  );
}
