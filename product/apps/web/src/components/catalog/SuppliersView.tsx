"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { Icon } from "../Icon";
import { addressFields, addressValues, CURRENCY_PATTERN, nestAddress, TAX_ID_PATTERN, useAddressLabels, useTaxOptions } from "./commercial";
import type { FieldDef, FormValues, Mode } from "./FormDialog";
import { nestProfile, profileToValues, valuesToProfile } from "./qrProfile";
import { ResourceManager, StatusBadge, type Column } from "./ResourceManager";
import { CODE_PATTERN, DATE_FORMATS, GS1_IDENTITIES, QR_PARSERS, type ParsedScan, type Supplier } from "./types";

const BLANK: FormValues = {
  code: "",
  name: "",
  contact_name: "",
  email: "",
  phone: "",
  notes: "",
  tax_id: "",
  currency: "",
  payment_terms_days: "",
  ...addressValues("addr", null),
  ...profileToValues({ parser: "opaque" }),
};

const usesDates = (v: FormValues) => v.qr_parser === "url_template" || v.qr_parser === "regex";

export function SuppliersView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.suppliers");
  const terms = useTranslations("catalog.commercial");
  const addressLabels = useAddressLabels();
  const { regions } = useTaxOptions();

  const columns = useMemo<Column<Supplier>[]>(
    () => [
      { key: "code", label: t("code"), render: (r) => <code className="code">{r.code}</code> },
      { key: "name", label: t("name"), render: (r) => r.name },
      {
        key: "contact",
        label: t("contact"),
        render: (r) => (
          <span>
            {r.contact_name ?? (r.email || r.phone ? null : "—")}
            {r.email ? <span className="cell-meta">{r.email}</span> : null}
            {r.phone ? <span className="cell-meta">{r.phone}</span> : null}
          </span>
        ),
      },
      {
        key: "qr",
        label: t("qrProfile"),
        render: (r) => t(`parsers.${r.qr_profile.parser}`),
        filter: { kind: "select", options: QR_PARSERS.map((p) => ({ value: p, label: t(`parsers.${p}`) })) },
      },
      {
        key: "tax_id",
        label: terms("taxId"),
        render: (r) => (
          <span>
            {r.tax_id ? <code className="code">{r.tax_id}</code> : "—"}
            {r.address?.region ? <span className="cell-meta">{terms("regionShort", { region: r.address.region })}</span> : null}
          </span>
        ),
      },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, terms],
  );

  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 32, pattern: CODE_PATTERN, hint: t("codeHint") },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "contact_name", label: t("contactName"), kind: "text", nullable: true, maxLength: 100 },
      { name: "email", label: t("email"), kind: "text", nullable: true, maxLength: 200, pattern: "[^@\\s]+@[^@\\s]+\\.[^@\\s]+" },
      { name: "phone", label: t("phone"), kind: "text", nullable: true, maxLength: 40, pattern: "[0-9+()./ \\-]*" },
      { name: "notes", label: t("notes"), kind: "textarea", nullable: true, maxLength: 2000 },
      {
        name: "qr_parser",
        label: t("qrProfile"),
        kind: "select",
        required: true,
        options: QR_PARSERS.map((p) => ({ value: p, label: t(`parsers.${p}`) })),
        hint: t("qrProfileHint"),
      },
      {
        name: "qr_identity",
        label: t("identity"),
        kind: "select",
        required: true,
        options: GS1_IDENTITIES.map((i) => ({ value: i, label: t(`identities.${i}`) })),
        hint: t("identityHint"),
        visible: (v) => v.qr_parser === "gs1",
      },
      {
        name: "qr_template",
        label: t("template"),
        kind: "text",
        required: true,
        maxLength: 300,
        hint: t("templateHint"),
        visible: (v) => v.qr_parser === "url_template",
      },
      {
        name: "qr_pattern",
        label: t("pattern"),
        kind: "text",
        required: true,
        maxLength: 300,
        hint: t("patternHint"),
        visible: (v) => v.qr_parser === "regex",
      },
      {
        name: "qr_date_format",
        label: t("dateFormat"),
        kind: "select",
        required: true,
        options: DATE_FORMATS.map((f) => ({ value: f, label: f })),
        visible: usesDates,
      },
      { name: "tax_id", label: terms("taxId"), kind: "text", nullable: true, upper: true, maxLength: 20, pattern: TAX_ID_PATTERN, hint: terms("taxIdHint"), section: terms("section") },
      { name: "currency", label: terms("currency"), kind: "text", nullable: true, upper: true, maxLength: 3, pattern: CURRENCY_PATTERN, hint: terms("currencyHint") },
      { name: "payment_terms_days", label: terms("paymentTerms"), kind: "number", nullable: true, min: 0, max: 365, hint: terms("paymentTermsHint") },
      ...addressFields("addr", addressLabels(terms("address")), regions),
    ],
    [t, terms, addressLabels, regions],
  );

  const transform = useCallback(
    (body: Record<string, unknown>, values: FormValues, mode: Mode) =>
      nestProfile(nestAddress(body, values, "addr", "address", mode), values, mode === "create"),
    [],
  );

  return (
    <ResourceManager<Supplier>
      resource="catalog/v1/suppliers"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={BLANK}
      toForm={(r) => ({
        code: r.code,
        name: r.name,
        contact_name: r.contact_name ?? "",
        email: r.email ?? "",
        phone: r.phone ?? "",
        notes: r.notes ?? "",
        tax_id: r.tax_id ?? "",
        currency: r.currency ?? "",
        payment_terms_days: r.payment_terms_days === null ? "" : String(r.payment_terms_days),
        ...addressValues("addr", r.address),
        ...profileToValues(r.qr_profile),
      })}
      transform={transform}
      dialogExtra={(values) => <ProfileTest values={values} />}
      text={{
        add: t("add"),
        createTitle: t("createTitle"),
        editTitle: t("editTitle"),
        emptyTitle: t("emptyTitle"),
        emptyBody: t("emptyBody"),
        listLabel: t("listLabel"),
      }}
    />
  );
}

/** Try the profile being edited on a sample scan before saving it. */
function ProfileTest({ values }: { values: FormValues }) {
  const t = useTranslations("catalog.suppliers");
  const id = useId();
  const [sample, setSample] = useState("");
  const [result, setResult] = useState<ParsedScan | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const outcome = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (result || problem) outcome.current?.scrollIntoView?.({ block: "nearest" });
  }, [result, problem]);

  async function test() {
    if (!sample) return;
    setBusy(true);
    setResult(null);
    setProblem(null);
    try {
      setResult(await api<ParsedScan>("catalog/v1/suppliers/qr-profile/test", { method: "POST", body: { qr_profile: valuesToProfile(values), value: sample } }));
    } catch (error) {
      const reason = error instanceof ApiError && error.code === "QR_NOT_MATCHED" ? String(error.extras.reason ?? "") : "";
      const known = ["length", "pattern", "code", "date", "quantity", "gs1_format", "check_digit"].includes(reason);
      setProblem(known ? t(`reasons.${reason}`) : error instanceof ApiError && error.code === "VALIDATION_ERROR" ? t("profileInvalid") : t("testFailed"));
    } finally {
      setBusy(false);
    }
  }

  const facts: [string, string | null][] = result
    ? [
        [t("parsed.code"), result.code],
        [t("parsed.lot"), result.lot],
        [t("parsed.expiry"), result.expiry_date],
        [t("parsed.production"), result.production_date],
        [t("parsed.quantity"), result.quantity],
        [t("parsed.gtin"), result.gtin],
        [t("parsed.serial"), result.serial],
        [t("parsed.sscc"), result.sscc],
      ]
    : [];

  return (
    <section className="profile-test" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="section-title">
        {t("testTitle")}
      </h3>
      <div className="field">
        <label htmlFor={id} className="field-label">
          {t("sample")}
        </label>
        <div className="input-row">
          <input
            id={id}
            className="input input-code"
            value={sample}
            maxLength={512}
            autoComplete="off"
            spellCheck={false}
            aria-describedby={`${id}-hint`}
            onChange={(e) => setSample(e.target.value)}
            onKeyDown={(e) => {
              // a scanner ends with Enter: test instead of submitting the form
              if (e.key === "Enter") {
                e.preventDefault();
                void test();
              }
            }}
          />
          <button type="button" className="button button-secondary" disabled={busy || !sample} aria-busy={busy || undefined} onClick={() => void test()}>
            {t("test")}
          </button>
        </div>
        <p id={`${id}-hint`} className="field-hint">
          {t("sampleHint")}
        </p>
      </div>
      <div ref={outcome} aria-live="polite">
        {problem ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{problem}</span>
          </p>
        ) : null}
        {result ? (
          <dl className="facts">
            {facts
              .filter(([, v]) => v !== null)
              .map(([label, value]) => (
                <div key={label} className="fact">
                  <dt>{label}</dt>
                  <dd className="code">{value}</dd>
                </div>
              ))}
          </dl>
        ) : null}
      </div>
    </section>
  );
}
