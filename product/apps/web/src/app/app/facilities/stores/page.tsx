import { getTranslations } from "next-intl/server";
import { StoresView } from "@/components/catalog/StoresView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { isAdmin } from "@/lib/nav";
import { FacilitiesTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("facilities", "catalog.tabs.stores");

export default async function StoresPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("facilities"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.facilities")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.facilities")} description={t("catalog.stores.description")} />
      <FacilitiesTabs current="stores" />
      <StoresView canWrite={isAdmin(user.roles)} />
    </>
  );
}
