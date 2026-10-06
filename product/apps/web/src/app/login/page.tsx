import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { getTranslations } from "next-intl/server";
import { Brand } from "@/components/Brand";
import { Icon } from "@/components/Icon";
import { LocaleSwitcher } from "@/components/LocaleSwitcher";
import { LOGIN_ERROR_CODES } from "@/lib/handlers";
import { LOCALE_INFO } from "@/lib/locales";
import { safeReturnTo } from "@/lib/oidc";
import { getBootstrap, getLocale, getSessionUser } from "@/lib/server";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("login");
  return { title: t("title") };
}

type Search = Promise<Record<string, string | string[] | undefined>>;

const first = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

export default async function LoginPage({ searchParams }: { searchParams: Search }) {
  const params = await searchParams;
  const returnTo = safeReturnTo(first(params.return_to));

  if (await getSessionUser()) redirect(returnTo);

  const [t, locale, { data }] = await Promise.all([getTranslations(), getLocale(), getBootstrap()]);
  const rawError = first(params.error);
  const error = rawError
    ? (LOGIN_ERROR_CODES as readonly string[]).includes(rawError)
      ? rawError
      : "login_failed"
    : null;
  const signedOut = first(params.signed_out) === "1";

  // Nothing to tell the user (no error, not just signed out): go straight to the branded sign-in page
  // instead of showing a screen whose only content is a button.
  if (!error && !signedOut) redirect(`/bff/login?return_to=${encodeURIComponent(returnTo)}`);

  const product = data.branding.productName;

  return (
    <main className="auth-page" id="main">
      <div className="auth-card">
        <div className="auth-brand">
          <Brand size="lg" />
        </div>
        <h1 className="auth-title">{t("login.title")}</h1>
        <p className="auth-subtitle">{product ? t("login.subtitle", { product }) : t("login.subtitleGeneric")}</p>

        {error ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{t(`login.errors.${error}`)}</span>
          </p>
        ) : signedOut ? (
          <p className="banner banner-info" role="status">
            {t("login.signedOut")}
          </p>
        ) : null}

        <a className="button button-primary button-block" href={`/bff/login?return_to=${encodeURIComponent(returnTo)}`}>
          {t("login.action")}
        </a>

        <div className="auth-footer">
          <LocaleSwitcher
            current={locale}
            label={t("common.language")}
            failedLabel={t("common.languageFailed")}
            options={data.enabledLocales.map((code) => ({
              code,
              name: LOCALE_INFO[code].nativeName,
              dir: LOCALE_INFO[code].dir,
            }))}
          />
          {data.branding.supportUrl ? (
            <a className="link" href={data.branding.supportUrl} rel="noopener noreferrer" target="_blank">
              {t("login.help")}
            </a>
          ) : null}
        </div>
      </div>
    </main>
  );
}
