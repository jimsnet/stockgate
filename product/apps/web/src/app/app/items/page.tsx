import { getTranslations } from "next-intl/server";
import { ItemsView } from "@/components/catalog/ItemsView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canEditItems } from "@/lib/nav";
import { ItemsTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("items");

export default async function ItemsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("items"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.items")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.items")} description={t("modules.items.description")} />
      <ItemsTabs current="items" />
      <ItemsView canWrite={canEditItems(user.roles)} />
    </>
  );
}
