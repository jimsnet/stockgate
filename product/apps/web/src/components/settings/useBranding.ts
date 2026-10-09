"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Theme } from "@/lib/theme";

/** `GET /api/platform/v1/branding` */
export interface BrandingRecord {
  tenant_code: string;
  product_name: string;
  company_name: string;
  logo_url: string | null;
  favicon_url: string | null;
  support_url: string | null;
  qr_uri_scheme: string;
  theme: Theme;
  default_locale: string;
  default_timezone: string;
  /** ISO 3166 code; picks the tax regime (IN = India GST) */
  country: string;
  /** ISO 4217 code of the books; documents in other currencies carry an exchange rate */
  base_currency: string;
  updated_at: string;
  version: number;
}

export type AssetKind = "logo" | "favicon";

/**
 * Form values edited on top of a server record. When a newer record arrives (another section saved), an
 * untouched form follows it and a form with unsaved edits keeps them. `reset` starts over from given values.
 */
export function useDraft<T>(source: T, version: number) {
  const [state, setState] = useState({ version, base: source, draft: source });
  let current = state;
  if (state.version !== version) {
    const untouched = JSON.stringify(state.draft) === JSON.stringify(state.base);
    current = { version, base: source, draft: untouched ? source : state.draft };
    setState(current);
  }
  const setDraft = useCallback((update: (draft: T) => T) => setState((s) => ({ ...s, draft: update(s.draft) })), []);
  const reset = useCallback((value: T) => setState((s) => ({ ...s, base: value, draft: value })), []);
  return { draft: current.draft, setDraft, reset };
}

const PATH = "platform/v1/branding";

/**
 * The tenant's branding record plus the three ways to change it. Every change returns the new record (and
 * version), so the next change is checked against what the admin is looking at. After a change the server
 * components are refreshed, so the shell shows the new names, colours and logo right away.
 */
export function useBranding() {
  const router = useRouter();
  const [record, setRecord] = useState<BrandingRecord | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<BrandingRecord>(PATH, { signal: controller.signal })
      .then(setRecord)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setLoadError(error);
      });
    return () => controller.abort();
  }, [reloads]);

  const reload = useCallback(() => setReloads((n) => n + 1), []);

  const apply = useCallback(
    (next: BrandingRecord) => {
      setRecord(next);
      router.refresh();
      return next;
    },
    [router],
  );

  const patch = useCallback(
    async (body: Record<string, unknown>) => {
      if (!record) throw new Error("branding not loaded");
      return apply(await api<BrandingRecord>(PATH, { method: "PATCH", body, version: record.version }));
    },
    [record, apply],
  );

  const upload = useCallback(
    async (kind: AssetKind, file: File) => {
      if (!record) throw new Error("branding not loaded");
      return apply(await api<BrandingRecord>(`${PATH}/assets/${kind}`, { method: "PUT", file, version: record.version }));
    },
    [record, apply],
  );

  const remove = useCallback(
    async (kind: AssetKind) => {
      if (!record) throw new Error("branding not loaded");
      return apply(await api<BrandingRecord>(`${PATH}/assets/${kind}`, { method: "DELETE", version: record.version }));
    },
    [record, apply],
  );

  return { record, loadError, reload, patch, upload, remove };
}
