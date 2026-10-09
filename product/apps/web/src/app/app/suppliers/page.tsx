import { getTranslations } from "next-intl/server";
import { SuppliersView } from "@/components/catalog/SuppliersView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canEditSuppliers } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("suppliers");

export default async function SuppliersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("suppliers"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.suppliers")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.suppliers")} description={t("modules.suppliers.description")} />
      <SuppliersView canWrite={canEditSuppliers(user.roles)} />
    </>
  );
}
