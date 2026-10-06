"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { THEME_COOKIE } from "@/lib/constants";
import { useThemeName, type ThemeList } from "./settings/ThemesView";

/**
 * The user's own theme, kept in a cookie. The stylesheet (/bff/theme.css) reads it and falls back to the
 * organisation's default, so a deleted theme or a signed-out page never breaks the look.
 */
export function ThemePicker({ current }: { current: string }) {
  const t = useTranslations("shell");
  const router = useRouter();
  const nameOf = useThemeName();
  const [list, setList] = useState<ThemeList | null>(null);
  const [failed, setFailed] = useState(false);
  const [chosen, setChosen] = useState(current);

  useEffect(() => {
    const controller = new AbortController();
    api<ThemeList>("platform/v1/themes", { signal: controller.signal })
      .then(setList)
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setFailed(true);
      });
    return () => controller.abort();
  }, []);

  if (failed) return <p className="popover-meta">{t("themeFailed")}</p>;
  if (!list) return null;
  const active = list.items.some((i) => i.id === chosen) ? chosen : list.default_theme_id;

  function choose(id: string) {
    const follow = id === list?.default_theme_id;
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    // choosing the default stores nothing, so the user follows later changes of the default
    document.cookie = `${THEME_COOKIE}=${follow ? "" : id}; Path=/; Max-Age=${follow ? 0 : 31536000}; SameSite=Lax${secure}`;
    setChosen(follow ? "default" : id);
    router.refresh();
  }

  return (
    <div className="theme-picker" role="group" aria-label={t("themeLabel")}>
      <p className="popover-key">{t("themeLabel")}</p>
      <ul className="menu-list">
        {list.items.map((item) => (
          <li key={item.id}>
            <button type="button" className="menu-item" aria-pressed={item.id === active} onClick={() => choose(item.id)}>
              <span className="theme-swatches" aria-hidden="true">
                {(["background", "primary", "accent"] as const).map((key) => (
                  <span key={key} className="theme-swatch" style={{ background: item.theme.color[key] }} />
                ))}
              </span>
              <span className="menu-label">{nameOf(item)}</span>
              {item.id === list.default_theme_id ? <span className="popover-meta">{t("themeDefault")}</span> : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
