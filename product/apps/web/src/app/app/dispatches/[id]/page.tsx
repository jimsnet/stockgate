import { getTranslations } from "next-intl/server";
import { DispatchView } from "@/components/commerce/Dispatches";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canOperate, canPay } from "@/lib/nav";
import { documentId, isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("dispatches");

type Search = Promise<Record<string, string | string[] | undefined>>;

export default async function DispatchPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Search }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([loadModule("dispatches"), getTranslations(), documentId(params), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.dispatches")} roles={user.roles} />;
  const order = one(search.order);
  return (
    <>
      <PageHeader title={t("nav.dispatches")} />
      <DispatchView key={id} id={id} orderId={order && isUuid(order) ? order : null} canOperate={canOperate(user.roles)} canInvoice={canPay(user.roles)} />
    </>
  );
}
