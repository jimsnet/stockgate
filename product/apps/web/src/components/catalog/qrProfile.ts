import type { FormValues } from "./FormDialog";
import type { QrProfile } from "./types";

/** The profile's settings as flat form fields (qr_*), so the generic form can edit them. */
export function profileToValues(profile: QrProfile): FormValues {
  return {
    qr_parser: profile.parser,
    qr_identity: profile.parser === "gs1" ? profile.identity : "auto",
    qr_template: profile.parser === "url_template" ? profile.template : "",
    qr_pattern: profile.parser === "regex" ? profile.pattern : "",
    qr_date_format: profile.parser === "url_template" || profile.parser === "regex" ? profile.date_format : "YYMMDD",
  };
}

export function valuesToProfile(values: FormValues): QrProfile {
  const text = (name: string) => String(values[name] ?? "").trim();
  switch (values.qr_parser) {
    case "gs1":
      return { parser: "gs1", identity: (text("qr_identity") || "auto") as "auto" };
    case "url_template":
      return { parser: "url_template", template: text("qr_template"), date_format: text("qr_date_format") || "YYMMDD" };
    case "regex":
      // a pattern is not trimmed: spaces may be part of it
      return { parser: "regex", pattern: String(values.qr_pattern ?? ""), date_format: text("qr_date_format") || "YYMMDD" };
    default:
      return { parser: "opaque" };
  }
}

/** Replaces the qr_* fields of a request body by one qr_profile (only when one of them changed). */
export function nestProfile(body: Record<string, unknown>, values: FormValues, creating: boolean): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  let touched = creating;
  for (const [key, value] of Object.entries(body)) {
    if (key.startsWith("qr_")) touched = true;
    else out[key] = value;
  }
  if (touched) out.qr_profile = valuesToProfile(values);
  return out;
}
