import { getTranslations } from "next-intl/server";
import { PurchaseOrderView } from "@/components/commerce/PurchaseOrders";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canBill, canPurchase } from "@/lib/nav";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("purchaseOrders");

export default async function PurchaseOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("purchaseOrders"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.purchaseOrders")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.purchaseOrders")} />
      <PurchaseOrderView key={id} id={id} userId={user.sub} canWrite={canPurchase(user.roles)} canApprove={canApprove(user.roles)} canBill={canBill(user.roles)} />
    </>
  );
}
