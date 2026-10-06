"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useId, useState } from "react";
import { api } from "@/lib/api";
import { parseTheme, type Theme } from "@/lib/theme";
import { Icon } from "../Icon";
import { IDLE, LoadState, run, SaveStatus, type SaveState } from "./save";
import { ThemeFields, ThemePreview } from "./ThemeEditor";

/** `GET /api/platform/v1/themes` */
export interface ThemeItem {
  id: string;
  name: string;
  preset: boolean;
  theme: Theme;
  version: number | null;
}

export interface ThemeList {
  default_theme_id: string;
  items: ThemeItem[];
}

const PATH = "platform/v1/themes";

/** Display name: built-in themes are translated, saved ones show the name the admin gave. */
export function useThemeName() {
  const t = useTranslations("settings.themes");
  return (item: Pick<ThemeItem, "id" | "name" | "preset">) =>
    item.preset && t.has(`preset.${item.id}` as never) ? t(`preset.${item.id}` as never) : item.name;
}

/** What the editor is showing: an existing theme, or a new one started as a copy. */
type Editing = { kind: "existing"; id: string } | { kind: "new"; from: Theme; name: string };

export function ThemesView({ productName, logoUrl }: { productName: string; logoUrl: string | null }) {
  const t = useTranslations("settings.themes");
  const router = useRouter();
  const nameOf = useThemeName();
  const [list, setList] = useState<ThemeList | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [reloads, setReloads] = useState(0);
  const [editing, setEditing] = useState<Editing | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<ThemeList>(PATH, { signal: controller.signal })
      .then(setList)
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setLoadError(error);
      });
    return () => controller.abort();
  }, [reloads]);

  const reload = useCallback(() => setReloads((n) => n + 1), []);
  /** after any write: the page's own stylesheet may depend on what changed */
  const changed = useCallback(
    (next: ThemeList) => {
      setList(next);
      router.refresh();
    },
    [router],
  );

  if (!list) return <LoadState error={loadError} onRetry={reload} />;
  const current = editing ?? { kind: "existing", id: list.default_theme_id };
  const selected = current.kind === "existing" ? (list.items.find((i) => i.id === current.id) ?? list.items[0]) : null;

  return (
    <div className="settings">
      <p className="field-hint">{t("intro")}</p>
      <div className="themes-layout">
        <ul className="menu-list themes-list" aria-label={t("listLabel")}>
          {list.items.map((item) => (
            <li key={item.id}>
              <button
                type="button"
                className="menu-item"
                aria-pressed={selected?.id === item.id}
                onClick={() => setEditing({ kind: "existing", id: item.id })}
              >
                <span className="theme-swatches" aria-hidden="true">
                  {(["background", "primary", "accent"] as const).map((key) => (
                    <span key={key} className="theme-swatch" style={{ background: item.theme.color[key] }} />
                  ))}
                </span>
                <span className="menu-label">{nameOf(item)}</span>
                {item.id === list.default_theme_id ? <span className="badge badge-ok">{t("isDefault")}</span> : null}
                {item.preset ? <span className="badge badge-muted">{t("builtIn")}</span> : null}
              </button>
            </li>
          ))}
        </ul>
        {selected ? (
          <ExistingTheme
            key={selected.id}
            item={selected}
            isDefault={selected.id === list.default_theme_id}
            productName={productName}
            logoUrl={logoUrl}
            onCopy={(from, name) => setEditing({ kind: "new", from, name })}
            onChanged={changed}
            onDeleted={(next) => {
              setEditing(null);
              changed(next);
            }}
            refetch={() => api<ThemeList>(PATH)}
          />
        ) : current.kind === "new" ? (
          <NewTheme
            key={current.name}
            from={current.from}
            initialName={current.name}
            productName={productName}
            logoUrl={logoUrl}
            onCancel={() => setEditing(null)}
            onCreated={(next, id) => {
              setEditing({ kind: "existing", id });
              changed(next);
            }}
          />
        ) : null}
      </div>
    </div>
  );
}

function ExistingTheme({
  item,
  isDefault,
  productName,
  logoUrl,
  onCopy,
  onChanged,
  onDeleted,
  refetch,
}: {
  item: ThemeItem;
  isDefault: boolean;
  productName: string;
  logoUrl: string | null;
  onCopy: (from: Theme, name: string) => void;
  onChanged: (list: ThemeList) => void;
  onDeleted: (list: ThemeList) => void;
  refetch: () => Promise<ThemeList>;
}) {
  const t = useTranslations("settings.themes");
  const ts = useTranslations("settings");
  const nameOf = useThemeName();
  const [name, setName] = useState(item.name);
  const [draft, setDraft] = useState<Theme>(item.theme);
  const [state, setState] = useState<SaveState>(IDLE);
  const [confirming, setConfirming] = useState(false);
  const nameId = useId();

  const valid = parseTheme(draft);
  const dirty = name.trim() !== item.name || JSON.stringify(draft) !== JSON.stringify(item.theme);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!valid || item.preset) return;
    await run(setState, async () => {
      await api<ThemeItem>(`${PATH}/${item.id}`, { method: "PUT", body: { name: name.trim(), theme: valid }, version: item.version ?? undefined });
      onChanged(await refetch());
    });
  }

  return (
    <form className="settings-section" aria-label={nameOf(item)} onSubmit={(e) => void save(e)}>
      <h2 className="section-title">{nameOf(item)}</h2>
      {item.preset ? <p className="field-hint">{t("readOnly")}</p> : null}
      {isDefault ? <p className="field-hint">{t("defaultNote")}</p> : null}
      {!item.preset ? (
        <div className="field settings-narrow">
          <label htmlFor={nameId} className="field-label">
            {t("name")}
            <span aria-hidden="true"> *</span>
          </label>
          <input id={nameId} className="input" required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
      ) : null}
      <div className="theme-editor">
        <ThemeFields draft={draft} setDraft={setDraft} readOnly={item.preset} />
        <ThemePreview theme={valid ?? item.theme} productName={productName} logoUrl={logoUrl} />
      </div>
      {!valid ? <InvalidBanner /> : null}
      <SaveStatus state={state} />
      {confirming ? (
        <div className="banner banner-warning" role="alert">
          <Icon name="warning" size={20} />
          <span>{t("deleteConfirm", { name: item.name })}</span>
          <button
            type="button"
            className="button button-danger button-small"
            disabled={state.busy}
            onClick={() =>
              void run(setState, async () => {
                await api(`${PATH}/${item.id}`, { method: "DELETE" });
                onDeleted(await refetch());
              })
            }
          >
            {t("deleteYes")}
          </button>
          <button type="button" className="button button-secondary button-small" onClick={() => setConfirming(false)}>
            {t("keep")}
          </button>
        </div>
      ) : null}
      <div className="form-actions">
        {!item.preset && !isDefault ? (
          <button type="button" className="button button-secondary" disabled={state.busy} onClick={() => setConfirming(true)}>
            {t("delete")}
          </button>
        ) : null}
        {!isDefault ? (
          <button
            type="button"
            className="button button-secondary"
            disabled={state.busy || dirty}
            onClick={() => void run(setState, async () => onChanged(await api<ThemeList>(`${PATH}/default`, { method: "PUT", body: { theme_id: item.id } })))}
          >
            {t("makeDefault")}
          </button>
        ) : null}
        <button
          type="button"
          className="button button-secondary"
          disabled={!valid || state.busy}
          onClick={() => valid && onCopy(valid, t("copyName", { name: nameOf(item) }).slice(0, 60))}
        >
          {t("saveCopy")}
        </button>
        {!item.preset ? (
          <>
            <button
              type="button"
              className="button button-secondary"
              disabled={!dirty || state.busy}
              onClick={() => {
                setName(item.name);
                setDraft(item.theme);
              }}
            >
              {t("discard")}
            </button>
            <button type="submit" className="button button-primary" disabled={!valid || !dirty || state.busy} aria-busy={state.busy || undefined}>
              {state.busy ? ts("saving") : ts("save")}
            </button>
          </>
        ) : null}
      </div>
    </form>
  );
}

function NewTheme({
  from,
  initialName,
  productName,
  logoUrl,
  onCancel,
  onCreated,
}: {
  from: Theme;
  initialName: string;
  productName: string;
  logoUrl: string | null;
  onCancel: () => void;
  onCreated: (list: ThemeList, id: string) => void;
}) {
  const t = useTranslations("settings.themes");
  const ts = useTranslations("settings");
  const [name, setName] = useState(initialName);
  const [draft, setDraft] = useState<Theme>(from);
  const [state, setState] = useState<SaveState>(IDLE);
  const nameId = useId();
  const valid = parseTheme(draft);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    if (!valid) return;
    await run(setState, async () => {
      const created = await api<ThemeItem>(PATH, { method: "POST", body: { name: name.trim(), theme: valid } });
      onCreated(await api<ThemeList>(PATH), created.id);
    });
  }

  return (
    <form className="settings-section" aria-label={t("newTitle")} onSubmit={(e) => void create(e)}>
      <h2 className="section-title">{t("newTitle")}</h2>
      <div className="field settings-narrow">
        <label htmlFor={nameId} className="field-label">
          {t("name")}
          <span aria-hidden="true"> *</span>
        </label>
        <input id={nameId} className="input" required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </div>
      <div className="theme-editor">
        <ThemeFields draft={draft} setDraft={setDraft} />
        <ThemePreview theme={valid ?? from} productName={productName} logoUrl={logoUrl} />
      </div>
      {!valid ? <InvalidBanner /> : null}
      <SaveStatus state={state} />
      <div className="form-actions">
        <button type="button" className="button button-secondary" disabled={state.busy} onClick={onCancel}>
          {t("cancel")}
        </button>
        <button type="submit" className="button button-primary" disabled={!valid || !name.trim() || state.busy} aria-busy={state.busy || undefined}>
          {state.busy ? ts("saving") : t("create")}
        </button>
      </div>
    </form>
  );
}

function InvalidBanner() {
  const t = useTranslations("settings.branding");
  return (
    <p className="banner banner-warning" role="status">
      <Icon name="warning" size={20} />
      <span>{t("themeInvalid")}</span>
    </p>
  );
}
