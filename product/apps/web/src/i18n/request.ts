import { getRequestConfig } from "next-intl/server";
import { getLocale } from "@/lib/server";

export default getRequestConfig(async () => {
  const locale = await getLocale();
  return {
    locale,
    messages: (await import(`../../messages/${locale}.json`)).default,
    // Dates and times are shown in the tenant's zone once the platform service exposes it (bootstrap).
    timeZone: "UTC",
  };
});
