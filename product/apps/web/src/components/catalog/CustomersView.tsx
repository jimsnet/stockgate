"use client";

import { useTranslations } from "next-intl";
import { useCallback, useMemo } from "react";
import { addressFields, addressValues, CURRENCY_PATTERN, nestAddress, TAX_ID_PATTERN, useAddressLabels, useTaxOptions } from "./commercial";
import type { FieldDef, FormValues, Mode } from "./FormDialog";
import { ResourceManager, StatusBadge, type Column } from "./ResourceManager";
import { CODE_PATTERN, type Customer } from "./types";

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
  credit_limit: "",
  ...addressValues("bill", null),
  ...addressValues("ship", null),
};

export function CustomersView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.customers");
  const terms = useTranslations("catalog.commercial");
  const addressLabels = useAddressLabels();
  const { regions } = useTaxOptions();

  const columns = useMemo<Column<Customer>[]>(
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
      { key: "tax_id", label: terms("taxId"), render: (r) => (r.tax_id ? <code className="code">{r.tax_id}</code> : "—") },
      {
        key: "region",
        label: terms("region"),
        render: (r) => (r.shipping_address ?? r.billing_address)?.region ?? "—",
        filter: regions.length ? { kind: "select", options: regions } : { kind: "text" },
      },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, terms, regions],
  );

  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 32, pattern: CODE_PATTERN, hint: t("codeHint") },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "contact_name", label: t("contactName"), kind: "text", nullable: true, maxLength: 100 },
      { name: "email", label: t("email"), kind: "text", nullable: true, maxLength: 200, pattern: "[^@\\s]+@[^@\\s]+\\.[^@\\s]+" },
      { name: "phone", label: t("phone"), kind: "text", nullable: true, maxLength: 40, pattern: "[0-9+()./ \\-]*" },
      { name: "notes", label: t("notes"), kind: "textarea", nullable: true, maxLength: 2000 },
      { name: "tax_id", label: terms("taxId"), kind: "text", nullable: true, upper: true, maxLength: 20, pattern: TAX_ID_PATTERN, hint: terms("taxIdHint"), section: terms("section") },
      { name: "currency", label: terms("currency"), kind: "text", nullable: true, upper: true, maxLength: 3, pattern: CURRENCY_PATTERN, hint: terms("currencyHint") },
      { name: "payment_terms_days", label: terms("paymentTerms"), kind: "number", nullable: true, min: 0, max: 365, hint: terms("paymentTermsHint") },
      { name: "credit_limit", label: t("creditLimit"), kind: "number", decimal: true, nullable: true, min: 0, hint: t("creditLimitHint") },
      ...addressFields("bill", addressLabels(t("billingAddress")), regions),
      ...addressFields("ship", { ...addressLabels(t("shippingAddress")), regionHint: t("shippingHint") }, regions),
    ],
    [t, terms, addressLabels, regions],
  );

  const transform = useCallback(
    (body: Record<string, unknown>, values: FormValues, mode: Mode) =>
      nestAddress(nestAddress(body, values, "bill", "billing_address", mode), values, "ship", "shipping_address", mode),
    [],
  );

  return (
    <ResourceManager<Customer>
      resource="catalog/v1/customers"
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
        credit_limit: r.credit_limit ?? "",
        ...addressValues("bill", r.billing_address),
        ...addressValues("ship", r.shipping_address),
      })}
      transform={transform}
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
