import { getTranslations } from "next-intl/server";
import { TaxView } from "@/components/commerce/TaxView";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { isAdmin } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("tax");

export default async function TaxPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("tax"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.tax")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.tax")} description={t("modules.tax.description")} />
      <TaxView canWrite={isAdmin(user.roles)} />
    </>
  );
}
