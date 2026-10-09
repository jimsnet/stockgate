import { getTranslations } from "next-intl/server";
import { SalesInvoiceView } from "@/components/commerce/SalesInvoices";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canPay } from "@/lib/nav";
import { documentId, isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("salesInvoices");

type Search = Record<string, string | string[] | undefined>;

export default async function SalesInvoicePage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([loadModule("salesInvoices"), getTranslations(), documentId(params), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.salesInvoices")} roles={user.roles} />;
  // "Invoice" on a dispatch or an order opens a new invoice for that customer (and dispatch)
  const customer = one(search.customer);
  const dispatch = one(search.dispatch);
  return (
    <>
      <PageHeader title={t("nav.salesInvoices")} />
      <SalesInvoiceView
        key={id}
        id={id}
        customerId={customer && isUuid(customer) ? customer : null}
        dispatchId={dispatch && isUuid(dispatch) ? dispatch : null}
        canWrite={canPay(user.roles)}
      />
    </>
  );
}
