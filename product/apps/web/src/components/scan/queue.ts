"use client";

import { api, ApiError } from "@/lib/api";
import type { ScanAction, ScanResult } from "../ops/types";

/**
 * Scans taken while offline, kept in IndexedDB until they can be sent. Each carries its own idempotency key,
 * so sending one twice (a retry after a lost answer) acts once. Entries belong to the user and tenant that
 * scanned them: on a shared device another user never sends (or sees) them.
 */

export interface Queued {
  key: string;
  action: ScanAction;
  body: Record<string, unknown>;
  owner: string;
  queued_at: string;
  /** set when the server refused it: it stays listed until the user dismisses it */
  error: string | null;
}

const DB = "wms-scan";
const STORE = "queue";
export const MAX_QUEUED = 500;

export const ENDPOINT: Record<ScanAction, string> = {
  qc: "workflow/v1/scan/qc",
  pick: "workflow/v1/scan/pick",
  dispatch_pick: "workflow/v1/scan/dispatch-pick",
  transfer_add: "workflow/v1/scan/transfer-add",
  transfer_confirm: "workflow/v1/scan/transfer-confirm",
};

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => {
      const store = request.result.createObjectStore(STORE, { keyPath: "key" });
      store.createIndex("owner", "owner");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("indexedDB"));
  });
}

async function tx<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const request = work(db.transaction(STORE, mode).objectStore(STORE));
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error ?? new Error("indexedDB"));
    });
  } finally {
    db.close();
  }
}

export async function list(owner: string): Promise<Queued[]> {
  const rows = await tx<Queued[]>("readonly", (s) => s.index("owner").getAll(owner) as IDBRequest<Queued[]>);
  return rows.sort((a, b) => a.queued_at.localeCompare(b.queued_at));
}

export async function add(entry: Queued): Promise<void> {
  if ((await list(entry.owner)).length >= MAX_QUEUED) throw new Error("QUEUE_FULL");
  await tx("readwrite", (s) => s.put(entry));
}

export async function remove(key: string): Promise<void> {
  await tx("readwrite", (s) => s.delete(key));
}

async function update(entry: Queued): Promise<void> {
  await tx("readwrite", (s) => s.put(entry));
}

export function send(action: ScanAction, body: Record<string, unknown>, key: string): Promise<ScanResult> {
  return api<ScanResult>(ENDPOINT[action], { method: "POST", body, headers: { "idempotency-key": key } });
}

/** A failure worth retrying later (no connection, server busy) rather than a refusal of the scan itself. */
export function isTransient(error: unknown): boolean {
  if (!(error instanceof ApiError)) return true;
  return error.status === 0 || error.status === 408 || error.status === 429 || error.status >= 500;
}

/**
 * Sends the owner's queued scans in the order they were taken. Stops at the first transient failure (still
 * offline); a refusal is kept with its code so the user sees what did not go through.
 */
export async function replay(owner: string): Promise<{ sent: number; refused: number; left: number }> {
  let sent = 0;
  let refused = 0;
  const entries = (await list(owner)).filter((e) => e.error === null);
  for (const entry of entries) {
    try {
      await send(entry.action, entry.body, entry.key);
      await remove(entry.key);
      sent++;
    } catch (error) {
      if (isTransient(error)) break;
      await update({ ...entry, error: error instanceof ApiError ? error.code : "INTERNAL_ERROR" });
      refused++;
    }
  }
  return { sent, refused, left: (await list(owner)).length };
}
