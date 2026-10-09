import { getTranslations } from "next-intl/server";
import { PaymentsList } from "@/components/commerce/Payments";
import { NoAccess } from "@/components/NoAccess";
import { PageHeader } from "@/components/PageHeader";
import { loadModule, moduleMetadata } from "@/lib/module";
import { canPay } from "@/lib/nav";

export const generateMetadata = () => moduleMetadata("payments");

export default async function PaymentsPage() {
  const [{ user, allowed }, t] = await Promise.all([loadModule("payments"), getTranslations()]);
  if (!allowed) return <NoAccess title={t("nav.payments")} roles={user.roles} />;
  return (
    <>
      <PageHeader title={t("nav.payments")} description={t("modules.payments.description")} />
      <PaymentsList canWrite={canPay(user.roles)} />
    </>
  );
}
