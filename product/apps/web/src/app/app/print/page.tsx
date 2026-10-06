import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { PrintView } from "@/components/print/PrintView";
import { loadModule, moduleMetadata } from "@/lib/module";
import { one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("print");

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function PrintPage({ searchParams }: { searchParams: Search }) {
  const [{ user, allowed }, t, search] = await Promise.all([loadModule("print"), getTranslations(), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.print")} roles={user.roles} />;
  const codes = (one(search.codes) ?? "")
    .split(",")
    .map((c) => c.trim())
    .filter((c) => c.length > 0 && c.length <= 512)
    .slice(0, 500);
  return (
    <>
      <div className="no-print">
        <PageHeader title={t("nav.print")} description={t("modules.print.description")} />
      </div>
      <PrintView initialCodes={codes} />
    </>
  );
}
