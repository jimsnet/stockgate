import { getTranslations } from "next-intl/server";
import { getThemeChoice } from "@/lib/server";
import type { SessionUser } from "@/lib/session";
import { Icon } from "./Icon";
import { ThemePicker } from "./ThemePicker";

/** Account menu using the native popover API: light-dismiss, Esc and focus handling without client JS. */
export async function UserMenu({ user }: { user: SessionUser }) {
  const [t, theme] = await Promise.all([getTranslations(), getThemeChoice()]);
  const display = user.name || user.username || user.email || "";
  const initial = Array.from(display)[0]?.toUpperCase() ?? "";
  const roleLabels = user.roles
    .filter((r) => t.has(`roles.${r}`))
    .map((r) => t(`roles.${r}`));

  return (
    <div className="user-menu">
      <button type="button" className="icon-button avatar" popoverTarget="account-popover" aria-label={t("common.account")}>
        {initial ? <span aria-hidden="true">{initial}</span> : <Icon name="user" />}
      </button>
      <div id="account-popover" popover="auto" className="popover" role="dialog" aria-label={t("common.account")}>
        <p className="popover-title">{display}</p>
        {user.email && user.email !== display ? <p className="popover-meta">{user.email}</p> : null}
        <p className="popover-meta">
          <span className="popover-key">{t("shell.roles")}: </span>
          {roleLabels.length ? roleLabels.join(", ") : t("shell.noRoles")}
        </p>
        <ThemePicker current={theme} />
        <form method="post" action="/bff/logout">
          <button type="submit" className="button button-secondary button-block">
            <Icon name="logout" size={20} />
            {t("common.signOut")}
          </button>
        </form>
      </div>
    </div>
  );
}
