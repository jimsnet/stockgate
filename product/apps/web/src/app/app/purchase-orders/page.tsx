import { getTranslations } from "next-intl/server";
import { PurchaseOrdersList } from "@/components/commerce/PurchaseOrders";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canPurchase } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("purchaseOrders");

export default async function PurchaseOrdersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("purchaseOrders"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.purchaseOrders")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.purchaseOrders")} description={t("modules.purchaseOrders.description")} />
      <PurchaseOrdersList canWrite={canPurchase(user.roles)} />
    </>
  );
}
