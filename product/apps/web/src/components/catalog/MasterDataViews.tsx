"use client";

import { useTranslations } from "next-intl";
import { useMemo } from "react";
import { useDisplayName } from "./builtin";
import type { FieldDef, FormValues } from "./FormDialog";
import { ResourceManager, StatusBadge, yesNoFilter, type Column } from "./ResourceManager";
import { CODE_PATTERN, KIND_PATTERN, UOM_PATTERN, type Department, type StoreKind, type Uom } from "./types";

const UOM_BLANK: FormValues = { code: "", name: "", decimal_places: "0" };
const DEPARTMENT_BLANK: FormValues = { code: "", name: "" };
const KIND_BLANK: FormValues = { code: "", name: "", default_allocatable: true };

export function UnitsView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.units");
  const displayName = useDisplayName();
  const columns = useMemo<Column<Uom>[]>(
    () => [
      { key: "code", label: t("code"), render: (r) => <code className="code">{r.code}</code> },
      { key: "name", label: t("name"), render: (r) => displayName("units", r) },
      { key: "decimals", label: t("decimals"), render: (r) => r.decimal_places, filter: { kind: "number" } },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, displayName],
  );
  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 16, pattern: UOM_PATTERN },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 100 },
      { name: "decimal_places", label: t("decimals"), kind: "number", required: true, createOnly: true, min: 0, max: 6, hint: t("decimalsHint") },
    ],
    [t],
  );
  return (
    <ResourceManager<Uom>
      resource="catalog/v1/uoms"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={UOM_BLANK}
      toForm={(r) => ({ code: r.code, name: r.name, decimal_places: String(r.decimal_places) })}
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

export function DepartmentsView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.departments");
  const columns = useMemo<Column<Department>[]>(
    () => [
      { key: "code", label: t("code"), render: (r) => <code className="code">{r.code}</code> },
      { key: "name", label: t("name"), render: (r) => r.name },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t],
  );
  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 32, pattern: CODE_PATTERN, hint: t("codeHint") },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
    ],
    [t],
  );
  return (
    <ResourceManager<Department>
      resource="catalog/v1/departments"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={DEPARTMENT_BLANK}
      toForm={(r) => ({ code: r.code, name: r.name })}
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

export function StoreKindsView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.storeKinds");
  const common = useTranslations("catalog.common");
  const displayName = useDisplayName();
  const columns = useMemo<Column<StoreKind>[]>(
    () => [
      { key: "code", label: t("code"), render: (r) => <code className="code">{r.code}</code> },
      { key: "name", label: t("name"), render: (r) => displayName("storeKinds", r) },
      {
        key: "alloc",
        label: t("defaultAllocatable"),
        render: (r) => (r.default_allocatable ? common("yes") : common("no")),
        filter: yesNoFilter(common("yes"), common("no")),
      },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, common, displayName],
  );
  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, maxLength: 32, pattern: KIND_PATTERN, hint: t("codeHint") },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "default_allocatable", label: t("defaultAllocatable"), kind: "checkbox", hint: t("defaultAllocatableHint") },
    ],
    [t],
  );
  return (
    <ResourceManager<StoreKind>
      resource="catalog/v1/store-kinds"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={KIND_BLANK}
      toForm={(r) => ({ code: r.code, name: r.name, default_allocatable: r.default_allocatable })}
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
