import { getRequestConfig } from "next-intl/server";
import { getBootstrap, getLocale } from "@/lib/server";

export default getRequestConfig(async () => {
  const [locale, { data }] = await Promise.all([getLocale(), getBootstrap()]);
  return {
    locale,
    messages: (await import(`../../messages/${locale}.json`)).default,
    // the organisation's zone (Settings → Language and time zone)
    timeZone: data.timeZone,
  };
});
