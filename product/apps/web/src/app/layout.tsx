import type { Metadata, Viewport } from "next";
import { NextIntlClientProvider } from "next-intl";
import { getMessages, getTranslations } from "next-intl/server";
import { clientMessages } from "@/i18n/client";
import { directionOf } from "@/lib/locales";
import { getBootstrap, getLocale, getThemeChoice } from "@/lib/server";
// Order matters: later files may refine earlier ones.
import "@/styles/base.css";
import "@/styles/controls.css";
import "@/styles/shell.css";
import "@/styles/components.css";
import "@/styles/responsive.css";
import "@/styles/settings.css";
import "@/styles/operations.css";
import "@/styles/commerce.css";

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
  const [locale, { data }, messages, theme] = await Promise.all([getLocale(), getBootstrap(), getMessages(), getThemeChoice()]);
  return (
    <html lang={locale} dir={directionOf(locale)}>
      <head>
        {/* The query only changes the URL when the theme choice or the organisation default changes. */}
        <link id="theme" rel="stylesheet" href={`/bff/theme.css?v=${encodeURIComponent(`${theme}.${data.version ?? "0"}`)}`} />
      </head>
      <body>
        <NextIntlClientProvider messages={clientMessages(messages as Record<string, unknown>) as never}>{children}</NextIntlClientProvider>
      </body>
    </html>
  );
}
