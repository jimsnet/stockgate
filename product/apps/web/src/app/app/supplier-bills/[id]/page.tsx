import { getTranslations } from "next-intl/server";
import { SupplierBillView } from "@/components/commerce/SupplierBills";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canApprove, canBill, canPay } from "@/lib/nav";
import { documentId, isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("supplierBills");

type Search = Record<string, string | string[] | undefined>;

export default async function SupplierBillPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([loadModule("supplierBills"), getTranslations(), documentId(params), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.supplierBills")} roles={user.roles} />;
  // "Enter bill" on a purchase order opens a new bill for that order
  const order = one(search.po);
  return (
    <>
      <PageHeader title={t("nav.supplierBills")} />
      <SupplierBillView
        key={id}
        id={id}
        userId={user.sub}
        orderId={order && isUuid(order) ? order : null}
        canWrite={canBill(user.roles)}
        canPay={canPay(user.roles)}
        canApprove={canApprove(user.roles)}
      />
    </>
  );
}
