"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { MADE_TYPES, type Sku } from "../catalog/types";
import { editableQty, useDates, useLoad, useQty } from "./data";
import { DocFrame } from "./DocFrame";
import { DocList } from "./DocList";
import { SkuLink } from "./StockLinks";
import { LineEditor, newLine, type LineBase } from "./LineEditor";
import type { Recipe } from "./types";
import { ErrorBanner, StatusCell, Facts, Loading, Picker, skuOption, TextField, type Option } from "./ui";

const BASE = "workflow/v1/recipes";
const LIST = "/app/consumption/recipes";
const MADE = { item_type: MADE_TYPES };

export function RecipesList({ canEdit }: { canEdit: boolean }) {
  const t = useTranslations("ops.recipes");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  const dates = useDates();
  return (
    <>
      <p className="field-hint">{t("hint")}</p>
      <DocList<Recipe>
        resource={BASE}
        label={t("list")}
        statuses={["active", "inactive"]}
        searchLabel={t("search")}
        empty={{ title: t("emptyTitle"), body: t("emptyBody") }}
        create={canEdit ? { href: `${LIST}/new`, label: t("new") } : undefined}
        href={(r) => `${LIST}/${r.id}`}
        number={(r) => r.code}
        columns={[
          { key: "code", label: t("code"), render: (r) => r.code },
          { key: "name", label: t("name"), render: (r) => r.name },
          {
            key: "makes",
            label: t("makes"),
            render: (r) => (
              <span className="cell-stack">
                <span>
                  {qty(r.output_quantity)} {r.output_uom_code} <span className="code">{r.output_sku_code}</span>
                </span>
                <span className="cell-meta">{r.output_sku_name}</span>
              </span>
            ),
          },
          { key: "lines", label: t("materials"), render: (r) => r.line_count, filter: { kind: "number" } },
          { key: "status", label: tc("status"), render: (r) => <StatusCell status={r.status} /> },
          { key: "updated", label: t("updated"), render: (r) => dates.dateTime(r.updated_at), filter: { kind: "date" } },
        ]}
      />
    </>
  );
}

type Line = LineBase & { wastage: string };
const blankLine = () => newLine<Line>({ wastage: "" });

interface Draft {
  code: string;
  name: string;
  output: Option | null;
  output_quantity: string;
  notes: string;
  lines: Line[];
}

const toDraft = (r: Recipe): Draft => ({
  code: r.code,
  name: r.name,
  output: { id: r.output_sku_id, label: r.output_sku_code, meta: r.output_sku_name },
  output_quantity: editableQty(r.output_quantity),
  notes: r.notes ?? "",
  lines: (r.lines ?? []).map((l) => ({
    key: `${l.line_no}`,
    sku: { id: l.sku_id, label: l.sku_code, meta: l.sku_name },
    info: null,
    quantity: editableQty(l.quantity),
    wastage: Number(l.wastage_quantity) > 0 ? editableQty(l.wastage_quantity) : "",
  })),
});

const toBody = (d: Draft, status: Recipe["status"]) => ({
  code: d.code.trim(),
  name: d.name.trim(),
  output_sku_id: d.output?.id,
  output_quantity: d.output_quantity.trim(),
  notes: d.notes.trim() || null,
  status,
  lines: d.lines.map((l) => ({ sku_id: l.sku?.id, quantity: l.quantity.trim(), wastage_quantity: l.wastage.trim() || "0" })),
});

export function RecipeView({ id, canEdit }: { id: string; canEdit: boolean }) {
  const isNew = id === "new";
  const { data, setData, error, reload } = useLoad<Recipe>(isNew ? null : `${BASE}/${id}`);
  if (isNew) return <RecipeEditor recipe={null} onSaved={() => undefined} />;
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (canEdit) return <RecipeEditor recipe={data} onSaved={setData} />;
  return <RecipeDetail recipe={data} />;
}

function RecipeEditor({ recipe, onSaved }: { recipe: Recipe | null; onSaved: (r: Recipe) => void }) {
  const t = useTranslations("ops.recipes");
  const td = useTranslations("ops.doc");
  const router = useRouter();
  const initial = useMemo<Draft>(
    () => (recipe ? toDraft(recipe) : { code: "", name: "", output: null, output_quantity: "1", notes: "", lines: [blankLine()] }),
    [recipe],
  );
  const [draft, setDraft] = useState<Draft>(initial);
  const [busy, setBusy] = useState<"save" | "status" | null>(null);
  const [failure, setFailure] = useState<unknown>(null);
  const status = recipe?.status ?? "active";
  const dirty = recipe === null || JSON.stringify(toBody(draft, status)) !== JSON.stringify(toBody(initial, status));
  const outputId = draft.output?.id ?? null;
  const { data: outputSku } = useLoad<Sku>(outputId ? `catalog/v1/skus/${outputId}` : null);
  const outputUnit = outputSku?.id === outputId ? outputSku.base_uom_code : null;

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy("save");
    setFailure(null);
    try {
      if (recipe === null) {
        const created = await api<Recipe>(BASE, { method: "POST", body: toBody(draft, "active") });
        router.replace(`${LIST}/${created.id}`);
      } else {
        const saved = await api<Recipe>(`${BASE}/${recipe.id}`, { method: "PUT", body: toBody(draft, status), version: recipe.version });
        onSaved(saved);
        setDraft(toDraft(saved));
      }
    } catch (problem) {
      setFailure(problem);
    } finally {
      setBusy(null);
    }
  }

  async function toggle(current: Recipe) {
    setBusy("status");
    setFailure(null);
    try {
      const next = current.status === "active" ? "inactive" : "active";
      onSaved(await api<Recipe>(`${BASE}/${current.id}`, { method: "PATCH", body: { status: next }, version: current.version }));
    } catch (problem) {
      setFailure(problem);
    } finally {
      setBusy(null);
    }
  }

  return (
    <DocFrame
      back={{ href: LIST, label: t("back") }}
      title={recipe ? `${recipe.code} · ${recipe.name}` : t("new")}
      status={recipe?.status}
      actions={
        recipe ? (
          <button
            type="button"
            className={`button ${recipe.status === "active" ? "button-secondary" : "button-primary"}`}
            disabled={busy !== null || dirty}
            aria-busy={busy === "status" || undefined}
            onClick={() => void toggle(recipe)}
          >
            {recipe.status === "active" ? t("deactivate") : t("activate")}
          </button>
        ) : null
      }
    >
      <p className="field-hint">{recipe?.status === "inactive" ? t("inactiveHint") : t("activeHint")}</p>
      {dirty && recipe ? <p className="field-hint">{td("saveFirst")}</p> : null}
      <form className="doc-form" onSubmit={(e) => void save(e)}>
        <ErrorBanner error={failure} />
        <div className="form-grid">
          <TextField label={t("code")} value={draft.code} max={40} code required onChange={(code) => setDraft((d) => ({ ...d, code }))} />
          <TextField label={t("name")} value={draft.name} max={200} required onChange={(name) => setDraft((d) => ({ ...d, name }))} />
          <Picker
            label={t("product")}
            hint={t("productHint")}
            value={draft.output}
            required
            resource="catalog/v1/skus"
            query={MADE}
            toOption={skuOption}
            onChange={(output) => setDraft((d) => ({ ...d, output }))}
          />
          <div className="field">
            <label htmlFor="recipe-yield" className="field-label">
              {t("yield")}
              {outputUnit ? ` (${outputUnit})` : null}
              <span aria-hidden="true"> *</span>
            </label>
            <input
              id="recipe-yield"
              className="input"
              inputMode="decimal"
              required
              pattern="\d{1,12}(\.\d{1,6})?"
              autoComplete="off"
              aria-describedby="recipe-yield-hint"
              value={draft.output_quantity}
              onChange={(e) => setDraft((d) => ({ ...d, output_quantity: e.target.value }))}
            />
            <p id="recipe-yield-hint" className="field-hint">
              {t("yieldHint")}
            </p>
          </div>
          <TextField label={t("notes")} value={draft.notes} max={2000} onChange={(notes) => setDraft((d) => ({ ...d, notes }))} />
        </div>
        <LineEditor<Line>
          lines={draft.lines}
          blank={blankLine}
          onChange={(apply) => setDraft((d) => ({ ...d, lines: apply(d.lines) }))}
          extra={(line, set) => (
            <div className="field">
              <label htmlFor={`${line.key}-waste`} className="field-label">
                {t("wastage")}
                {line.info ? ` (${line.info.base_uom_code})` : null}
              </label>
              <input
                id={`${line.key}-waste`}
                className="input"
                inputMode="decimal"
                pattern="\d{1,12}(\.\d{1,6})?"
                autoComplete="off"
                placeholder="0"
                aria-describedby="recipe-lines-hint"
                value={line.wastage}
                onChange={(e) => set({ wastage: e.target.value })}
              />
            </div>
          )}
        />
        <p id="recipe-lines-hint" className="field-hint">
          {t("linesHint")}
        </p>
        <div className="form-actions">
          <button type="submit" className="button button-primary" disabled={busy !== null || !dirty} aria-busy={busy === "save" || undefined}>
            {busy === "save" ? td("saving") : t("save")}
          </button>
        </div>
      </form>
    </DocFrame>
  );
}

function RecipeDetail({ recipe }: { recipe: Recipe }) {
  const t = useTranslations("ops.recipes");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  return (
    <DocFrame back={{ href: LIST, label: t("back") }} title={`${recipe.code} · ${recipe.name}`} status={recipe.status}>
      <Facts
        items={[
          [t("product"), <span key="p" className="code">{recipe.output_sku_code}</span>],
          [t("yield"), `${qty(recipe.output_quantity)} ${recipe.output_uom_code}`],
          [t("notes"), recipe.notes ?? "—"],
        ]}
      />
      <RecipeLines recipe={recipe} caption={tc("lines")} />
    </DocFrame>
  );
}

function RecipeLines({ recipe, caption }: { recipe: Recipe; caption: string }) {
  const t = useTranslations("ops.recipes");
  const tc = useTranslations("ops.cols");
  const qty = useQty();
  return (
    <table className="data-table">
      <caption className="section-title">{caption}</caption>
      <thead>
        <tr>
          <th scope="col">#</th>
          <th scope="col">{tc("sku")}</th>
          <th scope="col">{tc("quantity")}</th>
          <th scope="col">{t("wastage")}</th>
        </tr>
      </thead>
      <tbody>
        {(recipe.lines ?? []).map((l) => (
          <tr key={l.line_no}>
            <td data-label="#">{l.line_no}</td>
            <td data-label={tc("sku")}>
              <SkuLink id={l.sku_id} code={l.sku_code} /> <span className="cell-meta">{l.sku_name}</span>
            </td>
            <td data-label={tc("quantity")}>
              {qty(l.quantity)} {l.base_uom_code}
            </td>
            <td data-label={t("wastage")}>
              {qty(l.wastage_quantity)} {l.base_uom_code}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
