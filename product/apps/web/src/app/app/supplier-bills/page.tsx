import { getTranslations } from "next-intl/server";
import { SupplierBillsList } from "@/components/commerce/SupplierBills";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canBill } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("supplierBills");

export default async function SupplierBillsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("supplierBills"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.supplierBills")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.supplierBills")} description={t("modules.supplierBills.description")} />
      <SupplierBillsList canWrite={canBill(user.roles)} />
    </>
  );
}
