import { getTranslations } from "next-intl/server";
import { CustomerOrdersList } from "@/components/commerce/CustomerOrders";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canSell } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("customerOrders");

export default async function CustomerOrdersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("customerOrders"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.customerOrders")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.customerOrders")} description={t("modules.customerOrders.description")} />
      <CustomerOrdersList canWrite={canSell(user.roles)} />
    </>
  );
}
