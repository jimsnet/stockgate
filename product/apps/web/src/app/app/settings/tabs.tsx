import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export type SettingsSection = "units" | "departments" | "storeKinds" | "workflow" | "branding" | "themes" | "regional";

export async function SettingsTabs({ current }: { current: SettingsSection }) {
  const t = await getTranslations("catalog.tabs");
  return (
    <SubNav
      label={t("settingsLabel")}
      current={current}
      items={[
        { id: "units", href: "/app/settings", label: t("units") },
        { id: "departments", href: "/app/settings/departments", label: t("departments") },
        { id: "storeKinds", href: "/app/settings/store-kinds", label: t("storeKinds") },
        { id: "workflow", href: "/app/settings/workflow", label: t("workflow") },
        { id: "branding", href: "/app/settings/branding", label: t("branding") },
        { id: "themes", href: "/app/settings/themes", label: t("themes") },
        { id: "regional", href: "/app/settings/regional", label: t("regional") },
      ]}
    />
  );
}
