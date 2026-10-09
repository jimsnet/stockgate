"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { IconButton } from "../IconButton";
import { stockHref } from "../ops/inventoryUrl";
import { useDisplayName } from "./builtin";
import { HSN_PATTERN, useTaxOptions } from "./commercial";
import type { FieldDef, FormValues } from "./FormDialog";
import { ResourceManager, StatusBadge, yesNoFilter, type Column } from "./ResourceManager";
import { SkuQrButton, SkuQrDialog, SkuQrPreview, useQrScheme } from "./SkuQr";
import { ITEM_TYPES, SKU_PATTERN, TRACKING_MODES, type Sku, type Uom } from "./types";
import { useActiveList } from "./useActiveList";

const BLANK: FormValues = {
  sku_code: "",
  name: "",
  description: "",
  category: "",
  gtin: "",
  item_type: "raw_material",
  tracking_mode: "lot_quantity",
  serialize_on: "receive",
  base_uom_code: "EA",
  shelf_life_days: "",
  default_block_size: "",
  requires_qc: true,
  re_qc_on_transfer: false,
  tax_category: "",
  hsn_code: "",
  purchase_price: "",
  sale_price: "",
};

const isSerialized = (v: FormValues) => v.tracking_mode === "serialized_item";
const usesPacks = (v: FormValues) => v.tracking_mode !== "lot_quantity";

export function ItemsView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.items");
  const common = useTranslations("catalog.common");
  const uoms = useActiveList<Uom>("catalog/v1/uoms");
  const displayName = useDisplayName();
  const modes = useMemo(() => TRACKING_MODES.map((m) => ({ value: m, label: t(`modes.${m}`) })), [t]);
  const types = useMemo(() => ITEM_TYPES.map((v) => ({ value: v, label: t(`types.${v}`) })), [t]);
  const terms = useTranslations("catalog.commercial");
  const { categories } = useTaxOptions();
  const scheme = useQrScheme();
  const [qrFor, setQrFor] = useState<Sku | null>(null);
  const router = useRouter();

  const columns = useMemo<Column<Sku>[]>(
    () => [
      {
        key: "code",
        label: t("code"),
        render: (r) => (
          <span className="sku-code-cell">
            <code className="code">{r.sku_code}</code>
            <SkuQrButton code={r.sku_code} onClick={() => setQrFor(r)} />
            <IconButton icon="inventory" label={t("showStock", { code: r.sku_code })} onClick={() => router.push(stockHref({ sku: { id: r.id, label: r.sku_code } }))} />
          </span>
        ),
      },
      {
        key: "name",
        label: t("name"),
        render: (r) => (
          <span className="cell-stack">
            <span>{r.name}</span>
            {r.category ? <span className="cell-meta">{r.category}</span> : null}
          </span>
        ),
      },
      { key: "type", label: t("itemType"), render: (r) => t(`types.${r.item_type}`), filter: { kind: "select", options: types } },
      { key: "mode", label: t("trackingMode"), render: (r) => t(`modes.${r.tracking_mode}`), filter: { kind: "select", options: modes } },
      { key: "uom", label: t("baseUom"), render: (r) => r.base_uom_code },
      {
        key: "qc",
        label: t("requiresQc"),
        render: (r) => (r.requires_qc ? common("yes") : common("no")),
        filter: yesNoFilter(common("yes"), common("no")),
      },
      {
        key: "tax",
        label: terms("taxCategory"),
        render: (r) => (
          <span className="cell-stack">
            <span>{r.tax_category ?? "—"}</span>
            {r.hsn_code ? <span className="cell-meta">{terms("hsnShort", { code: r.hsn_code })}</span> : null}
          </span>
        ),
        filter: categories.length ? { kind: "select", options: categories } : undefined,
      },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, common, terms, router, types, modes, categories],
  );

  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "sku_code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 64, pattern: SKU_PATTERN },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "description", label: t("description"), kind: "textarea", nullable: true, maxLength: 2000 },
      { name: "category", label: t("category"), kind: "text", nullable: true, maxLength: 100 },
      { name: "gtin", label: t("gtin"), kind: "text", nullable: true, maxLength: 14, pattern: "\\d{8}|\\d{12,14}", hint: t("gtinHint") },
      { name: "item_type", label: t("itemType"), kind: "select", required: true, options: types, hint: t("itemTypeHint") },
      { name: "tracking_mode", label: t("trackingMode"), kind: "select", required: true, createOnly: true, options: modes, hint: t("trackingModeHint") },
      {
        name: "serialize_on",
        label: t("serializeOn"),
        kind: "select",
        required: true,
        options: [
          { value: "receive", label: t("serialize.receive") },
          { value: "demand", label: t("serialize.demand") },
        ],
        visible: isSerialized,
      },
      {
        name: "base_uom_code",
        label: t("baseUom"),
        kind: "select",
        required: true,
        createOnly: true,
        options: uoms.map((u) => ({ value: u.code, label: `${displayName("units", u)} (${u.code})` })),
      },
      { name: "shelf_life_days", label: t("shelfLife"), kind: "number", nullable: true, min: 1, max: 36500 },
      { name: "default_block_size", label: t("blockSize"), kind: "number", nullable: true, min: 2, max: 100000, hint: t("blockSizeHint"), visible: usesPacks },
      { name: "requires_qc", label: t("requiresQc"), kind: "checkbox", hint: t("requiresQcHint") },
      { name: "re_qc_on_transfer", label: t("reQc"), kind: "checkbox", hint: t("reQcHint") },
      categories.length
        ? { name: "tax_category", label: terms("taxCategory"), kind: "select", nullable: true, options: categories, hint: terms("taxCategoryHint"), section: terms("section") }
        : { name: "tax_category", label: terms("taxCategory"), kind: "text", nullable: true, upper: true, maxLength: 20, hint: terms("taxCategoryHint"), section: terms("section") },
      { name: "hsn_code", label: terms("hsn"), kind: "text", nullable: true, maxLength: 8, pattern: HSN_PATTERN, hint: terms("hsnHint") },
      { name: "purchase_price", label: terms("purchasePrice"), kind: "number", decimal: true, nullable: true, min: 0, hint: terms("priceHint") },
      { name: "sale_price", label: terms("salePrice"), kind: "number", decimal: true, nullable: true, min: 0 },
    ],
    [t, terms, modes, types, uoms, displayName, categories],
  );

  return (
    <>
    <ResourceManager<Sku>
      resource="catalog/v1/skus"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={BLANK}
      toForm={(r) => ({
        sku_code: r.sku_code,
        name: r.name,
        description: r.description ?? "",
        category: r.category ?? "",
        gtin: r.gtin ?? "",
        item_type: r.item_type,
        tracking_mode: r.tracking_mode,
        serialize_on: r.serialize_on ?? "receive",
        base_uom_code: r.base_uom_code,
        shelf_life_days: r.shelf_life_days === null ? "" : String(r.shelf_life_days),
        default_block_size: r.default_block_size === null ? "" : String(r.default_block_size),
        requires_qc: r.requires_qc,
        re_qc_on_transfer: r.re_qc_on_transfer,
        tax_category: r.tax_category ?? "",
        hsn_code: r.hsn_code ?? "",
        purchase_price: r.purchase_price ?? "",
        sale_price: r.sale_price ?? "",
      })}
      text={{
        add: t("add"),
        createTitle: t("createTitle"),
        editTitle: t("editTitle"),
        emptyTitle: t("emptyTitle"),
        emptyBody: t("emptyBody"),
        listLabel: t("listLabel"),
      }}
      dialogExtra={(values) => (
        <section className="field" aria-label={t("qr")}>
          <span className="field-label">{t("qr")}</span>
          <SkuQrPreview scheme={scheme} code={String(values.sku_code ?? "")} name={String(values.name ?? "")} />
        </section>
      )}
    />
    <SkuQrDialog sku={qrFor} scheme={scheme} onClose={() => setQrFor(null)} />
    </>
  );
}
