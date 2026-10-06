import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export type SettingsSection = "units" | "departments" | "storeKinds";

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
      ]}
    />
  );
}
