import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { InspectionsList } from "@/components/ops/Qc";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";

export const generateMetadata = () => moduleMetadata("qc");

export default async function QcPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("qc"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.qc")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.qc")} description={t("modules.qc.description")} />
      <InspectionsList />
    </>
  );
}
