# Decisions — orders, invoicing and tax (2026-10-09)

Decisions taken while adding purchase orders, customer orders, invoicing and tax to Release 1 (tracker items
R1-09 to R1-15). Adding them lifts scope freeze B4 for orders. Design detail is in
[04 Domain model §2.6, §3.7–3.9](../design/04-domain-model.md) and [06 API design §6c](../design/06-api-design.md).
Full log in [tracking-status.md](tracking-status.md).

## Settled decisions

| # | Topic | Decision |
|---|-------|----------|
| O1 | Where it lives | A separate service, **svc-commerce** (schema `commerce`, API `/api/commerce/v1`), owns everything that carries money: orders, bills, invoices, payments, tax and e-invoicing. Stock still moves only in svc-workflow and svc-inventory; the services talk through the outbox and Kafka (`wms.commerce.events`, `wms.commerce.commands`) |
| O2 | Customers | A catalog master like suppliers (GSTIN, billing and shipping address with region, currency, payment terms, credit limit), replicated through `catalog.customer_*` |
| O3 | Tax | **Data-driven engine per country**, not code: regime, categories, dated rates and components (`intra_region`, `inter_region`, `always`). India GST is the seed pack (0, 0.25, 3, 5, 18, 40 %; 12 % and 28 % kept inactive as history; state codes; CGST + SGST within a state, IGST between states). Administrators edit it under Administration > Tax |
| O4 | Place of supply | The supplying facility's region against the customer's shipping (or the supplier's) region. Tax is rounded per line and per component; the invoice total per the regime |
| O5 | Currency | Each document has a currency and a hand-entered exchange rate to the tenant's base currency (no rate feed). Amounts `numeric(18,2)`, quantities 6 decimals |
| O6 | Approvals | Purchase orders above a threshold (0 = all), bills, and customer orders that need it (tenant setting, or over the credit limit) need an approver who is not the author, unless the tenant allows self-approval (default off) |
| O7 | Receipts and POs | A receipt may name a purchase order and its lines; workflow refuses over-receipt beyond the tolerance. Commerce tracks received, accepted (QC) and rejected quantities per order line from workflow's events |
| O8 | Three-way match | A bill line matches when its quantity ≤ accepted − already billed, its price is within the price tolerance and its tax category agrees. Otherwise `exception`, which an approver may override with a reason |
| O9 | Make to order | A `make` line raises a production issue from the SKU's active recipe (only semi-finished and finished SKUs); short sub-assemblies are listed and can be raised with one click |
| O10 | Dispatch | A new workflow document (delivery note, `DN-`) and a new inventory transaction kind `dispatch`; only QC-passed stock leaves; picking reuses scanning. It sits under Stock movement, since it is warehouse work |
| O11 | Invoice numbering | `INV/<fy>/<5 digits>` (at most 16 characters, as GST requires), a gap-free series **per facility (GST registration) and financial year**; the year starts in April by default (tenant setting) |
| O12 | Invoice changes | An issued invoice is frozen. It may be cancelled only without payments and before e-invoice registration (or after the IRN was cancelled on the portal). **Credit notes are R2** |
| O13 | Printing | Purchase orders, delivery notes and invoices print from print-CSS pages; "Save as PDF" gives the PDF. Exports are CSV (invoices, bills, payments) plus a GSTR-1-style CSV; no direct GST return filing |
| O14 | E-invoice off by default | Built but **switched off until an administrator configures a GSTIN**. Off, an invoice can be downloaded as IRP JSON and its IRN entered by hand; the same for e-way bills |
| O15 | Credentials | Portal credentials live **only in OpenBao** (`secret/wms/<env>/einvoice/<tenant>`), are put there by operations, are held only in memory, and are never accepted or shown by the API or UI. Switching a GSTIN on without them is refused |
| O16 | Portal calls | Never inside a user request: issuing puts `commerce.einvoice_requested` in the outbox and a commerce consumer calls the portal. Retryable failures back off and retry; the last failure goes to the dead letter and marks the invoice failed (the user retries). Every call is logged in `einvoice_deliveries` |
| O17 | Providers | `nic_irp` talks to NIC directly with its mandated encryption (RSA for the login, AES-256-ECB with the session key for payloads); `gsp` sends the same requests as plain JSON to a GSP that encrypts for us |
| O18 | E-way bill | Made **from the IRN** through the IRP when the GSTIN has e-way bills on and the dispatch value reaches the threshold (₹50,000 by default, editable). B2C sales, or anything without an IRN, take an e-way bill number entered by hand |
| O19 | IRN cancel | The IRP allows cancelling an IRN within 24 hours; the user cancels on the portal and records it here (within that window), after which the invoice may be cancelled |
| O20 | Roles | New roles `purchasing`, `sales` and `accounts`; admins and supervisors keep full access, viewers read. New navigation group **Orders**; Dispatches under Stock movement, Customers under Master data, Tax and Integrations under Administration |

## Not in Release 1

- Credit notes and debit notes (returns, price corrections).
- Automatic exchange rates.
- E-invoice cancellation through the API (cancel on the portal, then record it).
- Filing GST returns; only the GSTR-1-style CSV is produced.
