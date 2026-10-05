type Level = "debug" | "info" | "warn" | "error";

const REDACT = /token|secret|password|authorization|cookie|code_verifier/i;

function clean(fields: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, REDACT.test(k) ? "[redacted]" : v]));
}

/** One JSON line per event, like the Python services, so one log pipeline handles both. */
export function log(level: Level, msg: string, fields: Record<string, unknown> = {}): void {
  const line = JSON.stringify({
    ts: new Date().toISOString(),
    level: level.toUpperCase(),
    logger: "web",
    msg,
    service: "web",
    env: process.env.WMS_ENV ?? "dev",
    ...clean(fields),
  });
  (level === "error" ? console.error : level === "warn" ? console.warn : console.log)(line);
}
