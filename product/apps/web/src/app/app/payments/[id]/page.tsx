import { getTranslations } from "next-intl/server";
import { PaymentView } from "@/components/commerce/Payments";
import type { PaymentDirection } from "@/components/commerce/types";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canPay } from "@/lib/nav";
import { documentId, isUuid, one } from "@/lib/params";

export const generateMetadata = () => moduleMetadata("payments");

type Search = Record<string, string | string[] | undefined>;

export default async function PaymentPage({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ user, allowed }, t, id, search] = await Promise.all([loadModule("payments"), getTranslations(), documentId(params), searchParams]);
  if (!allowed) return <NoAccess title={t("nav.payments")} roles={user.roles} />;
  // "Record payment" on a bill opens a new payment to its supplier, allocated to that bill
  const direction: PaymentDirection = one(search.direction) === "in" ? "in" : "out";
  const party = one(search.party);
  const document = one(search.document);
  return (
    <>
      <PageHeader title={t("nav.payments")} />
      <PaymentView
        key={id}
        id={id}
        direction={direction}
        partyId={party && isUuid(party) ? party : null}
        documentId={document && isUuid(document) ? document : null}
        canWrite={canPay(user.roles)}
      />
    </>
  );
}
