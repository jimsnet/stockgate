import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export type SettingsSection = "units" | "branding" | "themes" | "regional" | "maintenance";

export async function SettingsTabs({ current }: { current: SettingsSection }) {
  const t = await getTranslations("catalog.tabs");
  return (
    <SubNav
      label={t("settingsLabel")}
      current={current}
      items={[
        { id: "units", href: "/app/settings", label: t("units") },
        { id: "branding", href: "/app/settings/branding", label: t("branding") },
        { id: "themes", href: "/app/settings/themes", label: t("themes") },
        { id: "regional", href: "/app/settings/regional", label: t("regional") },
        { id: "maintenance", href: "/app/settings/maintenance", label: t("maintenance") },
      ]}
    />
  );
}
