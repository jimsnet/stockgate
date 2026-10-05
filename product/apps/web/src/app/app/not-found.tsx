import { getTranslations } from "next-intl/server";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { DEFAULT_LANDING } from "@/lib/oidc";

export default async function AppNotFound() {
  const t = await getTranslations("notFound");
  return (
    <>
      <PageHeader title={t("title")} />
      <EmptyState icon="warning" title={t("title")} body={t("body")} action={{ href: DEFAULT_LANDING, label: t("action") }} />
    </>
  );
}
