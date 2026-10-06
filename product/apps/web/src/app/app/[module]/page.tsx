import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { EmptyState } from "@/components/EmptyState";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { canAccess, moduleById } from "@/lib/nav";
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
 * the page is for and what to do next. Modules with real content have their own route folder (it wins over this
 * dynamic route).
 */
export default async function ModulePage({ params }: Props) {
  const { module: id } = await params;
  const def = moduleById(id);
  if (!def) notFound();

  const [user, t] = await Promise.all([requireUser(), getTranslations()]);
  if (!canAccess(def, user.roles)) return <NoAccess title={t(`nav.${def.id}`)} roles={user.roles} />;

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
