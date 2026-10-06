import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { InspectionView } from "@/components/ops/Qc";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canInspect } from "@/lib/nav";
import { documentId, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("qc");

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function InspectionPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Search }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([
    loadModule("qc"),
    getTranslations(),
    documentId(params),
    searchParams,
  ]);
  if (!allowed) return <NoAccess title={t("nav.qc")} roles={user.roles} />;
  if (id === "new") notFound();
  return (
    <>
      <PageHeader title={t("nav.qc")} />
      <InspectionView key={id} id={id} userId={user.sub} canDecide={canInspect(user.roles)} initialCode={(one(search.code) ?? "").slice(0, 100)} />
    </>
  );
}
