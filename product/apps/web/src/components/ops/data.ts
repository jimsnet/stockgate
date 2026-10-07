"use client";

import { useFormatter, useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Paged } from "@/lib/api";
import type { Facility, Store } from "../catalog/types";
import { WAITING } from "./types";

type Query = Record<string, string | number | boolean | readonly string[] | null | undefined>;

const isAbort = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

/** GET a resource; reloads when the path or query changes. */
export function useLoad<T>(path: string | null, query?: Query) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [reloads, setReloads] = useState(0);
  const key = JSON.stringify(query ?? {});

  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    setError(null);
    api<T>(path, { query: JSON.parse(key) as Query, signal: controller.signal })
      .then(setData)
      .catch((failure: unknown) => {
        if (!isAbort(failure)) setError(failure);
      });
    return () => controller.abort();
  }, [path, key, reloads]);

  const reload = useCallback(() => setReloads((n) => n + 1), []);
  return { data, setData, error, reload };
}

const POLL_MS = 1500;
const POLL_LIMIT_MS = 60_000;

/**
 * A workflow document. While it waits for inventory (posting, reserving, shipping…) it is fetched again every
 * 1.5 s for up to a minute, so the screen shows the outcome without a manual reload.
 */
export function useDocument<T extends { status: string; recording_output?: boolean }>(path: string | null) {
  const load = useLoad<T>(path);
  const { data, reload } = load;
  const since = useRef<number | null>(null);
  const waiting = data !== null && (WAITING.has(data.status) || data.recording_output === true);

  useEffect(() => {
    if (!waiting) {
      since.current = null;
      return;
    }
    since.current ??= Date.now();
    if (Date.now() - since.current > POLL_LIMIT_MS) return;
    const timer = setTimeout(reload, POLL_MS);
    return () => clearTimeout(timer);
  }, [waiting, data, reload]);

  return { ...load, waiting };
}

/** Runs a status action (POST …/approve etc.) and hands back the updated document. */
export function useAction<T>(onDone: (doc: T) => void) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const run = useCallback(
    async (name: string, path: string, body?: unknown, version?: number, method: "POST" | "PUT" = "POST") => {
      setBusy(name);
      setError(null);
      try {
        onDone(await api<T>(path, { method, body, version }));
        return true;
      } catch (failure) {
        setError(failure);
        return false;
      } finally {
        setBusy(null);
      }
    },
    [onDone],
  );
  return { busy, error, setError, run };
}

/**
 * Message for a failure: the workflow/inventory/QR codes first, then the catalog ones, then a generic text.
 * A document's ``last_error`` (inventory's refusal) is translated the same way.
 */
export function useOpsError() {
  const ops = useTranslations("ops.errors");
  const catalog = useTranslations("catalog.errors");
  return useCallback(
    (error: unknown): string => {
      const code =
        error instanceof ApiError
          ? error.code
          : typeof error === "object" && error !== null && "code" in error
            ? String((error as { code: unknown }).code).toUpperCase()
            : "INTERNAL_ERROR";
      if (ops.has(code as never)) return ops(code as never);
      if (catalog.has(code as never)) return catalog(code as never);
      return ops("generic");
    },
    [ops, catalog],
  );
}

/** Active facilities and stores (small lists) for selects and for showing codes by id. */
export function usePlaces() {
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [stores, setStores] = useState<Store[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    const query = { status: "active", limit: 200 };
    api<Paged<Facility>>("catalog/v1/facilities", { query, signal: controller.signal })
      .then((p) => setFacilities([...p.items].sort((a, b) => a.path.localeCompare(b.path))))
      .catch(() => setFacilities([]));
    api<Paged<Store>>("catalog/v1/stores", { query, signal: controller.signal })
      .then((p) => setStores(p.items))
      .catch(() => setStores([]));
    return () => controller.abort();
  }, []);
  return useMemo(() => {
    const facility = new Map(facilities.map((f) => [f.id, f]));
    const store = new Map(stores.map((s) => [s.id, s]));
    return {
      facilities,
      stores,
      defaultStore: stores.find((s) => s.is_default) ?? null,
      facilityCode: (id: string | null | undefined) => (id ? (facility.get(id)?.code ?? "…") : "—"),
      facilityType: (id: string) => facility.get(id)?.type ?? null,
      storeCode: (id: string | null | undefined) => (id ? (store.get(id)?.code ?? "…") : "—"),
    };
  }, [facilities, stores]);
}

/** Quantities arrive as decimal strings; shown in the user's locale without trailing zeros. */
export function useQty() {
  const format = useFormatter();
  return useCallback(
    (value: string | number | null | undefined) =>
      value === null || value === undefined || value === "" ? "—" : format.number(Number(value), { maximumFractionDigits: 6 }),
    [format],
  );
}

export function useDates() {
  const format = useFormatter();
  return useMemo(
    () => ({
      date: (value: string | null | undefined) =>
        !value
          ? "—"
          : value.length === 10
            ? format.dateTime(new Date(`${value}T00:00:00Z`), { dateStyle: "medium", timeZone: "UTC" })
            : format.dateTime(new Date(value), { dateStyle: "medium" }),
      dateTime: (value: string | null | undefined) =>
        value ? format.dateTime(new Date(value), { dateStyle: "medium", timeStyle: "short" }) : "—",
    }),
    [format],
  );
}

/** One key per scan/attempt, so a resend (offline queue, flaky network) acts once on the server. */
export function newKey(prefix = "web"): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

/** Decimal input check before sending (the service validates again, with the SKU's precision). */
/** A stored decimal ("23.000000") as typed ("23"), for editing; exact, no float rounding. */
export function editableQty(value: string): string {
  return value.includes(".") ? value.replace(/\.?0+$/, "") : value;
}

export function isQuantity(value: string): boolean {
  return /^\d{1,12}(\.\d{1,6})?$/.test(value.trim()) && Number(value) > 0;
}
