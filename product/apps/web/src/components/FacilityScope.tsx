"use client";

import { useTranslations } from "next-intl";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, type Paged } from "@/lib/api";
import { FACILITY_COOKIE, MAX_FACILITY_SELECTION } from "@/lib/constants";
import { Icon } from "./Icon";

interface FacilityRow {
  id: string;
  code: string;
  name: string;
  path: string;
}

interface Scope {
  /** chosen facility ids; empty means every facility the user may see */
  selected: string[];
  choose: (ids: string[]) => void;
}

const ScopeContext = createContext<Scope>({ selected: [], choose: () => undefined });

/**
 * The facilities the user is working in, picked in the top bar and kept in a cookie (read on the server, so
 * a reload keeps the choice). It only narrows lists: the services still limit everything to the user's scopes.
 */
export function FacilityScopeProvider({ initial, children }: { initial: string[]; children: React.ReactNode }) {
  const [selected, setSelected] = useState(initial);
  const value = useMemo<Scope>(
    () => ({
      selected,
      choose: (ids) => {
        const next = ids.slice(0, MAX_FACILITY_SELECTION);
        const secure = window.location.protocol === "https:" ? "; Secure" : "";
        const age = next.length ? 31536000 : 0;
        document.cookie = `${FACILITY_COOKIE}=${encodeURIComponent(next.join(","))}; Path=/; Max-Age=${age}; SameSite=Lax${secure}`;
        setSelected(next);
      },
    }),
    [selected],
  );
  return <ScopeContext.Provider value={value}>{children}</ScopeContext.Provider>;
}

/** Query value for list endpoints (`facility_id`, repeated); undefined when every facility is shown. */
export function useFacilityFilter(): string[] | undefined {
  const { selected } = useContext(ScopeContext);
  return selected.length ? selected : undefined;
}

export function FacilitySwitcher() {
  const t = useTranslations("shell");
  const { selected, choose } = useContext(ScopeContext);
  const popover = useRef<HTMLDivElement>(null);
  const [facilities, setFacilities] = useState<FacilityRow[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [draft, setDraft] = useState<string[]>(selected);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api<Paged<FacilityRow>>("catalog/v1/facilities", { query: { status: "active", limit: 200 }, signal: controller.signal })
      .then((p) => setFacilities([...p.items].sort((a, b) => a.path.localeCompare(b.path))))
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setFailed(true);
      });
    return () => controller.abort();
  }, []);

  const first = facilities?.find((f) => f.id === selected[0]);
  const label =
    selected.length === 0 ? t("scopeAll") : selected.length === 1 && first ? first.code : t("scopeCount", { count: selected.length });
  const term = filter.trim().toLowerCase();
  const shown = (facilities ?? []).filter((f) => !term || f.code.toLowerCase().includes(term) || f.name.toLowerCase().includes(term));

  function toggle(id: string) {
    setDraft((d) => (d.includes(id) ? d.filter((x) => x !== id) : [...d, id]));
  }

  function apply(ids: string[]) {
    choose(ids);
    popover.current?.hidePopover?.();
  }

  return (
    <div className="scope-switcher">
      <button
        type="button"
        className="chip chip-button"
        popoverTarget="facility-popover"
        aria-label={`${t("scopeLabel")}: ${label}`}
        title={selected.length === 1 ? first?.name : undefined}
      >
        <Icon name="pin" size={18} />
        <span className="chip-text">{label}</span>
      </button>
      <div
        id="facility-popover"
        ref={popover}
        popover="auto"
        className="popover popover-wide"
        role="dialog"
        aria-label={t("scopeLabel")}
        onToggle={(event) => {
          if ((event.nativeEvent as ToggleEvent).newState === "open") {
            setDraft(selected);
            setFilter("");
          }
        }}
      >
        <p className="popover-title">{t("scopeLabel")}</p>
        <p className="popover-meta">{t("scopeHint")}</p>
        {failed ? (
          <p className="field-hint">{t("scopeUnavailable")}</p>
        ) : facilities === null ? (
          <p className="field-hint">…</p>
        ) : (
          <>
            {facilities.length > 8 ? (
              <input type="search" className="input" placeholder={t("scopeSearch")} aria-label={t("scopeSearch")} value={filter} onChange={(e) => setFilter(e.target.value)} />
            ) : null}
            <ul className="scope-list">
              {shown.map((f) => (
                <li key={f.id} style={{ paddingInlineStart: `${(f.path.split(".").length - 1) * 1.25}rem` }}>
                  <label className="field-check">
                    <input
                      type="checkbox"
                      className="checkbox"
                      checked={draft.includes(f.id)}
                      disabled={!draft.includes(f.id) && draft.length >= MAX_FACILITY_SELECTION}
                      onChange={() => toggle(f.id)}
                    />
                    <span className="code">{f.code}</span>
                    <span className="cell-meta">{f.name}</span>
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}
        <div className="popover-actions">
          <button type="button" className="button button-secondary" onClick={() => apply([])}>
            {t("scopeAll")}
          </button>
          <button type="button" className="button button-primary" disabled={draft.length === 0} onClick={() => apply(draft)}>
            {t("scopeApply")}
          </button>
        </div>
      </div>
    </div>
  );
}
