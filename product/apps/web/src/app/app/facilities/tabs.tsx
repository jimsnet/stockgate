import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export async function FacilitiesTabs({ current }: { current: "locations" | "stores" }) {
  const t = await getTranslations("catalog.tabs");
  return (
    <SubNav
      label={t("facilitiesLabel")}
      current={current}
      items={[
        { id: "locations", href: "/app/facilities", label: t("locations") },
        { id: "stores", href: "/app/facilities/stores", label: t("stores") },
      ]}
    />
  );
}
