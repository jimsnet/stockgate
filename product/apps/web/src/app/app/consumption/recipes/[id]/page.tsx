import { getTranslations } from "next-intl/server";
import { NoAccess } from "@/components/NoAccess";
import { RecipeView } from "@/components/ops/Recipes";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove } from "@/lib/nav";
import { documentId } from "@/lib/params";
import { ConsumptionTabs } from "../../tabs";

export const generateMetadata = () => moduleMetadata("consumption", "ops.issues.tabRecipes");

export default async function RecipePage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("consumption"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.consumption")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.consumption")} />
      <ConsumptionTabs current="recipes" />
      <RecipeView key={id} id={id} canEdit={canApprove(user.roles)} />
    </>
  );
}
