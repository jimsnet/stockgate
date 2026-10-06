import { getTranslations } from "next-intl/server";
import { SubNav } from "@/components/SubNav";

export async function TransfersTabs({ current }: { current: "transfers" | "routes" }) {
  const t = await getTranslations("ops.transfers");
  return (
    <SubNav
      label={t("tabsLabel")}
      current={current}
      items={[
        { id: "transfers", href: "/app/transfers", label: t("tabTransfers") },
        { id: "routes", href: "/app/transfers/routes", label: t("tabRoutes") },
      ]}
    />
  );
}
