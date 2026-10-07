"use client";

import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";
import type { Paged } from "@/lib/api";
import { rowOpen } from "../rowOpen";
import { useDates, useLoad, useQty } from "./data";
import { DocLink, SkuLink, TraceLink } from "./StockLinks";
import type { DocRef, StockItemHit, Trace, TraceInput, TraceItem, TraceUse } from "./types";
import { Empty, ErrorBanner, Facts, Loading, type Option } from "./ui";

const HITS = 25;

/**
 * Batch genealogy: find a batch, unit or pack by its code or by the receipt / issue that brought it in, then see
 * where it came from (supplier receipts, through every production step) and what it went into.
 */
export function Traceability({
  item,
  search,
  onSearch,
  onItem,
}: {
  item: Option | null;
  search: string;
  onSearch: (q: string) => void;
  onItem: (item: Option) => void;
}) {
  const t = useTranslations("ops.trace");
  const id = useId();
  const [q, setQ] = useState(search);
  useEffect(() => setQ((current) => (current.trim() === search ? current : search)), [search]);
  useEffect(() => {
    const typed = q.trim();
    if (typed === search) return;
    const timer = setTimeout(() => onSearch(typed), 300);
    return () => clearTimeout(timer);
  }, [q, search, onSearch]);

  return (
    <>
      <p className="field-hint">{t("intro")}</p>
      <div className="toolbar toolbar-wrap">
        <label className="field-inline toolbar-search" htmlFor={id}>
          <span className="visually-hidden">{t("search")}</span>
          <input id={id} type="search" className="input" placeholder={t("search")} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
      </div>
      {search ? <Hits q={search} onPick={onItem} /> : null}
      {item ? <TraceView id={item.id} /> : !search ? <Empty title={t("startTitle")} body={t("startBody")} /> : null}
    </>
  );
}

function Hits({ q, onPick }: { q: string; onPick: (item: Option) => void }) {
  const t = useTranslations("ops.trace");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const dates = useDates();
  const { data, error, reload } = useLoad<Paged<StockItemHit>>("inventory/v1/stock-items", { q, limit: HITS });
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data) return <Loading />;
  if (data.items.length === 0) return <p className="field-hint">{t("noHits", { q })}</p>;
  return (
    <table className="data-table">
      <caption className="section-title">{t("hits", { count: data.total })}</caption>
      <thead>
        <tr>
          <th scope="col">{ti("code")}</th>
          <th scope="col">{ti("sku")}</th>
          <th scope="col">{ti("source")}</th>
          <th scope="col">{ti("onHand")}</th>
          <th scope="col">{ti("expiry")}</th>
        </tr>
      </thead>
      <tbody>
        {data.items.map((h) => {
          const pick = () => onPick({ id: h.stock_item_id, label: h.code });
          return (
            <tr key={h.stock_item_id} {...rowOpen(pick)}>
              <td data-label={ti("code")}>
                <button type="button" className="link link-button code" onClick={pick}>
                  {h.code}
                </button>
                <span className="cell-meta">
                  {ti(`kinds.${h.kind}`)}
                  {h.pack_code && h.pack_code !== h.code ? ` · ${h.pack_code}` : ""}
                </span>
              </td>
              <td data-label={ti("sku")}>
                <span className="code">{h.sku_code}</span>
                <span className="cell-meta">{h.sku_name}</span>
              </td>
              <td data-label={ti("source")} className="code">
                {h.source_number ?? "—"}
              </td>
              <td data-label={ti("onHand")}>
                {qty(h.on_hand)} <span className="cell-meta">{h.uom_code}</span>
              </td>
              <td data-label={ti("expiry")}>{dates.date(h.expiry_date)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** The supplier batches at the bottom of the "made from" tree: what a product was ultimately made of. */
function rawInputs(nodes: TraceInput[], out: TraceInput[] = []): TraceInput[] {
  for (const n of nodes) {
    if (n.inputs.length === 0) out.push(n);
    else rawInputs(n.inputs, out);
  }
  return out;
}

/** Every product batch made, at any level, from the traced batch. */
function madeProducts(uses: TraceUse[], out: { item: TraceItem; quantity: string; document: DocRef }[] = []) {
  for (const u of uses) {
    for (const o of u.outputs) {
      out.push({ item: o.item, quantity: o.quantity, document: u.document });
      madeProducts(o.used_in, out);
    }
  }
  return out;
}

function Origins({ item }: { item: TraceItem }) {
  const t = useTranslations("ops.trace");
  if (item.origins.length === 0) return <>—</>;
  return (
    <span className="trace-origins">
      {item.origins.map((o, i) => (
        <span key={`${o.document_id ?? i}`} title={t(`origin.${o.kind}`)}>
          <DocLink type={o.document_type} id={o.document_id} number={o.document_number} />
        </span>
      ))}
    </span>
  );
}

function ItemLabel({ item }: { item: TraceItem }) {
  return (
    <>
      <TraceLink id={item.stock_item_id} code={item.code} /> <span className="code">{item.sku_code}</span> <span className="cell-meta">{item.sku_name}</span>
    </>
  );
}

function TraceView({ id }: { id: string }) {
  const t = useTranslations("ops.trace");
  const ti = useTranslations("ops.inventory");
  const qty = useQty();
  const dates = useDates();
  const { data, error, reload } = useLoad<Trace>(`inventory/v1/stock-items/${id}/trace`);
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!data || data.item.stock_item_id !== id) return <Loading />;
  const { item } = data;
  const raw = rawInputs(data.inputs);
  const products = madeProducts(data.used_in);

  return (
    <div className="trace">
      <h2 className="section-title">{t("title", { code: item.code })}</h2>
      {data.truncated ? (
        <p className="banner banner-warning" role="note">
          {t("truncated")}
        </p>
      ) : null}
      <Facts
        items={[
          [ti("sku"), <SkuLink key="sku" id={item.sku_id} code={item.sku_code} />],
          [t("name"), item.sku_name],
          [ti("kind"), ti(`kinds.${item.kind}`)],
          ...(item.pack_code && item.pack_code !== item.code ? ([[ti("pack"), <span key="p" className="code">{item.pack_code}</span>]] as [string, React.ReactNode][]) : []),
          [ti("made"), dates.date(item.manufacture_date)],
          [ti("expiry"), dates.date(item.expiry_date)],
          [t("cameFrom"), <Origins key="o" item={item} />],
          [
            ti("onHand"),
            data.on_hand.length === 0 ? (
              t("noneLeft")
            ) : (
              <span key="oh" className="trace-origins">
                {data.on_hand.map((h) => (
                  <span key={`${h.facility_id}-${h.store_code}-${h.qc_status}`}>
                    {qty(h.quantity)} {item.uom_code} · <span className="code">{h.facility_code} / {h.store_code}</span> · {ti(`qc.${h.qc_status}`)}
                  </span>
                ))}
              </span>
            ),
          ],
        ]}
      />

      <section aria-labelledby="trace-back">
        <h3 id="trace-back" className="section-title">
          {t("madeFrom")}
        </h3>
        {data.inputs.length === 0 ? (
          <p className="field-hint">{item.origins.some((o) => o.kind === "production") ? t("madeFromNone") : t("fromSupplier")}</p>
        ) : (
          <>
            <table className="data-table">
              <caption className="visually-hidden">{t("rawMaterials")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("rawBatch")}</th>
                  <th scope="col">{t("receivedOn")}</th>
                  <th scope="col">{t("usedBy")}</th>
                  <th scope="col">{t("usedQty")}</th>
                </tr>
              </thead>
              <tbody>
                {raw.map((n, i) => (
                  <tr key={`${n.item.stock_item_id}-${n.document.document_id ?? ""}-${i}`}>
                    <td data-label={t("rawBatch")}>
                      <ItemLabel item={n.item} />
                    </td>
                    <td data-label={t("receivedOn")}>
                      <Origins item={n.item} />
                    </td>
                    <td data-label={t("usedBy")}>
                      <DocLink type={n.document.document_type} id={n.document.document_id} number={n.document.document_number} />
                    </td>
                    <td data-label={t("usedQty")}>
                      {qty(n.quantity)} <span className="cell-meta">{n.item.uom_code}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <details className="trace-details">
              <summary>{t("stepByStep")}</summary>
              <InputTree nodes={data.inputs} />
            </details>
          </>
        )}
      </section>

      <section aria-labelledby="trace-forward">
        <h3 id="trace-forward" className="section-title">
          {t("usedIn")}
        </h3>
        {data.used_in.length === 0 ? (
          <p className="field-hint">{t("notUsed")}</p>
        ) : (
          <>
            {products.length > 0 ? (
              <table className="data-table">
                <caption className="visually-hidden">{t("productsMade")}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t("productBatch")}</th>
                    <th scope="col">{t("madeBy")}</th>
                    <th scope="col">{t("madeQty")}</th>
                  </tr>
                </thead>
                <tbody>
                  {products.map((p, i) => (
                    <tr key={`${p.item.stock_item_id}-${i}`}>
                      <td data-label={t("productBatch")}>
                        <ItemLabel item={p.item} />
                      </td>
                      <td data-label={t("madeBy")}>
                        <DocLink type={p.document.document_type} id={p.document.document_id} number={p.document.document_number} />
                      </td>
                      <td data-label={t("madeQty")}>
                        {qty(p.quantity)} <span className="cell-meta">{p.item.uom_code}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="field-hint">{t("noProducts")}</p>
            )}
            <details className="trace-details" open={products.length === 0}>
              <summary>{t("stepByStep")}</summary>
              <UseTree uses={data.used_in} uom={item.uom_code} />
            </details>
          </>
        )}
      </section>

      <section aria-labelledby="trace-history">
        <h3 id="trace-history" className="section-title">
          {t("history")}
        </h3>
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">{t("when")}</th>
              <th scope="col">{t("what")}</th>
              <th scope="col">{ti("quantity")}</th>
              <th scope="col">{ti("place")}</th>
              <th scope="col">{ti("qcStatus")}</th>
              <th scope="col">{t("document")}</th>
            </tr>
          </thead>
          <tbody>
            {data.events.map((e, i) => (
              <tr key={i}>
                <td data-label={t("when")}>{dates.dateTime(e.occurred_at)}</td>
                <td data-label={t("what")}>{t.has(`kinds.${e.kind}` as never) ? t(`kinds.${e.kind}` as never) : e.kind}</td>
                <td data-label={ti("quantity")}>
                  {e.direction === "in" ? "+" : "−"}
                  {qty(e.quantity)} <span className="cell-meta">{item.uom_code}</span>
                </td>
                <td data-label={ti("place")} className="code">
                  {e.facility_code} / {e.store_code}
                </td>
                <td data-label={ti("qcStatus")}>{ti(`qc.${e.qc_status}`)}</td>
                <td data-label={t("document")}>
                  <DocLink type={e.document_type} id={e.document_id} number={e.document_number} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}

function InputTree({ nodes }: { nodes: TraceInput[] }) {
  const t = useTranslations("ops.trace");
  const qty = useQty();
  return (
    <ul className="trace-tree">
      {nodes.map((n, i) => (
        <li key={`${n.item.stock_item_id}-${i}`}>
          <ItemLabel item={n.item} />
          <span className="cell-meta">
            {t("treeUsed", { quantity: qty(n.quantity), uom: n.item.uom_code })}{" "}
            <DocLink type={n.document.document_type} id={n.document.document_id} number={n.document.document_number} />
            {" · "}
            {t("treeFrom")} <Origins item={n.item} />
          </span>
          {n.inputs.length > 0 ? <InputTree nodes={n.inputs} /> : null}
        </li>
      ))}
    </ul>
  );
}

function UseTree({ uses, uom }: { uses: TraceUse[]; uom: string }) {
  const t = useTranslations("ops.trace");
  const qty = useQty();
  const dates = useDates();
  return (
    <ul className="trace-tree">
      {uses.map((u, i) => (
        <li key={`${u.document.document_id ?? ""}-${i}`}>
          <DocLink type={u.document.document_type} id={u.document.document_id} number={u.document.document_number} />
          <span className="cell-meta">{t("treeIssued", { quantity: qty(u.quantity), uom, date: dates.date(u.occurred_at) })}</span>
          {u.outputs.length > 0 ? (
            <ul className="trace-tree">
              {u.outputs.map((o, j) => (
                <li key={`${o.item.stock_item_id}-${j}`}>
                  <ItemLabel item={o.item} />
                  <span className="cell-meta">{t("treeMade", { quantity: qty(o.quantity), uom: o.item.uom_code })}</span>
                  {o.used_in.length > 0 ? <UseTree uses={o.used_in} uom={o.item.uom_code} /> : null}
                </li>
              ))}
            </ul>
          ) : (
            <span className="cell-meta">{t("treeConsumed")}</span>
          )}
        </li>
      ))}
    </ul>
  );
}
