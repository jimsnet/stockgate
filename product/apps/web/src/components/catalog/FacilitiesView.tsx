"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { Icon } from "../Icon";
import { IconButton } from "../IconButton";
import { addressFields, addressValues, nestAddress, TAX_ID_PATTERN, useAddressLabels, useTaxOptions } from "./commercial";
import { FormDialog, useErrorMessage, type FieldDef, type FormValues, type Mode } from "./FormDialog";
import { StatusBadge } from "./ResourceManager";
import { CODE_PATTERN, FACILITY_TYPES, type FacilityNode } from "./types";

type DialogState = { mode: Mode; node: FacilityNode | null; initial: FormValues } | null;

/** Nodes matching the search, plus their ancestors so each match keeps its place in the tree. */
export function filterTree(nodes: FacilityNode[], term: string): FacilityNode[] {
  const needle = term.trim().toLowerCase();
  if (!needle) return nodes;
  const out: FacilityNode[] = [];
  for (const node of nodes) {
    const children = filterTree(node.children, term);
    const hit = node.code.toLowerCase().includes(needle) || node.name.toLowerCase().includes(needle);
    if (hit || children.length) out.push({ ...node, children: hit ? node.children : children });
  }
  return out;
}

function flatten(nodes: FacilityNode[], out: FacilityNode[] = []): FacilityNode[] {
  for (const node of nodes) {
    out.push(node);
    flatten(node.children, out);
  }
  return out;
}

interface Props {
  canWrite: boolean;
  /** creating top-level facilities needs access to every facility */
  canCreateRoot: boolean;
}

export function FacilitiesView({ canWrite, canCreateRoot }: Props) {
  const t = useTranslations("catalog.facilities");
  const common = useTranslations("catalog.common");
  const terms = useTranslations("catalog.commercial");
  const addressLabels = useAddressLabels();
  const { regions } = useTaxOptions();
  const message = useErrorMessage();
  const [tree, setTree] = useState<FacilityNode[] | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [actionError, setActionError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [showInactive, setShowInactive] = useState(false);
  const [term, setTerm] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<DialogState>(null);
  const [reloads, setReloads] = useState(0);
  const reload = useCallback(() => setReloads((n) => n + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    api<FacilityNode[]>("catalog/v1/facilities/tree", {
      query: { status: showInactive ? undefined : "active" },
      signal: controller.signal,
    })
      .then(setTree)
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setLoadError(error);
      });
    return () => controller.abort();
  }, [showInactive, reloads]);

  const all = useMemo(() => flatten(tree ?? []), [tree]);
  const visible = useMemo(() => filterTree(tree ?? [], term), [tree, term]);

  const fields = useMemo<FieldDef[]>(() => {
    const editing = dialog?.mode === "edit" ? dialog.node : null;
    // a facility cannot move under itself or its own descendants
    const parents = all.filter(
      (n) => !editing || (n.id !== editing.id && !n.path.startsWith(`${editing.path}.`)),
    );
    return [
      { name: "code", label: t("code"), kind: "text", required: true, createOnly: true, upper: true, maxLength: 32, pattern: CODE_PATTERN, hint: t("codeHint") },
      { name: "name", label: t("name"), kind: "text", required: true, maxLength: 200 },
      { name: "type", label: t("type"), kind: "select", required: true, options: FACILITY_TYPES.map((v) => ({ value: v, label: t(`types.${v}`) })), hint: t("typeHint") },
      {
        name: "parent_id",
        label: t("parent"),
        kind: "select",
        nullable: true,
        required: !canCreateRoot,
        options: parents.map((n) => ({ value: n.id, label: `${n.path} — ${n.name}` })),
        hint: canCreateRoot ? t("parentHint") : undefined,
      },
      { name: "timezone", label: t("timezone"), kind: "text", nullable: true, maxLength: 64, hint: t("timezoneHint") },
      { name: "tax_id", label: terms("taxId"), kind: "text", nullable: true, upper: true, maxLength: 20, pattern: TAX_ID_PATTERN, hint: t("taxIdHint"), section: terms("section") },
      ...addressFields("addr", addressLabels(terms("address")), regions),
    ];
  }, [t, terms, all, dialog, canCreateRoot, addressLabels, regions]);

  function openCreate(parent: FacilityNode | null) {
    const childType = parent ? FACILITY_TYPES[Math.min(FACILITY_TYPES.indexOf(parent.type) + 1, FACILITY_TYPES.length - 1)] : "warehouse";
    setDialog({
      mode: "create",
      node: null,
      initial: { code: "", name: "", type: childType ?? "bin", parent_id: parent?.id ?? "", timezone: "", tax_id: "", ...addressValues("addr", null) },
    });
  }

  function openEdit(node: FacilityNode) {
    setDialog({
      mode: "edit",
      node,
      initial: {
        code: node.code,
        name: node.name,
        type: node.type,
        parent_id: node.parent_id ?? "",
        timezone: node.timezone ?? "",
        tax_id: node.tax_id ?? "",
        ...addressValues("addr", node.address),
      },
    });
  }

  async function save(body: Record<string, unknown>) {
    if (!dialog) return;
    if (dialog.mode === "create") {
      await api("catalog/v1/facilities", { method: "POST", body });
    } else if (dialog.node) {
      await api(`catalog/v1/facilities/${dialog.node.id}`, { method: "PATCH", body, version: dialog.node.version });
    }
    setDialog(null);
    setSaved(true);
    reload();
  }

  async function toggle(node: FacilityNode) {
    setActionError(null);
    setSaved(false);
    try {
      await api(`catalog/v1/facilities/${node.id}`, {
        method: "PATCH",
        body: { status: node.status === "active" ? "inactive" : "active" },
        version: node.version,
      });
      setSaved(true);
    } catch (error) {
      setActionError(error);
    }
    reload();
  }

  const flip = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  function renderNodes(nodes: FacilityNode[], level: number): React.ReactNode {
    return (
      <ul className={level === 0 ? "tree" : "tree-group"}>
        {nodes.map((node) => {
          const open = !collapsed.has(node.id) || term.trim() !== "";
          const groupId = `fac-${node.id}`;
          return (
            <li key={node.id} className="tree-item" data-inactive={node.status !== "active" || undefined}>
              <div className="tree-row">
                {node.children.length ? (
                  <button
                    type="button"
                    className="icon-button tree-toggle"
                    aria-expanded={open}
                    aria-controls={groupId}
                    aria-label={open ? t("collapse", { name: node.name }) : t("expand", { name: node.name })}
                    onClick={() => flip(node.id)}
                  >
                    <span className="tree-chevron" data-open={open}>
                      <Icon name="chevron" size={18} />
                    </span>
                  </button>
                ) : (
                  <span className="tree-spacer" aria-hidden="true" />
                )}
                <div className="tree-label">
                  <span className="tree-name">{node.name}</span>
                  <span className="cell-meta">
                    <code className="code">{node.path}</code> · {t(`types.${node.type}`)}
                    {node.timezone ? ` · ${node.timezone}` : ""}
                    {node.tax_id ? ` · ${node.tax_id}` : ""}
                  </span>
                </div>
                {node.status !== "active" ? <StatusBadge status={node.status} /> : null}
                {canWrite ? (
                  <div className="row-actions">
                    {node.status === "active" && node.type !== "bin" ? (
                      <IconButton icon="plus" label={t("addChild")} onClick={() => openCreate(node)} />
                    ) : null}
                    <IconButton icon="edit" label={common("edit")} onClick={() => openEdit(node)} />
                    <IconButton
                      icon={node.status === "active" ? "deactivate" : "activate"}
                      label={node.status === "active" ? common("deactivate") : common("activate")}
                      onClick={() => void toggle(node)}
                    />
                  </div>
                ) : null}
              </div>
              {node.children.length && open ? <div id={groupId}>{renderNodes(node.children, level + 1)}</div> : null}
            </li>
          );
        })}
      </ul>
    );
  }

  return (
    <section className="resource" aria-label={t("listLabel")}>
      <div className="toolbar">
        <label className="field-inline toolbar-search">
          <span className="visually-hidden">{common("search")}</span>
          <input type="search" className="input" placeholder={common("search")} value={term} onChange={(e) => setTerm(e.target.value)} />
        </label>
        <label className="field-check-inline">
          <input type="checkbox" className="checkbox" checked={showInactive} onChange={(e) => setShowInactive(e.target.checked)} />
          <span>{t("showInactive")}</span>
        </label>
        <div className="toolbar-spacer" />
        {canWrite && canCreateRoot ? (
          <button type="button" className="button button-primary" onClick={() => openCreate(null)}>
            {t("add")}
          </button>
        ) : null}
      </div>

      <div aria-live="polite" className="live">
        {saved ? (
          <p className="banner banner-info" role="status">
            {common("saved")}
          </p>
        ) : null}
        {actionError ? (
          <p className="banner banner-danger" role="alert">
            <Icon name="warning" size={20} />
            <span>{message(actionError)}</span>
          </p>
        ) : null}
      </div>

      {loadError ? (
        <div className="banner banner-danger" role="alert">
          <Icon name="warning" size={20} />
          <span>{message(loadError)}</span>
          <button type="button" className="button button-secondary" onClick={reload}>
            {common("retry")}
          </button>
        </div>
      ) : tree === null ? (
        <p className="loading" role="status" aria-busy="true">
          {common("loading")}
        </p>
      ) : visible.length === 0 ? (
        <div className="empty-state">
          <div className="empty-icon">
            <Icon name="facilities" size={32} />
          </div>
          <h2 className="empty-title">{term ? common("noResults") : t("emptyTitle")}</h2>
          <p className="empty-body">{term ? common("noResultsBody") : t("emptyBody")}</p>
          {canWrite && canCreateRoot && !term ? (
            <button type="button" className="button button-primary" onClick={() => openCreate(null)}>
              {t("add")}
            </button>
          ) : null}
        </div>
      ) : (
        renderNodes(visible, 0)
      )}

      {canWrite ? (
        <FormDialog
          open={dialog !== null}
          title={dialog?.mode === "edit" ? t("editTitle") : t("createTitle")}
          mode={dialog?.mode ?? "create"}
          fields={fields}
          initial={dialog?.initial ?? EMPTY}
          onSubmit={save}
          onClose={() => setDialog(null)}
          transform={(body, values, mode) => nestAddress(body, values, "addr", "address", mode)}
        />
      ) : null}
    </section>
  );
}

const EMPTY: FormValues = {};
