"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { api } from "@/lib/api";
import { ConfirmButton, ErrorBanner } from "../ops/ui";

interface Resent {
  counts: Record<string, number>;
  total: number;
}

const KINDS = ["uom", "store_kind", "department", "facility", "store", "sku", "supplier", "customer"] as const;

/** Repairs for administrators: announcing the catalog again so other services' copies catch up. */
export function MaintenanceView() {
  const t = useTranslations("settings.maintenance");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<Resent | null>(null);

  async function resend() {
    setBusy(true);
    setError(null);
    try {
      setResult(await api<Resent>("catalog/v1/admin/resend", { method: "POST" }));
    } catch (failure) {
      setError(failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-section settings-narrow" aria-labelledby="resend-title">
      <h2 id="resend-title" className="section-title">
        {t("resendTitle")}
      </h2>
      <p className="field-hint">{t("resendHint")}</p>
      <ErrorBanner error={error} />
      <div className="row-actions">
        <ConfirmButton label={t("resend")} title={t("resendConfirmTitle")} body={t("resendConfirmBody")} busy={busy} onConfirm={resend} />
      </div>
      {result ? (
        <div role="status">
          <p>{t("resent", { total: result.total })}</p>
          <ul>
            {KINDS.filter((k) => result.counts[k] !== undefined).map((k) => (
              <li key={k}>{t(`kinds.${k}`, { count: result.counts[k] ?? 0 })}</li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}
