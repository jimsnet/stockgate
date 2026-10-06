import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { ReceiptView } from "@/components/ops/Inbound";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canOperate } from "@/lib/nav";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("inbound");

export default async function ReceiptPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("inbound"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.inbound")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.inbound")} />
      <ReceiptView key={id} id={id} canWrite={canOperate(user.roles)} canOverride={canApprove(user.roles)} />
    </>
  );
}
