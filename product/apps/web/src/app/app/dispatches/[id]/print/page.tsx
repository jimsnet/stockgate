import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { DeliveryNotePrint } from "@/components/commerce/Dispatches";
import { NoAccess } from "@/components/NoAccess";
import { loadModule, moduleMetadata } from "@/lib/module";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("dispatches");

export default async function DeliveryNotePage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("dispatches"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.dispatches")} roles={user.roles} />;
  if (id === "new") notFound();
  return <DeliveryNotePrint id={id} />;
}
