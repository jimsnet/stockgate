import type { Metadata, Viewport } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";
import { directionOf } from "@/lib/locales";
import { getBootstrap, getLocale } from "@/lib/server";
import { themeToCss } from "@/lib/theme";
import "./globals.css";

// Branding, language and the public host are per request, so nothing here can be prerendered at build time.
export const dynamic = "force-dynamic";

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export async function generateMetadata(): Promise<Metadata> {
  const [{ data }, t] = await Promise.all([getBootstrap(), getTranslations("brand")]);
  const name = data.branding.productName || t("fallbackName");
  return {
    title: { default: name, template: `%s · ${name}` },
    applicationName: name,
    icons: data.branding.faviconUrl ? { icon: data.branding.faviconUrl } : undefined,
    robots: { index: false, follow: false },
  };
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const [locale, { data }, messages] = await Promise.all([getLocale(), getBootstrap(), getMessages()]);
  // Only client components need messages in the browser; everything else is rendered on the server.
  const all = messages as Record<string, unknown>;
  const clientMessages = { errorPage: all.errorPage, catalog: all.catalog, settings: all.settings };
  return (
    <html lang={locale} dir={directionOf(locale)}>
      <head>
        {/* Theme tokens were validated in parseBootstrap; nothing else is ever written into this element. */}
        <style id="theme" dangerouslySetInnerHTML={{ __html: themeToCss(data.branding.theme) }} />
      </head>
      <body>
        <NextIntlClientProvider messages={clientMessages as never}>{children}</NextIntlClientProvider>
      </body>
    </html>
  );
}
