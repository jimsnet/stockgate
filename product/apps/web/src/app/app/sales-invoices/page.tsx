import { getTranslations } from "next-intl/server";
import { SalesInvoicesList } from "@/components/commerce/SalesInvoices";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canPay } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("salesInvoices");

export default async function SalesInvoicesPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("salesInvoices"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.salesInvoices")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.salesInvoices")} description={t("modules.salesInvoices.description")} />
      <SalesInvoicesList canWrite={canPay(user.roles)} />
    </>
  );
}
