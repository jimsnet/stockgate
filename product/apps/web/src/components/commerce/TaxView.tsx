"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useState } from "react";
import { api } from "@/lib/api";
import { useErrorMessage } from "../catalog/FormDialog";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";
import { IDLE, run, type SaveState } from "../settings/save";
import { StatusIcon } from "../StatusIcon";

type Rule = "intra_region" | "inter_region" | "always";
const RULES: readonly Rule[] = ["intra_region", "inter_region", "always"];
const ROUNDINGS = ["0.01", "0.05", "0.10", "0.50", "1.00"];

interface RateOut {
  id: string;
  rate: string;
  valid_from: string;
  valid_to: string | null;
  status: string;
}

interface CategoryOut {
  code: string;
  name: string;
  description: string | null;
  status: string;
  current_rate: string | null;
  rates: RateOut[];
}

interface ComponentOut {
  code: string;
  name: string;
  rule: Rule;
  share: string;
}

export interface Regime {
  country: string;
  name: string;
  total_rounding: string;
  version: number;
  components: ComponentOut[];
  categories: CategoryOut[];
  regions: { code: string; name: string }[];
}

interface Preview {
  place: "intra" | "inter" | null;
  rate: string;
  net: string;
  taxes: { code: string; name: string; rate: string; amount: string }[];
  tax: string;
  total: string;
}

const PATH = "commerce/v1/tax";

/** Administration > Tax: the tenant's tax regime (categories with dated rates, components, regions). */
export function TaxView({ canWrite }: { canWrite: boolean }) {
  const t = useTranslations("commerce.tax");
  const message = useErrorMessage();
  const [regime, setRegime] = useState<Regime | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [state, setState] = useState<SaveState>(IDLE);
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<Regime>(`${PATH}/regime`, { signal: controller.signal })
      .then(setRegime)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setLoadError(error);
      });
    return () => controller.abort();
  }, [reloads]);

  /** Every change answers with the whole regime; a stale version (412) reloads it. */
  const change = useCallback(
    async (method: "POST" | "PUT" | "PATCH", path: string, body: Record<string, unknown>) => {
      if (!regime) return;
      await run(setState, async () => {
        try {
          setRegime(await api<Regime>(`${PATH}/${path}`, { method, body, version: regime.version }));
        } catch (error) {
          setReloads((n) => n + 1);
          throw error;
        }
      });
    },
    [regime],
  );

  if (!regime) {
    return loadError ? (
      <div className="banner banner-danger" role="alert">
        <Icon name="warning" size={20} />
        <span>{message(loadError)}</span>
        <button type="button" className="button button-secondary" onClick={() => setReloads((n) => n + 1)}>
          {t("retry")}
        </button>
      </div>
    ) : (
      <p className="loading" role="status" aria-busy="true">
        {t("loading")}
      </p>
    );
  }

  return (
    <div className="settings-stack">
      <div aria-live="polite" className="live">
        {state.saved ? (
          <p className="banner banner-info" role="status">
            {t("saved")}
          </p>
        ) : null}
        {state.error ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{message(state.error)}</span>
          </p>
        ) : null}
      </div>
      <RegimeSection regime={regime} canWrite={canWrite} busy={state.busy} onSave={(body) => change("PUT", "regime", body)} />
      <PreviewSection regime={regime} />
      <CategoriesSection regime={regime} canWrite={canWrite} busy={state.busy} change={change} />
      <ComponentsSection regime={regime} canWrite={canWrite} busy={state.busy} onSave={(components) => change("PUT", "components", { components })} />
      <RegionsSection regime={regime} canWrite={canWrite} busy={state.busy} onSave={(regions) => change("PUT", "regions", { regions })} />
    </div>
  );
}

type Change = (method: "POST" | "PUT" | "PATCH", path: string, body: Record<string, unknown>) => Promise<void>;

function RegimeSection({ regime, canWrite, busy, onSave }: { regime: Regime; canWrite: boolean; busy: boolean; onSave: (body: Record<string, unknown>) => Promise<void> }) {
  const t = useTranslations("commerce.tax");
  const ids = { name: useId(), rounding: useId() };
  const [name, setName] = useState(regime.name);
  const [rounding, setRounding] = useState(regime.total_rounding);
  useEffect(() => {
    setName(regime.name);
    setRounding(regime.total_rounding);
  }, [regime.name, regime.total_rounding]);
  const dirty = name.trim() !== regime.name || rounding !== regime.total_rounding;

  return (
    <form
      className="settings-section settings-narrow"
      aria-labelledby="tax-regime-title"
      onSubmit={(e) => {
        e.preventDefault();
        void onSave({ name: name.trim(), total_rounding: rounding });
      }}
    >
      <h2 id="tax-regime-title" className="section-title">
        {t("regime.title", { country: regime.country })}
      </h2>
      <p className="field-hint">{t("regime.hint")}</p>
      <div className="field">
        <label htmlFor={ids.name} className="field-label">
          {t("regime.name")}
        </label>
        <input id={ids.name} className="input" required maxLength={100} readOnly={!canWrite} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="field">
        <label htmlFor={ids.rounding} className="field-label">
          {t("regime.rounding")}
        </label>
        <select id={ids.rounding} className="select" disabled={!canWrite} value={rounding} aria-describedby={`${ids.rounding}-hint`} onChange={(e) => setRounding(e.target.value)}>
          {(ROUNDINGS.includes(rounding) ? ROUNDINGS : [rounding, ...ROUNDINGS]).map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
        <p id={`${ids.rounding}-hint`} className="field-hint">
          {t("regime.roundingHint")}
        </p>
      </div>
      {canWrite ? (
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={busy || !dirty || !name.trim()}>
            {t("save")}
          </button>
        </div>
      ) : null}
    </form>
  );
}

function PreviewSection({ regime }: { regime: Regime }) {
  const t = useTranslations("commerce.tax");
  const message = useErrorMessage();
  const id = useId();
  const active = regime.categories.filter((c) => c.status === "active");
  const [category, setCategory] = useState(active[0]?.code ?? "");
  const [amount, setAmount] = useState("1000");
  const [seller, setSeller] = useState(regime.regions[0]?.code ?? "");
  const [buyer, setBuyer] = useState(regime.regions[0]?.code ?? "");
  const [on, setOn] = useState("");
  const [result, setResult] = useState<Preview | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!category || amount === "" || Number.isNaN(Number(amount))) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<Preview>(`${PATH}/preview`, {
        query: { category, amount, seller_region: seller || undefined, buyer_region: buyer || undefined, on: on || undefined },
        signal: controller.signal,
      })
        .then((r) => {
          setResult(r);
          setError(null);
        })
        .catch((failure: unknown) => {
          if (failure instanceof DOMException && failure.name === "AbortError") return;
          setResult(null);
          setError(failure);
        });
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [category, amount, seller, buyer, on, regime.version]);

  const regionSelect = (label: string, value: string, set: (v: string) => void, suffix: string) => (
    <div className="field">
      <label htmlFor={`${id}-${suffix}`} className="field-label">
        {label}
      </label>
      {regime.regions.length ? (
        <select id={`${id}-${suffix}`} className="select" value={value} onChange={(e) => set(e.target.value)}>
          <option value="">—</option>
          {regime.regions.map((r) => (
            <option key={r.code} value={r.code}>
              {r.code} — {r.name}
            </option>
          ))}
        </select>
      ) : (
        <input id={`${id}-${suffix}`} className="input input-code" maxLength={10} value={value} onChange={(e) => set(e.target.value.toUpperCase())} />
      )}
    </div>
  );

  return (
    <section className="settings-section" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="section-title">
        {t("preview.title")}
      </h2>
      <p className="field-hint">{t("preview.hint")}</p>
      <div className="form-grid form-grid-3">
        <div className="field">
          <label htmlFor={`${id}-category`} className="field-label">
            {t("preview.category")}
          </label>
          <select id={`${id}-category`} className="select" value={category} onChange={(e) => setCategory(e.target.value)}>
            {active.map((c) => (
              <option key={c.code} value={c.code}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-amount`} className="field-label">
            {t("preview.amount")}
          </label>
          <input id={`${id}-amount`} className="input" type="number" inputMode="decimal" step="any" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-on`} className="field-label">
            {t("preview.on")}
          </label>
          <input id={`${id}-on`} className="input" type="date" value={on} onChange={(e) => setOn(e.target.value)} />
        </div>
        {regionSelect(t("preview.seller"), seller, setSeller, "seller")}
        {regionSelect(t("preview.buyer"), buyer, setBuyer, "buyer")}
      </div>
      <div aria-live="polite">
        {error ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{message(error)}</span>
          </p>
        ) : result ? (
          <dl className="facts">
            <div className="fact">
              <dt>{t("preview.place")}</dt>
              <dd>{t(`preview.places.${result.place ?? "unknown"}`)}</dd>
            </div>
            <div className="fact">
              <dt>{t("preview.rate")}</dt>
              <dd>{result.rate} %</dd>
            </div>
            {result.taxes.map((part) => (
              <div className="fact" key={part.code}>
                <dt>
                  {part.name} ({part.rate} %)
                </dt>
                <dd className="num">{part.amount}</dd>
              </div>
            ))}
            <div className="fact">
              <dt>{t("preview.total")}</dt>
              <dd className="num">{result.total}</dd>
            </div>
          </dl>
        ) : null}
      </div>
    </section>
  );
}

function CategoriesSection({ regime, canWrite, busy, change }: { regime: Regime; canWrite: boolean; busy: boolean; change: Change }) {
  const t = useTranslations("commerce.tax");
  const common = useTranslations("catalog.common");
  const id = useId();
  const [open, setOpen] = useState<string | null>(null);
  const [draft, setDraft] = useState({ rate: "", valid_from: "" });
  const [create, setCreate] = useState({ code: "", name: "", rate: "", valid_from: "" });
  const [adding, setAdding] = useState(false);

  return (
    <section className="settings-section" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className="section-title">
        {t("categories.title")}
      </h2>
      <p className="field-hint">{t("categories.hint")}</p>
      <div className="table-scroll">
        <table className="data-table">
          <caption className="visually-hidden">{t("categories.title")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("categories.code")}</th>
              <th scope="col">{t("categories.name")}</th>
              <th scope="col">{t("categories.rate")}</th>
              <th scope="col">{t("categories.status")}</th>
              <th scope="col">
                <span className="visually-hidden">{common("actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {regime.categories.map((c) => (
              <CategoryRow
                key={c.code}
                category={c}
                expanded={open === c.code}
                onToggle={() => {
                  setOpen(open === c.code ? null : c.code);
                  setDraft({ rate: "", valid_from: "" });
                }}
                canWrite={canWrite}
                busy={busy}
                draft={draft}
                setDraft={setDraft}
                change={change}
              />
            ))}
          </tbody>
        </table>
      </div>
      {canWrite ? (
        adding ? (
          <form
            className="form-grid form-grid-3"
            aria-label={t("categories.add")}
            onSubmit={(e) => {
              e.preventDefault();
              void change("POST", "categories", { ...create, code: create.code.trim().toUpperCase(), name: create.name.trim() }).then(() => {
                setCreate({ code: "", name: "", rate: "", valid_from: "" });
                setAdding(false);
              });
            }}
          >
            <LabeledInput label={t("categories.code")} value={create.code} onChange={(v) => setCreate({ ...create, code: v })} required maxLength={20} pattern="[A-Za-z0-9][A-Za-z0-9_.\-]{0,19}" code />
            <LabeledInput label={t("categories.name")} value={create.name} onChange={(v) => setCreate({ ...create, name: v })} required maxLength={100} />
            <LabeledInput label={t("categories.rate")} value={create.rate} onChange={(v) => setCreate({ ...create, rate: v })} required type="number" />
            <LabeledInput label={t("categories.validFrom")} value={create.valid_from} onChange={(v) => setCreate({ ...create, valid_from: v })} required type="date" />
            <div className="form-actions">
              <button type="button" className="button button-secondary" onClick={() => setAdding(false)}>
                {common("cancel")}
              </button>
              <button type="submit" className="button button-primary" disabled={busy}>
                {t("categories.add")}
              </button>
            </div>
          </form>
        ) : (
          <div className="form-actions">
            <button type="button" className="button button-secondary" onClick={() => setAdding(true)}>
              {t("categories.add")}
            </button>
          </div>
        )
      ) : null}
    </section>
  );
}

function CategoryRow({
  category: c,
  expanded,
  onToggle,
  canWrite,
  busy,
  draft,
  setDraft,
  change,
}: {
  category: CategoryOut;
  expanded: boolean;
  onToggle: () => void;
  canWrite: boolean;
  busy: boolean;
  draft: { rate: string; valid_from: string };
  setDraft: (d: { rate: string; valid_from: string }) => void;
  change: Change;
}) {
  const t = useTranslations("commerce.tax");
  const common = useTranslations("catalog.common");
  return (
    <>
      <tr data-inactive={c.status !== "active" || undefined}>
        <td data-label={t("categories.code")}>
          <code className="code">{c.code}</code>
        </td>
        <td data-label={t("categories.name")}>
          <span className="cell-stack">
            <span>{c.name}</span>
            {c.description ? <span className="cell-meta">{c.description}</span> : null}
          </span>
        </td>
        <td data-label={t("categories.rate")} className="num">
          {c.current_rate === null ? "—" : `${c.current_rate} %`}
        </td>
        <td data-label={t("categories.status")}>
          <StatusIcon status={c.status} label={c.status === "active" ? common("active") : common("inactive")} />
        </td>
        <td className="row-actions">
          <IconButton icon="history" label={expanded ? t("categories.hideRates") : t("categories.showRates", { code: c.code })} onClick={onToggle} />
          {canWrite ? (
            <IconButton
              icon={c.status === "active" ? "deactivate" : "activate"}
              label={c.status === "active" ? common("deactivate") : common("activate")}
              onClick={() => void change("PATCH", `categories/${encodeURIComponent(c.code)}`, { status: c.status === "active" ? "inactive" : "active" })}
            />
          ) : null}
        </td>
      </tr>
      {expanded ? (
        <tr className="row-detail">
          <td colSpan={5}>
            <table className="data-table data-table-compact">
              <caption className="visually-hidden">{t("categories.ratesOf", { code: c.code })}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("categories.rate")}</th>
                  <th scope="col">{t("categories.validFrom")}</th>
                  <th scope="col">{t("categories.validTo")}</th>
                  <th scope="col">{t("categories.status")}</th>
                  {canWrite ? (
                    <th scope="col">
                      <span className="visually-hidden">{common("actions")}</span>
                    </th>
                  ) : null}
                </tr>
              </thead>
              <tbody>
                {c.rates.map((r) => (
                  <tr key={r.id} data-inactive={r.status !== "active" || undefined}>
                    <td className="num">{r.rate} %</td>
                    <td>{r.valid_from}</td>
                    <td>{r.valid_to ?? t("categories.openEnded")}</td>
                    <td>
                      <StatusIcon status={r.status} label={r.status === "active" ? common("active") : common("inactive")} />
                    </td>
                    {canWrite ? (
                      <td className="row-actions">
                        <IconButton
                          icon={r.status === "active" ? "deactivate" : "activate"}
                          label={r.status === "active" ? common("deactivate") : common("activate")}
                          onClick={() => void change("PATCH", `rates/${r.id}`, { status: r.status === "active" ? "inactive" : "active" })}
                        />
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
            {canWrite ? (
              <form
                className="form-grid form-grid-3"
                aria-label={t("categories.changeRate")}
                onSubmit={(e) => {
                  e.preventDefault();
                  void change("POST", `categories/${encodeURIComponent(c.code)}/rates`, draft).then(() => setDraft({ rate: "", valid_from: "" }));
                }}
              >
                <LabeledInput label={t("categories.newRate")} value={draft.rate} onChange={(v) => setDraft({ ...draft, rate: v })} required type="number" />
                <LabeledInput label={t("categories.validFrom")} value={draft.valid_from} onChange={(v) => setDraft({ ...draft, valid_from: v })} required type="date" hint={t("categories.changeHint")} />
                <div className="form-actions">
                  <button type="submit" className="button button-primary" disabled={busy}>
                    {t("categories.changeRate")}
                  </button>
                </div>
              </form>
            ) : null}
          </td>
        </tr>
      ) : null}
    </>
  );
}

function ComponentsSection({ regime, canWrite, busy, onSave }: { regime: Regime; canWrite: boolean; busy: boolean; onSave: (components: ComponentOut[]) => Promise<void> }) {
  const t = useTranslations("commerce.tax");
  const common = useTranslations("catalog.common");
  const id = useId();
  const [rows, setRows] = useState<ComponentOut[]>(regime.components);
  useEffect(() => setRows(regime.components), [regime.components]);
  const set = (index: number, patch: Partial<ComponentOut>) => setRows(rows.map((r, i) => (i === index ? { ...r, ...patch } : r)));

  return (
    <form
      className="settings-section"
      aria-labelledby={`${id}-title`}
      onSubmit={(e) => {
        e.preventDefault();
        void onSave(rows.map((r) => ({ ...r, code: r.code.trim().toUpperCase(), name: r.name.trim() })));
      }}
    >
      <h2 id={`${id}-title`} className="section-title">
        {t("components.title")}
      </h2>
      <p className="field-hint">{t("components.hint")}</p>
      <div className="table-scroll">
        <table className="data-table">
          <caption className="visually-hidden">{t("components.title")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("components.code")}</th>
              <th scope="col">{t("components.name")}</th>
              <th scope="col">{t("components.rule")}</th>
              <th scope="col">{t("components.share")}</th>
              {canWrite ? (
                <th scope="col">
                  <span className="visually-hidden">{common("actions")}</span>
                </th>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, index) =>
              canWrite ? (
                <tr key={index}>
                  <td data-label={t("components.code")}>
                    <input className="input input-code" aria-label={t("components.code")} required maxLength={10} pattern="[A-Za-z][A-Za-z0-9_]{0,9}" value={r.code} onChange={(e) => set(index, { code: e.target.value })} />
                  </td>
                  <td data-label={t("components.name")}>
                    <input className="input" aria-label={t("components.name")} required maxLength={100} value={r.name} onChange={(e) => set(index, { name: e.target.value })} />
                  </td>
                  <td data-label={t("components.rule")}>
                    <select className="select" aria-label={t("components.rule")} value={r.rule} onChange={(e) => set(index, { rule: e.target.value as Rule })}>
                      {RULES.map((rule) => (
                        <option key={rule} value={rule}>
                          {t(`components.rules.${rule}`)}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td data-label={t("components.share")}>
                    <input className="input" aria-label={t("components.share")} type="number" inputMode="decimal" step="any" min={0} max={1} required value={r.share} onChange={(e) => set(index, { share: e.target.value })} />
                  </td>
                  <td className="row-actions">
                    <IconButton icon="trash" label={t("components.remove", { code: r.code || "—" })} onClick={() => setRows(rows.filter((_, i) => i !== index))} />
                  </td>
                </tr>
              ) : (
                <tr key={index}>
                  <td data-label={t("components.code")}>
                    <code className="code">{r.code}</code>
                  </td>
                  <td data-label={t("components.name")}>{r.name}</td>
                  <td data-label={t("components.rule")}>{t(`components.rules.${r.rule}`)}</td>
                  <td data-label={t("components.share")} className="num">
                    {r.share}
                  </td>
                </tr>
              ),
            )}
          </tbody>
        </table>
      </div>
      {canWrite ? (
        <div className="form-actions">
          <button type="button" className="button button-secondary" disabled={rows.length >= 10} onClick={() => setRows([...rows, { code: "", name: "", rule: "always", share: "1" }])}>
            {t("components.add")}
          </button>
          <button type="submit" className="button button-primary" disabled={busy || rows.length === 0}>
            {t("save")}
          </button>
        </div>
      ) : null}
    </form>
  );
}

function RegionsSection({ regime, canWrite, busy, onSave }: { regime: Regime; canWrite: boolean; busy: boolean; onSave: (regions: { code: string; name: string }[]) => Promise<void> }) {
  const t = useTranslations("commerce.tax");
  const id = useId();
  const asText = (regions: Regime["regions"]) => regions.map((r) => `${r.code} ${r.name}`).join("\n");
  const [text, setText] = useState(asText(regime.regions));
  useEffect(() => setText(asText(regime.regions)), [regime.regions]);
  const parsed = text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [code = "", ...rest] = line.split(/\s+/);
      return { code: code.toUpperCase(), name: rest.join(" ") };
    });
  const invalid = parsed.some((r) => !/^[A-Z0-9]{1,10}$/.test(r.code) || !r.name);

  return (
    <form
      className="settings-section settings-narrow"
      aria-labelledby={`${id}-title`}
      onSubmit={(e) => {
        e.preventDefault();
        if (!invalid) void onSave(parsed);
      }}
    >
      <h2 id={`${id}-title`} className="section-title">
        {t("regions.title", { count: regime.regions.length })}
      </h2>
      <div className="field">
        <label htmlFor={id} className="field-label">
          {t("regions.list")}
        </label>
        <textarea id={id} className="input input-code" rows={10} readOnly={!canWrite} value={text} aria-invalid={invalid || undefined} aria-describedby={`${id}-hint`} onChange={(e) => setText(e.target.value)} />
        <p id={`${id}-hint`} className="field-hint">
          {invalid ? t("regions.invalid") : t("regions.hint")}
        </p>
      </div>
      {canWrite ? (
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={busy || invalid}>
            {t("save")}
          </button>
        </div>
      ) : null}
    </form>
  );
}

function LabeledInput({
  label,
  value,
  onChange,
  type = "text",
  required,
  maxLength,
  pattern,
  hint,
  code,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "number" | "date";
  required?: boolean;
  maxLength?: number;
  pattern?: string;
  hint?: string;
  code?: boolean;
}) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id} className="field-label">
        {label}
      </label>
      <input
        id={id}
        className={code ? "input input-code" : "input"}
        type={type}
        inputMode={type === "number" ? "decimal" : undefined}
        step={type === "number" ? "any" : undefined}
        min={type === "number" ? 0 : undefined}
        max={type === "number" ? 100 : undefined}
        required={required}
        maxLength={maxLength}
        pattern={pattern}
        value={value}
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint ? (
        <p id={`${id}-hint`} className="field-hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
