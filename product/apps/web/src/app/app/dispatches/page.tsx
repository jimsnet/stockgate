import { getTranslations } from "next-intl/server";
import { DispatchesList } from "@/components/commerce/Dispatches";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("dispatches");

export default async function DispatchesPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("dispatches"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.dispatches")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.dispatches")} description={t("modules.dispatches.description")} />
      <DispatchesList canWrite={canOperate(user.roles)} />
    </>
  );
}
