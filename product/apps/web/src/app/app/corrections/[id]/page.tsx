import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { CorrectionView } from "@/components/ops/Corrections";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canOperate } from "@/lib/nav";
import { documentId, isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("corrections");

type Search = Record<string, string | string[] | undefined>;

export default async function CorrectionPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([loadModule("corrections"), getTranslations(), documentId(params), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.corrections")} roles={user.roles} />;
  const facility = one(search.facility);
  const holding = one(search.holding);
  // "Correct" on an inventory row opens a new correction for that stock position
  const prefill = {
    facility: facility && isUuid(facility) ? facility : null,
    code: one(search.code)?.slice(0, 100) ?? "",
    holding: holding && isUuid(holding) ? holding : null,
  };
  return (
    <>
      <PageHeader title={t("nav.corrections")} />
      <CorrectionView key={id} id={id} userId={user.sub} canWrite={canOperate(user.roles)} canApprove={canApprove(user.roles)} prefill={prefill} />
    </>
  );
}
