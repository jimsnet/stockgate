"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { api, ApiError, type Paged } from "@/lib/api";
import type { ParsedScan, Sku } from "../catalog/types";
import { Icon } from "../Icon";
import { parseValue } from "../scan/parse";
import { ScanInput } from "../scan/ScanInput";
import { useOpsError } from "./data";
import type { Resolved } from "./types";
import { skuOption, type Option } from "./ui";

const REASONS = ["length", "pattern", "code", "date", "quantity", "gs1_format", "check_digit"];

export interface SupplierMatch {
  id: string;
  code: string;
  name: string;
  parsed: ParsedScan;
}

/** What one scan puts on a new receipt line. */
export interface ScannedLine {
  sku: Option | null;
  info: Sku | null;
  quantity: string;
  lot_code: string;
  manufacture_date: string;
  expiry_date: string;
  supplier_code: string;
  supplier_raw: string;
}

interface LineLike {
  sku: Option | null;
  info: Sku | null;
  supplier_code: string;
}

interface Props {
  supplierId: string | null;
  lines: LineLike[];
  onSupplier: (supplier: Option) => void;
  /** adds the line and returns its 1-based number */
  onAdd: (line: ScannedLine) => number;
}

type Note = { tone: "info" | "warning" | "danger"; text: string };

async function skuByGtin(gtin: string): Promise<Sku | null> {
  const page = await api<Paged<Sku>>("catalog/v1/skus", { query: { gtin, status: "active", limit: 1 } });
  return page.items[0] ?? null;
}

/** A product QR code (``<scheme>sku/<code>`` or a bare SKU code) gives the product of a new line. */
async function productFromQr(raw: string): Promise<Sku | null> {
  const scanned = parseValue(raw);
  if (!scanned || (scanned.target !== null && scanned.target !== "sku")) return null;
  try {
    const found = await api<Resolved>("qr/v1/resolve", { query: { value: raw } });
    return found.target === "sku" ? await api<Sku>(`catalog/v1/skus/${found.id}`) : null;
  } catch {
    return null;
  }
}

/**
 * Builds a receipt from scans: each supplier label (read with the supplier's label format, or identifying the
 * supplier when none is chosen yet) adds a line with the product found by its barcode number (GTIN) and the
 * code, batch, expiry and quantity on the label. A product QR code adds a line for that product.
 */
export function ReceiptScan({ supplierId, lines, onSupplier, onAdd }: Props) {
  const t = useTranslations("ops.inbound");
  const tr = useTranslations("catalog.suppliers.reasons");
  const message = useOpsError();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note | null>(null);
  const [pending, setPending] = useState<{ raw: string; matches: SupplierMatch[] } | null>(null);

  async function addParsed(parsed: ParsedScan, raw: string) {
    const same = lines.findIndex((l) => l.supplier_code.trim() === parsed.code);
    if (same >= 0) {
      setNote({ tone: "warning", text: t("scanDuplicate", { line: same + 1 }) });
      return;
    }
    let sku: Sku | null = null;
    let copied: Option | null = null;
    if (parsed.gtin) sku = await skuByGtin(parsed.gtin);
    else copied = [...lines].reverse().find((l) => l.sku && l.supplier_code.trim())?.sku ?? null;
    const previous = copied ? lines.find((l) => l.sku?.id === copied.id)?.info ?? null : null;
    const info = sku ?? previous;
    const n = onAdd({
      sku: sku ? skuOption(sku as never) : copied,
      info,
      quantity: parsed.quantity ?? (info && info.tracking_mode !== "lot_quantity" && info.default_block_size ? String(info.default_block_size) : ""),
      lot_code: parsed.lot ?? "",
      manufacture_date: parsed.production_date ?? "",
      expiry_date: parsed.expiry_date ?? "",
      supplier_code: parsed.code,
      supplier_raw: raw,
    });
    if (sku) setNote({ tone: "info", text: t("scanAdded", { line: n, sku: sku.sku_code, code: parsed.code }) });
    else if (parsed.gtin) setNote({ tone: "warning", text: t("scanNoProduct", { line: n, gtin: parsed.gtin }) });
    else if (copied) setNote({ tone: "warning", text: t("scanSameProduct", { line: n, sku: copied.label }) });
    else setNote({ tone: "warning", text: t("scanNoGtin", { line: n }) });
  }

  async function addProduct(raw: string): Promise<boolean> {
    const sku = await productFromQr(raw);
    if (!sku) return false;
    const n = onAdd({ sku: skuOption(sku as never), info: sku, quantity: "", lot_code: "", manufacture_date: "", expiry_date: "", supplier_code: "", supplier_raw: "" });
    setNote({ tone: "info", text: t("scanAddedProduct", { line: n, sku: sku.sku_code }) });
    return true;
  }

  async function choose(match: SupplierMatch, raw: string) {
    setPending(null);
    onSupplier({ id: match.id, label: match.code, meta: match.name });
    setBusy(true);
    try {
      await addParsed(match.parsed, raw);
    } catch (error) {
      setNote({ tone: "danger", text: message(error) });
    } finally {
      setBusy(false);
    }
  }

  async function scan(raw: string) {
    setBusy(true);
    setNote(null);
    setPending(null);
    try {
      if (parseValue(raw)?.target === "sku" && (await addProduct(raw))) return;
      if (supplierId) {
        try {
          const parsed = await api<ParsedScan>(`catalog/v1/suppliers/${supplierId}/parse`, { method: "POST", body: { value: raw } });
          await addParsed(parsed, raw);
        } catch (error) {
          if (!(error instanceof ApiError && error.code === "QR_NOT_MATCHED")) throw error;
          if (await addProduct(raw)) return;
          const reason = String(error.extras.reason ?? "");
          setNote({ tone: "danger", text: REASONS.includes(reason) ? tr(reason) : message(error) });
        }
        return;
      }
      const { items } = await api<{ items: SupplierMatch[] }>("catalog/v1/suppliers/identify", { method: "POST", body: { value: raw } });
      const [only, ...more] = items;
      if (only && more.length === 0) {
        onSupplier({ id: only.id, label: only.code, meta: only.name });
        await addParsed(only.parsed, raw);
      } else if (only) {
        setPending({ raw, matches: items });
      } else if (!(await addProduct(raw))) {
        setNote({ tone: "danger", text: t("noSupplierMatch") });
      }
    } catch (error) {
      setNote({ tone: "danger", text: message(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-section receipt-scan" aria-label={t("scanAdd")}>
      <ScanInput label={t("scanAdd")} hint={t("scanAddHint")} busy={busy} onScan={scan} />
      <div aria-live="polite" className="live">
        {note ? (
          <p className={`banner banner-${note.tone}`} role={note.tone === "danger" ? "alert" : "status"}>
            {note.tone === "info" ? null : <Icon name="warning" size={20} />}
            <span>{note.text}</span>
          </p>
        ) : null}
        {pending ? (
          <div className="banner banner-info supplier-choices">
            <span>{t("pickSupplier")}</span>
            <div>
              {pending.matches.map((m) => (
                <button key={m.id} type="button" className="button button-secondary" onClick={() => void choose(m, pending.raw)}>
                  <span className="code">{m.code}</span> {m.name}
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}
