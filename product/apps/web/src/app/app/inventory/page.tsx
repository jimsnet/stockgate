import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { InventoryView } from "@/components/ops/Inventory";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("inventory");

export default async function InventoryPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("inventory"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.inventory")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.inventory")} description={t("modules.inventory.description")} />
      <InventoryView canPrint={canOperate(user.roles)} canCorrect={canOperate(user.roles)} />
    </>
  );
}
