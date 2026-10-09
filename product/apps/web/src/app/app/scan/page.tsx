import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { ScanView, type Task } from "@/components/scan/ScanView";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canInspect, canOperate } from "@/lib/nav";
import { isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("scan");

const TASKS = new Set(["qc", "pick", "dispatch_pick", "transfer_add", "transfer_confirm"]);

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function ScanPage({ searchParams }: { searchParams: Search }) {
  const [{ user, allowed }, t, search] = await Promise.all([loadModule("scan"), getTranslations(), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.scan")} roles={user.roles} />;
  const action = one(search.task);
  const id = one(search.id);
  const task: Task | null =
    action && TASKS.has(action) && (id === null ? action === "qc" : isUuid(id))
      ? { action: action as Task["action"], id, number: null }
      : null;
  const code = one(search.code);
  return (
    <>
      <PageHeader title={t("nav.scan")} description={t("modules.scan.description")} />
      <ScanView
        owner={`${user.tenantId}:${user.sub}`}
        canQc={canInspect(user.roles)}
        canOperate={canOperate(user.roles)}
        initialTask={task}
        initialCode={code && code.length <= 512 ? code : null}
      />
    </>
  );
}
