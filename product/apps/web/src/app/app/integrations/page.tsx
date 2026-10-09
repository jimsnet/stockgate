import { getTranslations } from "next-intl/server";
import { IntegrationsView } from "@/components/commerce/EInvoice";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { isAdmin } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("integrations");

export default async function IntegrationsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("integrations"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.integrations")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.integrations")} description={t("modules.integrations.description")} />
      <IntegrationsView canWrite={isAdmin(user.roles)} />
    </>
  );
}
