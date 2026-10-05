import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { EmptyState } from "@/components/EmptyState";
import { PageHeader } from "@/components/PageHeader";
import { DEFAULT_LANDING } from "@/lib/oidc";
import { canAccess, hasUiRole, moduleById } from "@/lib/nav";
import { requireUser } from "@/lib/server";

type Props = { params: Promise<{ module: string }> };

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { module: id } = await params;
  if (!moduleById(id)) return {};
  const t = await getTranslations("nav");
  return { title: t(id as never) };
}

/**
 * Release 1 module placeholders: each module has its route, title, description and an empty state that says what
 * the page is for and what to do next. The real content arrives with the module's own tasks (P2+).
 */
export default async function ModulePage({ params }: Props) {
  const { module: id } = await params;
  const def = moduleById(id);
  if (!def) notFound();

  const [user, t] = await Promise.all([requireUser(), getTranslations()]);

  if (!canAccess(def, user.roles)) {
    const noRoles = !hasUiRole(user.roles);
    return (
      <>
        <PageHeader title={t(`nav.${def.id}`)} />
        <EmptyState
          icon="warning"
          title={noRoles ? t("noAccess.noRolesTitle") : t("noAccess.title")}
          body={noRoles ? t("noAccess.noRolesBody") : t("noAccess.body")}
          action={noRoles ? undefined : { href: DEFAULT_LANDING, label: t("noAccess.action") }}
        />
      </>
    );
  }

  const next = def.next ? moduleById(def.next) : undefined;
  const action = next && canAccess(next, user.roles) ? { href: next.href, label: t("empty.goTo", { module: t(`nav.${next.id}`) }) } : undefined;

  return (
    <>
      <PageHeader title={t(`nav.${def.id}`)} description={t(`modules.${def.id}.description`)} />
      <EmptyState
        icon={def.icon}
        title={t(`modules.${def.id}.emptyTitle`)}
        body={t(`modules.${def.id}.emptyBody`)}
        action={action}
      />
    </>
  );
}
