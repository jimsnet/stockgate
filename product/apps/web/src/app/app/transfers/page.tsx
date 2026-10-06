import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { TransfersList } from "@/components/ops/Transfers";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";
import { TransfersTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("transfers");

export default async function TransfersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("transfers"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.transfers")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.transfers")} description={t("modules.transfers.description")} />
      <TransfersTabs current="transfers" />
      <TransfersList canWrite={canOperate(user.roles)} />
    </>
  );
}
