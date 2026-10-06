import { getTranslations } from "next-intl/server";
import { hasUiRole } from "@/lib/nav";
import { DEFAULT_LANDING } from "@/lib/oidc";
import { EmptyState } from "./EmptyState";
import { PageHeader } from "./PageHeader";

/** Shown instead of a module the user's roles do not include (also when the URL is typed in directly). */
export async function NoAccess({ title, roles }: { title: string; roles: readonly string[] }) {
  const t = await getTranslations("noAccess");
  const noRoles = !hasUiRole(roles);
  return (
    <>
      <PageHeader title={title} />
      <EmptyState
        icon="warning"
        title={noRoles ? t("noRolesTitle") : t("title")}
        body={noRoles ? t("noRolesBody") : t("body")}
        action={noRoles ? undefined : { href: DEFAULT_LANDING, label: t("action") }}
      />
    </>
  );
}
