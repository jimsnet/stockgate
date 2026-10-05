import { getTranslations } from "next-intl/server";
import { getBootstrap } from "@/lib/server";

/** Logo and product name from the tenant's branding. Nothing here is hardcoded. */
export async function Brand({ size = "md" }: { size?: "md" | "lg" }) {
  const t = await getTranslations("brand");
  const { data } = await getBootstrap();
  const name = data.branding.productName || t("fallbackName");
  return (
    <span className={`brand brand-${size}`}>
      {data.branding.logoUrl ? (
        // The logo is served by the platform service as a same-site path; plain <img> keeps CSP simple.
        // eslint-disable-next-line @next/next/no-img-element
        <img className="brand-logo" src={data.branding.logoUrl} alt="" height={32} />
      ) : null}
      <span className="brand-name">{name}</span>
    </span>
  );
}
