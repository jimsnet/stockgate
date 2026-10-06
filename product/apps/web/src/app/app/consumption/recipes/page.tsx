import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { RecipesList } from "@/components/ops/Recipes";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove } from "@/lib/nav";
import { ConsumptionTabs } from "../tabs";

export const generateMetadata = () => moduleMetadata("consumption", "ops.issues.tabRecipes");

export default async function RecipesPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("consumption"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.consumption")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.consumption")} description={t("modules.consumption.description")} />
      <ConsumptionTabs current="recipes" />
      <RecipesList canEdit={canApprove(user.roles)} />
    </>
  );
}
