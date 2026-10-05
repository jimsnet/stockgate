import { getTranslations } from "next-intl/server";
import { Icon } from "./Icon";

/**
 * Facility scope. Today it only reports the scope from the sign-in token; switching between facilities
 * needs facility names and arrives with the Facilities module, so nothing here pretends to be interactive.
 */
export async function ScopeChip({ scopes }: { scopes: string[] }) {
  const t = await getTranslations("shell");
  const all = scopes.includes("*");
  const text = all ? t("scopeAll") : t("scopeCount", { count: scopes.length });
  return (
    <span className="chip" title={t("scopeHint")} aria-label={`${t("scopeLabel")}: ${text}`}>
      <Icon name="pin" size={18} />
      <span className="chip-text">{text}</span>
    </span>
  );
}
