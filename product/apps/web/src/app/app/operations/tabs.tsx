import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export type OperationsSection = "workflow" | "numbering" | "departments" | "storeKinds";

export async function OperationsTabs({ current }: { current: OperationsSection }) {
  const t = await getTranslations("catalog.tabs");
  return (
    <SubNav
      label={t("operationsLabel")}
      current={current}
      items={[
        { id: "workflow", href: "/app/operations", label: t("workflow") },
        { id: "numbering", href: "/app/operations/numbering", label: t("numbering") },
        { id: "departments", href: "/app/operations/departments", label: t("departments") },
        { id: "storeKinds", href: "/app/operations/store-kinds", label: t("storeKinds") },
      ]}
    />
  );
}
