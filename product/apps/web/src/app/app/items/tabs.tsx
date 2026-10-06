import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export async function ItemsTabs({ current }: { current: "items" | "suppliers" }) {
  const t = await getTranslations("catalog.tabs");
  return (
    <SubNav
      label={t("itemsLabel")}
      current={current}
      items={[
        { id: "items", href: "/app/items", label: t("items") },
        { id: "suppliers", href: "/app/items/suppliers", label: t("suppliers") },
      ]}
    />
  );
}
