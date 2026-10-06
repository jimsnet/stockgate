import { getTranslations } from "next-intl/server";
import { FacilitiesView } from "@/components/catalog/FacilitiesView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { isAdmin } from "@/lib/nav";
import { FacilitiesTabs } from "./tabs";

export const generateMetadata = () => moduleMetadata("facilities", "catalog.tabs.locations");

export default async function FacilitiesPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("facilities"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.facilities")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.facilities")} description={t("modules.facilities.description")} />
      <FacilitiesTabs current="locations" />
      <FacilitiesView canWrite={isAdmin(user.roles)} canCreateRoot={user.scopes.includes("*")} />
    </>
  );
}
