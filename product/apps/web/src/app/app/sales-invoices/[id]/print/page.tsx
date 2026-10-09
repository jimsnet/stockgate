import { notFound } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { SalesInvoicePrint } from "@/components/commerce/SalesInvoices";
import { NoAccess } from "@/components/NoAccess";
import { loadModule, moduleMetadata } from "@/lib/module";
import { documentId } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("salesInvoices");

export default async function SalesInvoicePrintPage({ params }: { params: Promise<{ id: string }> }) {
  const [{ user, allowed }, t, id] = await Promise.all([loadModule("salesInvoices"), getTranslations(), documentId(params)]);
  if (!allowed) return <NoAccess title={t("nav.salesInvoices")} roles={user.roles} />;
  if (id === "new") notFound();
  return <SalesInvoicePrint id={id} />;
}
