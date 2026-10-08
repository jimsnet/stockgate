import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { CorrectionsList } from "@/components/ops/Corrections";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("corrections");

export default async function CorrectionsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("corrections"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.corrections")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.corrections")} description={t("modules.corrections.description")} />
      <CorrectionsList canWrite={canOperate(user.roles)} />
    </>
  );
}
