"use client";

import { useTranslations } from "next-intl";
import { useCallback, useMemo } from "react";
import { IconButton } from "../IconButton";
import { useDisplayName } from "./builtin";
import type { FieldDef, FormValues, Mode } from "./FormDialog";
import { ResourceManager, StatusBadge, yesNoFilter, type Column } from "./ResourceManager";
import { CODE_PATTERN, type Department, type Store, type StoreKind } from "./types";
import { useActiveList } from "./useActiveList";

const BLANK: FormValues = { code: "", name: "", kind_code: "storehouse", department_id: "", allocatable: true };

export function StoresView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("catalog.stores");
  const common = useTranslations("catalog.common");
  const kinds = useActiveList<StoreKind>("catalog/v1/store-kinds");
  const departments = useActiveList<Department>("catalog/v1/departments");

  const displayName = useDisplayName();
  const kindName = useCallback(
    (code: string) => {
      const kind = kinds.find((k) => k.code === code);
      return kind ? displayName("storeKinds", kind) : code;
    },
    [kinds, displayName],
  );
  const kindOptions = useMemo(() => kinds.map((k) => ({ value: k.code, label: displayName("storeKinds", k) })), [kinds, displayName]);
  const departmentName = useCallback(
    (id: string | null) => (id ? (departments.find((d) => d.id === id)?.name ?? "…") : common("none")),
    [departments, common],
  );

  const columns = useMemo<Column<Store>[]>(
    () => [
      {
        key: "code",
        label: t("code"),
        render: (r) => (
          <span className="cell-stack">
            <code className="code">{r.code}</code>
            {r.is_default ? <span className="badge badge-primary">{t("defaultBadge")}</span> : null}
          </span>
        ),
      },
      { key: "name", label: t("name"), render: (r) => displayName("stores", r) },
      { key: "kind", label: t("kind"), render: (r) => kindName(r.kind_code), filter: { kind: "select", options: kindOptions } },
      {
        key: "department",
        label: t("department"),
        render: (r) => departmentName(r.department_id),
        filter: { kind: "select", options: departments.map((d) => ({ value: d.id, label: d.name })) },
      },
      {
        key: "allocatable",
        label: t("allocatable"),
        render: (r) => (r.allocatable ? common("yes") : common("no")),
        filter: yesNoFilter(common("yes"), common("no")),
      },
      { key: "status", label: t("status"), render: (r) => <StatusBadge status={r.status} /> },
    ],
    [t, common, kindName, departmentName, displayName, kindOptions, departments],
  );

  const fields = useMemo<FieldDef[]>(
    () => [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 32, pattern: CODE_PATTERN },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "kind_code", label: t("kind"), kind: "select", required: true, options: kindOptions },
      {
        name: "department_id",
        label: t("department"),
        kind: "select",
        nullable: true,
        options: departments.map((d) => ({ value: d.id, label: `${d.name} (${d.code})` })),
        hint: t("departmentHint"),
      },
      { name: "allocatable", label: t("allocatable"), kind: "checkbox", hint: t("allocatableHint") },
    ],
    [t, kindOptions, departments],
  );

  // A new store takes its kind's default for "allocatable" (an archive is not allocatable, for example)
  const adjust = useCallback(
    (changed: string, values: FormValues, mode: Mode): FormValues => {
      if (changed !== "kind_code" || mode !== "create") return values;
      const kind = kinds.find((k) => k.code === values.kind_code);
      return kind ? { ...values, allocatable: kind.default_allocatable } : values;
    },
    [kinds],
  );

  return (
    <ResourceManager<Store>
      resource="catalog/v1/stores"
      columns={columns}
      fields={fields}
      canWrite={canWrite}
      blank={BLANK}
      adjust={adjust}
      toForm={(r) => ({
        code: r.code,
        name: r.name,
        kind_code: r.kind_code,
        department_id: r.department_id ?? "",
        allocatable: r.allocatable,
      })}
      canToggle={(r) => !r.is_default}
      extraActions={(r, run) =>
        !r.is_default && r.status === "active" && r.allocatable ? (
          <IconButton icon="star" label={t("makeDefault")} onClick={() => void run({ is_default: true })} />
        ) : null
      }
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
