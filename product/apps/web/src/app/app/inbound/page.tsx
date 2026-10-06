import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { ReceiptsList } from "@/components/ops/Inbound";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("inbound");

export default async function InboundPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("inbound"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.inbound")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.inbound")} description={t("modules.inbound.description")} />
      <ReceiptsList canWrite={canOperate(user.roles)} />
    </>
  );
}
