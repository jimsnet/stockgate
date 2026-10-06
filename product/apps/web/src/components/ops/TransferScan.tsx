"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { api } from "@/lib/api";
import { Icon } from "../Icon";
import { ScanInput } from "../scan/ScanInput";
import { editableQty, useOpsError } from "./data";
import type { Resolved } from "./types";
import type { Option } from "./ui";

type QcStatus = "pending" | "passed" | "failed";

/** What one scan puts on a new transfer line. */
export interface ScannedTransferLine {
  sku: Option;
  quantity: string;
  qc_status: QcStatus;
  stock_item_id: string | null;
  code: string | null;
}

interface Props {
  fromFacilityId: string | null;
  fromStoreId: string;
  lines: { stock_item_id: string | null; qc_status: QcStatus }[];
  /** the from location and store, set by the first scanned stock when none is chosen yet */
  onFrom: (facility: Option, storeId: string) => void;
  /** adds the line and returns its 1-based number */
  onAdd: (line: ScannedTransferLine) => number;
}

type Note = { tone: "info" | "warning" | "danger"; text: string };

/**
 * Adds transfer lines by scanning: a batch or unit label adds that exact stock with all of its free quantity at
 * the from location and store; a product QR adds a line for that product with the quantity left to fill in.
 */
export function TransferScan({ fromFacilityId, fromStoreId, lines, onFrom, onAdd }: Props) {
  const t = useTranslations("ops.transfers");
  const message = useOpsError();
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<Note | null>(null);

  function addStock(found: Resolved) {
    const free = found.actions.filter((a) => a.action === "transfer_add" && a.stock_item_id && a.facility_id && a.store_id);
    if (free.length === 0) {
      setNote({ tone: "warning", text: t("scanNoFree", { code: found.code }) });
      return;
    }
    const here = fromFacilityId
      ? free.filter((a) => a.facility_id === fromFacilityId && (!fromStoreId || a.store_id === fromStoreId))
      : free;
    const pick = here[0];
    if (!pick) {
      setNote({ tone: "warning", text: t("scanNotHere", { code: found.code }) });
      return;
    }
    const qc = (pick.qc_status ?? "passed") as QcStatus;
    const same = lines.findIndex((l) => l.stock_item_id === pick.stock_item_id && l.qc_status === qc);
    if (same >= 0) {
      setNote({ tone: "warning", text: t("scanDuplicate", { code: found.code, line: same + 1 }) });
      return;
    }
    if (!fromFacilityId) {
      const place = found.positions.find((p) => p.facility_id === pick.facility_id);
      onFrom({ id: pick.facility_id!, label: place?.facility_code ?? found.code }, pick.store_id!);
    }
    const quantity = editableQty(pick.quantity ?? "");
    const sku = found.sku!;
    const n = onAdd({
      sku: { id: sku.id, label: sku.code, meta: sku.name },
      quantity,
      qc_status: qc,
      stock_item_id: pick.stock_item_id,
      code: found.code,
    });
    setNote({ tone: "info", text: t("scanAdded", { line: n, code: found.code, sku: sku.code, quantity }) });
  }

  async function scan(raw: string) {
    setBusy(true);
    setNote(null);
    try {
      const found = await api<Resolved>("qr/v1/resolve", { query: { value: raw } });
      if (found.target === "sku") {
        const n = onAdd({
          sku: { id: found.id, label: found.code, meta: found.name ?? undefined },
          quantity: "",
          qc_status: "passed",
          stock_item_id: null,
          code: null,
        });
        setNote({ tone: "info", text: t("scanAddedProduct", { line: n, sku: found.code }) });
      } else if (found.target !== "item") {
        setNote({ tone: "warning", text: t("scanNotStock") });
      } else if (found.kind === "pack") {
        setNote({ tone: "warning", text: t("scanPack") });
      } else {
        addStock(found);
      }
    } catch (error) {
      setNote({ tone: "danger", text: message(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="settings-section receipt-scan" aria-label={t("scanAdd")}>
      <ScanInput label={t("scanAdd")} hint={t("scanAddHint")} busy={busy} onScan={(raw) => void scan(raw)} />
      <div aria-live="polite" className="live">
        {note ? (
          <p className={`banner banner-${note.tone}`} role={note.tone === "danger" ? "alert" : "status"}>
            {note.tone === "info" ? null : <Icon name="warning" size={20} />}
            <span>{note.text}</span>
          </p>
        ) : null}
      </div>
    </section>
  );
}
