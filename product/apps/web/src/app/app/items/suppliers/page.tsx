import { getTranslations } from "next-intl/server";
import { SuppliersView } from "@/components/catalog/SuppliersView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canEditItems } from "@/lib/nav";
import { ItemsTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("items", "catalog.tabs.suppliers");

export default async function SuppliersPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("items"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.items")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.items")} description={t("catalog.suppliers.description")} />
      <ItemsTabs current="suppliers" />
      <SuppliersView canWrite={canEditItems(user.roles)} />
    </>
  );
}
