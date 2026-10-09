"use client";

import { useTranslations } from "next-intl";
import type { Sku } from "../catalog/types";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";

/** Units shown one by one on a line; longer lines take one expiry for all. */
export const MAX_UNIT_DATES = 200;

export interface GroupDraft {
  key: string;
  quantity: string;
  expiry_date: string;
}

export interface ExpiryFields {
  quantity: string;
  manufacture_date: string;
  expiry_date: string;
  groups: GroupDraft[];
  unit_expiry: string[];
}

/** How a SKU's received stock can carry more than one expiry: a pack split into groups, or one date per unit.
 * Until the SKU's record is known, a line keeps what it already has. */
export function expirySplit(info: Sku | null, l?: Pick<ExpiryFields, "groups" | "unit_expiry">): "groups" | "units" | null {
  if (info === null) return l?.groups.length ? "groups" : l?.unit_expiry.length ? "units" : null;
  if (info.tracking_mode === "expiry_group") return "groups";
  if (info.tracking_mode === "serialized_item") return info.serialize_on === "demand" ? "groups" : "units";
  return null;
}

export const newGroup = (quantity = "", expiry_date = ""): GroupDraft => ({ key: crypto.randomUUID(), quantity, expiry_date });

/** Number of units a line's quantity makes, when it is a whole number small enough to list them. */
export function unitCount(quantity: string): number | null {
  const q = quantity.trim();
  if (!/^\d+$/.test(q)) return null;
  const n = Number(q);
  return n >= 1 && n <= MAX_UNIT_DATES ? n : null;
}

/** What the API takes: groups with a quantity, and one entry per unit (null = the line's expiry), or nothing. */
export function splitBody(split: "groups" | "units" | null, l: ExpiryFields) {
  const groups = split === "groups" ? l.groups.filter((g) => g.quantity.trim()) : [];
  const count = split === "units" ? unitCount(l.quantity) : null;
  const units = count === null ? [] : Array.from({ length: count }, (_, i) => l.unit_expiry[i] || null);
  return {
    groups: groups.length > 0 ? groups.map((g) => ({ quantity: g.quantity.trim(), expiry_date: g.expiry_date || null })) : null,
    unit_expiry: units.some((d) => d !== null) ? units : null,
  };
}

interface Props {
  lineKey: string;
  split: "groups" | "units";
  fields: ExpiryFields;
  set: (patch: Partial<ExpiryFields>) => void;
}

/** Expiry dates below the line's own: per group of one pack, or per serialized unit. */
export function ExpirySplit({ lineKey, split, fields, set }: Props) {
  return split === "groups" ? <Groups lineKey={lineKey} fields={fields} set={set} /> : <Units lineKey={lineKey} fields={fields} set={set} />;
}

function Groups({ lineKey, fields, set }: Omit<Props, "split">) {
  const t = useTranslations("ops.inbound.split");
  const { groups } = fields;
  const total = groups.reduce((sum, g) => sum + (Number(g.quantity) || 0), 0);
  const quantity = Number(fields.quantity) || 0;
  const update = (key: string, patch: Partial<GroupDraft>) => set({ groups: groups.map((g) => (g.key === key ? { ...g, ...patch } : g)) });
  return (
    <details className="line-wide expiry-split" open={groups.length > 0}>
      <summary>{groups.length > 0 ? t("groupsCount", { count: groups.length }) : t("groupsTitle")}</summary>
      <p className="field-hint">{t("groupsHint")}</p>
      {groups.length > 0 ? (
        <ol className="expiry-rows">
          {groups.map((g, n) => (
            <li key={g.key} className="expiry-row">
              <div className="field">
                <label htmlFor={`${lineKey}-g${g.key}-q`} className="field-label">
                  {t("groupQuantity", { n: n + 1 })}
                </label>
                <input
                  id={`${lineKey}-g${g.key}-q`}
                  className="input"
                  inputMode="decimal"
                  required
                  pattern="\d{1,12}(\.\d{1,6})?"
                  autoComplete="off"
                  value={g.quantity}
                  onChange={(e) => update(g.key, { quantity: e.target.value })}
                />
              </div>
              <div className="field">
                <label htmlFor={`${lineKey}-g${g.key}-e`} className="field-label">
                  {t("groupExpiry", { n: n + 1 })}
                </label>
                <input
                  id={`${lineKey}-g${g.key}-e`}
                  type="date"
                  className="input"
                  min={fields.manufacture_date || undefined}
                  value={g.expiry_date}
                  onChange={(e) => update(g.key, { expiry_date: e.target.value })}
                />
              </div>
              <IconButton icon="trash" label={t("removeGroup", { n: n + 1 })} onClick={() => set({ groups: groups.filter((x) => x.key !== g.key) })} />
            </li>
          ))}
        </ol>
      ) : null}
      {groups.length > 0 ? (
        <p className={`field-hint${total === quantity ? "" : " field-warning"}`} role="status">
          {t("groupsTotal", { total: String(total), quantity: String(quantity) })}
        </p>
      ) : null}
      <button
        type="button"
        className="button button-secondary button-add"
        onClick={() =>
          set({
            groups:
              groups.length === 0
                ? [newGroup(fields.quantity.trim(), fields.expiry_date), newGroup()]
                : [...groups, newGroup(total < quantity ? String(quantity - total) : "")],
          })
        }
      >
        <Icon name="plus" size={18} />
        {t("addGroup")}
      </button>
    </details>
  );
}

function Units({ lineKey, fields, set }: Omit<Props, "split">) {
  const t = useTranslations("ops.inbound.split");
  const count = unitCount(fields.quantity);
  const own = fields.unit_expiry.slice(0, count ?? 0).filter(Boolean).length;
  const at = (i: number, value: string) => {
    const next = Array.from({ length: count ?? 0 }, (_, n) => fields.unit_expiry[n] ?? "");
    next[i] = value;
    set({ unit_expiry: next });
  };
  return (
    <details className="line-wide expiry-split" open={own > 0}>
      <summary>{own > 0 ? t("unitsCount", { count: own }) : t("unitsTitle")}</summary>
      {count === null ? (
        <p className="field-hint">{t("unitsNeedCount", { max: MAX_UNIT_DATES })}</p>
      ) : (
        <>
          <p className="field-hint">{t("unitsHint")}</p>
          <ol className="expiry-units">
            {Array.from({ length: count }, (_, i) => (
              <li key={i} className="field">
                <label htmlFor={`${lineKey}-u${i}`} className="field-label">
                  {t("unit", { n: i + 1 })}
                </label>
                <input
                  id={`${lineKey}-u${i}`}
                  type="date"
                  className="input"
                  min={fields.manufacture_date || undefined}
                  placeholder={fields.expiry_date}
                  value={fields.unit_expiry[i] ?? ""}
                  onChange={(e) => at(i, e.target.value)}
                />
              </li>
            ))}
          </ol>
          {own > 0 ? (
            <button type="button" className="button button-secondary" onClick={() => set({ unit_expiry: [] })}>
              {t("clearUnits")}
            </button>
          ) : null}
        </>
      )}
    </details>
  );
}
