"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { FieldDef, FormValues, Mode } from "./FormDialog";
import type { Address } from "./types";

export const ADDRESS_PARTS = ["line1", "line2", "city", "region", "postal_code", "country"] as const;
type Part = (typeof ADDRESS_PARTS)[number];

export const TAX_ID_PATTERN = "[A-Za-z0-9][A-Za-z0-9/\\-]{1,19}";
export const CURRENCY_PATTERN = "[A-Za-z]{3}";
export const HSN_PATTERN = "[0-9]{4,8}";

interface Option {
  value: string;
  label: string;
}

export interface TaxOptions {
  categories: Option[];
  regions: Option[];
}

interface RegimeSummary {
  categories: { code: string; name: string; status: string; current_rate: string | null }[];
  regions: { code: string; name: string }[];
}

let cached: Promise<TaxOptions> | null = null;

/** Tax categories and regions of the tenant's regime; empty when the commerce service cannot be read. */
export function useTaxOptions(): TaxOptions {
  const [options, setOptions] = useState<TaxOptions>({ categories: [], regions: [] });
  useEffect(() => {
    cached ??= api<RegimeSummary>("commerce/v1/tax/regime")
      .then((r) => ({
        categories: r.categories
          .filter((c) => c.status === "active")
          .map((c) => ({ value: c.code, label: c.current_rate === null || c.name.includes("%") ? c.name : `${c.name} (${c.current_rate} %)` })),
        regions: r.regions.map((g) => ({ value: g.code, label: `${g.code} — ${g.name}` })),
      }))
      .catch(() => {
        cached = null;
        return { categories: [], regions: [] };
      });
    let live = true;
    void cached.then((o) => {
      if (live) setOptions(o);
    });
    return () => {
      live = false;
    };
  }, []);
  return options;
}

export interface AddressLabels {
  section: string;
  line1: string;
  line2: string;
  city: string;
  region: string;
  regionHint: string;
  postal_code: string;
  country: string;
}

export function useAddressLabels(): (section: string) => AddressLabels {
  const t = useTranslations("catalog.address");
  return useCallback(
    (section: string) => ({
      section,
      line1: t("line1"),
      line2: t("line2"),
      city: t("city"),
      region: t("region"),
      regionHint: t("regionHint"),
      postal_code: t("postalCode"),
      country: t("country"),
    }),
    [t],
  );
}

const key = (prefix: string, part: Part) => `${prefix}_${part}`;

/** Flat form fields for one address; `nestAddress` turns them back into an object. */
export function addressFields(prefix: string, labels: AddressLabels, regions: Option[]): FieldDef[] {
  return ADDRESS_PARTS.map((part, index): FieldDef => {
    const base = { name: key(prefix, part), label: labels[part], nullable: true, section: index === 0 ? labels.section : undefined };
    if (part === "region") {
      return regions.length
        ? { ...base, kind: "select", options: regions, hint: labels.regionHint }
        : { ...base, kind: "text", upper: true, maxLength: 10, pattern: "[A-Za-z0-9]{1,10}", hint: labels.regionHint };
    }
    if (part === "country") return { ...base, kind: "text", upper: true, maxLength: 2, pattern: "[A-Za-z]{2}" };
    return { ...base, kind: "text", maxLength: part === "postal_code" ? 20 : 200 };
  });
}

export function addressValues(prefix: string, address: Address | null | undefined): FormValues {
  const out: FormValues = {};
  for (const part of ADDRESS_PARTS) out[key(prefix, part)] = address?.[part] ?? "";
  return out;
}

/**
 * Replaces the flat address fields in a request body with one `field` object. The whole address is sent when any
 * part changed (the service replaces it), and null when every part was cleared.
 */
export function nestAddress(body: Record<string, unknown>, values: FormValues, prefix: string, field: string, mode: Mode) {
  const touched = ADDRESS_PARTS.some((part) => key(prefix, part) in body);
  for (const part of ADDRESS_PARTS) delete body[key(prefix, part)];
  if (!touched) return body;
  const address: Record<string, string | null> = {};
  for (const part of ADDRESS_PARTS) {
    const raw = String(values[key(prefix, part)] ?? "").trim();
    address[part] = raw === "" ? null : part === "region" || part === "country" ? raw.toUpperCase() : raw;
  }
  const empty = Object.values(address).every((v) => v === null);
  if (empty) {
    if (mode === "edit") body[field] = null;
  } else {
    body[field] = address;
  }
  return body;
}

export function formatAddress(address: Address | null | undefined): string {
  if (!address) return "";
  return [address.line1, address.line2, address.city, address.region, address.postal_code, address.country].filter(Boolean).join(", ");
}
