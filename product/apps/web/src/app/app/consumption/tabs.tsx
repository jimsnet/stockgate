import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export async function ConsumptionTabs({ current }: { current: "issues" | "recipes" | "wastage" }) {
  const t = await getTranslations("ops.issues");
  return (
    <SubNav
      label={t("tabsLabel")}
      current={current}
      items={[
        { id: "issues", href: "/app/consumption", label: t("tabIssues") },
        { id: "recipes", href: "/app/consumption/recipes", label: t("tabRecipes") },
        { id: "wastage", href: "/app/consumption/wastage", label: t("tabWastage") },
      ]}
    />
  );
}
