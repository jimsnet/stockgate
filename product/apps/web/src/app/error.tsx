"use client";

import { useTranslations } from "next-intl";

export default function ErrorPage({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  const t = useTranslations("errorPage");
  return (
    <main className="auth-page" id="main">
      <div className="auth-card" role="alert">
        <h1 className="auth-title">{t("title")}</h1>
        <p className="auth-subtitle">{t("body")}</p>
        <button type="button" className="button button-primary button-block" onClick={reset}>
          {t("retry")}
        </button>
      </div>
    </main>
  );
}
