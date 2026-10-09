import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { PurchaseOrderPrint } from "@/components/commerce/PurchaseOrderPrint";
import { NoAccess } from "@/components/NoAccess";
import { loadModule, moduleMetadata } from "@/lib/module";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("purchaseOrders");

export default async function PurchaseOrderPrintPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("purchaseOrders"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.purchaseOrders")} roles={user.roles} />;
  if (id === "new") notFound();
  return <PurchaseOrderPrint id={id} />;
}
