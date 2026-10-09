"use client";

import { useTranslations } from "next-intl";
import { useDates, useLoad, useQty } from "../ops/data";
import { ErrorBanner, Loading } from "../ops/ui";
import { PartyBlock, PrintFrame, useCompany } from "./PrintDoc";
import type { PurchaseOrder } from "./types";
import { Totals, useMoney } from "./ui";

export function PurchaseOrderPrint({ id }: { id: string }) {
  const t = useTranslations("commerce.po");
  const tp = useTranslations("commerce.print");
  const { data: order, error, reload } = useLoad<PurchaseOrder>(`commerce/v1/purchase-orders/${id}`);
  const company = useCompany();
  const dates = useDates();
  const qty = useQty();
  const money = useMoney();
  if (error) return <ErrorBanner error={error} onRetry={reload} />;
  if (!order) return <Loading />;
  const buyer = company?.legal_name ?? company?.company_name ?? order.facility.name;
  return (
    <PrintFrame back={{ href: `/app/purchase-orders/${order.id}`, label: order.number }} title={order.number}>
      <header className="print-head">
        <div>
          <p className="print-company">{buyer}</p>
          <h2 className="print-title">{tp("purchaseOrder")}</h2>
        </div>
        <dl className="print-meta">
          <div>
            <dt>{tp("number")}</dt>
            <dd className="code">{order.number}</dd>
          </div>
          <div>
            <dt>{t("orderDate")}</dt>
            <dd>{dates.date(order.order_date)}</dd>
          </div>
          <div>
            <dt>{t("expectedDate")}</dt>
            <dd>{dates.date(order.expected_date)}</dd>
          </div>
          <div>
            <dt>{t("paymentTerms")}</dt>
            <dd>{t("days", { days: order.payment_terms_days })}</dd>
          </div>
          {order.supplier_ref ? (
            <div>
              <dt>{t("supplierRef")}</dt>
              <dd>{order.supplier_ref}</dd>
            </div>
          ) : null}
        </dl>
      </header>
      <div className="print-parties">
        <PartyBlock heading={tp("supplier")} party={order.supplier} address={order.supplier.address} taxLabel={tp("taxId")} />
        <PartyBlock
          heading={tp("deliverTo")}
          party={{ name: buyer === order.facility.name ? buyer : `${buyer} — ${order.facility.name}`, tax_id: order.facility.tax_id }}
          address={order.facility.address}
          taxLabel={tp("taxId")}
        />
      </div>
      <table className="print-table">
        <thead>
          <tr>
            <th>#</th>
            <th>{tp("item")}</th>
            <th>{tp("hsn")}</th>
            <th className="num">{tp("quantity")}</th>
            <th className="num">{tp("rate")}</th>
            <th className="num">{tp("taxable")}</th>
            <th className="num">{tp("taxRate")}</th>
            <th className="num">{tp("tax")}</th>
          </tr>
        </thead>
        <tbody>
          {order.lines.map((l) => (
            <tr key={l.id}>
              <td>{l.line_no}</td>
              <td>
                <span className="code">{l.sku_code}</span> {l.sku_name}
                {l.description ? <div className="print-note">{l.description}</div> : null}
              </td>
              <td className="code">{l.hsn_code ?? ""}</td>
              <td className="num">
                {qty(l.quantity)} {l.uom_code}
              </td>
              <td className="num">{money(l.unit_price, order.currency)}</td>
              <td className="num">{money(l.net_amount, order.currency)}</td>
              <td className="num">{l.tax_rate} %</td>
              <td className="num">{money(l.tax_amount, order.currency)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="print-totals">
        <Totals subtotal={order.subtotal} taxes={order.taxes} taxTotal={order.tax_total} total={order.total} currency={order.currency} />
      </div>
      {order.notes ? <p className="print-note">{order.notes}</p> : null}
      <footer className="print-sign">
        <p>{tp("authorised", { name: buyer })}</p>
        <p className="print-sign-line">{tp("signatory")}</p>
      </footer>
    </PrintFrame>
  );
}
