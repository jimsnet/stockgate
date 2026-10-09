import { getTranslations } from "next-intl/server";
import { CustomerOrderView } from "@/components/commerce/CustomerOrders";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canOperate, canPay, canSell } from "@/lib/nav";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("customerOrders");

export default async function CustomerOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("customerOrders"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.customerOrders")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.customerOrders")} />
      <CustomerOrderView key={id} id={id} userId={user.sub} canWrite={canSell(user.roles)} canApprove={canApprove(user.roles)} canOperate={canOperate(user.roles)} canInvoice={canPay(user.roles)} />
    </>
  );
}
