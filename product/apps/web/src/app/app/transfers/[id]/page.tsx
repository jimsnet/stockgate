import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { TransferView } from "@/components/ops/Transfers";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canOperate } from "@/lib/nav";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("transfers");

export default async function TransferPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("transfers"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.transfers")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.transfers")} />
      <TransferView
        key={id}
        id={id}
        userId={user.sub}
        roles={user.roles}
        canWrite={canOperate(user.roles)}
        canApprove={canApprove(user.roles)}
      />
    </>
  );
}
