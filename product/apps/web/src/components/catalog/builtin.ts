"use client";

import { useTranslations } from "next-intl";
import { useCallback } from "react";

/**
 * Names the catalog service gives the records it creates for every tenant
 * (must match services/svc-catalog/src/wms_catalog/defaults.py).
 * While a record still carries its seeded name it is shown translated; once renamed it is tenant data.
 */
export const SEEDED_NAMES = {
  storeKinds: {
    storehouse: "Storehouse",
    production_store: "Production store",
    production_floor: "Production floor",
    stockyard: "Stockyard",
    archive: "Archive",
  },
  stores: { MAIN: "Main store" },
  units: {
    EA: "Each",
    BOX: "Box",
    PACK: "Pack",
    SET: "Set",
    ROLL: "Roll",
    KG: "Kilogram",
    G: "Gram",
    L: "Litre",
    ML: "Millilitre",
    M: "Metre",
  },
} as const;

export type BuiltinGroup = keyof typeof SEEDED_NAMES;

export function isSeededName(group: BuiltinGroup, code: string, name: string): boolean {
  const names: Record<string, string> = SEEDED_NAMES[group];
  return Object.hasOwn(names, code) && names[code] === name;
}

/** Display name for a store kind, store or unit: translated while it is still the built-in one. */
export function useDisplayName() {
  const t = useTranslations("catalog.builtin");
  return useCallback(
    (group: BuiltinGroup, record: { code: string; name: string }) =>
      isSeededName(group, record.code, record.name) ? t(`${group}.${record.code}`) : record.name,
    [t],
  );
}
