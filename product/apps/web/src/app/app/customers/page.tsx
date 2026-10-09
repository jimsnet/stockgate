import { getTranslations } from "next-intl/server";
import { CustomersView } from "@/components/catalog/CustomersView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canEditCustomers } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("customers");

export default async function CustomersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("customers"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.customers")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.customers")} description={t("modules.customers.description")} />
      <CustomersView canWrite={canEditCustomers(user.roles)} />
    </>
  );
}
