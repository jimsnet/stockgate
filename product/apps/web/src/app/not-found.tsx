import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { Brand } from "@/components/Brand";
import { DEFAULT_LANDING } from "@/lib/oidc";

export default async function NotFound() {
  const t = await getTranslations("notFound");
  return (
    <main className="auth-page" id="main">
      <div className="auth-card">
        <div className="auth-brand">
          <Brand size="lg" />
        </div>
        <h1 className="auth-title">{t("title")}</h1>
        <p className="auth-subtitle">{t("body")}</p>
        <Link className="button button-primary button-block" href={DEFAULT_LANDING}>
          {t("action")}
        </Link>
      </div>
    </main>
  );
}
