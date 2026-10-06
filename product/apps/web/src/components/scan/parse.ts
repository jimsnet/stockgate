/** Same rules as the QR service (services/svc-qr/src/wms_qr/common.py): what a scanned text stands for. */

export const TARGETS = ["item", "sku", "facility", "store"] as const;
export type Target = (typeof TARGETS)[number];

const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$/;
const URI_RE = /^[A-Za-z][A-Za-z0-9+.-]*:\/\/(.+)$/;

export interface Scanned {
  code: string;
  /** null = not stated (a bare code typed in or read from a 1D barcode) */
  target: Target | null;
}

export function parseValue(value: string): Scanned | null {
  let text = value.trim();
  const match = URI_RE.exec(text);
  if (match) {
    const rest = match[1]!;
    const slash = rest.indexOf("/");
    const head = slash < 0 ? rest : rest.slice(0, slash);
    const tail = slash < 0 ? "" : rest.slice(slash + 1);
    if ((TARGETS as readonly string[]).includes(head) && tail) {
      return CODE_RE.test(tail) ? { code: tail, target: head as Target } : null;
    }
    text = rest;
  }
  return CODE_RE.test(text) ? { code: text, target: null } : null;
}

/** The text a label's QR code carries: ``<tenant scheme><target>/<code>``, e.g. ``wms://item/P-000001``. */
export function payload(scheme: string, target: string, code: string): string {
  return `${scheme}${target}/${code}`;
}
